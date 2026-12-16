#!/usr/bin/env python3
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cairn


def write_node(root, nid, kind, title, **meta):
    lines = ["---", "rg: 2", f"id: {nid}", f"kind: {kind}", f"title: {title}"]
    for key, value in meta.items():
        key = key.rstrip("_")
        if isinstance(value, bool):
            lines.append(f"{key}: {'true' if value else 'false'}")
        elif isinstance(value, (list, tuple)):
            lines.append(f"{key}: [{', '.join(value)}]")
        else:
            lines.append(f"{key}: {value}")
    lines += ["---", "", f"Canonical statement for {title}.", ""]
    (root / "research" / f"{nid}.md").write_text("\n".join(lines), encoding="utf-8")


def claim(root, nid, title, **meta):
    write_node(root, nid, "claim", title, **meta)


def route(root, nid, title, target, requires):
    write_node(root, nid, "route", title, target=target, requires=requires)


def compile_at(root):
    return cairn.compile_graph(str(root / "research"), str(root))[0]


def run_cli(root, *args):
    env = os.environ.copy()
    env["CAIRN_ROOT"] = str(root)
    env["CAIRN_STATE"] = str(root / ".state")
    return subprocess.run([sys.executable, str(ROOT / "cairn.py"), *args],
                          cwd=root, env=env, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def commit_project(root):
    commands = [
        ["git", "init", "-q"],
        ["git", "config", "user.name", "Cairn Tests"],
        ["git", "config", "user.email", "cairn-tests@example.invalid"],
        ["git", "add", "research"],
        ["git", "commit", "-qm", "fixture"],
    ]
    for command in commands:
        subprocess.run(command, cwd=root, check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)


class Project(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "research").mkdir()

    def tearDown(self):
        self.tmp.cleanup()


class NegationTests(Project):
    def test_non_hyperlinear_negation_survives_search_and_duplicate_checks(self):
        self.assertIn("not", cairn._tokens("not hyperlinear"))
        self.assertIn("no", cairn._tokens("no hyperlinear group"))
        self.assertNotEqual(
            cairn._negation_signature("Every non-hyperlinear group is sofic"),
            cairn._negation_signature("No non-hyperlinear group is sofic"))
        self.assertIn(r"\text{is}", cairn.house_to_tex("A is B"))
        claim(self.root, "a-positive", "Every non-hyperlinear group is sofic", root_=True)
        claim(self.root, "z-negative", "No non-hyperlinear group is sofic")
        claim(self.root, "c-copy", "Every non-hyperlinear group is sofic")
        graph = compile_at(self.root)
        pairs = {frozenset((a, b)) for a, b, _ in cairn.duplicate_findings(graph)}
        self.assertIn(frozenset(("a-positive", "c-copy")), pairs)
        self.assertNotIn(frozenset(("a-positive", "z-negative")), pairs)
        r = run_cli(self.root, "search", "no non-hyperlinear")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.splitlines()[0].startswith("z-negative"), r.stdout)

    def test_sparse_affinity_matches_exhaustive_cosine_selection(self):
        vectors = {
            "alpha": {"x": 1.0, "y": 0.5},
            "beta": {"x": 0.8, "z": 0.2},
            "gamma": {"y": 1.0, "z": 0.3},
            "delta": {"unshared": 1.0},
            "epsilon": {},
        }
        pairs = []
        ids = list(vectors)
        for i, left in enumerate(ids):
            for right in ids[i + 1:]:
                score = cairn.cosine(vectors[left], vectors[right])
                if score >= 0.16:
                    pairs.append((score, left, right))
        pairs.sort(reverse=True)
        counts, expected = {}, []
        for score, left, right in pairs:
            if counts.get(left, 0) < 3 and counts.get(right, 0) < 3:
                expected.append({"a": left, "b": right,
                                 "w": round(min(1.0, score), 2)})
                counts[left] = counts.get(left, 0) + 1
                counts[right] = counts.get(right, 0) + 1
        self.assertEqual(cairn.semantic_affinity(vectors), expected)

    def test_distinct_numeric_parameters_are_not_duplicate_claims(self):
        claim(self.root, "bound-seven", "Every model has index above 7")
        claim(self.root, "bound-nine", "Every model has index above 9")
        claim(self.root, "first-case", "The first rank fourteen case is fenced")
        claim(self.root, "third-case", "The third rank fourteen case is fenced")
        claim(self.root, "same-a", "Every model has index above 7")
        graph = compile_at(self.root)
        pairs = {frozenset((a, b)) for a, b, _ in cairn.duplicate_findings(graph)}
        self.assertIn(frozenset(("bound-seven", "same-a")), pairs)
        self.assertNotIn(frozenset(("bound-seven", "bound-nine")), pairs)
        self.assertNotIn(frozenset(("first-case", "third-case")), pairs)


