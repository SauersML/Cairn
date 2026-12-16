"""The solver and the graph views against the sweeps they replaced.

`Naive` is the original algorithm, quadratic and recursive but obviously a
reading of the definition. Everything the fast versions report, down to which
proof is credited and in what order, has to be what it reports."""

import importlib.util
import json
import os
import pathlib
import random
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("cairn_perf_solver", ROOT / "cairn.py")
cairn = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cairn)

FIELDS = """routes_into required_by invalidated_by refuted_by route_target
    route_requires invalidates_from refutes_from established refuted invalidated
    provenance roots goals frontier internal_open claim_impact unreachable_open
    dead_work detached_tops schema_invalid_routes""".split()


def claim(nid, **meta):
    return {"rg": 2, "id": nid, "kind": "claim", "title": f"Title {nid}", **meta}


def route(nid, target, requires, **meta):
    return {"rg": 2, "id": nid, "kind": "route", "title": f"Title {nid}",
            "target": target, "requires": requires, **meta}


def build(metas, state=None, node=cairn.Node):
    nodes = {m["id"]: node(dict(m), "", f"/r/research/{m['id']}.md", m["kind"], "/r")
             for m in metas}
    return cairn.Graph(nodes, [("error", "lint", "already there")], "/r", state=state)


def random_metas(rng, kind=None):
    """Small and dense, so that cycles, competing proofs, refuted premises,
    oscillation and malformed references all turn up often."""
    cids = [f"c{i}" for i in range(rng.randint(1, 12))]
    rids = [f"r{i}" for i in range(rng.randint(0, 20))]
    kind = kind or rng.choice(("monotone", "obstructed", "malformed"))
    acyclic = rng.random() < .5
    metas = []
    for cid in cids:
        m = claim(cid)
        for flag in ("root", "goal"):
            if rng.random() < .25:
                m[flag] = True
        if kind != "monotone":
            if rids and rng.random() < .3:
                m["invalidates"] = rng.choice(([rng.choice(rids)], rng.choice(rids),
                                               ["ghost", rng.choice(rids)], [], None))
            if rng.random() < .2:
                m["refuted_by"] = rng.choice((
                    [rng.choice(cids)], rng.choice(cids), ["ghost"],
                    [rng.choice(cids), rng.choice(cids)]))
        metas.append(m)
    for rid in rids:
        at = rng.randrange(len(cids))
        pool = cids[at + 1:] if acyclic else cids
        reqs = [rng.choice(pool) for _ in range(rng.choice((0, 0, 1, 1, 2, 3)))] if pool else []
        target = cids[at]
        if kind != "malformed":     # a repeated premise, or the target, makes it so
            reqs = [q for q in dict.fromkeys(reqs) if q != target]
        elif rng.random() < .25:
            target = rng.choice((target, "ghost", None, 5, rid))
            reqs = rng.choice((reqs + ["ghost"], [rid] + reqs, None, cids[0], 7))
        metas.append(route(rid, target, reqs))
        if kind == "malformed" and rng.random() < .1:
            metas[-1].update(rng.choice(({"title": " "}, {"rg": 1}, {"status": "OPEN"})))
    rng.shuffle(metas)
    return metas


