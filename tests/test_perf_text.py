#!/usr/bin/env python3
"""The text index must answer exactly like reading every document would."""
import contextlib
import fcntl
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
STOP = {"the", "and", "for", "with", "from", "into", "are", "its", "this",
        "that", "one", "two", "via", "under", "over"}


# --- the definitions, as plainly as they can be written -------------------

def words_of(text):
    return [w for w in re.findall(r"[a-z0-9]+", text.lower())
            if (len(w) > 2 or w == "no") and w not in STOP]


def tokens(text):
    return set(words_of(text))


def naive_similar(text, nodes, kinds=None, limit=5, threshold=0.5, exclude=(),
                  min_overlap=2):
    t, out = tokens(text), []
    for n in nodes.values():
        if (kinds and n.kind not in kinds) or n.id in exclude:
            continue
        u = tokens(n.title + " " + n.id.replace("-", " "))
        if not t or not u:
            continue
        inter = len(t & u)
        score = inter / min(len(t), len(u))
        if inter >= min_overlap and score >= threshold:
            out.append((round(score, 2), n))
    return sorted(out, key=lambda x: (-x[0], x[1].id))[:limit]


def naive_search(root, graph, query, limit, notes):
    hay = []
    for n in graph.nodes.values():
        head = tokens(n.title + " " + n.id.replace("-", " "))
        hay.append((n.id, n.kind, n.status, n.title, head, head | tokens(n.body)))
    for path in sorted((root / "notes").rglob("*")) if notes else ():
        if path.suffix in (".md", ".txt"):
            head = tokens(path.name.replace("-", " ").replace("_", " "))
            text = path.read_bytes().decode("utf-8", "ignore")
            hay.append((str(path.relative_to(root)), "note", "-", path.name,
                        head, head | tokens(text)))
    q, scored = tokens(query), []
    for key, kind, status, title, head, full in hay:
        inhead, infull = len(q & head), len(q & full)
        if not infull or (len(q) > 1 and not inhead and infull < 2):
            continue
        scored.append(((inhead + infull) / (2 * len(q)), key, kind, status, title))
    return sorted(scored, key=lambda x: (-x[0], x[1]))[:limit]


def naive_vectors(claims):
    docs = {}
    for cid, c in claims.items():
        ws = words_of(c.title + " " + c.body)
        docs[cid] = set(ws) | {a + "_" + b for a, b in zip(ws, ws[1:])}
    df = {}
    for features in docs.values():
        for f in features:
            df[f] = df.get(f, 0) + 1
    n = max(1, len(claims))
    return {cid: {f: math.log(1 + n / df[f]) for f in features
                  if df[f] <= max(3.0, 0.35 * n)} for cid, features in docs.items()}


def naive_cosine(u, v):
    num = math.fsum(w * v[f] for f, w in u.items() if f in v)
    du = math.sqrt(math.fsum(w * w for w in u.values()))
    dv = math.sqrt(math.fsum(w * w for w in v.values()))
    return num / (du * dv) if du and dv else 0.0


def naive_nearest(graph, new_ids, limit, floor):
    vecs = naive_vectors(graph.claims)
    return {cid: [(s, o) for s, o in sorted(
        ((naive_cosine(vecs[cid], vecs[oid]), oid)
         for oid in graph.established if oid != cid), reverse=True)[:limit]
        if s >= floor] for cid in new_ids}


def naive_duplicates(cairn, graph, only_ids=None):
    out, vecs = [], naive_vectors(graph.claims)
    for cid, c in graph.claims.items():
        if only_ids is not None and cid not in only_ids:
            continue
        for oid, cand in sorted(graph.claims.items()):
            t, u = tokens(c.title), tokens(cand.title)
            if (oid == cid or len(t & u) < 2
                    or oid in (c.meta.get("distinct_from") or {})
                    or cid in (cand.meta.get("distinct_from") or {})
                    or (oid < cid and (only_ids is None or oid in only_ids))
                    or len(t & u) / len(t | u) < 0.6
                    or cairn._parameter_signature(c.title)
                    != cairn._parameter_signature(cand.title)
                    or cairn._negation_signature(c.title + " " + c.id)
                    != cairn._negation_signature(cand.title + " " + cand.id)):
                continue
            score = naive_cosine(vecs[cid], vecs[oid])
            if score >= 0.25:
                out.append((cid, oid, round(score, 2)))
    return out