class CycleTests(Project):
    def test_two_claim_ring_is_equivalence_only_when_both_edges_are_unary(self):
        claim(self.root, "alpha", "Alpha conclusion", root_=True)
        claim(self.root, "beta", "Beta premise")
        claim(self.root, "gamma", "Gamma extra premise")
        route(self.root, "alpha-from-beta-gamma", "Alpha from beta and gamma",
              "alpha", ["beta", "gamma"])
        route(self.root, "beta-from-alpha", "Beta from alpha", "beta", ["alpha"])
        graph = compile_at(self.root)
        self.assertTrue(any(rule == "cycle" for _, rule, _ in graph.errors), graph.errors)
        claim(self.root, "killer", "The long alpha route fails",
              invalidates=["alpha-from-beta-gamma"])
        route(self.root, "prove-killer", "Proof of route failure", "killer", [])
        graph = compile_at(self.root)
        self.assertEqual(graph.routes["alpha-from-beta-gamma"].status, "INVALIDATED")
        self.assertFalse(any(rule == "cycle" for _, rule, _ in graph.errors), graph.errors)

    def test_established_side_conditions_preserve_an_effective_equivalence(self):
        claim(self.root, "lemma", "Established side condition")
        route(self.root, "lemma-proof", "Proof of the side condition", "lemma", [])
        claim(self.root, "alpha", "Alpha formulation", root_=True)
        claim(self.root, "beta", "Beta formulation")
        route(self.root, "alpha-from-beta", "Alpha from beta and the lemma",
              "alpha", ["lemma", "beta"])
        route(self.root, "beta-from-alpha", "Beta from alpha and the lemma",
              "beta", ["lemma", "alpha"])
        graph = compile_at(self.root)
        self.assertEqual(graph.routes["alpha-from-beta"].blocked_on, ["beta"])
        self.assertEqual(graph.routes["beta-from-alpha"].blocked_on, ["alpha"])
        self.assertFalse(any(rule == "cycle" for _, rule, _ in graph.errors),
                         graph.errors)


