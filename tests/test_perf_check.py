"""The edit loop's shortcuts against the plain way of doing the same thing."""
import ast
import contextlib
import importlib.util
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

CAIRN = Path(__file__).resolve().parents[1] / "cairn.py"
WORDS = ("group ring field sofic amenable bound radical kernel not no rank "
         "two three lattice").split()


def load_cairn(root):
    """The module as a process started in `root` would see it."""
    with mock.patch.dict(os.environ, {"CAIRN_ROOT": str(root),
                                      "CAIRN_STATE": str(root / "state")}):
        spec = importlib.util.spec_from_file_location("cairn_check_test", CAIRN)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


class ParserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.cairn = load_cairn(Path(cls.tmp.name))

    def outcome(self, parse, text):
        try:
            meta, body = parse(text, "p.md")
        except self.cairn.FrontmatterError as e:
            return str(e)
        return repr(list(meta.items())), body

    def same(self, text):
        self.assertEqual(self.outcome(self.cairn._parse_lines, text),
                         self.outcome(self.cairn.parse_frontmatter, text),
                         repr(text))

    def test_odd_documents(self):
        for text in (
                "", "---", "---\n", "---\n---", "---\n---\n", "---\na: 1\n---",
                "---\na: 1\n---\n\n\nbody\n\n", "---\na: 1\n ---\t\nb: 2\n---\nx",
                "---\r\na: 1\r\n---\r\nbody\r\n", "\x0c---\na: 1\n---\nbody",
                "---\na: 1\n\x0c---\nb: 2\n---\nbody", "---\nt: a --- b\n---\nbody",
                "---\nl:\n  - \n---\n", "---\nl:\n  -\n---\n", "---\nl:\n---\n",
                "---\nl:\n  - a\n  k: v\n---\n", "---\nl:\n  k: v\n  k: w\n---\n",
                "---\nl:\n  k:\n---\n", "---\nl:\n  k: [a, b]\n---\n",
                "---\nl:\n  - a\n\n  - b\n---\n", "---\nl:\n \x0c- a\n---\n",
                "---\nl: [a,\n  b]\n---\n", "---\nl: [a\n---\n", "---\nl: [\n---\n",
                "---\nl: ['a,b', \"c]\", ]\n---\n", "---\nt: [a] and [b]\n---\n",
                "---\na: 1\na: 2\n---\n", "---\nl:\nl: 2\n---\n", "---\n  - a\n---\n",
                "---\nt: |\n  x\n---\n", "---\n# c\na: 1\n---\n", "---\nn: \u0663\n---\n",
                "---\nn: \u00b2\n---\n", "---\nn: -0\nm: -\n---\n", "---\nt: '\n---\n",
                "---\nt: a\u2028b\xa0\n---\n\x85body", "---\na: 1\n---\nx\n---\ny\n"):
            with self.subTest(text=text):
                self.same(text)

    def test_random_documents(self):
        rng = random.Random(1)
        values = ["", " ", " x", " [a, b]", " [", " []", " true", " ~", " 12", " 'q'",
                  " {a}", " a: b", " ---", " \xa0v\x0c", " # c", " [1, true, 'a,b']"]
        fast = 0
        for _ in range(4000):
            lines = []
            for _ in range(rng.randrange(6)):
                key, value = rng.choice("abcde"), rng.choice(values)
                lines.append(rng.choice([key + ":", key + ":", "  - ", "  " + key + ":"])
                             + value)
            if rng.random() < 0.1:
                lines.append(rng.choice(["", " ", "#", "x", " ---", "\t- a", "\r"]))
            text = "\n".join(["---", *lines, "---", rng.choice(["", "b", "\n---\nb\n"])])
            self.same(text)
            fast += self.cairn._parse_header("\n".join(lines)) is not None
        self.assertGreater(fast, 100)      # or this compared nothing


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "repo"
        self.research = self.root / "research"
        self.research.mkdir(parents=True)
        (self.root / ".gitignore").write_text(".cairn/\nstate/\nhistory-*\n")
        self.clock = 1_797_380_000

    def git(self, *argv, check=True):
        self.clock += 60
        stamp = f"{self.clock} +0000"
        env = dict(os.environ, GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp,
                   GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")
        return subprocess.run(["git", "-C", str(self.root), *argv], check=check,
                              capture_output=True, text=True, env=env).stdout

    def commit(self, message="c"):
        self.git("add", "-A")
        self.git("commit", "-qm", message, "--allow-empty")

    def node(self, nid, head, body="body"):
        (self.research / f"{nid}.md").write_text(
            f"---\nrg: 2\nid: {nid}\n{head}---\n\n{body}\n", encoding="utf-8")

    def claim(self, nid, extra="", title="a title", body="body"):
        self.node(nid, f"kind: claim\ntitle: {title}\n{extra}", body)

    def route(self, nid, target, *requires):
        self.node(nid, f"kind: route\ntitle: a route\ntarget: {target}\n"
                       f"requires: [{', '.join(requires)}]\n")

    def random_graph(self, rng, n=9):
        claims = [f"c{rng.choice(['', '-b', '-b-c'])}{i}" for i in range(n)]
        for i, cid in enumerate(claims):
            extra = "root: true\n" if i == 0 else ""
            if rng.random() < 0.2:
                extra += f"refuted_by: [{rng.choice(claims)}]\n"
            if rng.random() < 0.2:
                extra += f"invalidates: [r{rng.randrange(n)}]\n"
            self.claim(cid, extra, " ".join(rng.choices(WORDS, k=5)))
        for i in range(n):
            self.route(f"r{i}", rng.choice(claims),
                       *rng.sample(claims, rng.randrange(3)))
        return claims

    def disturb(self, rng, claims):
        """One random uncommitted change."""
        files = sorted(self.research.glob("[cr]*.md"))
        path = rng.choice(files)
        what = rng.randrange(7)
        if what == 0:
            path.unlink()
        elif what == 1:
            path.write_text(path.read_text() + "more\n")
        elif what == 2:
            self.route(f"r-new{rng.randrange(9)}", rng.choice(claims))
        elif what == 3:
            self.claim(f"c-new{rng.randrange(9)}")
        elif what == 4:
            path.write_text(path.read_text().replace("root: true", "root: 1"))
        elif what == 5:
            path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        else:
            new = f"{path.stem}-moved"
            (self.research / f"{new}.md").write_text(
                path.read_text().replace(f"id: {path.stem}\n", f"id: {new}\n"))
            path.unlink()
            self.git("add", "-A")

    @staticmethod
    def derived(graph):
        return (graph.established, graph.refuted, graph.invalidated, graph.provenance,
                graph.dead_work, graph.detached_tops, graph.frontier,
                {i: (n.status, n.blocked_on, n.reachable)
                 for i, n in graph.nodes.items()})

    def test_baselines_equal_a_checkout_of_head(self):
        rng = random.Random(3)
        reused = 0
        for _ in range(8):
            for old in self.research.glob("*.md"):
                old.unlink()
            claims = self.random_graph(rng)
            if not (self.root / ".git").exists():
                self.git("init", "-q")
            self.commit()
            cairn = load_cairn(self.root)
            plain, _ = cairn.compile_graph(use_cache=False)
            want = self.derived(plain)
            for _ in range(rng.randrange(1, 4)):
                self.disturb(rng, claims)
            current, _ = cairn.compile_graph(use_cache=False)
            now = self.derived(current)
            for graph in (cairn.head_graph(current),
                          cairn.previous_graph(cairn.changed_research_files(),
                                               current, cairn.GitStatus())):
                if graph is None:
                    continue
                self.assertEqual(want, self.derived(graph))
                self.assertEqual(now, self.derived(current))    # left alone
                reused += graph is current
        self.assertGreater(reused, 0)

    def test_the_first_file_gets_the_credit_not_the_first_id(self):
        self.claim("goal", "root: true\n")
        self.route("ra", "goal")
        self.route("ra-b", "goal")     # "ra-b.md" < "ra.md", but "ra" < "ra-b"
        self.git("init", "-q")
        self.commit()
        self.route("zz", "goal")
        cairn = load_cairn(self.root)
        current, _ = cairn.compile_graph(use_cache=False)
        old = cairn.head_graph(current)
        self.assertEqual({"goal", "ra", "ra-b"}, set(old.nodes))
        self.assertEqual("ra-b", old.provenance["goal"])

    def test_a_graph_is_reused_only_when_it_would_solve_alike(self):
        self.claim("goal", "root: true\n")
        self.git("init", "-q")
        self.commit()
        cairn = load_cairn(self.root)
        for extra, title, alike in (("root: true\n", "another title", True),
                                    ("root: 1\n", "a title", False),
                                    ("", "a title", False)):
            self.claim("goal", extra, title, "another body")
            current, _ = cairn.compile_graph(use_cache=False)
            old = cairn.previous_graph({"goal"}, current)
            self.assertEqual(alike, old is current, extra)
            self.assertEqual(["goal"], old.roots)

    def test_head_is_read_with_the_newlines_open_would_give(self):
        self.claim("goal", "root: true\n")
        for nid, newline in (("dos", b"\r\n"), ("mac", b"\r")):
            self.route(nid, "goal")
            path = self.research / f"{nid}.md"
            path.write_bytes(path.read_bytes().replace(b"\n", newline))
        self.git("init", "-q")
        self.commit()
        cairn = load_cairn(self.root)
        plain, _ = cairn.compile_graph(use_cache=False)
        for nid in ("dos", "mac"):
            self.claim(nid)
        current, _ = cairn.compile_graph(use_cache=False)
        for old in (cairn.head_graph(current),
                    cairn.previous_graph({"dos", "mac"}, current)):
            self.assertEqual({n.id: (n.meta, n.body) for n in plain.nodes.values()},
                             {n.id: (n.meta, n.body) for n in old.nodes.values()})

    def test_no_history_and_no_git(self):
        self.claim("one", "root: true\n")
        cairn = load_cairn(self.root)
        with mock.patch.object(cairn, "_GIT", "/nonexistent/git"):
            self.assertIsNone(cairn.changed_research_files())
            self.assertIsNone(cairn.previous_graph(cairn.changed_research_files()))
            self.assertEqual(127, cairn._git("status").returncode)
            self.assertEqual({}, cairn.head_graph().nodes)
        self.git("init", "-q")
        self.git("add", "-A")
        status = cairn.GitStatus()
        self.assertEqual((None, {"one"}, {}), (status.head, status.changed, status.before))
        self.assertEqual({}, cairn.head_graph().nodes)
        self.assertEqual({}, cairn.previous_graph({"one"}).nodes)

    def test_status_reads_every_kind_of_change(self):
        for nid in ("kept", "edited", "gone", "uncached", "staged", "old-name"):
            self.claim(nid, title=nid, body=f"a body long enough to follow {nid} " * 5)
        self.git("init", "-q")
        self.commit()
        self.claim("edited", body="new")
        (self.research / "gone.md").unlink()
        self.git("update-index", "--force-remove", "research/uncached.md")
        self.claim("staged", body="new")
        self.git("add", "research/staged.md")
        self.git("mv", "research/old-name.md", "research/new-name.md")
        self.claim("untracked")
        (self.research / "caf\u00e9 x.md").write_text("not a node")
        (self.research / "FRONTIER.md").write_text("generated")
        (self.research / "sub").mkdir()
        (self.research / "sub" / "deep.md").write_text("not a node")
        cairn = load_cairn(self.root)
        want = {"edited", "gone", "uncached", "staged", "old-name", "new-name", "untracked",
                "caf\u00e9 x"}

        def seen(status):
            fetched = {nid for nid, _ in cairn._cat_file_batch(
                list(status.before.values()), list(status.before))}
            return status.changed, fetched

        expected = (want, {"edited", "gone", "uncached", "staged", "old-name"})
        self.assertEqual(expected, seen(cairn.GitStatus()))

        # git before 2.18 does not know every flag used above
        start = cairn.GitStatus._start

        def old_git(*flags):
            return start(*flags, *(["--no-such-flag"] if len(flags) > 1 else []))
        with mock.patch.object(cairn.GitStatus, "_start", staticmethod(old_git)):
            self.assertEqual(expected, seen(cairn.GitStatus()))

    def test_history_is_remembered_and_extended(self):
        rng = random.Random(5)
        claims = self.random_graph(rng)
        self.git("init", "-q")
        self.commit()
        cairn = load_cairn(self.root)
        full = []
        log_groups = cairn._log_groups

        def counted(window, *revisions):
            full.append(".." not in revisions[0])
            return log_groups(window, *revisions)

        def check(expect_full):
            head = self.git("rev-parse", "HEAD").strip()
            for window in (300, 3):
                full.clear()
                with mock.patch.object(cairn, "_log_groups", counted):
                    got = cairn._history(head, window)
                self.assertEqual(log_groups(window, head), got)
                if window == 300:
                    self.assertEqual(expect_full, full)
                (self.root / ".cairn/cache/history.json").rename(
                    self.root / f"history-{window}")
            (self.root / "history-300").rename(self.root / ".cairn/cache/history.json")

        check([True])
        check([])                                   # same HEAD
        for step in range(4):                       # a straight line onwards
            self.claim(rng.choice(claims), body=f"step {step}")
            (self.root / "other.txt").write_text(str(step))
            self.commit()
            self.git("commit", "-qm", "empty", "--allow-empty")
        check([False])
        branch = self.git("rev-parse", "--abbrev-ref", "HEAD").strip()
        self.git("checkout", "-qb", "side", "HEAD~3")
        self.claim("on-the-side")
        self.commit()
        check([True])                               # not a descendant
        self.git("checkout", "-q", branch)
        check([True])
        self.git("merge", "-q", "side", "-m", "merge")
        check([True])                               # no straight line

    def test_recently_touched_equals_sorting_every_stamp(self):
        rng = random.Random(7)
        claims = self.random_graph(rng, 12)
        self.git("init", "-q")
        self.commit()
        for step in range(5):
            for cid in rng.sample(claims, 2):
                self.claim(cid, body=f"step {step}")
            self.commit()
        cairn = load_cairn(self.root)
        for pending in (0, 1, 9):
            for i in range(pending):
                self.claim(f"pending{i}")
            graph, _ = cairn.compile_graph(use_cache=False)
            stamps = cairn.recent_touch_stamps(graph)
            today = cairn.time.strftime("%Y-%m-%d")
            want = [(today if stamp == "9999" else stamp[:10], nid) for stamp, nid in
                    sorted(((s, i) for i, s in stamps.items()), reverse=True)[:8]]
            self.assertEqual(want, [(day, n.id) for day, n
                                    in cairn.recently_touched(graph)])

    def test_check_asks_git_for_the_status_once(self):
        self.claim("one", "root: true\n")
        self.git("init", "-q")
        self.commit()
        self.claim("one", "root: true\n", body="edited")
        cairn = load_cairn(self.root)
        calls = []
        popen = subprocess.Popen

        def spy(argv, *rest, **kw):
            calls.append((argv[3:], kw))
            return popen(argv, *rest, **kw)
        with mock.patch.object(cairn.subprocess, "Popen", spy), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, cairn.cmd_check(
                mock.Mock(changed=False, strict=False, json=False)))
        status = [kw for argv, kw in calls if argv[0] == "status"]
        self.assertEqual(1, len(status))
        self.assertEqual("0", status[0]["env"]["GIT_OPTIONAL_LOCKS"])

    def test_json_lists_every_detached_top_and_text_the_new_ones(self):
        self.claim("top", "root: true\n", "sofic amenable group bound")
        for i in range(12):
            self.claim(f"lane{i:02}", title=f"sofic amenable kernel {i}")
        self.git("init", "-q")
        self.commit()
        cairn = load_cairn(self.root)

        def check(**kw):
            args = {"changed": False, "strict": False, "json": False, **kw}
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                cairn.cmd_check(mock.Mock(**args))
            return out.getvalue(), err.getvalue()
        tops = json.loads(check(json=True)[0])["detached_tops"]
        self.assertEqual([f"lane{i:02}" for i in range(12)], [t["id"] for t in tops])
        self.assertNotIn("to reconnect a lane", check()[1])
        for i in range(12):
            self.claim(f"newlane{i:02}", title=f"sofic amenable field {i}")
        said = check()[1]
        self.assertEqual(10, said.count("  newlane"))
        self.assertIn("... and 2 more", said)

    def test_a_batch_of_new_holes_costs_a_fixed_number_of_lookups(self):
        # Each lookup reads every established claim. Counted, not timed.
        self.claim("known", "root: true\n", "sofic amenable group bound")
        self.route("proof", "known")
        self.git("init", "-q")
        cairn, asked = load_cairn(self.root), []
        lookup = cairn.nearest_established

        def counted(graph, ids, **kw):
            asked.extend(ids)
            return lookup(graph, ids, **kw)

        def check(*options):
            asked.clear()
            out = io.StringIO()
            with mock.patch.object(cairn, "nearest_established", counted), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                cairn.cmd_check(cairn._plain_args(["check", *options]))
            return out.getvalue(), len(asked)

        def holes(first, last):
            for i in range(first, last):
                self.claim(f"hole{i:03}", title=f"sofic amenable field {i}")

        for has_head in (False, True):       # before the first commit, and after
            with self.subTest(has_head=has_head):
                if has_head:
                    self.commit()
                start = 500 * has_head
                holes(start, start + 12)
                said, n = check()
                self.assertEqual(10, n)
                self.assertIn("... and 2 more new open claim(s) were not compared", said)
                self.assertEqual(10, said.count("parks a hole"))
                self.assertIn("... and 2 more warning(s): 2 parked", said)
                holes(start + 12, start + 400)
                said, n = check()
                self.assertEqual(0, n)
                self.assertIn("so 400 new open claim(s) were not compared", said)
                self.assertEqual(10, said.count("parks a hole"))
                self.assertIn("390 parked", said)
                payload = json.loads(check("--json")[0])
                self.assertEqual(([], 400), (payload["compose_hints"],
                                             payload["compose_hints_omitted"]))
                self.assertEqual(0, len(asked))
                payload, n = check("--json", "--all-hints")
                self.assertEqual(400, n)
                self.assertEqual(0, json.loads(payload)["compose_hints_omitted"])


    def test_warnings_come_ten_of_a_kind_the_changed_pages_first(self):
        self.claim("goal", "root: true\n")
        self.route("goal-proof", "goal")
        titles = ("sofic amenable group bound", "trace kernel spectrum lemma",
                  "expander matching median graph")
        for i in range(24):         # three families of 8, 28 pairs in each
            self.claim(f"twin{i:02}", "root: true\n", titles[i % 3])
        self.git("init", "-q")
        self.commit()
        self.claim("twin23", "root: true\n", titles[2], "Edited.")
        cairn = load_cairn(self.root)

        def check(*options):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cairn.cmd_check(cairn._plain_args(["check", *options]))
            return code, out.getvalue(), err.getvalue()
        code, _, said = check()
        self.assertEqual(cairn.EXIT_OK, code)
        pairs = [line for line in said.splitlines() if "possible duplicate" in line]
        self.assertEqual(10, len(pairs))
        self.assertEqual([True] * 7 + [False] * 3, ["twin23" in line for line in pairs])
        self.assertIn("... and 74 more warning(s): 74 duplicate "
                      "(`cairn check --json` lists all)", said)
        # nothing is held back from a program, nor of what makes a check fail
        every = json.loads(check("--json")[1])["findings"]
        self.assertEqual(84, sum(f["rule"] == "duplicate" for f in every))
        for option, n in (("--strict", 84), ("--changed", 7)):
            code, _, said = check(option)
            self.assertNotEqual(cairn.EXIT_OK, code)
            self.assertEqual(n, said.count("possible duplicate"))
            self.assertNotIn("more warning(s)", said)

    def test_frontier_prints_the_best_holes_and_counts_the_others(self):
        self.claim("goal", "root: true\ngoal: true\n")
        holes = [f"hole{i:02}" for i in range(25)]
        self.route("goal-proof", "goal", *holes)
        for i in range(23):
            self.claim(f"far{i:02}", "root: true\n")
        for hole in holes:
            self.claim(hole)
        cairn = load_cairn(self.root)

        def ask(*options):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                cairn.cmd_frontier(cairn._plain_args(["frontier", *options]))
            return out.getvalue()

        def listed(text):
            return (sum(f"{h} " in text or f"{h}\n" in text for h in holes),
                    sum(f"far{i:02}" in text for i in range(23)))
        whole = ask("--limit", "0")
        self.assertEqual((25, 23), listed(whole))
        self.assertNotIn("more, ranked lower", whole)
        short = ask()
        self.assertIn("... and 5 more, ranked lower (`cairn frontier --goal goal "
                      "--limit 0` lists all)", short)
        self.assertIn("... and 3 more, ranked lower (`cairn frontier --limit 0`", short)
        self.assertEqual((20, 20), listed(short))
        self.assertIn("... and 45 more", ask("--flat", "--limit", "3"))
        # the short answer is the head of the long one, line by line
        lines = iter(whole.splitlines())
        self.assertTrue(all(line in lines for line in short.splitlines()
                            if not line.startswith("  ... and ")))
        for options in (("--json",), ("--json", "--limit", "3")):
            got = json.loads(ask(*options))
            self.assertEqual((48, 25, 23), (len(got["frontier"]), len(
                got["goals"][0]["holes"]), len(got["elsewhere"])))

    def test_a_graph_read_from_git_equals_a_checkout_of_that_commit(self):
        rng, commits, want = random.Random(7), [], []
        state = {"CAIRN_STATE": str(self.root / "state")}
        self.git("init", "-q")
        data = self.root / "data"
        for turn in range(10):
            if turn % 4 == 0:
                for page in self.research.glob("*.md"):
                    page.unlink()
                claims = self.random_graph(rng)
            else:
                self.disturb(rng, claims)
            data.mkdir(exist_ok=True)
            (data / "keep").write_text("")          # git knows no empty folder
            shutil.rmtree(self.root / ".cairn", ignore_errors=True)
            for name in ("a", "b"):         # comes and goes; its readers stay the same
                if rng.random() < 0.5:
                    (data / name).write_text(str(turn))
                elif (data / name).exists():
                    (data / name).unlink()
            pins = [f"{rng.choice(commits)}:data/{name}" for name in "ab"] if commits else []
            for page in rng.sample(sorted(self.research.glob("*.md")), 3):
                cited = rng.sample(["data/a", "data/b", "data", "no/such", *pins], 2)
                text = page.read_text()
                if "artifacts:" not in text and "\ntitle:" in text:
                    page.write_text(text.replace("\ntitle:", "\nartifacts: ["
                                                 + ", ".join(cited) + "]\ntitle:", 1))
            if turn == 5:
                (self.research / "broken.md").write_text("no frontmatter\n")
            self.commit()
            commits.append(self.git("rev-parse", "HEAD").strip())
            with mock.patch.dict(os.environ, state):
                cairn = load_cairn(self.root)
                cairn.SEED_MIN = 1          # leave parses for the other clone
                graph, _ = cairn.compile_graph(use_cache=False)
            want.append((self.derived(graph), {n.id: n.title for n in graph.nodes.values()}))
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(os.path.realpath(tmp)) / "copy"
            self.git("clone", "-q", "--no-checkout", "file://" + str(self.root), str(copy))
            self.assertEqual([".git"], os.listdir(copy))
            for others in (self.root / "state", copy / "nobody"):
                with mock.patch.dict(os.environ, {"CAIRN_STATE": str(others)}):
                    cairn, shared = load_cairn(copy), 0
                    for i in range(len(commits)):
                        j = rng.randrange(len(commits))
                        got = cairn.committed_graphs(commits[i], commits[j])
                        for k, (graph, tree) in zip((i, j), got):
                            self.assertEqual(want[k], (self.derived(graph), {
                                n.id: n.title for n in graph.nodes.values()}))
                            self.assertIn("research", tree)
                            shared += any(n._src for n in graph.nodes.values())
                    self.assertEqual(others.name == "state", shared > 0)
            self.assertEqual([".git"], os.listdir(copy))        # it only reads

    def test_changed_names_what_is_proved_new_and_lost(self):
        reviews = self.root / "research-reviews"
        reviews.mkdir()
        self.claim("goal", "root: true\n", "the goal")
        self.route("goal-proof", "goal", "left", "right")
        for nid in ("left", "right", "shaky", "above", "quiet", "spare", "wrong", "leaves"):
            self.claim(nid, title=f"about {nid}")
        for nid in ("left", "shaky", "quiet"):
            self.route(f"{nid}-proof", nid)
        self.route("above-proof", "above", "shaky")
        (reviews / "left-proof.md").write_text("VERDICT: correct\nREVIEWER: r1\n")
        self.git("init", "-q")
        self.commit()
        old = self.git("rev-parse", "HEAD").strip()
        self.git("tag", "before")
        self.commit("nothing")
        self.route("right-proof", "right")
        (reviews / "right-proof.md").write_text(
            "VERDICT: correct\nREVIEWER: r2\nPROVER: p\n\nVERDICT: not this one\n")
        self.commit()
        first = self.git("log", "-1", "--format=%h").strip()
        self.claim("hole", "distinct_from:\n  right: it is weaker\n", "a new hole")
        self.route("shaky-proof", "shaky", "hole")
        self.claim("quiet", title="about quiet", body="other words")
        self.claim("spare", title="a better title")
        self.claim("wrong", "refuted_by: [counterexample]\n", "about wrong")
        self.claim("counterexample", title="it fails")
        self.route("counterexample-proof", "counterexample")
        (self.research / "leaves.md").unlink()
        (reviews / "left-proof-2.md").write_text("VERDICT: gap\nREVIEWER: r3\n")
        self.commit()
        last = self.git("log", "-1", "--format=%h").strip()

        def ask(*argv, stdin=""):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {"CAIRN_STATE": str(self.root / "state")}), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                    mock.patch.object(sys, "stdin", io.StringIO(stdin)):
                cairn = load_cairn(self.root)
                args = cairn._plain_args(["changed", *argv]) or cairn._full_args(
                    ["changed", *argv])
                cairn.cmd_changed(args)
            return out.getvalue()
        said = ask("--since", old)
        for block in (
                "PROVED (3)\n"
                f"  counterexample | it fails | new -> established | by counterexample-proof: "
                f"no review | {last}\n"
                "  goal | the goal | open -> established | by goal-proof: no review; once "
                "these were proved: right | -\n"
                f"  right | about right | open -> established | by right-proof: correct, "
                f"reader r2, prover p | {first}\n",
                "PROVED FALSE (1)\n  wrong | about wrong | open -> refuted | proved false by "
                f"established claim counterexample | {last}\n",
                f"NEW, NOT PROVED (1)\n  hole | a new hole | new -> open | - | {last}\n",
                "SAME STATUS, OTHER ROUTES OR REVIEWS (1)\n  left | about left | established | "
                "by left-proof: correct, reader r1; gap, reader r3; route left-proof has "
                f"another review | {last}\n",
                "LOST THEIR STATUS (2)\n  above | about above | established -> open | "
                "above-proof needs shaky | -\n"
                "  shaky | about shaky | established -> open | shaky-proof needs hole | "
                f"{last}\n",
                f"PAGE GONE (1)\n  leaves | about leaves | open -> gone | - | {last}\n",
                f"OTHER TITLE (1)\n  spare | about spare -> a better title | {last}\n",
                "ONLY TEXT (1)\n  quiet\n",
                "all claims: established 4 -> 5, open 5 -> 4, refuted 0 -> 1\n",
                "2 commit(s) with pages\n"):
            self.assertIn(block, said)
        self.assertEqual(said, ask("--since", "before", "--to", "HEAD"))
        self.assertIn("no claim changed\n", ask("--since", "HEAD"))
        self.assertIn("  ... and 2 more (`--limit 0` lists all)\n",
                      ask("--since", old, "--limit", "1"))

        # for some claims only, given by name, by a route, or by a text
        said = ask("--since", old, "right-proof", "quiet")
        self.assertIn("looking at 2 claim(s)", said)
        self.assertIn("PROVED (1)\n  right |", said)
        self.assertIn(f"  hole | a new hole | new -> open | names right | {last}\n", said)
        for other in ("goal |", "wrong |", "LOST"):
            self.assertNotIn(other, said)
        text = "See `right`, research/quiet.md and no-such-claim.\n"
        self.assertEqual(said, ask("--since", old, "--named-in", "-", stdin=text))
        self.assertIn("nothing changed for them", ask("--since", first, "goal"))
        said = ask("--since", first, "right", "--all")
        self.assertIn("UNCHANGED (1)\n  right | about right | established | by right-proof: "
                      "correct, reader r2, prover p | -\n", said)

        # sentences that were true once
        notes = self.root / "notes"
        notes.mkdir()
        (notes / "map.md").write_text(
            "The case `left-hand` is an open subset.  `right` is new and `about-right` is open.\n")
        self.claim("about-right", title="with a hyphen")
        self.claim("still-open", title="nobody knows")
        self.commit()
        self.route("about-right-proof", "about-right")
        self.claim("tail", body="This needs still-open, which is open. See also\n"
                                "about-right (open).\n\n- `about-right` is an open set\n"
                                "- not\nyet proved: about-right\n- about-right is proved")
        self.commit()
        said = ask("--since", "HEAD~1", "--stale")
        self.assertIn("STILL CALLED OPEN (3)\n"
                      "  about-right | established | research/tail.md | ", said)
        self.assertEqual(2, said.count("| established | research/tail.md | "))
        self.assertEqual(1, said.count("| established | notes/map.md | "))
        self.assertNotIn("still-open |", said)
        self.assertNotIn("STILL", ask("--since", "HEAD~1"))
        self.assertIn("no page calls one of them open", ask("--since", "HEAD", "--stale"))
        self.assertIn("STILL CALLED OPEN (3)", ask("--since", "HEAD", "--stale", "--all"))
        self.git("reset", "-q", "--hard", "HEAD~2")

        got = json.loads(ask("--since", old, "--json"))
        rows = {row["id"]: row for row in got["changes"]}
        self.assertEqual("text", rows["quiet"]["change"])
        self.assertEqual("about spare", rows["spare"]["old_title"])
        self.assertEqual(["open"], [r["now"] for r in rows["shaky"]["routes"]])
        self.assertEqual([4, 5], got["totals"]["established"])
        day = self.git("log", "-1", "--format=%cs", old).strip()
        with self.assertRaisesRegex(SystemExit, "no commit before"):
            ask("--since", "1999-01-01")
        with self.assertRaisesRegex(SystemExit, "no commit 'nonsense'"):
            ask("--since", "nonsense")
        self.assertIn("no claim changed", ask("--since", f"{int(day[:4]) + 1}-01-01"))

    def test_the_basis_of_a_claim_reads_from_the_ground_up(self):
        self.claim("goal", "root: true\n", "the goal")
        self.route("goal-proof", "goal", "left", "right")
        self.route("goal-other", "goal", "hole")
        for nid in ("left", "right", "ground", "hole", "apart", "circle"):
            self.claim(nid, title=f"about {nid}")
        self.route("left-proof", "left", "ground")
        self.route("right-proof", "right", "ground", "circle")
        self.route("circle-proof", "circle", "right")
        self.route("ground-proof", "ground")
        self.route("apart-proof", "apart")
        reviews = self.root / "research-reviews"
        reviews.mkdir()
        (reviews / "ground-proof.md").write_text("VERDICT: correct\nREVIEWER: somebody\n")
        cairn = load_cairn(self.root)

        def ask(*options):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                cairn.cmd_why(cairn._plain_args(["why", *options]))
            return out.getvalue()
        got = json.loads(ask("goal", "--basis", "--json"))
        order = [row["id"] for row in got["basis"]]
        self.assertEqual({"goal", "left", "right", "ground", "hole", "circle"}, set(order))
        self.assertEqual("goal", order[-1])
        at = {nid: i for i, nid in enumerate(order)}
        for row in got["basis"]:        # premises first, but for the circle
            for q in (q for r in row["routes"] for q in r["requires"]):
                self.assertTrue(at[q] < at[row["id"]] or {q, row["id"]} == {"right", "circle"})
        self.assertEqual(["hole"], got["unproved_ends"])
        self.assertEqual("correct, reader somebody",
                         got["basis"][at["ground"]]["routes"][0]["review"])
        said = ask("goal", "--basis")
        self.assertTrue(said.startswith("goal [OPEN] — the goal\nrests on 5 claim(s): "
                                        "2 established, 3 open\n"), said)
        self.assertIn("unproved ends (1): hole\n", said)
        self.assertIn("ground [✓] about ground\n      ground-proof: direct proof · "
                      "review: correct, reader somebody\n", said)
        ground = re.search(r"^ *(\d+)\. ground ", said, re.M)[1]
        self.assertIn(f"left-proof: needs {ground} · review: none\n", said)
        self.assertIn("rests on 1 claim(s): 1 established\n", ask("left", "--basis"))
        with self.assertRaises(SystemExit):
            ask("left-proof", "--basis")

        # the same from git, where no file is checked out
        plain = {nid: ask(nid) for nid in ("goal", "left", "hole", "left-proof")}
        self.git("init", "-q")
        self.commit()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
                os.environ, {"XDG_STATE_HOME": str(self.root / "state")}):
            os.environ.pop("CAIRN_STATE", None)
            copy = Path(os.path.realpath(tmp)) / "copy"
            self.git("clone", "-q", "--no-checkout", "file://" + str(self.root), str(copy))
            cairn = load_cairn(copy)
            self.assertEqual(said, ask("goal", "--basis", "--at", "HEAD"))
            for nid, text in plain.items():
                self.assertEqual(text, ask(nid, "--at", "HEAD"))
            env = dict(os.environ, CAIRN_ROOT=str(copy))
            for argv, code, text in ((["status"], 1, "no files are checked out"),
                                     (["why", "goal"], 1, "no files are checked out"),
                                     (["why", "goal", "--at", "HEAD"], 0, ""),
                                     (["changed", "--since", "HEAD"], 0, "")):
                r = subprocess.run([sys.executable, "-S", str(CAIRN), *argv], env=env,
                                   capture_output=True, text=True)
                self.assertEqual(code, r.returncode, r.stderr)
                self.assertIn(text, r.stderr)
            r = subprocess.run([sys.executable, "-S", str(CAIRN), "status", "--json"], env=env,
                               capture_output=True, text=True)
            self.assertIn("no files are checked out", json.loads(r.stdout)["error"])
            self.assertEqual([".git"], os.listdir(copy))        # it only reads

    def test_check_says_what_an_error_in_a_route_file_costs(self):
        self.claim("goal", "root: true\n")
        self.claim("lemma")
        self.route("goal-proof", "goal", "lemma")
        self.node("lemma-proof", "kind: route\ntitle: a route\ntarget: lemma\n"
                                 "requires: []\nartifacts: [https://example.org/a.pdf]\n")
        self.route("lost", "goal", "nowhere")
        self.git("init", "-q")
        self.commit()
        cairn, out = load_cairn(self.root), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cairn.cmd_check(cairn._plain_args(["check"]))
        self.assertEqual(cairn.EXIT_INVALID, code)
        said = out.getvalue()
        self.assertIn("put the web address into the text", said)
        self.assertIn("research/lemma-proof.md: the error in this file switches the route "
                      "off, it does not count as a proof; 2 claim(s) change status by "
                      "that: goal, lemma", said)
        self.assertIn("research/lost.md: the error in this file switches the route off, "
                      "it does not count as a proof\n", said)

    def test_a_pin_missing_from_a_shallow_clone_is_not_called_wrong(self):
        self.claim("one", "root: true\n")
        self.git("init", "-q")
        self.commit()
        old = self.git("rev-parse", "HEAD").strip()
        self.claim("one", f"root: true\nartifacts: [{old}:research/one.md]\n")
        self.commit()
        with tempfile.TemporaryDirectory() as tmp:
            for depth, want in (([], []), (["--depth", "1"], ["not checkable here"])):
                copy = os.path.join(os.path.realpath(tmp), f"copy{len(depth)}")
                self.git("clone", "-q", *depth, "file://" + str(self.root), copy)
                cairn = load_cairn(Path(copy))
                errors = cairn.compile_graph()[1]
                self.assertEqual(len(want), len(errors))
                for text, error in zip(want, errors):
                    self.assertIn(text, error[2])


    def test_a_shallow_clone_never_calls_a_settled_claim_open(self):
        """The proof does not count there, and nobody is sent to prove it again."""
        self.git("init", "-q")
        self.git("config", "uploadpack.allowAnySHA1InWant", "true")
        (self.root / "old.txt").write_text("a computation\n")
        self.claim("settled", "root: true\ngoal: true\n")
        self.commit()
        sha = self.git("rev-parse", "HEAD").strip()
        (self.root / "old.txt").unlink()

        def pages(pin):
            self.node("settled-proof", "kind: route\ntitle: a route\ntarget: settled\n"
                                       f"requires: []\nartifacts: [{pin}]\n")
            self.claim("after", "root: true\n")
            self.route("after-proof", "after", "settled")
            self.claim("really-open", "root: true\n", title="zebra stripes")
            self.commit()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        def clone(name):
            copy = Path(os.path.realpath(tmp.name)) / name
            self.git("clone", "-q", "--depth", "1", "file://" + str(self.root), str(copy))
            return copy

        def run(copy, *argv):
            cairn, out, err = load_cairn(copy), io.StringIO(), io.StringIO()
            command = getattr(cairn, "cmd_" + argv[0])
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = command(cairn._plain_args(list(argv)))
                except SystemExit as e:
                    code = str(e)
            return code, out.getvalue(), err.getvalue()

        pages(f"{sha}:old.txt")
        copy = clone("full-name")
        code, _, err = run(copy, "check")
        self.assertNotEqual(0, code)                    # as strict as anywhere
        self.assertEqual(1, err.count("ERROR"), err)
        self.assertIn("1 route(s) and 0 claim page(s) cannot be checked", err)
        self.assertNotIn("switches the route off", err)
        for again in range(2):                          # compiled, then from the cache
            _, out, err = run(copy, "status")
            self.assertEqual(1, err.count("ERROR"), err)
            self.assertIn("2 claim(s) not checkable in this shallow clone, so not known "
                          "to be open: after, settled\n", out)
            self.assertIn("  settled [NOT CHECKABLE HERE]", out)
            self.assertIn("(0 established", out)
        for nid in ("settled", "after"):
            code, out, _ = run(copy, "why", nid)
            self.assertTrue(out.startswith(f"{nid} [NOT CHECKABLE HERE] — "), out)
            self.assertNotIn("frontier hole", out)
            self.assertIn("so it may well be settled", run(copy, "lock", nid)[0])
        self.assertTrue(run(copy, "why", "really-open")[1].startswith("really-open [OPEN]"))
        self.assertIn("[claim/NOT CHECKABLE HERE]", run(copy, "search", "settled")[1])
        self.assertIn("[claim/OPEN]", run(copy, "search", "zebra")[1])
        packet = run(copy, "context", "settled")[1]
        self.assertIn("STATUS: NOT CHECKABLE HERE", packet)
        self.assertNotIn("NEARBY FAILED SPACE", packet)
        got = json.loads(run(copy, "status", "--json")[1])
        self.assertEqual((["after", "settled"], 0), (got["not_checkable_here"],
                                                     got["established"]))

        # the command it prints is the one that helps
        command = re.search(r"`(git fetch [^`]*)`", err)[1].split()
        self.assertEqual(["git", "fetch", "--depth", "1", "origin", sha], command)
        subprocess.run([*command[:1], "-C", str(copy), *command[1:]], check=True,
                       capture_output=True)
        _, out, err = run(copy, "status")
        self.assertEqual("", err)
        self.assertIn("(2 established", out)
        self.assertNotIn("not checkable", out)

        # an abbreviated name cannot be fetched by itself, so do not say so
        pages(f"{sha[:9]}:old.txt")
        copy = clone("short-name")
        err = run(copy, "status")[2]
        self.assertIn("`git fetch --unshallow` fetches them", err)
        self.assertIn(f"these are abbreviated: {sha[:9]}\n", err)
        self.git("-C", str(copy), "fetch", "-q", "--unshallow")
        self.assertIn("(2 established", run(copy, "status")[1])

        # a commit that is there, without the file: an error of the page itself
        pages("HEAD:never.txt")
        err = run(clone("wrong"), "status")[2]
        self.assertIn("artifact not found: HEAD:never.txt", err)
        self.assertNotIn("shallow", err)