class Naive:
    """What compile() derives, from the metadata alone, by plain sweeps."""

    def __init__(self, metas):
        def listed(m, key):
            v = m.get(key)
            return v if isinstance(v, list) else [] if v is None else [v]
        self.claims = {m["id"]: m for m in metas if m["kind"] == "claim"}
        self.routes = {m["id"]: m for m in metas if m["kind"] == "route"}
        self.requires = {r: [q for q in listed(m, "requires") if q in self.claims]
                         for r, m in self.routes.items()}
        self.target = {r: m.get("target") for r, m in self.routes.items()}
        self.kills = {c: [r for r in listed(m, "invalidates") if r in self.routes]
                      for c, m in self.claims.items()}
        self.refuters = {c: [q for q in listed(m, "refuted_by") if q in self.claims]
                         for c, m in self.claims.items()}
        self.into = {c: [r for r in self.routes if self.target[r] == c] for c in self.claims}
        self.unsound = {r for r, m in self.routes.items() if not (
            isinstance(m["requires"], list) and self.target[r] in self.claims
            and self.requires[r] == m["requires"]
            and len(set(m["requires"])) == len(m["requires"])
            and self.target[r] not in m["requires"]
            and m["title"].strip() and m["rg"] == 2 and "status" not in m)}
        self.est, self.ref, self.inv, self.prov, self.stable = self.solve()
        self.live = {c: [r for r in rs if r not in self.inv] for c, rs in self.into.items()}

    def solve(self, forced=frozenset()):
        prev_inv, prev_ref, seen = set(self.unsound), set(), []
        for _ in range(64):
            est, prov, changed = set(forced) - prev_ref, {}, True
            while changed:
                changed = False
                for rid, target in self.target.items():
                    if (rid in prev_inv or target not in self.claims
                            or target in est or target in prev_ref):
                        continue
                    if all(q in est for q in self.requires[rid]):
                        est.add(target)
                        prov[target] = rid
                        changed = True
            ref = {c for c, by in self.refuters.items() if any(q in est for q in by)}
            inv = {r for c in est & set(self.kills) for r in self.kills[c]}
            inv |= self.unsound | {
                    r for r in self.routes
                    if self.target[r] in ref or any(q in ref for q in self.requires[r])}
            if inv == prev_inv and ref == prev_ref:
                return est, ref, inv, prov, True
            if (inv, ref) in seen:
                return est, ref, inv, prov, False
            seen.append((prev_inv, prev_ref))
            prev_inv, prev_ref = inv, ref
        return est, prev_ref, prev_inv, prov, False

    def cost(self, assume=frozenset()):
        inf, done = float("inf"), self.est | set(assume)
        plans = {c: rs for c, rs in self.live.items() if rs and c not in done}
        cost = {c: 0 if c in done else inf if c in self.ref or c in plans else 1
                for c in self.claims}
        for _ in range(len(cost) + 1):
            for c, rs in plans.items():
                cost[c] = min([cost[c]] + [sum(cost[q] for q in self.requires[r]) for r in rs])
        return {c: None if v == inf else v for c, v in cost.items()}

    def parents(self, gid):
        seen, queue = {gid: None}, [gid]
        while queue:
            u = queue.pop(0)
            for v in (q for r in self.live[u] for q in self.requires[r]):
                if v not in seen:
                    seen[v] = u
                    queue.append(v)
        return seen

    def necessary(self, gid, holes):
        """By definition: without this one hole, but with every other."""
        cone = set(self.parents(gid))

        def reaches(given):
            known, before = set(given), None
            while before != len(known):
                before = len(known)
                known |= {c for c in cone for r in self.live[c]
                          if all(q in known for q in self.requires[r])}
            return gid in known
        base = self.est & cone
        return reaches(base | set(holes)), {
            h for h in holes if not reaches(base | set(holes) - {h})}

    def derivation(self, cid, depth=0, seen=None):
        seen = set() if seen is None else seen
        rid, pad = self.prov.get(cid), "  " * depth
        if cid in self.ref:          # proved and refuted: an unstable graph
            return [f"{pad}{cid} REFUTED"]
        reqs = self.requires[rid]
        out = [f"{pad}{cid} ✓ via {rid}" + ("" if reqs else "  (direct proof)")]
        if cid not in seen:
            seen.add(cid)
            for q in reqs:
                out += self.derivation(q, depth + 1, seen)
        return out


