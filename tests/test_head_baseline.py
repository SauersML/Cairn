"""The graph as of HEAD: exact, in memory, and never sharing derived state."""
import importlib.util
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

CAIRN = Path(__file__).resolve().parents[1] / "cairn.py"


class HeadBaselineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name)) / "repo"
        self.research = self.root / "research"
        self.research.mkdir(parents=True)
        (self.root / ".gitignore").write_text(".cairn/\n")
        self.clock = 1_700_000_000_000_000_001
        self.git("init", "-q")
        env = {"CAIRN_ROOT": str(self.root), "CAIRN_STATE": tmp.name + "/state"}
        with mock.patch.dict(os.environ, env):
            spec = importlib.util.spec_from_file_location("cairn_head_test", CAIRN)
            self.cairn = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.cairn)
            self.cairn.shared_dir()

    def git(self, *argv):
        return subprocess.run(
            ["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.com",
             *argv], check=True, capture_output=True, text=True).stdout

    def commit(self):
        self.age(self.research)
        self.git("add", "-A")
        self.git("commit", "-qm", "c")

    def age(self, path):
        """Nothing in this test was written while git was looking."""
        self.clock += 2_000_000_003
        os.utime(path, ns=(self.clock, self.clock))

    def write(self, nid, text):
        path = self.research / f"{nid}.md"
        path.write_text(text, encoding="utf-8")
        self.age(path)
        self.age(self.research)
        return path

    def claim(self, nid, body="Initial claim.", title=None):
        return self.write(nid, f"---\nrg: 2\nid: {nid}\nkind: claim\n"
                               f"title: {title or 'Fixture ' + nid}\nroot: true\n---\n{body}\n")

    def route(self, nid, target, requires="[]", extra=""):
        return self.write(nid, f"---\nrg: 2\nid: {nid}\nkind: route\ntitle: Prove {target}\n"
                               f"target: {target}\nrequires: {requires}\n{extra}---\nDerivation.\n")

    def unlink(self, nid):
        os.unlink(self.research / f"{nid}.md")
        self.age(self.research)

    def current(self):
        graph, _ = self.cairn.compile_graph(use_cache=False)
        self.assertNotIn("cache_error", self.cairn.TELEMETRY_EXTRA)
        return graph

    def baselines(self, current):
        """Both ways to ask, and what each fetched from HEAD."""
        cairn = self.cairn
        for ask in (lambda: cairn.head_graph(current),
                    lambda: cairn.previous_graph(cairn.changed_research_files(), current)):
            with mock.patch.object(cairn, "_parse_blobs", wraps=cairn._parse_blobs) as parse:
                graph = ask()
            yield graph, sorted(parse.call_args.args[0])

    def statuses(self, graph):
        return {i: n.status for i, n in graph.nodes.items()}

    def test_unchanged_sources_are_reused_without_sharing_derived_state(self):
        self.claim("target-claim")
        self.commit()
        self.route("new-proof", "target-claim")
        current = self.current()
        for old, fetched in self.baselines(current):
            self.assertEqual([], fetched)
            self.assertEqual({"target-claim": "OPEN"}, self.statuses(old))
            self.assertEqual("ESTABLISHED", current.nodes["target-claim"].status)
            self.assertIsNot(old.nodes["target-claim"], current.nodes["target-claim"])
        self.assertEqual(["new-proof.md", "target-claim.md"],
                         sorted(os.listdir(self.research)))

    def test_a_rename_changes_both_ids(self):
        path = self.claim("old-claim", "Long common fixture body. " * 40)
        self.claim("untouched-claim")
        self.commit()
        text = path.read_text().replace("old-claim", "renamed-claim")
        for stage in (False, True):
            if stage:
                self.git("add", "-A")
            else:
                self.unlink("old-claim")
                self.write("renamed-claim", text)
            changed = self.cairn.changed_research_files()
            self.assertEqual({"old-claim", "renamed-claim"}, changed)
            for old, fetched in self.baselines(self.current()):
                self.assertEqual({"old-claim", "untouched-claim"}, set(old.nodes))
                self.assertEqual(["old-claim"], fetched)

    def test_more_than_two_hundred_changes_keep_the_complete_baseline(self):
        ids = [f"claim-{i:03}" for i in range(205)]
        for nid in ids:
            self.claim(nid)
        self.commit()
        for nid in ids:
            self.claim(nid, "Edited.").write_text(
                (self.research / f"{nid}.md").read_text().replace("root: true\n", ""))
        self.route("proof", "claim-000")
        for old, fetched in self.baselines(self.current()):
            self.assertEqual(ids, fetched)
            self.assertEqual(ids, sorted(old.nodes))
            self.assertEqual(ids, old.frontier)
            self.assertEqual({"Initial claim."}, {n.body.strip() for n in old.nodes.values()})

    def test_deleted_route_and_untracked_replacement(self):
        self.claim("target-claim")
        self.route("old-proof", "target-claim")
        self.commit()
        self.unlink("old-proof")
        self.claim("new-claim")
        current = self.current()
        self.assertEqual("OPEN", current.nodes["target-claim"].status)
        for old, _ in self.baselines(current):
            self.assertEqual({"target-claim": "ESTABLISHED", "old-proof": "COMPLETE"},
                             self.statuses(old))

    def test_a_malformed_past_is_judged_as_it_would_have_been(self):
        self.claim("target-claim")
        self.claim("other-claim")
        self.route("bad-proof", "target-claim", "[missing-claim]")
        self.route("cites-nothing", "other-claim", extra="artifacts: [gone.txt]\n")
        self.write("bad-node", "---\nrg: 2\nid: bad-node\nkind: invalid\n---\nBad.\n")
        self.write("malformed-node", "No frontmatter.\n")
        self.commit()
        want = self.statuses(self.current())
        self.assertEqual("INVALIDATED", want["cites-nothing"])
        self.assertEqual("OPEN", want["other-claim"])
        self.route("bad-proof", "target-claim")
        self.claim("bad-node")
        self.claim("malformed-node")
        # one missing artifact in a node that is kept, then in one fetched
        for repair in (False, True):
            if repair:
                self.route("cites-nothing", "other-claim")
            current = self.current()
            self.assertEqual("ESTABLISHED", current.nodes["target-claim"].status)
            for old, fetched in self.baselines(current):
                self.assertEqual(repair, "cites-nothing" in fetched)
                self.assertEqual(want, self.statuses(old))
                self.assertEqual(["missing-claim"], old.route_requires["bad-proof"])

    def test_repairing_only_the_form_of_a_route_is_a_change(self):
        self.claim("target-claim")
        for old_text, new_text in (("title: Prove target-claim", "title: ''"),
                                   ("rg: 2", "rg: 1"),
                                   ("requires: []", "requires: []\nstatus: OPEN"),
                                   ("requires: []", "requires: []\nartifacts: [gone.txt]")):
            with self.subTest(new_text):
                good = self.route("proof", "target-claim").read_text()
                self.write("proof", good.replace(old_text, new_text))
                self.commit()
                self.write("proof", good)
                current = self.current()
                self.assertEqual("ESTABLISHED", current.nodes["target-claim"].status)
                for old, _ in self.baselines(current):
                    self.assertEqual("OPEN", old.nodes["target-claim"].status)
        # while a new wording changes nothing the solver could see
        self.commit()
        self.write("proof", good.replace("title: Prove", "title: Newly prove"))
        current = self.current()
        for old, _ in self.baselines(current):
            self.assertIs(current, old)

    def test_text_that_changed_after_the_compile_is_not_reused(self):
        self.claim("target-claim")
        self.commit()
        self.claim("target-claim", "Intermediate source.")
        self.route("new-proof", "target-claim")
        current = self.current()
        self.claim("target-claim")               # as HEAD has it, once more
        for old, fetched in self.baselines(current):
            self.assertEqual(["target-claim"], fetched)
            self.assertEqual("Initial claim.", old.nodes["target-claim"].body.strip())
            self.assertEqual("Intermediate source.",
                             current.nodes["target-claim"].body.strip())

    def test_files_that_changed_between_git_and_the_compile(self):
        cairn = self.cairn
        for nid in ("edited", "deleted", "same"):
            self.claim(nid)
        self.commit()
        self.route("proof", "same")
        status = cairn.GitStatus()
        self.assertEqual({"proof"}, status.changed)
        # someone else's edits, which git did not see and the compile does
        now = time.time_ns()
        for path in (self.claim("edited", "Unseen."), self.claim("added")):
            os.utime(path, ns=(now, now))
        self.unlink("deleted")
        os.utime(self.research, ns=(now, now))
        current = self.current()
        self.assertEqual({"edited", "added", "same", "proof"}, set(current.nodes))
        for old in (cairn.head_graph(current, status),
                    cairn.previous_graph(status.changed, current, status)):
            self.assertEqual(dict.fromkeys(("deleted", "edited", "same"), "OPEN"),
                             self.statuses(old))
            self.assertEqual("Initial claim.", old.nodes["edited"].body.strip())

    def test_no_commit_no_change_and_no_git_are_three_things(self):
        cairn = self.cairn
        self.claim("first-claim")
        current = self.current()
        # research/ as a whole is untracked: its files are named all the same
        self.assertEqual({"first-claim"}, cairn.changed_research_files())
        self.git("config", "status.showUntrackedFiles", "no")
        self.assertEqual({"first-claim"}, cairn.changed_research_files())
        self.assertEqual({}, cairn.previous_graph({"first-claim"}, current).nodes)
        self.assertIsNone(cairn.previous_graph(None, current))
        self.assertIs(current, cairn.previous_graph(set(), current))

    def test_what_git_cannot_read_is_an_error_not_a_partial_baseline(self):
        cairn = self.cairn
        self.claim("target-claim")
        self.commit()
        self.route("new-proof", "target-claim")
        self.claim("target-claim", "Edited.")
        current, status = self.current(), cairn.GitStatus()
        self.assertEqual({"target-claim", "new-proof"}, status.changed)
        for lost, asks in (("HEAD:research/target-claim.md", (
                               lambda: cairn.head_graph(current),
                               lambda: cairn.previous_graph({"target-claim"}, current))),
                           ("HEAD:research", (lambda: cairn.head_graph(current, status),))):
            name = self.git("rev-parse", lost).strip()
            path = self.root / ".git" / "objects" / name[:2] / name[2:]
            os.chmod(path, 0o600)
            os.unlink(path)
            for ask in asks:
                with self.assertRaisesRegex(RuntimeError, "incomplete Cairn baseline"):
                    ask()

    def test_a_commit_without_research_is_an_empty_baseline(self):
        self.git("add", ".gitignore")
        self.git("commit", "-qm", "c")
        self.claim("first-claim")
        self.assertEqual({}, self.cairn.head_graph(self.current()).nodes)


if __name__ == "__main__":
    unittest.main()
