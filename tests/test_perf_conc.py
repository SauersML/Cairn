"""Startup, locks and telemetry when many copies of the tool run at once."""
import contextlib
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import cairn  # noqa: E402


class SharedState(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        patch = mock.patch.object(cairn, "_SHARED", self.dir)
        patch.start()
        self.addCleanup(patch.stop)

    def path(self, *parts):
        return os.path.join(self.dir, *parts)


def together(n, work):
    """Run work(i) in n threads released at once. flock belongs to the open
    file, so threads contend for the mutex exactly as processes do."""
    gate, out = threading.Barrier(n), [None] * n

    def one(i):
        gate.wait()
        out[i] = work(i)
    threads = [threading.Thread(target=one, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return out


class Locks(SharedState):
    def expire(self, nid):
        path = self.path("locks", nid + ".json")
        with open(path) as f:
            lock = json.load(f)
        lock["expires_at"] = time.time() - 1
        with open(path, "w") as f:
            json.dump(lock, f)

    def test_one_winner(self):
        for round_ in range(5):
            nid = f"hole-{round_}"
            if round_ % 2:      # an expired claim is up for grabs, once
                cairn.acquire_lock(nid, 60)
                self.expire(nid)
            got = together(24, lambda i: cairn.acquire_lock(nid, 60))
            won = [lock for lock, _ in got if lock]
            self.assertEqual(len(won), 1)
            self.assertEqual(cairn.read_lock(nid), won[0])
            self.assertTrue(all(holder == won[0] for lock, holder in got if not lock))

    def test_distinct_locks_all_succeed(self):
        got = together(24, lambda i: cairn.acquire_lock(f"hole-{i}", 60))
        self.assertTrue(all(lock for lock, _ in got))
        self.assertEqual(len(cairn.all_locks()), 24)

    def test_reader_never_deletes_a_fresh_lock(self):
        cairn.acquire_lock("hole", 60)
        self.expire("hole")
        sweep = cairn._sweep_locks

        def late(nids):     # someone claims between the read and the tidying
            self.assertEqual(nids, ["hole"])
            self.assertIsNotNone(cairn.acquire_lock("hole", 60)[0])
            sweep(nids)
        with mock.patch.object(cairn, "_sweep_locks", late):
            self.assertEqual(cairn.all_locks(), {})
        self.assertIsNotNone(cairn.read_lock("hole"))

    def test_expired_files_are_tidied_without_waiting(self):
        cairn.acquire_lock("hole", 60)
        self.expire("hole")
        with cairn._lock_mutex():       # busy: answer now, tidy later
            self.assertEqual(cairn.all_locks(), {})
            self.assertTrue(os.path.exists(self.path("locks", "hole.json")))
        self.assertEqual(cairn.all_locks(), {})
        self.assertFalse(os.path.exists(self.path("locks", "hole.json")))

    def test_unlock_spares_a_successor(self):
        cairn.acquire_lock("hole", 60)
        mutex = cairn._lock_mutex

        def slow(*flags):
            with mock.patch.object(cairn, "_lock_mutex", mutex):
                self.expire("hole")
                self.assertIsNotNone(cairn.acquire_lock("hole", 90)[0])
            return mutex(*flags)
        with mock.patch.object(cairn, "_lock_mutex", slow):
            self.assertFalse(cairn.release_lock("hole"))
        self.assertEqual(cairn.read_lock("hole")["ttl_seconds"], 90)

    def test_simultaneous_unlocks(self):
        cairn.acquire_lock("hole", 60)
        got = together(12, lambda i: cairn.release_lock("hole"))
        self.assertEqual(sorted(got), [False] * 11 + [True])

    def test_crash_before_replace_is_harmless(self):
        os.makedirs(self.path("locks"))
        with open(self.path("locks", "hole.json.tmp"), "w") as f:
            f.write('{"node": "ho')
        self.assertEqual(cairn.all_locks(), {})
        self.assertIsNotNone(cairn.acquire_lock("hole", 60)[0])
        self.assertEqual(os.listdir(self.path("locks")).count("hole.json.tmp"), 0)

    def test_format_on_disk(self):
        lock, _ = cairn.acquire_lock("hole", 60)
        with open(self.path("locks", "hole.json")) as f:
            self.assertEqual(f.read(), json.dumps(lock, indent=1))
        self.assertEqual(list(lock), ["node", "acquired_at", "ttl_seconds", "expires_at"])


def naive_attempts():
    counts = {}
    for e in cairn.read_telemetry():
        if e.get("cmd") != "lock" or e.get("exit") != 0:
            continue
        argv, nid, i = e.get("argv", []), None, 1
        while i < len(argv):
            if argv[i] == "--ttl":
                i += 2
                continue
            if isinstance(argv[i], str) and not argv[i].startswith("-"):
                nid = argv[i]
                break
            i += 1
        if nid:
            counts[nid] = counts.get(nid, 0) + 1
    return counts


class Telemetry(SharedState):
    def line(self, r):
        cmd = r.choice(["lock", "lock", "status", "search"])
        argv = r.choice([[cmd, f"n-{r.randrange(5)}"], [cmd, "--ttl", "5m", f"n-{r.randrange(5)}"],
                         [cmd, "--json"], [cmd, "lock"], [cmd]])
        return json.dumps({"ts": "t", "cmd": cmd, "argv": argv, "exit": r.choice([0, 0, 3]),
                           "ms": r.random()}) + "\n"

    def test_incremental_attempts_match_a_full_count(self):
        log = self.path("telemetry.jsonl")
        self.assertEqual(cairn.lock_attempts(), {})
        for seed in range(12):
            r = random.Random(seed)
            with mock.patch.object(cairn, "ATTEMPTS_SAVE", r.choice([1, 400, 1 << 16])):
                for _ in range(25):
                    text = "".join(self.line(r) for _ in range(r.randrange(6)))
                    event = r.random()
                    if event < .15:
                        text += self.line(r)[:r.randrange(1, 40)]    # cut short
                    elif event < .25:
                        text += self.line(r)[:-1]     # whole, newline missing
                    elif event < .3:
                        text += "not json\n\n"
                    mode = "a"
                    if event > .95:
                        mode = "w"          # truncated in place
                    elif event > .9:
                        os.replace(log, log + ".1")     # rotated
                    elif event > .85:       # rewritten at the same length
                        with open(log) as f:
                            lines = f.readlines()
                        r.shuffle(lines)
                        os.unlink(log)
                        text = "".join(lines)
                    with open(log, mode) as f:
                        f.write(text)
                    self.assertEqual(cairn.lock_attempts(), naive_attempts())

    def test_damaged_memo_is_ignored(self):
        with open(self.path("telemetry.jsonl"), "w") as f:
            f.write("".join(self.line(random.Random(i)) for i in range(20)))
        want = naive_attempts()
        for text in ("", "{", "[]", "3", '{"offset": -5}', '{"offset": "x"}'):
            with open(self.path("lock-attempts.json"), "w") as f:
                f.write(text)
            self.assertEqual(cairn.lock_attempts(), want)

    def test_resumes_from_the_memo(self):
        r = random.Random(0)
        with open(self.path("telemetry.jsonl"), "w") as f:
            f.write("".join(self.line(r) for _ in range(50)))
        with mock.patch.object(cairn, "ATTEMPTS_SAVE", 1):
            cairn.lock_attempts()
        want = naive_attempts()
        with mock.patch.object(cairn, "_locked_node", side_effect=AssertionError):
            self.assertEqual(cairn.lock_attempts(), want)

    def test_tail_reads_the_same_rows_as_the_whole_log(self):
        r = random.Random(1)
        with open(self.path("telemetry.jsonl"), "w") as f:
            for i in range(900):
                f.write(self.line(r) if i % 50 else "broken {\n")
                if i == 700:
                    f.write(json.dumps({"cmd": "x" * 90000}) + "\n")
            f.write('{"cut')
        rows = cairn.read_telemetry()
        for n in (1, 7, 198, 199, 200, 500, 5000):
            self.assertEqual(cairn._last_telemetry(n), rows[-n:])

    def test_one_write_per_line(self):
        with mock.patch.object(cairn.os, "write", wraps=os.write) as write:
            cairn.record_telemetry("search", ["search", "x" * 300000], 0, 1, 1)
        self.assertEqual(write.call_count, 1)
        self.assertEqual(len(cairn.read_telemetry()), 1)

    def test_legacy_log_is_carried_once(self):
        legacy = self.path("old")
        os.makedirs(legacy)
        with open(os.path.join(legacy, "telemetry.jsonl"), "w") as f:
            f.write('{"n": 1}\n{"n": 2}')
        with mock.patch.object(cairn, "STATE_DIR", legacy):
            together(12, lambda i: cairn.record_telemetry("status", [str(i)], 0, 1, 1))
            rows = cairn.read_telemetry()
        self.assertEqual([e["n"] for e in rows if "n" in e], [1, 2])
        self.assertEqual(len(rows), 14)


class ProjectKey(unittest.TestCase):
    def resolve(self, cache):
        env = {k: v for k, v in os.environ.items() if k != "CAIRN_STATE"}
        git = SimpleGit("git@example.org:Some/Repo.git\n")
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(cairn, "_SHARED", None), \
                mock.patch.object(cairn, "CACHE_DIR", cache), \
                mock.patch.object(cairn, "_git", git):
            return os.path.basename(cairn.shared_dir()), git.calls

    def test_an_unfinished_stamp_is_not_believed(self):
        with tempfile.TemporaryDirectory() as cache:
            stamp = os.path.join(cache, "project-key")
            open(stamp, "w").close()
            self.assertEqual(self.resolve(cache), ("some-repo", 1))
            self.assertEqual(self.resolve(cache), ("some-repo", 0))
            self.assertEqual(os.listdir(cache), ["project-key"])
            with open(stamp, "w") as f:     # as older versions wrote it
                f.write("other-key")
            self.assertEqual(self.resolve(cache), ("other-key", 0))
            with open(stamp, "w") as f:     # resolved: there is no key
                f.write("\n")
            self.assertEqual(self.resolve(cache), (".cairn", 0))


class SimpleGit:
    def __init__(self, url):
        self.url, self.calls = url, 0

    def __call__(self, *argv):
        self.calls += 1
        return subprocess.CompletedProcess(argv, 0, self.url, "")


class CommandLine(unittest.TestCase):
    def test_plain_calls_parse_as_argparse_would(self):
        words = ["--json", "--limit", "5", "--budget", "--ttl", "45m", "a", "b c", "--notes",
                 "--similar", "--goal", "--flat", "--tail", "--port", "--serve", "", "-5",
                 "--changed", "--all-hints", "--strict", "--", "--lim", "--limit=3", "-h", "-"]
        names = [n for name, aliases, _, _ in cairn.COMMAND_LINE for n in (name, *aliases)]
        r, plain = random.Random(0), 0
        calls = [[n, *extra] for n in names for extra in ([], ["a"], ["a", "--json"], ["--json", "a"])]
        calls += [[r.choice(names)] + [r.choice(words) for _ in range(r.randrange(1, 5))]
                  for _ in range(150)]
        for argv in calls:
            got = cairn._plain_args(argv)
            if got is None:
                continue        # argparse decides, as before
            plain += 1
            self.assertEqual(vars(got), vars(cairn._full_args(argv)), argv)
        self.assertGreater(plain, 30)
        self.assertIsNone(cairn._plain_args([]))

    def test_usage_errors_keep_their_exit_code(self):
        for argv in ([], ["bogus"], ["why"], ["search", "a", "--limit", "x"]):
            with self.assertRaises(SystemExit) as stop, contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                cairn._full_args(argv)
            self.assertEqual(stop.exception.code, cairn.EXIT_USAGE)

    def test_lazy_modules_can_be_used_and_patched(self):
        lazy = cairn._Lazy("subprocess")
        with mock.patch.object(cairn, "subprocess", lazy):
            with mock.patch("cairn.subprocess.run", return_value="patched"):
                self.assertEqual(cairn.subprocess.run(), "patched")
                self.assertEqual(lazy.run(), "patched")
            self.assertIs(cairn.subprocess, subprocess)
        self.assertIs(subprocess.run, lazy.run)


class Launcher(unittest.TestCase):
    def test_processes_race_for_one_lock_through_the_launcher(self):
        with tempfile.TemporaryDirectory() as top:
            bin_, repo = os.path.join(top, "tools"), os.path.join(top, "repo")
            os.makedirs(bin_)
            os.makedirs(os.path.join(repo, "research"))
            shutil.copy(os.path.join(ROOT, "bin", "cairn"), bin_)
            shutil.copy(os.path.join(ROOT, "cairn.py"), bin_)     # vendored side by side
            with open(os.path.join(repo, "research", "hole.md"), "w") as f:
                f.write("---\nrg: 2\nid: hole\nkind: claim\ntitle: A hole\nroot: true\n---\n\nText.\n")
            with open(os.path.join(repo, "json.py"), "w") as f:   # must not be imported
                f.write("raise SystemExit('imported from the working directory')\n")
            env = dict(os.environ, CAIRN_STATE=os.path.join(top, "state"))
            env.pop("CAIRN_ROOT", None)
            run = [os.path.join(bin_, "cairn"), "lock", "hole", "--json"]
            jobs = [subprocess.Popen(run, cwd=repo, env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True) for _ in range(6)]
            done = [(*job.communicate(), job.returncode) for job in jobs]
            self.assertEqual(sorted(code for _, _, code in done), [0] + [3] * 5, done)
            for out, _, code in done:
                self.assertEqual(json.loads(out)["status"], "claimed" if code else "locked")
            with open(os.path.join(top, "state", "telemetry.jsonl")) as f:
                rows = [json.loads(line) for line in f]
            self.assertEqual(sorted(e["exit"] for e in rows), [0] + [3] * 5)


if __name__ == "__main__":
    unittest.main()