class RandomGraphs(unittest.TestCase):
    def graphs(self, count, kind=None):
        for self.seed in range(count):
            metas = random_metas(random.Random(self.seed), kind)
            yield metas, Naive(metas), build(metas)

    def _formatMessage(self, msg, standard):
        return super()._formatMessage(msg, f"{standard}\n(random graph {self.seed})")

    def test_solution_and_provenance(self):
        unstable = 0
        for metas, naive, graph in self.graphs(250):
            unstable += not naive.stable
            for given in [()] + [(c,) for c in naive.claims] + [tuple(naive.claims)[:4]]:
                want, got = naive.solve(frozenset(given)), graph._solve(forced=frozenset(given))
                self.assertEqual(got, want)
                self.assertEqual(list(got[3]), list(want[3]))      # firing order
                again = graph._suppose(given)
                self.assertEqual(again[:3] + again[4:], want[:3] + want[4:])
            self.assertEqual(
                (graph.established, graph.refuted, graph.invalidated),
                (naive.est, naive.ref, naive.inv))
            self.assertEqual(list(graph.provenance.items()), list(naive.prov.items()))
            self.assertEqual(set(graph.schema_invalid_routes), naive.unsound)
            self.assertEqual(naive.stable, not any(
                rule == "stratification" for _, rule, _ in graph.errors))
        self.assertGreater(unstable, 5)      # the case is actually exercised

    def test_views(self):
        for metas, naive, graph in self.graphs(150):
            for cid in naive.claims:
                parents = naive.parents(cid)
                self.assertEqual(cairn.goal_cone(graph, cid), set(parents))
                for other in naive.claims:
                    path = cairn.chain_to(graph, cid, other)
                    if other not in parents:
                        self.assertIsNone(path)
                        continue
                    want = [other]
                    while parents[want[-1]] is not None:
                        want.append(parents[want[-1]])
                    self.assertEqual(path, want)
                    self.assertEqual(cairn.chain_ends(graph, cid, other),
                                     want if len(want) <= 6 else want[:5] + ["…", cid])
                if graph.claims[cid].status == "ESTABLISHED":
                    self.assertEqual(cairn.derivation_lines(graph, cid), naive.derivation(cid))
                self.assertEqual(cairn.remaining_cost(graph, {cid}), naive.cost({cid}))
            self.assertEqual(list(cairn.remaining_cost(graph).items()),
                             list(naive.cost().items()))

    def test_necessity(self):
        seen = {True: 0, False: 0}
        for metas, naive, graph in self.graphs(250, "monotone"):
            for cid in naive.claims:
                cone = naive.parents(cid)
                holes = [h for h in cairn.undecomposed_open(graph) if h in cone and h != cid]
                if holes and graph.claims[cid].status == "OPEN":
                    connected, necessary = naive.necessary(cid, holes)
                    seen[connected] += 1
                    self.assertEqual(
                        cairn.monotone_frontier_necessity(graph, cid, holes),
                        (connected, necessary if connected else set(), True))
        self.assertGreater(min(seen.values()), 20)

    def test_restored_graph_equals_solved_graph(self):
        class Deferring(cairn.Node):
            """A node that fetches its lists from the graph when asked."""
            _graph = None

            def __init__(self, *args):
                super().__init__(*args)
                self.__dict__.pop("status_reasons", None)
                self.__dict__.pop("blocked_on", None)

            def __getattr__(self, name):
                if name not in ("status_reasons", "blocked_on"):
                    raise AttributeError(name)
                value = [] if self._graph is None else self._graph._node_list(self.id, name)
                setattr(self, name, value)
                return value

        eager, order = cairn.Node, random.Random(1)
        for metas, _, graph in self.graphs(150):
            state = json.loads(json.dumps(graph.export_state(), separators=(",", ":")))
            for node in (eager, Deferring):
                cairn.Node = node
                try:
                    back = build(metas, state, node)
                finally:
                    cairn.Node = eager
                # any field may be the first one somebody asks for
                for name in order.sample(FIELDS, len(FIELDS)):
                    want, got = getattr(graph, name), getattr(back, name)
                    self.assertIs(type(got), type(want), name)
                    self.assertEqual(got, want, name)
                    if isinstance(want, dict):
                        self.assertEqual(list(got), list(want), name)
                self.assertEqual(json.dumps(back.to_json()), json.dumps(graph.to_json()))
                self.assertEqual(back.errors, graph.errors)
                self.assertEqual(list(back.claims), list(graph.claims))
                self.assertEqual(list(back.routes), list(graph.routes))
                self.assertEqual(back.export_state(), graph.export_state())
                for cid in graph.claims:
                    self.assertEqual(back._suppose([cid]), graph._suppose([cid]))


