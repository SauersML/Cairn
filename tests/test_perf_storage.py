#!/usr/bin/env python3
"""The compile cache may change how fast an answer comes, never the answer."""
import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load_cairn(root, state=None):
    """cairn.py as a module of its own, rooted at one project."""
    env = {"CAIRN_ROOT": str(root), "CAIRN_STATE": str(state or root / ".state")}
    with mock.patch.dict(os.environ, env):
        spec = importlib.util.spec_from_file_location("cairn_under_test",
                                                      ROOT / "cairn.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.shared_dir()
    return module


def write(project, nid, kind="claim", title=None, body="Statement.", **meta):
    lines = ["---", "rg: 2", f"id: {nid}", f"kind: {kind}",
             f"title: {title or nid.replace('-', ' ')}"]
    for key, value in meta.items():
        value = (f"[{', '.join(value)}]" if isinstance(value, list) else
                 str(value).lower() if isinstance(value, bool) else value)
        lines.append(f"{key}: {value}")
    path = project / "research" / f"{nid}.md"
    path.write_text("\n".join(lines + ["---", "", body, ""]), encoding="utf-8")
    age(path)
    return path


def age(path):
    """Make a file look a minute old, or it counts as still being written.
    Every call gives a later time, as every real edit would."""
    age.clock += 2_000_000_003     # git compares whole seconds
    os.utime(path, ns=(age.clock, age.clock))


age.clock = 1_700_000_000_000_000_001


def picture(compiled):
    """Everything a command can see of a compile, order included."""
    graph, errors = compiled
    assert errors is graph.errors
    return {
        "errors": list(errors), "compile_errors": graph.compile_errors,
        "nodes": [(i, n.id, n.kind, n.title, n.path, n.relpath,
                   json.dumps(n.meta), n.body, n.status, n.status_reasons,
                   n.blocked_on, n.reachable) for i, n in graph.nodes.items()],
        "claims": list(graph.claims), "routes": list(graph.routes),
        "sets": [sorted(s) for s in (graph.established, graph.refuted,
                                     graph.invalidated)],
        "frontier": graph.frontier, "roots": graph.roots, "goals": graph.goals,
        "provenance": sorted(graph.provenance.items()),
        "impact": graph.claim_impact, "json": json.dumps(graph.to_json())}


class Project(unittest.TestCase):
    maxDiff = 2000

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "project"
        (self.root / "research").mkdir(parents=True)
        self.cairn = load_cairn(self.root)
        self.cache = self.root / ".cairn" / "cache"

    def seed_graph(self):
        write(self.root, "goal", goal=True, root=True)
        write(self.root, "left", body="The left lemma.")
        write(self.root, "right", body="The right lemma.")
        write(self.root, "goal-via-both", "route", target="goal",
              requires=["left", "right"])
        write(self.root, "left-proof", "route", target="left", requires=[])

    def check_same(self, cairn=None, **how):
        """Compile through the cache, compare with a compile without one."""
        cairn = cairn or self.cairn
        cairn.TELEMETRY_EXTRA.clear()
        got = cairn.compile_graph(**how)
        self.assertNotIn("cache_error", cairn.TELEMETRY_EXTRA)
        self.assertEqual(picture(got),
                         picture(cairn.compile_graph(reuse_parses=False)))
        return got[0]

    def hit(self):
        return self.cairn.compile_graph()[0].cache_hit


class IncrementalTests(Project):
    def random_edit(self, rng, step):
        """One change of the kinds agents make, several of them mistakes."""
        research = self.root / "research"
        ids = sorted(p.stem for p in research.glob("*.md"))
        nid = rng.choice(ids)
        path = research / f"{nid}.md"
        text = path.read_text(encoding="utf-8")
        claims = [i for i in ids if i.startswith("c")] or ["c0"]
        what = rng.randrange(11)
        if what == 0:
            path.unlink()
            return
        if what == 1:
            write(self.root, f"c{step}", title=rng.choice(["√2 is 𝔽ine", "x: y", "'7'"]),
                  goal=rng.random() < .3, root=rng.random() < .3)
            return
        if what in (2, 3, 4):
            write(self.root, f"r{step}", "route", target=rng.choice(claims),
                  requires=rng.sample(claims, min(len(claims), rng.randrange(3))))
            return
        if what == 5:
            text = text.replace("title:", "title: again", 1)
        elif what == 6:
            text += f"\n## Attempts\n\r\nStep {step} — fails.\r"
        elif what == 7:
            text = text.replace("---\n", "", 1)
        elif what == 8:
            text = text.replace("\n---\n", f"\nartifacts: [notes/{step}.md]\n---\n", 1)
        elif what == 9:
            text = text.replace("kind: claim", f"kind: claim\nrefuted_by: {rng.choice(claims)}", 1)
        else:
            for name in os.listdir(research):
                wanted = (research / name).read_text(encoding="utf-8")
                if "artifacts: [notes/" in wanted:
                    at = wanted.index("notes/")
                    (self.root / "notes").mkdir(exist_ok=True)
                    (self.root / wanted[at:wanted.index("]", at)]).write_text("x")
            return
        path.write_bytes(text.encode("utf-8"))
        age(path)

    def test_every_refresh_equals_a_compile_from_scratch(self):
        for seed in range(int(os.environ.get("CAIRN_FUZZ", 2))):
            rng = random.Random(seed)
            for i in range(6):
                write(self.root, f"c{i}", root=i == 0)
            for step in range(100 * seed + 10, 100 * seed + 50):
                for _ in range(rng.randrange(1, 4)):
                    self.random_edit(rng, step)
                self.check_same(use_cache=rng.random() < .8)
                self.assertTrue(self.check_same().cache_hit)

    def test_only_changed_files_are_read_again(self):
        self.seed_graph()
        self.check_same()
        write(self.root, "left", body="Another wording.")
        with mock.patch.object(self.cairn, "_read_source",
                               wraps=self.cairn._read_source) as read:
            self.cairn.compile_graph(use_cache=False)
            self.assertEqual([os.path.basename(c.args[0])
                              for c in read.call_args_list], ["left.md"])
            read.reset_mock()
            self.assertFalse(self.cairn.compile_graph(use_cache=False)[0].cache_hit)
            self.assertTrue(self.hit())
            self.assertFalse(read.called)

    def test_an_invalid_graph_is_cached_and_leaves_outputs_alone(self):
        self.seed_graph()
        run = lambda *a: subprocess.run(
            [sys.executable, str(ROOT / "cairn.py"), *a], capture_output=True,
            text=True, env={**os.environ, "CAIRN_ROOT": str(self.root),
                            "CAIRN_STATE": str(self.root / ".state")})
        self.assertEqual(run("check").returncode, 0)
        outputs = [self.root / "research" / "FRONTIER.md", self.cache / "graph.json"]
        before = [p.read_bytes() for p in outputs]
        write(self.root, "stray", "route", target="nowhere", requires=[])
        self.assertEqual(run("check").returncode, self.cairn.EXIT_INVALID)
        status = run("status", "--json")
        self.assertTrue(json.loads(status.stdout)["cache_hit"])
        self.assertIn("nowhere", status.stderr)
        self.assertEqual([p.read_bytes() for p in outputs], before)

    def test_an_artifact_that_appears_clears_its_cached_error(self):
        self.seed_graph()
        write(self.root, "cites", artifacts=["notes/late.md", "HEAD:notes/pin.md"])
        self.assertEqual(len(self.check_same().errors), 2)
        self.assertTrue(self.hit())
        (self.root / "notes").mkdir()
        (self.root / "notes" / "late.md").write_text("here")
        self.assertEqual(len(self.check_same().errors), 1)
        self.assertTrue(self.hit())
        # and one that goes is noticed with the next edit, even of a body
        (self.root / "notes" / "late.md").unlink()
        write(self.root, "left", body="Reworded.")
        self.assertEqual(len(self.check_same().errors), 2)
        (self.root / "notes" / "late.md").write_text("back")
        self.check_same()
        (self.root / "notes" / "late.md").unlink()
        self.assertEqual(len(self.check_same(use_cache=False).errors), 2)

    def test_lint_and_solver_never_read_bodies(self):
        # Reusing their results after an edit to bodies alone rests on this.
        self.seed_graph()
        write(self.root, "copy", title="the very same words here", refuted_by="left")
        write(self.root, "copied", title="the very same words here", invalidates=["r"])
        write(self.root, "r", "route", target="copy", requires=["copied"])
        nodes = self.cairn.load_nodes([])
        for node in nodes.values():
            del node.body            # reading it now raises AttributeError
        errors = []
        self.cairn.lint_nodes(nodes, errors)
        self.cairn.Graph(nodes, errors)
        self.assertTrue(errors)

    def test_a_file_written_this_instant_is_not_trusted(self):
        self.seed_graph()
        path = write(self.root, "left", body="Version one.")
        with mock.patch.object(self.cairn, "_settled", return_value=False):
            self.check_same()
        st = path.stat()
        path.write_text(path.read_text().replace("one", "two"))
        os.utime(path, ns=(st.st_mtime_ns, st.st_mtime_ns))
        self.assertIn("Version two.", self.check_same().nodes["left"].body)
        self.assertTrue(self.hit())
        now = 1_700_000_000_123_456_789
        self.assertFalse(self.cairn._settled(now - 1_000_000, now))
        self.assertTrue(self.cairn._settled(now - 1_000_000_000, now))
        self.assertFalse(self.cairn._settled(1_700_000_000_000_000_000, now + 10**9))

    def test_names_that_are_not_sources(self):
        self.seed_graph()
        self.check_same()
        write(self.root, "numbered", title="7")      # parsed as an int
        write(self.root, "listed", title="[a, b]")
        self.assertEqual(self.check_same().nodes["numbered"].title, "7")
        self.assertEqual(self.check_same().nodes["listed"].title, "['a', 'b']")
        for name in ("README.md", "FRONTIER.md", "left.md.swp", "x.txt"):
            (self.root / "research" / name).write_text("not a node")
            self.assertTrue(self.check_same().cache_hit, name)
        bad = self.root / "research" / "Bad Name.md"
        bad.write_text("---\nrg: 2\n---\n")
        age(bad)
        self.check_same()
        (self.root / "elsewhere.md").write_text(
            "---\nrg: 2\nid: linked\nkind: claim\ntitle: Linked\n---\n")
        (self.root / "research" / "linked.md").symlink_to("../elsewhere.md")
        age(self.root / "elsewhere.md")
        self.assertIn("linked", self.check_same().nodes)
        self.assertTrue(self.hit())
        (self.root / "research" / "dir.md").mkdir()
        with self.assertRaises(IsADirectoryError):   # as without a cache
            self.cairn.compile_graph()

    def test_empty_and_missing_research(self):
        self.assertEqual(self.check_same().nodes, {})
        self.assertTrue(self.hit())
        (self.root / "research").rmdir()
        self.assertEqual(self.check_same().nodes, {})

    @unittest.skipUnless(sys.platform == "darwin", "macOS system call")
    def test_bulk_stat_sees_what_scandir_sees(self):
        self.seed_graph()
        write(self.root, "é-odd-name")
        for name in ("README.md", "FRONTIER.md", "other.txt"):
            (self.root / "research" / name).write_text("x")
        os.makedirs(self.root / "research" / "artifacts")
        where, scan = str(self.root / "research"), self.cairn._Scan
        with mock.patch.object(self.cairn, "BULK_STAT_MIN", 0):
            bulk = scan(where)
            self.assertTrue(bulk.raw.startswith(b"bulk"))
            self.assertEqual(bulk.rows(), scan(where, bulk=False).rows())
            self.check_same()
            self.assertTrue(self.hit())
            (self.root / "research" / "FRONTIER.md").write_text("regenerated")
            self.assertEqual(scan(where).raw, bulk.raw)
            write(self.root, "right", body="New.")
            self.assertNotEqual(scan(where).raw, bulk.raw)
            self.check_same()


class LazyTests(Project):
    def test_a_body_belongs_to_the_version_that_was_parsed(self):
        self.seed_graph()
        self.check_same()
        graph = self.cairn.compile_graph()[0]
        twin = self.cairn.compile_graph()[0]
        self.assertNotIn("body", graph.nodes["left"].__dict__)
        write(self.root, "left", title="Changed", body="Changed.")
        (self.root / "research" / "right.md").unlink()
        self.check_same()            # another process refreshes the cache
        self.assertEqual(graph.nodes["left"].body, "The left lemma.")
        self.assertEqual(graph.nodes["left"].meta["title"], "left")
        self.assertEqual(graph.nodes["right"].body, "The right lemma.")
        self.cairn.prefetch_bodies(twin.nodes.values())
        self.assertTrue(all("body" in n.__dict__ for n in twin.nodes.values()))
        self.assertEqual(twin.nodes["left"].body, "The left lemma.")

    def test_attributes_stay_ordinary_attributes(self):
        self.seed_graph()
        self.check_same()
        node = self.cairn.compile_graph()[0].nodes["left"]
        node.body, node.note = "mine", 1
        self.assertEqual((node.body, node.note), ("mine", 1))
        with self.assertRaises(AttributeError):
            node.nothing
        other = copy.deepcopy(self.cairn.compile_graph()[0].nodes["right"])
        self.assertEqual(other.body, "The right lemma.")
        st = (self.root / "research" / "right.md").stat()
        self.assertEqual(other.sig, ("right.md", st.st_mtime_ns, st.st_size, st.st_ino))
        made = self.cairn.Node({"id": "x"}, "b", "/a/x.md", "claim", "/a")
        self.assertEqual((made.relpath, made.sig, made.title), ("x.md", None, "(untitled)"))

    def test_a_restored_graph_may_derive_a_nodes_lists_on_demand(self):
        class Restored:
            def _node_list(self, nid, name):
                return [nid, name]
        self.seed_graph()
        write(self.root, "left", body="So this one is parsed, not cached.")
        for node in self.cairn.compile_graph()[0].nodes.values():
            self.assertIsInstance(node.blocked_on, list)
        for node in self.cairn.load_nodes([]).values():
            self.assertEqual((node.status_reasons, node.blocked_on), ([], []))
            self.assertIs(node.blocked_on, node.blocked_on)
        for node in self.cairn.load_nodes([]).values():
            node._graph = Restored()
            self.assertEqual(node.blocked_on, [node.id, "blocked_on"])

    def test_relative_paths_are_what_relpath_says(self):
        for path, root in (("/a/b/c.md", "/a"), ("/a/c.md", "/a"), ("/c.md", "/"),
                           ("/a/c.md", "/b/d"), ("r/c.md", "."), ("c.md", ".")):
            self.assertEqual(self.cairn._relpath(path, root), os.path.relpath(path, root))


class DamageTests(Project):
    def test_any_damage_falls_back_to_the_right_answer(self):
        self.seed_graph()
        self.check_same()
        rng = random.Random(1)
        good = {p.name: p.read_bytes() for p in self.cache.iterdir()}
        for name, data in good.items():
            for trial in range(12):
                for other in self.cache.iterdir():
                    other.unlink()
                for other, whole in good.items():
                    (self.cache / other).write_bytes(whole)
                bad = bytearray(data)
                if trial == 0:
                    bad = b""
                elif trial == 1:
                    bad = data[:len(data) // 2]
                elif trial == 2:
                    bad = os.urandom(len(data))
                elif trial == 3:
                    bad = None
                elif bad:
                    bad[rng.randrange(len(bad))] ^= 1 << rng.randrange(8)
                (self.cache / name).unlink()
                if bad is not None:
                    (self.cache / name).write_bytes(bad)
                self.check_same()
                self.check_same()

    def test_damaged_record_of_a_changed_file_is_an_error_not_a_guess(self):
        self.seed_graph()
        self.check_same()
        graph = self.cairn.compile_graph()[0]
        log = next(self.cache.glob("nodes-*.dat"))
        log.write_bytes(bytes(log.stat().st_size))
        write(self.root, "left", body="Changed.")
        self.assertEqual(graph.nodes["right"].body, "The right lemma.")
        with self.assertRaises(SystemExit):
            graph.nodes["left"].body
        self.check_same()

    @unittest.skipIf(os.geteuid() == 0, "root writes anywhere")
    def test_read_only_and_absent_cache_directories(self):
        self.seed_graph()
        for directory in (self.root / ".cairn", self.cache):
            directory.mkdir(exist_ok=True)
            directory.chmod(0o500)
            self.addCleanup(directory.chmod, 0o700)
            got = self.cairn.compile_graph()
            self.assertEqual(picture(got), picture(
                self.cairn.compile_graph(reuse_parses=False)))
            self.assertEqual(list(directory.iterdir()), [])
            directory.chmod(0o700)

    def test_a_full_disk_costs_only_speed(self):
        self.seed_graph()
        def full(*_):
            raise OSError(28, "No space left on device")
        with mock.patch.object(self.cairn.os, "write", full):
            got = self.cairn.compile_graph()
        self.assertIn("cache_error", self.cairn.TELEMETRY_EXTRA)
        self.assertEqual(picture(got), picture(self.check_and_return()))

    def test_a_first_compile_holds_few_pages_at_a_time(self):
        self.seed_graph()
        for i in range(40):
            write(self.root, f"c{i}", body=f"Statement ∀{i}. " * 50)
        self.cairn.SPILL_BYTES, held = 4000, []
        spill = self.cairn._Index.spill

        def watched(index, directory, records, parsed):
            held.append(sum(len(b) for _, b in index.fresh.values()))
            spill(index, directory, records, parsed)
        with mock.patch.object(self.cairn._Index, "spill", watched):
            self.check_same()
        self.assertGreater(len(held), 5)
        self.assertLess(max(held), 6000)
        self.assertEqual(len(list(self.cache.glob("nodes-*.dat"))), 1)
        self.assertTrue(self.hit())
        self.check_same()
        # The disk fills up on the way: slower, not wrong, and no half a log.
        for path in self.cache.iterdir():
            path.unlink()
        write_, calls = os.write, []

        def filling(fd, data):
            calls.append(1)
            if len(calls) > 3:
                raise OSError(28, "No space left on device")
            return write_(fd, data)
        with mock.patch.object(self.cairn.os, "write", filling):
            got = self.cairn.compile_graph()
        self.assertEqual(picture(got), picture(self.check_and_return()))
        del got
        self.assertEqual(list(self.cache.glob("nodes*")), [])

    def check_and_return(self):
        return self.cairn.compile_graph(reuse_parses=False)

    def test_litter_is_swept_and_the_log_does_not_grow_without_bound(self):
        self.seed_graph()
        self.check_same()
        old = [self.cache / n for n in ("graph-1.json.tmp", "nodes-dead.dat",
                                        "nodes.sqlite3")]
        for path in old:
            path.write_text("x")
            age(path)
        young = self.cache / "graph.json-2.tmp"
        young.write_text("someone is writing this")
        for i in range(5):
            write(self.root, "left", body=f"{i}" * (6 << 20))
            self.check_same()
        self.assertFalse(any(p.exists() for p in old))
        self.assertTrue(young.exists())
        logs = list(self.cache.glob("nodes-*.dat"))
        self.assertEqual(len(logs), 1)
        self.assertLess(logs[0].stat().st_size, 30 << 20)

    def test_other_code_does_not_trust_this_codes_results(self):
        self.seed_graph()
        self.check_same()
        self.assertTrue(self.hit())
        with mock.patch.object(self.cairn, "__version__", "0"):
            self.assertFalse(self.hit())


class CloneTests(Project):
    """Fresh clones start from each other's parses, by blob."""

    def setUp(self):
        super().setUp()
        self.shared = self.base / "shared"
        self.cairn = load_cairn(self.root, self.shared)
        self.cairn.SEED_MIN = 1
        self.seed_graph()
        self.git("init", "-q")
        self.git("config", "user.name", "Cairn Tests")
        self.git("config", "user.email", "cairn-tests@example.invalid")
        self.git("config", "core.autocrlf", "false")
        self.git("add", "research")
        self.git("commit", "-qm", "fixture")

    def git(self, *argv, cwd=None):
        subprocess.run(["git", *argv], cwd=cwd or self.root, check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def clone(self, name):
        root = self.base / name
        self.git("clone", "-q", str(self.root), str(root))
        for path in (root / "research").iterdir():
            age(path)
        self.git("update-index", "--refresh", cwd=root)
        cairn = load_cairn(root, self.shared)
        cairn.SEED_MIN = 1
        return root, cairn

    def files_read(self, cairn):
        with mock.patch.object(cairn, "_read_source",
                               wraps=cairn._read_source) as read:
            cairn.TELEMETRY_EXTRA.clear()
            cairn.compile_graph()
            self.assertNotIn("cache_error", cairn.TELEMETRY_EXTRA)
            names = sorted(os.path.basename(c.args[0]) for c in read.call_args_list)
        self.check_same(cairn)
        return names

    def test_a_clone_reads_only_what_differs_from_known_blobs(self):
        self.check_same()
        root, cairn = self.clone("clean")
        self.assertEqual(self.files_read(cairn), [])
        root, cairn = self.clone("dirty")
        write(root, "left", body="The LEFT lemma.")     # same size
        write(root, "extra")
        (root / "research" / "right.md").unlink()
        self.assertEqual(self.files_read(cairn), ["extra.md", "left.md"])
        # what a dirty clone read is not offered to anybody
        root, cairn = self.clone("later")
        self.assertEqual(self.files_read(cairn), [])

    def test_files_git_was_told_not_to_look_at_are_read(self):
        self.check_same()
        root, cairn = self.clone("assumed")
        self.git("update-index", "--assume-unchanged", "research/left.md", cwd=root)
        write(root, "left", body="The LEFT lemma.")
        self.assertEqual(self.files_read(cairn), ["left.md"])
        root, cairn = self.clone("filtered")
        (root / ".git" / "info" / "attributes").write_text("research/left.md ident\n")
        self.assertEqual(self.files_read(cairn), ["left.md"])

    def test_damaged_unwritable_or_absent_shared_state(self):
        self.check_same()
        index = next(self.shared.glob("graph/*/nodes.idx"))
        log = next(self.shared.glob("graph/*/nodes-*.dat"))
        log.write_bytes(bytes(log.stat().st_size))
        root, cairn = self.clone("zeroed")
        self.check_same(cairn)
        index.write_bytes(b"garbage")
        root, cairn = self.clone("garbage")
        self.assertEqual(len(self.files_read(cairn)), 5)
        root, cairn = self.clone("orphan")
        self.assertEqual(self.files_read(cairn), [])
        for path in self.shared.glob("graph/*/*"):
            path.unlink()
        self.check_same(cairn)       # its log went away under it
        root, cairn = self.clone("nowhere")
        self.shared.chmod(0o500)
        self.addCleanup(self.shared.chmod, 0o700)
        self.check_same(cairn)

    def test_history_grows_and_branches_part(self):
        self.check_same()
        for step in range(4):
            write(self.root, f"new-{step}", body=f"Step {step}.")
            write(self.root, "left", body=f"Left at step {step}.")
            self.git("add", "research")
            self.git("commit", "-qm", f"step {step}")
            root, cairn = self.clone(f"at-{step}")
            self.assertEqual(self.files_read(cairn),
                             ["left.md", f"new-{step}.md"])
            root, cairn = self.clone(f"again-{step}")
            self.assertEqual(self.files_read(cairn), [])


    CHECKOUT = """if True:
        import importlib.util, os, sys, time
        spec = importlib.util.spec_from_file_location("c", sys.argv[1])
        c = importlib.util.module_from_spec(spec); spec.loader.exec_module(c)
        c.SEED_MIN, c.SPILL_BYTES, read, stop = 1, 2000, [], int(sys.argv[2])
        source = c._read_source
        def counted(path):
            if len(read) == stop:
                print("halfway", flush=True)
                time.sleep(600)
            read.append(path)
            return source(path)
        c._read_source = counted
        graph = c.compile_graph()[0]
        print(len(read), len(graph.established), len(graph.nodes),
              len(graph.nodes["c7"].body), c.TELEMETRY_EXTRA.get("cache_error"))
        """

    def start(self, root, stop=-1):
        env = {**os.environ, "CAIRN_ROOT": str(root), "CAIRN_STATE": str(self.shared)}
        process = subprocess.Popen(
            [sys.executable, "-c", self.CHECKOUT, str(ROOT / "cairn.py"), str(stop)],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.stderr.close)
        return process

    def fleet(self, n):
        for i in range(120):
            write(self.root, f"c{i}", body=f"Statement {i}. " * 20)
        self.git("add", "research")
        self.git("commit", "-qm", "more")
        return [self.clone(f"worker-{i}")[0] for i in range(n)]

    def answer(self, process):
        out, err = process.communicate(timeout=120)
        self.assertEqual(0, process.returncode, err)
        read, *rest = out.split()
        self.assertEqual(rest, ["1", "125", str(len("Statement 7. " * 20)), "None"], err)
        return int(read)

    def test_checkouts_that_start_together_parse_the_project_once(self):
        crowd = [self.start(root) for root in self.fleet(4)]
        self.assertEqual(sorted(map(self.answer, crowd)), [0, 0, 0, 125])

    def test_a_builder_killed_halfway_leaves_the_work_to_the_next(self):
        first, second, third = self.fleet(3)
        doomed = self.start(first, stop=60)
        self.assertEqual("halfway\n", doomed.stdout.readline())
        waiting = self.start(second)
        time.sleep(0.5)
        self.assertIsNone(waiting.poll())       # it lets the first one work
        doomed.kill()
        doomed.wait()
        self.assertEqual(self.answer(waiting), 125)
        self.assertEqual(self.answer(self.start(third)), 0)
        # and the checkout it happened in is none the worse
        self.assertEqual(self.answer(self.start(first)), 0)

    def test_one_search_for_duplicates_serves_all_with_the_same_claims(self):
        first, second = self.fleet(2)
        worked = []

        def ask(root, state=None):
            cairn = load_cairn(root, state or self.shared)
            cairn.TEXT_SCAN = 3
            graph, whole = cairn.compile_graph(use_cache=False)[0], cairn.duplicate_findings
            with mock.patch.object(cairn, "duplicate_findings",
                                   lambda *a, **k: worked.append(1) or whole(*a, **k)):
                found = cairn.all_duplicates(graph)
            self.assertEqual(whole(graph), found)
            n, worked[:] = len(worked), []
            return n, found
        for root in (first, second):
            for name in ("c1", "c2"):
                write(root, name, body="The same words here.", title="sofic group bound")
        n, found = ask(first)
        self.assertEqual((1, 1), (n, len(found)))       # not committed, and shared
        self.assertEqual((0, found), ask(second))
        write(second, "c2", body="Something else.", title="sofic group bound")
        n, other = ask(second)
        self.assertEqual(1, n)
        self.assertNotEqual(found, other)
        write(second, "c2", body="The same words here.", title="sofic group bound",
              distinct_from="\n  c1: it is not that")
        self.assertEqual((1, []), ask(second))
        self.assertEqual(found, ask(first)[1])
        self.assertEqual(0, ask(first)[0])
        # damaged, or nowhere to write it: worked out again, never wrong
        result = '["c1", "c2", 1.0]'
        self.assertTrue(any(result in path.read_text() for path in
                            self.shared.glob("graph/*/text-duplicates-*.json")))
        for path in self.shared.glob("graph/*/text-duplicates-*.json"):
            text = path.read_text()
            path.write_text(text.replace(", 1.0]", ", 0.5]"))
        self.assertEqual((1, found), ask(first))
        for path in self.shared.glob("graph/*/text-duplicates-*.json"):
            path.write_text(path.read_text()[:40])
        with mock.patch("os.replace", side_effect=OSError(30, "Read-only")):
            self.assertEqual((1, found), ask(first))

    def test_checkouts_share_the_text_indexes_of_what_is_committed(self):
        first, second = self.fleet(2)
        write(second, "c3", body="Only here: zebra stripes.")

        def ask(root, cairn):
            cairn.TEXT_SCAN = 3
            graph = cairn.compile_graph()[0]
            ids = ["c1", "c2", "c3"]
            return [
                cairn._search(graph, ["statement 7", "zebra"], 5, False),
                [(s, n.id) for s, n in cairn.similar_nodes("c1 c12", graph.nodes)],
                cairn.nearest_established(graph, ids, floor=0.01),
                cairn.duplicate_findings(graph, only_ids=ids)]
        for root in (first, second):
            cairn = load_cairn(root, self.shared)
            cairn.SEED_MIN = 1
            with mock.patch.object(cairn, "_index_words", wraps=cairn._index_words) as words, \
                    mock.patch.object(cairn, "_index_pairs", wraps=cairn._index_pairs) as pairs:
                got = ask(root, cairn)
            sizes = [len(c.args[0]) for c in words.call_args_list + pairs.call_args_list]
            self.assertEqual([125, 125, 123] if root == first else [], sorted(
                sizes, reverse=True))
            alone = load_cairn(root, self.base / f"alone-{root.name}")
            for path in (root / ".cairn" / "cache").iterdir():
                path.unlink()
            alone._text_segments = (
                lambda name, keys, *_, **__: ([], list(range(len(keys)))))
            self.assertEqual(ask(root, alone), got)
        self.assertEqual(3, len(list(self.shared.glob("graph/*/text-*.sqlite3"))))


class WriteTests(Project):
    def test_write_atomic(self):
        path = self.root / "out.txt"
        self.assertTrue(self.cairn.write_atomic(str(path), "ünï"))
        self.assertEqual(path.read_text(encoding="utf-8"), "ünï")
        path.chmod(0o640)
        os.utime(path, ns=(5, 5))
        self.assertFalse(self.cairn.write_atomic(str(path), "ünï"))
        self.assertEqual(path.stat().st_mtime_ns, 5)
        link = self.root / "link.txt"
        link.symlink_to("out.txt")
        self.assertTrue(self.cairn.write_atomic(str(link), "new"))
        self.assertTrue(link.is_symlink())
        self.assertEqual((path.read_text(), path.stat().st_mode & 0o777), ("new", 0o640))
        self.assertEqual([p for p in self.root.rglob("*.tmp")], [])

    def test_outputs_are_left_alone_when_nothing_changed(self):
        self.seed_graph()
        c, out = self.cairn, self.cache / "graph.json"
        c.write_outputs(c.compile_graph(use_cache=False)[0])
        said = json.loads(out.read_text())
        self.assertEqual(said["cache"]["format"], c.CACHE_FORMAT)
        first = out.stat().st_ino
        c.write_outputs(c.compile_graph(use_cache=False)[0])
        write(self.root, "left", body="Only the body.")
        c.write_outputs(c.compile_graph(use_cache=False)[0])
        self.assertEqual(out.stat().st_ino, first)
        out.write_text(out.read_text()[:100])
        c.write_outputs(c.compile_graph()[0])
        self.assertEqual(json.loads(out.read_text()), said)
        write(self.root, "left", title="Another title")
        c.write_outputs(c.compile_graph(use_cache=False)[0])
        self.assertEqual(json.loads(out.read_text())["nodes"]["left"]["title"],
                         "Another title")


class CrowdTests(Project):
    def test_many_processes_reading_while_files_change(self):
        self.seed_graph()
        # Each edit sets title and body of one claim together, so an answer
        # mixing two versions, or older than the edit before it, shows.
        script = (
            "import sys, importlib.util as u\n"
            "s = u.spec_from_file_location('c', sys.argv[1])\n"
            "c = u.module_from_spec(s); s.loader.exec_module(c)\n"
            "for _ in range(12):\n"
            "    n = c.compile_graph()[0].nodes['left']\n"
            "    print(n.title.split()[-1], n.body.split()[-1], n.meta['title'].split()[-1],\n"
            "          c.TELEMETRY_EXTRA.get('cache_error'), flush=True)\n")
        env = {**os.environ, "CAIRN_ROOT": str(self.root),
               "CAIRN_STATE": str(self.root / ".state")}
        final = 30
        write(self.root, "left", title="version 0", body="version 0")
        crowd = [subprocess.Popen(
            [sys.executable, "-c", script, str(ROOT / "cairn.py")], env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for _ in range(6)]
        side = self.root / "incoming"
        for version in range(1, final + 1):
            path = self.root / "research" / "left.md"
            side.write_text(path.read_text().replace(
                f"version {version - 1}", f"version {version}"))
            os.replace(side, path)
            self.check_same()
        for process in crowd:
            out, err = process.communicate()
            self.assertEqual((process.returncode, err), (0, ""))
            seen = [line.split() for line in out.splitlines()]
            self.assertEqual(len(seen), 12)
            for title, body, meta, error in seen:
                self.assertEqual((title, title, "None"), (body, meta, error))
            versions = [int(row[0]) for row in seen]
            self.assertEqual(versions, sorted(versions))
        self.assertEqual(self.check_same().nodes["left"].title, f"version {final}")

    def test_a_stopped_refresher_does_not_hold_everyone_up(self):
        self.seed_graph()
        self.check_same()
        holder = self.cairn._RefreshLock(str(self.cache))
        self.assertTrue(holder.take())
        os.utime(self.cache / "refresh.lock", (1, 1))
        write(self.root, "left", body="Edited meanwhile.")
        self.check_same()
        self.assertTrue(self.hit())
        holder.release()

    def test_nobody_waits_for_ever_for_a_slow_refresher(self):
        self.seed_graph()
        self.check_same()
        holder = self.cairn._RefreshLock(str(self.cache))
        self.assertTrue(holder.take())      # alive and well, and in no hurry
        write(self.root, "left", body="Edited meanwhile.")
        before = sorted(p.name for p in self.cache.iterdir())
        self.cairn.LOCK_LIMIT, said = 0.3, io.StringIO()
        with contextlib.redirect_stderr(said):
            self.assertEqual("Edited meanwhile.",
                             self.cairn.compile_graph()[0].nodes["left"].body)
        self.assertIn("going on without the shared index", said.getvalue())
        self.assertEqual(before, sorted(p.name for p in self.cache.iterdir()))
        holder.release()


if __name__ == "__main__":
    unittest.main(verbosity=2)
