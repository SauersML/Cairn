"""A route whose file has an error stays visible and never counts as a proof."""
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

CAIRN = Path(__file__).resolve().parents[1] / "cairn.py"

GOOD = """---
rg: 2
id: bad-proof
kind: route
title: Proposed proof
target: target-claim
requires: []
---
Proof text.
"""
CASES = {
    "missing premises": ("requires: []\n", ""),
    "null premises": ("requires: []", "requires: null"),
    "scalar premises": ("requires: []", "requires: known-claim"),
    "integer premise": ("requires: []", "requires: [17]"),
    "malformed premise": ("requires: []", "requires: [Not_An_Id]"),
    "unknown premise": ("requires: []", "requires: [missing-claim]"),
    "mixed unknown premise": ("requires: []", "requires: [known-claim, missing-claim]"),
    "route premise": ("requires: []", "requires: [known-proof]"),
    "own premise": ("requires: []", "requires: [bad-proof]"),
    "duplicate premises": ("requires: []", "requires: [known-claim, known-claim]"),
    "target as premise": ("requires: []", "requires: [target-claim]"),
    "missing target": ("target: target-claim\n", ""),
    "unknown target": ("target: target-claim", "target: missing-claim"),
    "route target": ("target: target-claim", "target: known-proof"),
    "list target": ("target: target-claim", "target: [target-claim]"),
    "unknown key": ("requires: []", "requires: []\nstatus: OPEN"),
    "wrong schema": ("rg: 2", "rg: 1"),
    "missing schema": ("rg: 2\n", ""),
    "missing title": ("title: Proposed proof\n", ""),
    "wrong title type": ("title: Proposed proof", "title: [bad, title]"),
    "missing artifact": ("requires: []", "requires: []\nartifacts: [missing.md]"),
    "malformed artifact": ("requires: []", "requires: []\nartifacts: [7]"),
}


class RouteSchemaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))
        self.research = self.root / "research"
        self.research.mkdir()
        env = {"CAIRN_ROOT": str(self.root), "CAIRN_STATE": str(self.root / "state")}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        spec = importlib.util.spec_from_file_location("cairn_route_schema", CAIRN)
        self.cairn = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.cairn)
        self.claim("target-claim")
        self.claim("known-claim")
        self.claim("consumer-claim")
        self.route("known-proof", "known-claim")
        self.route("consumer-proof", "consumer-claim", "target-claim")

    def write(self, nid, text):
        path = self.research / f"{nid}.md"
        path.write_text(text, encoding="utf-8")
        # a file this fresh would be read again by the next command
        self.clock = getattr(self, "clock", 1_700_000_000_000_000_001) + 2_000_000_003
        os.utime(path, ns=(self.clock, self.clock))

    def claim(self, nid, extra=""):
        self.write(nid, f"---\nrg: 2\nid: {nid}\nkind: claim\ntitle: Fixture {nid}\n"
                        f"root: true\n{extra}---\nStatement.\n")

    def route(self, nid, target, requires="", extra=""):
        self.write(nid, f"---\nrg: 2\nid: {nid}\nkind: route\ntitle: Prove {target}\n"
                        f"target: {target}\nrequires: [{requires}]\n{extra}---\nDerivation.\n")

    def compiled(self, **options):
        graph, errors = self.cairn.compile_graph(**options)
        self.assertNotIn("cache_error", self.cairn.TELEMETRY_EXTRA)
        return graph, errors

    def summary(self, graph):
        return [(n.id, n.status, list(n.status_reasons), list(n.blocked_on), n.reachable)
                for n in graph.nodes.values()]

    def test_no_malformed_route_becomes_a_proof(self):
        for name, (old, new) in CASES.items():
            with self.subTest(name):
                self.write("bad-proof", GOOD.replace(old, new))
                for options in ({"use_cache": False}, {}, {"reuse_parses": False}):
                    graph, errors = self.compiled(**options)
                    route = graph.nodes["bad-proof"]
                    self.assertEqual("INVALIDATED", route.status)
                    self.assertTrue(route.status_reasons)
                    for reason in route.status_reasons:
                        self.assertTrue(reason.startswith(
                            "schema-invalid route: research/bad-proof.md: "), reason)
                        self.assertIn(("error", reason.split(": ", 2)[2]), [
                            (sev, m.split(": ", 1)[1]) for sev, _, m in errors])
                    self.assertEqual("OPEN", graph.nodes["target-claim"].status)
                    self.assertEqual("OPEN", graph.nodes["consumer-claim"].status)
                    self.assertEqual("ESTABLISHED", graph.nodes["known-claim"].status)
                    self.assertNotIn("target-claim", graph.provenance)
                    self.assertIn("target-claim", graph.frontier)
                    # nor in a counterfactual
                    self.assertNotIn("target-claim", graph._solve({"known-claim"})[0])
                    self.assertNotIn("target-claim", graph._suppose({"known-claim"})[0])
                if name == "mixed unknown premise":
                    self.assertEqual(["known-claim", "missing-claim"],
                                     graph.route_requires["bad-proof"])

    def test_the_same_file_without_the_error_is_a_proof(self):
        self.write("bad-proof", GOOD)
        graph, errors = self.compiled()
        self.assertEqual([], errors)
        self.assertEqual({}, graph.schema_invalid_routes)
        self.assertEqual("ESTABLISHED", graph.nodes["consumer-claim"].status)

    def test_quick_check_agrees_with_the_full_one(self):
        cairn, nodes = self.cairn, self.cairn.load_nodes([])
        claims = {i for i, n in nodes.items() if n.kind == "claim"}
        metas = [{"requires": reqs, "target": tgt, "title": title, "rg": rg, **more}
                 for reqs in ([], ["known-claim"], ["known-claim", "consumer-claim"],
                              ["known-claim"] * 2, ["target-claim"], ["nope"], [7], [None],
                              [["known-claim"]], [{"a": 1}], None, "known-claim", {}, ())
                 for tgt in ("target-claim", "nope", "known-proof", None, 7, ["target-claim"])
                 for title in ("Fine", "", "  ", None, 7, ["Fine"])
                 for rg in (2, 1, "2", None)
                 for more in ({}, {"kind": "route", "id": "x", "artifacts": []}, {"why": 1})]
        good = 0
        for meta in metas + [{}]:
            node = cairn.Node(meta, "", str(self.research / "x.md"), "route", str(self.root))
            sound = cairn._route_is_sound(node, claims)
            self.assertEqual(not cairn.route_schema_errors(node, nodes), sound, meta)
            good += sound
        self.assertEqual(6, good)

    def test_a_graph_built_without_lint_fails_closed(self):
        self.write("bad-proof", GOOD)
        cairn = self.cairn
        for requires in ([{"not": "an id"}], [["known-claim"]], None, "known-claim"):
            nodes = cairn.load_nodes([])
            nodes["bad-proof"].meta["requires"] = requires
            errors = []
            cairn.lint_nodes(nodes, errors)
            self.assertTrue(any(sev == "error" for sev, _, _ in errors))
            graph = cairn.Graph(nodes, [])
            self.assertEqual("INVALIDATED", graph.nodes["bad-proof"].status)
            self.assertEqual("OPEN", graph.nodes["target-claim"].status)
            state = json.loads(json.dumps(graph.export_state()))
            again = cairn.Graph(nodes, [], state=state)
            self.assertEqual(graph.schema_invalid_routes, again.schema_invalid_routes)
            self.assertEqual(graph.route_requires, again.route_requires)

    def test_an_invalid_route_does_not_contradict_a_refutation(self):
        self.claim("target-claim", "refuted_by: [known-claim]\n")
        self.write("bad-proof", GOOD.replace("requires: []\n", ""))
        graph, errors = self.compiled()
        self.assertEqual("REFUTED", graph.nodes["target-claim"].status)
        self.assertNotIn("contradiction", [rule for _, rule, _ in errors])
        self.write("bad-proof", GOOD)
        graph, errors = self.compiled()
        self.assertIn("contradiction", [rule for _, rule, _ in errors])

    def test_the_cache_follows_an_artifact_that_comes_and_goes(self):
        self.write("bad-proof", GOOD.replace(
            "requires: []", "requires: []\nartifacts: [table.txt]"))
        for there in (False, True, False, True):
            if there:
                (self.root / "table.txt").write_text("data")
            elif (self.root / "table.txt").exists():
                os.unlink(self.root / "table.txt")
            # `check` is what notices that a file has gone
            fresh, _ = self.compiled(use_cache=False)
            want = "ESTABLISHED" if there else "OPEN"
            self.assertEqual(want, fresh.nodes["consumer-claim"].status)
            for _ in range(2):
                cached, errors = self.compiled()
                self.assertTrue(cached.cache_hit)
                self.assertEqual(self.summary(fresh), self.summary(cached))
                self.assertEqual(fresh.compile_errors, errors)

    def test_an_artifact_that_appears_is_seen_without_check(self):
        self.write("bad-proof", GOOD.replace(
            "requires: []", "requires: []\nartifacts: [table.txt]"))
        self.assertEqual("OPEN", self.compiled()[0].nodes["target-claim"].status)
        (self.root / "table.txt").write_text("data")
        self.assertEqual("ESTABLISHED", self.compiled()[0].nodes["target-claim"].status)

    def test_a_cached_state_nobody_can_read_still_disables_the_route(self):
        self.write("bad-proof", GOOD.replace(
            "requires: []", "requires: []\nartifacts: [missing.md]"))
        fresh, _ = self.compiled()
        with mock.patch.object(self.cairn.Graph, "_restore", side_effect=ValueError):
            graph, _ = self.cairn.compile_graph()
        self.assertTrue(graph.cache_hit)
        self.assertEqual(self.summary(fresh), self.summary(graph))

    def test_commands_survive_every_malformed_route(self):
        commands = [["status"], ["frontier", "--json"], ["check", "--json"], ["preview"],
                    ["search", "Proposed proof"], ["site"]]
        commands += [[c, i] for i in ("bad-proof", "target-claim", "known-claim")
                     for c in ("why", "context", "impact") if (c, i) != ("impact", "bad-proof")]
        cairn = self.cairn
        for name, (old, new) in CASES.items():
            self.write("bad-proof", GOOD.replace(old, new))
            for argv in commands:
                with self.subTest(name, command=argv), \
                        contextlib.redirect_stdout(io.StringIO()) as out, \
                        contextlib.redirect_stderr(io.StringIO()), \
                        mock.patch.object(sys, "argv", ["cairn", *argv]):
                    try:
                        code = cairn.main()
                    except SystemExit as e:
                        code = e.code
                    self.assertIn(code, (None, 0, 2, 4), out.getvalue())
                    if argv == ["why", "bad-proof"]:
                        self.assertIn("schema-invalid route: ", out.getvalue())

    def test_a_restatement_is_reported_only_for_a_route_that_counts(self):
        title = "title: Every amenable group has a sofic approximation of rank"
        for nid, tail in (("target-claim", " two"), ("known-claim", " three")):
            path = self.research / f"{nid}.md"
            self.write(nid, path.read_text().replace(f"title: Fixture {nid}", title + tail))
        rules = {}
        for key in ("", "\nstatus: OPEN"):
            self.write("bad-proof", GOOD.replace("requires: []",
                                                 "requires: [known-claim]" + key))
            rules[key] = [rule for _, rule, _ in self.compiled()[1]]
        self.assertEqual({"": ["restatement"], "\nstatus: OPEN": ["unknown-key"]}, rules)


if __name__ == "__main__":
    unittest.main()