class StateTests(unittest.TestCase):
    METAS = [claim("goal", goal=True, root=True), claim("lemma"), claim("wrong", refuted_by=["lemma"]),
             route("plan", "goal", ["lemma", "wrong"]), route("proof", "lemma", [])]

    def test_a_state_that_does_not_fit_is_refused_before_anything_changes(self):
        good = build(self.METAS).export_state()
        columns = good["columns"]
        bad = [7, [], "x", {}, {**good, "format": 0}, {**good, "columns": None},
               {**good, "sum": good["sum"] ^ 1},
               {**good, "columns": {k: v for k, v in columns.items() if k != "target"}}]
        bad += [{**good, "columns": {**columns, name: value}}
                for name in columns for value in (columns[name] + " ", None)]
        for state in bad:
            nodes = build(self.METAS).nodes
            for node in nodes.values():
                node.status = "untouched"
            errors = []
            with self.assertRaises(ValueError):
                cairn.Graph(nodes, errors, "/r", state=state)
            self.assertEqual({n.status for n in nodes.values()}, {"untouched"})
            self.assertEqual(errors, [])
        for metas in (self.METAS[1:], self.METAS[::-1]):
            with self.assertRaises(ValueError):
                build(metas, good)

    def test_missing_attributes_stay_missing(self):
        for graph in (build(self.METAS), build(self.METAS, build(self.METAS).export_state())):
            self.assertFalse(hasattr(graph, "cache_hit"))
            self.assertFalse(hasattr(graph, "_nonsense"))


class DeepGraphs(unittest.TestCase):
    """Deeper than Python recurses; quadratic work would show as minutes."""
    N = 5000

    def chain(self, *extra, proved):
        ids = [f"c{i:05d}" for i in range(self.N)]
        metas = [claim(ids[0], goal=True, root=True)] + [claim(i) for i in ids[1:]]
        metas += [route(f"r{i:05d}", a, [b]) for i, (a, b) in enumerate(zip(ids, ids[1:]))]
        if proved:
            metas.append(route("r99999", ids[-1], []))
        return ids, build(metas + list(extra))

    def test_proved_chain(self):
        ids, graph = self.chain(proved=True)
        self.assertEqual(graph.established, set(ids))
        lines = cairn.derivation_lines(graph, ids[0])
        self.assertEqual(len(lines), self.N)
        self.assertEqual(lines[999], "  " * 999 + "c00999 ✓ via r00999")
        self.assertEqual(lines[1000], "[depth 1000] c01000 ✓ via r01000")
        self.assertLess(sum(map(len, lines)), 2_000_000)
        cairn.render_tree(graph, ids[0], {}, max_depth=10 ** 9)

    def test_open_chain(self):
        ids, graph = self.chain(proved=False)
        self.assertEqual(graph.frontier, [ids[-1]])
        self.assertEqual(cairn.remaining_cost(graph)[ids[0]], 1)
        self.assertEqual(cairn.chain_to(graph, ids[0], ids[-1]), ids[::-1])
        self.assertEqual(cairn.chain_ends(graph, ids[0], ids[-1]),
                         ids[:-6:-1] + ["…", ids[0]])
        self.assertEqual(cairn.why_chain(graph, ids[-1])[0][0], ids[0])
        self.assertEqual(cairn.goal_depths(graph)[ids[-1]], self.N - 1)
        goals, _ = cairn.frontier_view(graph)
        self.assertEqual(goals[0]["necessary"], {ids[-1]})
        self.assertIn(ids[1], graph._suppose([ids[-1]])[0])

    def test_shared_premises_cost_more_than_a_float_can_hold(self):
        ids = [f"c{i:04d}" for i in range(1500)]
        metas = [claim(i) for i in ids]
        metas += [route(f"r{i:04d}", a, [b, c])
                  for i, (a, b, c) in enumerate(zip(ids, ids[1:], ids[2:]))]
        cost = cairn.remaining_cost(build(metas))
        self.assertEqual(cost[ids[-4]], 3)
        self.assertGreater(cost[ids[0]], 10 ** 308)

    def test_ring_longer_than_the_stack_is_one_line(self):
        ids, graph = self.chain(route("r99999", f"c{self.N - 1:05d}", ["c00000"]), proved=False)
        (_, rule, message), = graph.errors[1:]
        self.assertEqual(rule, "cycle")
        self.assertIn(f"-> ({self.N - 20} more) ->", message)
        self.assertTrue(message.endswith("-> c00000"))