def naive_mentions(root, nid, limit=5):
    return sorted(str(p.relative_to(root)) for p in (root / "notes").rglob("*")
                  if p.suffix in (".md", ".txt")
                  and nid in p.read_bytes().decode("utf-8", "ignore"))[:limit]


# --------------------------------------------------------------------------

VOCABULARY = ("group trace field finite soft sofic rank map bound no not never of "
              "a the two one 3 17 256 lattice Kähler Σum xİy Kazhdan "
              "Trace GROUP fin finitely the-field").split() + [
                  f"word{i}" for i in range(25)]


def load_cairn(root):
    """The module as it is when run against `root`."""
    with mock.patch.dict(os.environ, {"CAIRN_ROOT": str(root),
                                      "CAIRN_STATE": str(root / ".state")}):
        spec = importlib.util.spec_from_file_location("cairn_text", ROOT / "cairn.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    module.TEXT_SCAN = 4              # index even these tiny corpora
    module._TEXT_SETTLED = 1 << 62    # and files written a moment ago
    return module


class Corpus(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        (self.root / "research").mkdir()
        (self.root / "notes" / "deep").mkdir(parents=True)
        self.random = random.Random(self.id())
        self.clock = 1_700_000_000_000_000_000
        self.cairn = load_cairn(self.root)
        self.cache = self.root / ".cairn" / "cache"

    def words(self, low, high):
        return " ".join(self.random.choice(VOCABULARY)
                        for _ in range(self.random.randint(low, high)))

    def put(self, path, text):
        path.write_text(text, encoding="utf-8")
        self.clock += 1_000_003
        os.utime(path, ns=(self.clock, self.clock))

    def node(self, nid, kind="claim", title=None, body=None, extra=""):
        self.put(self.root / "research" / f"{nid}.md",
                 f"---\nrg: 2\nid: {nid}\nkind: {kind}\n"
                 f"title: {title or 'T ' + self.words(1, 7)}\n{extra}---\n\n"
                 + (self.words(0, 40) if body is None else body) + "\n")

    def note(self, name):
        ids = [p.stem for p in (self.root / "research").glob("*.md")] or ["none"]
        self.put(self.root / "notes" / name, " ".join(
            [self.words(0, 30), self.random.choice(["", "x", "sub-"])
             + self.random.choice(ids) + self.random.choice(["", "s", "-bis", "."])]))

    def fresh_id(self, kind):
        return "-".join([kind[0] + str(self.random.randrange(10 ** 6))]
                        + self.random.sample(["group", "of", "trace", "no", "the",
                                              "rank", "a", "sofic"],
                                             self.random.randint(0, 4)))

    def populate(self, claims=28, routes=10, notes=12):
        for _ in range(claims):
            self.node(self.fresh_id("claim"))
        ids = [p.stem for p in (self.root / "research").glob("c*.md")]
        for _ in range(routes):
            self.node(self.fresh_id("route"), "route",
                      extra=f"target: {self.random.choice(ids)}\nrequires: []\n")
        title, body = "T sofic group trace field bound", self.words(20, 30)
        for nid in ("twin-a", "twin-b", "twin-c"):
            self.node(nid, title=title, body=body)
            self.node("r-" + nid, "route", extra=f"target: {nid}\nrequires: []\n")
        for i in range(notes):
            self.note(self.random.choice(["", "deep/"]) + f"n{i}_group-map.md")
        (self.root / "notes" / "raw.txt").write_bytes(b"twin\xff-a and sofic\xfe group")
        self.note("skipped.pdf")

    def disturb(self):
        """One edit, deletion, rename or addition, to a node or a note."""
        nodes = sorted((self.root / "research").glob("c*.md"))
        notes = sorted(p for p in (self.root / "notes").rglob("n*.md"))
        action = self.random.randrange(7)
        if action == 0:
            self.node(self.random.choice(nodes).stem)
        elif action == 1:
            self.random.choice(nodes).unlink()
        elif action == 2:
            old, new = self.random.choice(nodes), self.fresh_id("claim")
            text = old.read_text(encoding="utf-8")
            old.unlink()
            self.put(self.root / "research" / f"{new}.md",
                     text.replace(f"id: {old.stem}\n", f"id: {new}\n"))
        elif action == 3:
            self.node(self.fresh_id("claim"))
        elif action == 4:
            self.random.choice(notes).unlink()
        elif action == 5:
            self.random.choice(notes).rename(
                self.root / "notes" / f"n{self.random.randrange(10**6)}-moved.md")
        else:
            self.note(f"n{self.random.randrange(20)}_group-map.md")

    def graph(self):
        return self.cairn.compile_graph(use_cache=False)[0]

    def compare(self, graph=None):
        cairn, graph = self.cairn, graph or self.graph()
        queries = [self.words(1, 5) for _ in range(3)] + ["", "the of", "no", "fin"]
        some = self.random.choice(sorted(graph.claims))
        for notes in (False, True):
            everything = {q: naive_search(self.root, graph, q, None, notes)
                          for q in queries}
            for limit in (10, 3, 0, 1000, -2):
                self.assertEqual(
                    cairn._despite_damage(
                        lambda: cairn._search(graph, queries, limit, notes)),
                    [(q, everything[q][:limit]) for q in queries], (notes, limit))
        prepared = cairn.TitleIndex(graph.nodes)
        for query in queries + [graph.claims[some].title]:
            for nodes in (graph.nodes, graph.claims):
                for options in (
                        {}, {"kinds": ("claim",), "threshold": 0.34, "exclude": {some}},
                        {"threshold": 0.2, "min_overlap": 1, "limit": 4},
                        {"threshold": 0.0, "min_overlap": 0, "limit": 50},
                        {"threshold": 0.25, "min_overlap": 1, "limit": -1}):
                    expected = naive_similar(query, nodes, **options)
                    self.assertEqual(cairn.similar_nodes(query, nodes, **options),
                                     expected, (query, options))
                    if nodes is graph.nodes:
                        self.assertEqual(
                            cairn.similar_nodes(query, prepared, **options), expected)
        only = set(self.random.sample(sorted(graph.claims), 5)) | {"twin-b", "gone"}
        for ids in (None, only, set()):
            self.assertEqual(cairn.duplicate_findings(graph, only_ids=ids),
                             naive_duplicates(cairn, graph, ids))
        new = sorted(graph.claims)[::9] + ["twin-a"] * ("twin-a" in graph.claims)
        for limit, floor in ((3, 0.12), (2, 0.3)):
            self.assertEqual(cairn.nearest_established(graph, new, limit, floor),
                             naive_nearest(graph, new, limit, floor))
        for nid in [some, "twin-a", "sofic", "no", "a-group-b", "n-o", "of-the-rank"]:
            self.assertEqual(cairn.notes_mentioning(nid),
                             naive_mentions(self.root, nid), nid)


class IndexTests(Corpus):
    def test_follows_edits_deletions_and_renames(self):
        self.populate()
        self.compare()
        for _ in range(6):  # too many to read directly, too few to start over
            self.node(self.fresh_id("claim"))
        for _ in range(6):
            self.compare()
            for _ in range(self.random.choice([0, 1, 1, 3, 12])):
                self.disturb()
        names = {p.name for p in self.cache.glob("text-*.sqlite3")}
        self.assertLessEqual({"text-nodes.sqlite3", "text-titles.sqlite3",
                              "text-notes.sqlite3", "text-claims.sqlite3"}, names)
        self.assertTrue(any("-recent" in name for name in names), names)
        self.assertFalse(list(self.cache.glob("text-*.tmp")))

    def test_an_edit_rereads_one_document(self):
        self.populate()
        self.compare()
        nid = sorted(p.stem for p in (self.root / "research").glob("c*.md"))[3]
        self.node(nid, body="unheardof")
        cairn, graph = self.cairn, self.graph()
        read = []
        with mock.patch.object(cairn, "_contained",
                               lambda text, words: read.append(text) or set()):
            corpora, rows = cairn._haystack(graph, True, {"unheardof"})
        self.assertEqual([row[0] for row in rows], [nid])
        self.assertEqual(len(read), 1)

    def test_same_ids_with_other_titles(self):
        """Titles are matched as they are now, whatever file they came from."""
        self.populate()
        self.compare()
        graph = self.graph()
        for n in list(graph.nodes.values())[::3]:
            n.title = "T " + self.words(2, 5)
        for query in ("group trace", "word3 word4 bound"):
            self.assertEqual(
                self.cairn.similar_nodes(query, graph.nodes, threshold=0.2, min_overlap=1),
                naive_similar(query, graph.nodes, threshold=0.2, min_overlap=1))

    def test_similar_titles_loses_no_pair(self):
        """Many short titles over few words, where every filter is tight."""
        cairn, rnd = self.cairn, self.random

        class Claim:
            def __init__(self, title):
                self.title = title
        for gate in (0.6, 0.5, 0.75, 1.0):
            claims = {f"c{i:03}": Claim(" ".join(
                f"w{min(rnd.randrange(12), rnd.randrange(12)):02}"
                for _ in range(rnd.randint(0, 11)))) for i in range(140)}
            some = set(rnd.sample(sorted(claims), 9)) | {"absent"}
            for only in (None, some):
                expected = []
                for cid in claims:
                    for oid in claims:
                        t, u = tokens(claims[cid].title), tokens(claims[oid].title)
                        if (cid != oid and (only is None or cid in only)
                                and not (oid < cid and (only is None or oid in only))
                                and len(t & u) >= 2 and len(t & u) / len(t | u) >= gate):
                            expected.append((cid, oid))
                with mock.patch.object(cairn, "DUP_LEXICAL", gate):
                    self.assertEqual(list(cairn._similar_titles(claims, only)), expected)

    def test_fresh_files_are_answered_but_not_stored(self):
        self.populate()
        self.cairn._TEXT_SETTLED = 0
        self.compare()
        self.assertEqual({p.name for p in self.cache.glob("text-*.sqlite3")},
                         {"text-titles.sqlite3"})  # keyed on the text itself


class UnusableIndexTests(Corpus):
    def setUp(self):
        super().setUp()
        self.populate()
        self.compare()
        self.files = sorted(self.cache.glob("text-*.sqlite3"))
        self.assertGreaterEqual(len(self.files), 4)

    def test_missing_foreign_or_broken_files(self):
        def garbage(path):
            path.write_bytes(b"not a database" * 400)

        def truncated(path):
            path.write_bytes(path.read_bytes()[:path.stat().st_size // 2])

        def empty(path):
            path.write_bytes(b"")

        def scribbled(path):  # opens well, fails on some of the words
            data = bytearray(path.read_bytes())
            db = sqlite3.connect(path)
            size = db.execute("PRAGMA page_size").fetchone()[0]
            page = db.execute("SELECT rootpage FROM sqlite_master "
                              "WHERE name = 'words'").fetchone()[0]
            db.close()
            data[(page - 1) * size:page * size] = b"\x99" * size
            path.write_bytes(data)

        def other_version(path):
            db = sqlite3.connect(path)
            db.execute("UPDATE meta SET value = 'x' WHERE key = 'version'")
            db.commit()
            db.close()

        for damage in (garbage, truncated, empty, scribbled, other_version, os.unlink):
            with self.subTest(damage.__name__):
                for path in self.files:
                    damage(path)
                self.compare()
                for path in self.files:  # and each was replaced by a good one
                    self.assertIsNotNone(self.cairn._Segment.open(path.stem[5:]))

    def test_read_only_cache(self):
        for path in self.files:
            path.unlink()
        with mock.patch.object(self.cairn, "_text_lock", lambda *_: None):
            self.compare()
        self.assertFalse(list(self.cache.glob("text-*.sqlite3")))
        shutil.rmtree(self.cache)
        self.cache.parent.joinpath("cache").write_text("in the way")
        self.compare()

    def test_no_second_builder(self):
        for path in self.files:
            path.unlink()
        with open(self.cache / "text-nodes.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with mock.patch.object(self.cairn, "_index_words",
                                   side_effect=AssertionError("built twice")):
                hay = self.cairn._haystack(self.graph(), False, {"group"})
        self.assertEqual(self.cairn._lexical_hits("group", hay, 10),
                         naive_search(self.root, self.graph(), "group", 10, False))

    def test_leftovers_of_a_killed_builder_are_removed(self):
        stray = self.cache / "text-nodes-abc.tmp"
        stray.write_text("half")
        (self.cache / "text-nodes.sqlite3").unlink()
        self.compare()
        self.assertFalse(stray.exists())


class WordTests(unittest.TestCase):
    def test_words_match_the_regular_expression(self):
        cairn = load_cairn(ROOT)
        everything = "\0".join(map(chr, range(sys.maxunicode + 1)))
        self.assertEqual(cairn._words(everything),
                         re.findall(r"[a-z0-9]+", everything.lower()))
        rnd = random.Random(5)
        alphabet = "abzAZ019 -_\nİKΣé\U0001d54f\ud800"
        for _ in range(2000):
            text = "".join(rnd.choice(alphabet) for _ in range(rnd.randrange(40)))
            self.assertEqual(cairn._words(text), re.findall(r"[a-z0-9]+", text.lower()))
            self.assertEqual(cairn._tokens(text), tokens(text))
            asked = {w for w in ("abz", "zab", "019", "no", "kaz", "azi", "9ab")}
            self.assertEqual(cairn._contained(text, asked), asked & tokens(text))

    def test_bitmaps(self):
        cairn, rnd = load_cairn(ROOT), random.Random(6)
        for size in (1, 7, 8, 200):
            maps = [rnd.getrandbits(size) for _ in range(rnd.randrange(12))]
            counts = [sum(m >> i & 1 for m in maps) for i in range(size)]
            planes = cairn._counters(maps)
            for k in range(14):
                hit = cairn._counted(planes, k, (1 << size) - 1)
                self.assertEqual(cairn._ones(hit),
                                 [i for i, c in enumerate(counts) if c == k])
                self.assertEqual(cairn._ones(hit, 3), cairn._ones(hit)[:3])
                self.assertEqual(cairn._flags(hit, size),
                                 "".join("01"[c == k] for c in counts))


class CommandTests(Corpus):
    def test_search_output_does_not_depend_on_the_index(self):
        self.populate()
        outputs = []
        for scan in (10 ** 9, 4, 4):  # directly, building, from the index
            self.cairn.TEXT_SCAN = scan
            for argv in (["search", "--notes", "group trace", "word1", "zzz"],
                         ["search", "--json", "sofic group"],
                         ["relevant", "twin-a", "trace field"], ["context", "twin-a"]):
                out, err = io.StringIO(), io.StringIO()
                with mock.patch.object(sys, "argv", ["cairn", *argv]), \
                        contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(err), \
                        self.assertRaises(SystemExit) as done:
                    self.cairn.main()
                self.assertIn(done.exception.code, (0, None))
                outputs.append(out.getvalue())
        self.assertEqual(outputs[:4], outputs[4:8])
        self.assertEqual(outputs[:4], outputs[8:])
        self.assertEqual(json.loads(outputs[1])["queries"], ["sofic group"])


if __name__ == "__main__":
    unittest.main()