class SourceTests(unittest.TestCase):
    def test_no_top_level_name_is_defined_twice(self):
        # In one file edited on many branches, two helpers of the same name
        # merge without a conflict, and the later one silently replaces the
        # earlier under its callers.
        first, twice = {}, []
        for item in ast.parse(CAIRN.read_text(encoding="utf-8")).body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if item.name in first:
                    twice.append(f"{item.name}: lines {first[item.name]} and {item.lineno}")
                first.setdefault(item.name, item.lineno)
        self.assertEqual([], twice)
        self.assertIn("cmd_check", first)


class ArtifactTests(unittest.TestCase):
    def test_listing_folders_agrees_with_asking_for_each_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "many" / "deep").mkdir(parents=True)
            for i in range(40):
                (root / "many" / f"f{i}").touch()
            (root / "many" / "dangling").symlink_to("nowhere")
            (root / "many" / "link").symlink_to("f1")
            (root / "top").touch()
            cairn = load_cairn(root)
            paths = [f"many/f{i}" for i in range(45)] + [
                "many/dangling", "many/link", "many/F1", "many/", "many/.", "many/..",
                "many/deep", "many/deep/x", "many//f1", "top", "", "gone/x",
                str(root / "top"), "/gone", "a\0b"]
            want = {p for p in paths if not os.path.exists(os.path.join(root, p))}
            self.assertEqual(want, cairn.absent_paths(str(root), paths))
            self.assertIn("many/dangling", want)


if __name__ == "__main__":
    sys.exit(unittest.main())