class CycleTests(unittest.TestCase):
    def test_every_ring_follows_live_routes_and_equivalences_are_not_rings(self):
        found = 0
        for seed in range(300):
            graph = build(random_metas(random.Random(seed)))
            rings = [m.split(": ")[1].split(" -> ") for _, rule, m in graph.errors
                     if rule == "cycle"]
            self.assertEqual(len(set(map(frozenset, rings))), len(rings))
            for ring in rings:
                found += 1
                self.assertEqual(ring[0], ring[-1])
                for a, b in zip(ring, ring[1:]):
                    self.assertTrue(any(
                        b in graph.route_requires[r] and r not in graph.invalidated
                        for r in graph.routes_into[a]))
        self.assertGreater(found, 30)
        equal = build([claim("a1"), claim("b1"), route("r1", "a1", ["b1"]),
                       route("r2", "b1", ["a1"])])
        self.assertEqual(len(equal.errors), 1)

    def test_an_equivalence_stays_one_when_its_ends_are_proved(self):
        def rings(*more, side=()):
            graph = build([claim(c) for c in ("left", "right", "side")] + [
                route("forward", "left", ["right", *side]),
                route("reverse", "right", ["left"]), *more])
            return graph, [m for _, rule, m in graph.errors if rule == "cycle"]

        both = route("lp", "left", []), route("rp", "right", [])
        proved = route("sp", "side", [])
        self.assertEqual([], rings()[1])                    # neither end proved
        self.assertEqual([], rings(both[0])[1])             # one
        self.assertEqual([], rings(*both)[1])               # both
        graph, found = rings(*both, proved, side=["side"])
        self.assertEqual([], graph.routes["forward"].blocked_on)
        self.assertEqual([], found)
        # an unproved side condition is not an equivalence, proved ends or not
        for ends in ((), both):
            graph, found = rings(*ends, side=["side"])
            self.assertEqual("OPEN", graph.claims["side"].status)
            self.assertEqual(1, len(found), found)
            self.assertIn("left", found[0])
            self.assertIn("right", found[0])

    def test_equivalences_match_the_plain_rule(self):
        reported = excused = 0
        for seed in range(300):
            graph = build(random_metas(random.Random(seed)))
            live = [r for r in graph.routes if r not in graph.invalidated]

            def alone(a, b):
                return any(graph.route_target[r] == a and b in graph.route_requires[r]
                           and all(q == b or q in graph.established
                                   for q in graph.route_requires[r]) for r in live)
            for _, rule, message in graph.errors:
                ring = message.split(": ")[-1].split(" -> ")
                if rule == "cycle" and len(ring) == 3:
                    reported += 1
                    self.assertFalse(alone(*ring[:2]) and alone(*ring[1:]), message)
            excused += any(alone(a, b) and alone(b, a) for a in graph.claims
                           for b in graph.claims if a < b)
        self.assertGreater(min(reported, excused), 10)

    def test_rings_do_not_depend_on_the_hash_seed(self):
        code = ("import random, sys; sys.path.insert(0, 'tests'); import test_perf_solver as t\n"
                "for s in range(40): print(t.build(t.random_metas(random.Random(s))).errors)")
        outputs = {subprocess.run(
            [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True,
            env={**os.environ, "PYTHONHASHSEED": str(seed)}).stdout for seed in (1, 2, 3)}
        self.assertEqual(len(outputs), 1)


if __name__ == "__main__":
    unittest.main()