class FrontierAndLockTests(Project):
    def setUp(self):
        super().setUp()
        claim(self.root, "main-root", "Unrelated root", root_=True)
        claim(self.root, "side-goal", "Side human goal", goal=True)
        claim(self.root, "side-leaf", "Non-hyperlinear side lemma")
        route(self.root, "side-via-leaf", "Reach side goal from its lemma",
              "side-goal", ["side-leaf"])
        claim(self.root, "outside-obstruction", "Unrelated obstruction",
              invalidates=["side-via-leaf"])
        claim(self.root, "settled", "Already settled claim")
        route(self.root, "prove-settled", "Proof of settled claim", "settled", [])

    def test_goal_only_hole_is_actionable_and_unrelated_obstruction_is_not_forced(self):
        graph = compile_at(self.root)
        views, _ = cairn.frontier_view(graph)
        side = next(g for g in views if g["id"] == "side-goal")
        self.assertEqual(side["holes"], ["side-leaf"])
        self.assertTrue(side["connected"])
        self.assertIn("side-leaf", side["necessary"])
        self.assertIn("side-leaf", cairn.actionable_frontier(graph))
        r = run_cli(self.root, "status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("side-leaf", r.stdout)
        self.assertNotIn("route-finding needed", r.stdout)
        r = run_cli(self.root, "check")
        self.assertEqual(r.returncode, 0, r.stderr)
        frontier = (self.root / "research" / "FRONTIER.md").read_text(encoding="utf-8")
        self.assertIn("side-leaf", frontier)
        self.assertIn("side-via-leaf", frontier)
        before = frontier
        write_node(self.root, "bad-key", "claim", "Bad key", status="established")
        r = run_cli(self.root, "check")
        self.assertEqual(r.returncode, cairn.EXIT_INVALID, (r.stdout, r.stderr))
        after = (self.root / "research" / "FRONTIER.md").read_text(encoding="utf-8")
        self.assertEqual(after, before)

    def test_check_json_reports_every_detached_top_without_prose(self):
        claim(self.root, "detached-one", "First detached theorem")
        claim(self.root, "detached-two", "Second detached theorem")
        r = run_cli(self.root, "check", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        payload = json.loads(r.stdout)
        self.assertEqual(payload["status"], "ok")
        tops = {row["id"] for row in payload["detached_tops"]}
        self.assertIn("detached-one", tops)
        self.assertIn("detached-two", tops)
        self.assertTrue(any(row["rule"] == "detached"
                            for row in payload["findings"]))
        self.assertTrue(payload["outputs_written"])

    def test_preexisting_inactive_lanes_remain_visible_without_rewarning(self):
        claim(self.root, "detached-one", "First detached theorem")
        commit_project(self.root)
        r = run_cli(self.root, "check", "--strict", "--json")
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        payload = json.loads(r.stdout)
        self.assertEqual(payload["findings"], [])
        self.assertIn("detached-one",
                      {row["id"] for row in payload["detached_tops"]})
        self.assertEqual(payload["newly_detached"], [])

    def test_locks_only_reserve_real_open_claims_and_ids_cannot_escape_state_dir(self):
        r = run_cli(self.root, "lock", "side-leaf", "--ttl", "5m")
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        self.assertEqual(run_cli(self.root, "unlock", "side-leaf").returncode, 0)
        self.assertIn("no other hole is claimed", r.stdout)
        r = run_cli(self.root, "lock", "side-via-leaf")
        self.assertEqual(r.returncode, 1)
        self.assertIn("route", r.stderr)
        r = run_cli(self.root, "lock", "settled")
        self.assertEqual(r.returncode, 1)
        self.assertIn("already established", r.stderr)
        r = run_cli(self.root, "lock", "side-lef")
        self.assertEqual(r.returncode, 1)
        self.assertIn("nearest:", r.stderr)
        self.assertIn("side-leaf", r.stderr)
        r = run_cli(self.root, "unlock", "../escape")
        self.assertEqual(r.returncode, 1)
        self.assertIn("malformed node id", r.stderr)

    def test_compiled_cache_is_used_only_for_an_identical_source_manifest(self):
        r = run_cli(self.root, "check")
        self.assertEqual(r.returncode, 0, r.stderr)
        cache = json.loads((self.root / ".cairn" / "cache" / "graph.json")
                           .read_text(encoding="utf-8"))
        self.assertEqual(cache["cache"]["format"], cairn.CACHE_FORMAT)
        self.assertNotIn("body", cache["nodes"]["side-leaf"])
        self.assertTrue((self.root / ".cairn" / "cache" / "nodes.idx").is_file())
        r = run_cli(self.root, "status", "--json")
        self.assertTrue(json.loads(r.stdout)["cache_hit"], r.stderr)
        claim(self.root, "fresh-hole", "A newly edited hole")
        r = run_cli(self.root, "status", "--json")
        self.assertFalse(json.loads(r.stdout)["cache_hit"], r.stderr)
        r = run_cli(self.root, "telemetry", "--json")
        telemetry = json.loads(r.stdout)["per_command"]["status"]
        self.assertIn("p90_ms", telemetry)
        self.assertIn("p50_cpu_ms", telemetry)
        self.assertIn("p90_rss_mb", telemetry)
        self.assertEqual(telemetry["cache_hits"], 1)
        self.assertEqual(telemetry["cache_misses"], 1)

    def test_notes_are_citable_artifacts_but_never_compiled_nodes(self):
        (self.root / "notes").mkdir()
        (self.root / "notes" / "derivation.md").write_text(
            "Supporting derivation, outside compiled state.\n", encoding="utf-8")
        claim(self.root, "cited-result", "Result with prose support",
              artifacts=["notes/derivation.md"])
        graph = compile_at(self.root)
        self.assertFalse(any(rule == "artifact" for _, rule, _ in graph.errors),
                         graph.errors)
        self.assertNotIn("derivation", graph.nodes)


class FrontierNecessityTests(Project):
    def test_and_or_dataflow_finds_all_and_only_unavoidable_holes(self):
        claim(self.root, "goal", "Goal", goal=True)
        for nid in ("common", "left", "right"):
            claim(self.root, nid, nid.title())
        route(self.root, "goal-left", "First proof plan", "goal",
              ["common", "left"])
        route(self.root, "goal-right", "Second proof plan", "goal",
              ["common", "right"])
        graph = compile_at(self.root)
        connected, necessary, stable = cairn.monotone_frontier_necessity(
            graph, "goal", ["common", "left", "right"])
        self.assertTrue(stable)
        self.assertTrue(connected)
        self.assertEqual(necessary, {"common"})
        view = cairn.frontier_view(graph)[0][0]
        self.assertEqual(view["necessary"], {"common"})


class RefutationTests(Project):
    def setUp(self):
        super().setUp()
        claim(self.root, "false-claim", "A false mathematical claim",
              root_=True, refuted_by="counterexample")
        claim(self.root, "counterexample", "A counterexample")
        route(self.root, "counterexample-proof", "Proof of the counterexample",
              "counterexample", [])
        claim(self.root, "consumer", "A consequence of the false claim")
        route(self.root, "consumer-from-false", "Use the false claim",
              "consumer", ["false-claim"])

    def test_established_refuter_proves_claim_false_and_invalidates_uses(self):
        graph = compile_at(self.root)
        self.assertEqual(graph.claims["false-claim"].status, "REFUTED")
        self.assertEqual(graph.refuted, {"false-claim"})
        self.assertEqual(graph.refuted_by["false-claim"], ["counterexample"])
        self.assertEqual(graph.routes["consumer-from-false"].status,
                         "INVALIDATED")
        self.assertIn("required claim false-claim is refuted",
                      graph.routes["consumer-from-false"].status_reasons)
        r = run_cli(self.root, "why", "false-claim")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("REFUTED — PROVED FALSE", r.stdout)
        self.assertIn("counterexample", r.stdout)
        r = run_cli(self.root, "status", "--json")
        self.assertEqual(json.loads(r.stdout)["refuted"], 1)
        r = run_cli(self.root, "site")
        self.assertEqual(r.returncode, 0, r.stderr)
        index = (self.root / ".cairn" / "site" / "index.html").read_text(
            encoding="utf-8")
        self.assertIn('"status":"REFUTED"', index)
        self.assertIn('"refuted_by":["counterexample"]', index)
        self.assertIn("proved false", index)

    def test_live_proof_and_refuter_are_a_hard_contradiction(self):
        route(self.root, "false-claim-proof", "Purported proof of false claim",
              "false-claim", [])
        graph = compile_at(self.root)
        contradictions = [m for s, rule, m in graph.errors
                          if s == "error" and rule == "contradiction"]
        self.assertEqual(len(contradictions), 1, graph.errors)
        self.assertIn("false-claim-proof", contradictions[0])
        r = run_cli(self.root, "check")
        self.assertEqual(r.returncode, cairn.EXIT_INVALID)


class CounterfactualTests(Project):
    def _nonmonotone_fixture(self):
        claim(self.root, "seed", "Seed theorem")
        route(self.root, "seed-proof", "Proof of seed", "seed", [])
        claim(self.root, "killer", "Obstruction to the direct target route",
              invalidates=["blocked-proof"])
        route(self.root, "killer-from-seed", "Seed establishes obstruction",
              "killer", ["seed"])
        claim(self.root, "target", "Target theorem", root_=True)
        route(self.root, "blocked-proof", "Direct target proof", "target", [])
        claim(self.root, "antidote", "Antidote to the obstruction",
              invalidates=["killer-from-seed"])
        claim(self.root, "standalone", "Disconnected canonical claim")

    def test_impact_why_and_site_report_retractions_and_reactivations(self):
        self._nonmonotone_fixture()
        r = run_cli(self.root, "impact", "antidote", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertIn("target", d["would_establish"])
        self.assertIn("killer", d["would_unestablish"])
        self.assertIn("killer-from-seed", d["would_invalidate"])
        self.assertIn("blocked-proof", d["would_reactivate"])
        r = run_cli(self.root, "why", "antidote")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("retracts established: killer", r.stdout)
        self.assertIn("reactivates routes: blocked-proof", r.stdout)
        r = run_cli(self.root, "site")
        self.assertEqual(r.returncode, 0, r.stderr)
        index = (self.root / ".cairn" / "site" / "index.html").read_text(encoding="utf-8")
        # Counterfactuals are now solved in the browser only when a panel is
        # opened.  A large site must not solve every open claim during build
        # or ship all of those derived lists in the landing page.
        self.assertNotIn('"lost"', index)
        self.assertNotIn('"reopened"', index)
        self.assertIn("function counterfactual(id)", index)
        self.assertIn("function givesFor(id)", index)
        self.assertIn("retracts", index)
        self.assertIn("reopens", index)
        self.assertNotIn('"html":', index)
        detail = json.loads((self.root / ".cairn" / "site" / "data" /
                             "details-0.json").read_text(encoding="utf-8"))
        self.assertIn("html", detail["antidote"])
        self.assertTrue((self.root / ".cairn" / "site" / "data" /
                         "search-0.json").is_file())
        self.assertIn('<option value="focus">one claim</option>', index)
        self.assertIn('<option value="goal">whole goal</option>', index)
        self.assertIn('ways per claim', index)
        self.assertIn('<option value="recent">recent</option>', index)
        self.assertIn('<option value="missing">fewest missing</option>', index)
        self.assertIn('"touched":', index)
        self.assertIn("const scope=currentScope(sd)", index)
        self.assertNotIn("d.orphan=d.type==='claim'", index)

    def test_unstable_counterfactual_is_never_presented_as_a_fact(self):
        claim(self.root, "trigger", "Trigger", root_=True)
        claim(self.root, "xx", "X obstruction", invalidates=["r-y"])
        claim(self.root, "yy", "Y obstruction", invalidates=["r-x"])
        route(self.root, "r-x", "Direct X", "xx", [])
        route(self.root, "r-y", "Trigger yields Y", "yy", ["trigger"])
        graph = compile_at(self.root)
        self.assertFalse(any(rule == "stratification" for _, rule, _ in graph.errors))
        r = run_cli(self.root, "impact", "trigger", "--json")
        self.assertEqual(r.returncode, 1)
        self.assertIn("stable invalidation fixpoint", r.stdout)
        r = run_cli(self.root, "why", "trigger")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("no stable invalidation fixpoint", r.stdout)
        r = run_cli(self.root, "site")
        self.assertEqual(r.returncode, 0, r.stderr)
        index = (self.root / ".cairn" / "site" / "index.html").read_text(encoding="utf-8")
        self.assertIn("return {est:new Set(),inv:new Set(),stable:false}", index)


if __name__ == "__main__":
    unittest.main(verbosity=2)
