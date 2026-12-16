#!/usr/bin/env python3
"""The site builder's shortcuts against the plain way of doing the same thing:
an incremental build must equal a build from nothing, in any process layout."""
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = ROOT / "cairn.py"


def load(root, program=PROGRAM):
    """This program as a module whose project is `root`."""
    module = types.ModuleType("cairn_under_test")
    module.__file__ = str(program)
    env = {"CAIRN_ROOT": str(root), "CAIRN_STATE": str(root / "state")}
    with mock.patch.dict(os.environ, env):
        exec(compile(Path(program).read_text(encoding="utf-8"), str(program),
                     "exec"), module.__dict__)
    return module


def tree(site):
    return {str(p.relative_to(site)): p.read_bytes()
            for p in Path(site).rglob("*") if p.is_file()}


class Project:
    def __init__(self, test):
        temp = tempfile.TemporaryDirectory()
        test.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / "research").mkdir()
        (self.root / "notes").mkdir()

    def node(self, nid, body="", kind="claim", **meta):
        head = "".join(f"{k}: {v}\n" for k, v in meta.items())
        (self.root / "research" / f"{nid}.md").write_text(
            f"---\nrg: 2\nid: {nid}\nkind: {kind}\ntitle: about {nid}\n{head}---\n"
            f"\n{body}\n", encoding="utf-8")

    def build(self, cairn, locks=()):
        graph, _ = cairn.compile_graph(use_cache=False)
        cairn.generate_site(graph, dict(locks))
        return tree(cairn.SITE_DIR)

    def build_from_nothing(self, cairn):
        with tempfile.TemporaryDirectory(dir=self.root) as fresh, \
                mock.patch.object(cairn, "SITE_DIR", os.path.join(fresh, "site")), \
                mock.patch.object(cairn, "CACHE_DIR", os.path.join(fresh, "cache")):
            return self.build(cairn)


class RenderingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.cairn = load(Path(cls.temp.name))

    def test_token_translator_equals_the_character_parser(self):
        cairn, rng = self.cairn, random.Random(1)
        alphabet = (list("abxyABn0129 _^({})[]+-*/=<>|~!:.,'\"\\@`$%é\u00a0\u0304²₁")
                    + ["alpha", "tensor", "in", "the", "foo-bar", "x-in-y", "->",
                       "|-->", "<=>", "^{-1}", "_(a_1)", "^{", "⊗", "𝔽", "\n"])
        for _ in range(4000):
            src = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 10)))
            self.assertEqual(cairn._tex_atoms(src), cairn._parse_tex_atoms(src), src)

    def test_a_digit_that_is_no_number_is_left_verbatim(self):
        # str.isdigit() accepts it and the number pattern does not
        self.assertIsNone(self.cairn.house_to_tex("\U0001d7d9 <= x"))
        self.assertIn("<code>", self.cairn.md_to_html("`\U0001d7d9 <= x`"))

    def test_autolink_equals_linking_word_by_word(self):
        cairn, rng = self.cairn, random.Random(2)
        ids = {"foo", "foo-bar", "ab", "n-1", "le2", "a" * 64}
        bits = ["foo", "foo-bar", "foo-", " ", ".", "ab", "`n - 1 <= 2`", "\n\n",
                "`foo-bar`", "[foo](ab.md)", "**ab**", "a" * 70, "\n```\nn - 1 = x\n```\n",
                "https://foo.ab/foo", "\n- ", "\n# ", "&", "<foo>"]
        for _ in range(500):
            page = cairn.md_to_html("".join(rng.choice(bits) for _ in range(12)), ids)
            out, in_a, in_math = [], 0, False
            for part in re.split(r"(<[^>]+>)", page):
                if part.startswith("<"):
                    in_a += part.startswith("<a") - part.startswith("</a")
                    in_math = ('class="mathblock"' in part
                               or in_math and not part.startswith("</div"))
                elif not in_a and not in_math:
                    part = re.sub(r"[a-z0-9][a-z0-9-]{1,63}", lambda m: (
                        f'<a href="{m[0]}.html">{m[0]}</a>' if m[0] in ids else m[0]), part)
                out.append(part)
            self.assertEqual(cairn.autolink(page, ids), "".join(out))


class IncrementalBuildTests(unittest.TestCase):
    def setUp(self):
        self.project = p = Project(self)
        p.node("goal-one", "see foo-later and `n - 1 <= 2`, notes/late.md:3 "
               "and notes/a.md\n\n```\nn - 1 = x\n```", goal="true")
        p.node("lemma-two", "uses goal-one & notes/late.md", refuted_by="[lemma-three]")
        p.node("lemma-three", "`lemma-two`", distinct_from="{lemma-two: because}")
        p.node("route-one", "argument by lemma-two", "route", target="goal-one",
               requires="[lemma-two, lemma-three]")
        p.node("route-two", "", "route", target="lemma-two", requires="[]")
        (p.root / "notes/a.md").write_text("# A\nmentions goal-one, notes/b.py:2\n")
        (p.root / "notes/b.py").write_text("x = 1\n# notes/a.md\n")
        self.cairn = load(p.root)

    def check(self, label):
        built = self.project.build(self.cairn)
        fresh = self.project.build_from_nothing(self.cairn)
        # pages of deleted nodes stay behind, as they always have
        self.assertEqual({k: built.get(k) for k in fresh}, fresh, label)
        return built

    def test_every_kind_of_edit(self):
        p, cairn = self.project, self.cairn
        research, site = p.root / "research", Path(cairn.SITE_DIR)
        self.check("first build")
        steps = [
            ("nothing", lambda: None),
            ("a node that text already named", lambda: p.node("foo-later", "new")),
            ("a node that only typeset text names", lambda: p.node("n-1", "new")),
            ("a node named like markup", lambda: p.node("code", "new")),
            ("a file that text already named",
             lambda: (p.root / "notes/late.md").write_text("late, about n-1")),
            ("two files with one page name",
             lambda: ((p.root / "notes-a.md").write_text("other"),
                      p.node("lemma-four", "notes/a.md and notes-a.md"))),
            ("a mention withdrawn", lambda: p.node("lemma-four", "nothing")),
            ("a file changed", lambda: (p.root / "notes/b.py").write_text("y = 2\n")),
            ("a file gone", lambda: (p.root / "notes/late.md").unlink()),
            ("a node gone", lambda: (research / "foo-later.md").unlink()),
            ("a status changed", lambda: p.node("route-three", "", "route",
                                                target="lemma-three", requires="[]")),
            ("nodes named like the site's own pages",
             lambda: (p.node("index", "i"), p.node("nodes", "n"))),
            ("many nodes at once",
             lambda: [p.node(f"extra-{i}", f"extra-{i + 1}") for i in range(50)]),
            ("a page damaged", lambda: (site / "goal-one.html").write_text("x")),
            ("a page deleted", lambda: (site / "lemma-two.html").unlink()),
            ("the record damaged", lambda: Path(cairn._site_state_path()).write_text("x")),
            ("the record's data damaged", lambda: self.flip_byte(cairn._site_state_path())),
        ]
        for label, edit in steps:
            edit()
            self.check(label)

    def flip_byte(self, path):
        data = bytearray(Path(path).read_bytes())
        data[len(data) // 2] ^= 1
        Path(path).write_bytes(data)

    def test_random_edits(self):
        p, rng = self.project, random.Random(3)
        names = [f"node-{i}" for i in range(12)] + ["x-y", "le3", "text"]
        live = set()
        for step in range(12):
            for nid in rng.sample(names, 2):
                if nid in live and rng.random() < .3:
                    (p.root / "research" / f"{nid}.md").unlink()
                    live.discard(nid)
                else:
                    p.node(nid, " ".join(rng.choices(
                        names + ["`x - y`", "`z <= 3`", "notes/a.md", "notes/q.md",
                                 "\n\n", "`node-1`"], k=15)))
                    live.add(nid)
            q = p.root / "notes/q.md"
            q.unlink() if q.exists() and rng.random() < .5 else q.write_text(str(step))
            self.check(step)

    def test_unchanged_pages_are_neither_rendered_nor_written(self):
        cairn = self.cairn
        before = self.check("first")
        stamps = {k: os.stat(os.path.join(cairn.SITE_DIR, k)).st_mtime_ns for k in before}
        with mock.patch.object(cairn, "md_to_html", side_effect=AssertionError):
            self.project.build(cairn)
        self.project.node("route-two", "edited", "route", target="lemma-two",
                          requires="[]")
        rendered = []
        original = cairn.md_to_html
        with mock.patch.object(cairn, "md_to_html", side_effect=lambda *a: (
                rendered.append(a[0].strip()), original(*a))[1]):
            self.project.build(cairn)
        self.assertEqual(rendered, ["edited"])
        after = {k: os.stat(os.path.join(cairn.SITE_DIR, k)).st_mtime_ns for k in before}
        self.assertEqual(stamps["goal-one.html"], after["goal-one.html"])
        self.assertNotEqual(stamps["route-two.html"], after["route-two.html"])


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.project = p = Project(self)
        for i in range(40):
            p.node(f"node-{i}", f"about node-{i * 7 % 40}, `x_{i} <= {i}` and "
                   f"notes/n{i % 5}.md")
        for i in range(5):
            (p.root / f"notes/n{i}.md").write_text(f"note on node-{i}")
        # vendored under another name, with no suffix
        self.program = p.root / "tool"
        shutil.copyfile(PROGRAM, self.program)
        self.cairn = load(p.root, self.program)
        with mock.patch.dict(os.environ, CAIRN_JOBS="1"):
            self.serial = p.build_from_nothing(self.cairn)

    def test_workers_produce_the_serial_site(self):
        jobs = []
        send = self.cairn._SiteRenderer._send
        def counted(renderer, worker, line):
            jobs.append(worker.pid)
            return send(renderer, worker, line)
        with mock.patch.dict(os.environ, CAIRN_JOBS="3"), \
                mock.patch.object(self.cairn._SiteRenderer, "_send", counted):
            self.assertEqual(self.project.build(self.cairn), self.serial)
        self.assertEqual(len(set(jobs)), 3)
        self.assertGreater(len(jobs), 3)

    def test_broken_workers_cost_only_time(self):
        for boot in ("raise SystemExit", "import sys\nsys.stdin.readline()\n"
                     "sys.stdin.readline()\nprint('[]')", "print('{', flush=True)"):
            with mock.patch.dict(os.environ, CAIRN_JOBS="3"), \
                    mock.patch.object(self.cairn, "_WORKER_BOOT", boot):
                self.assertEqual(self.project.build_from_nothing(self.cairn),
                                 self.serial, boot)
        with mock.patch.dict(os.environ, CAIRN_JOBS="3"), \
                mock.patch.object(sys, "executable", "/no/such/python"):
            self.assertEqual(self.project.build_from_nothing(self.cairn), self.serial)

    def test_simultaneous_builds_leave_one_whole_site(self):
        env = dict(os.environ, CAIRN_ROOT=str(self.project.root), CAIRN_JOBS="1",
                   CAIRN_STATE=str(self.project.root / "state"))
        builds = [subprocess.Popen([sys.executable, "-S", str(self.program), "site"],
                                   env=env, stdout=subprocess.DEVNULL) for _ in range(3)]
        self.assertEqual([b.wait() for b in builds], [0, 0, 0])
        self.assertEqual(tree(self.cairn.SITE_DIR), self.serial)
        self.assertEqual(self.project.build(self.cairn), self.serial)


class PageTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_page_script(self):
        r = subprocess.run(["node", str(ROOT / "tests" / "test_perf_site.js"),
                            str(PROGRAM)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_generator_and_page_name_shards_alike(self):
        cairn = load(Path(tempfile.gettempdir()))
        self.assertEqual(cairn._shard_of("123456789", 2 ** 32), 0xCBF43926)
        for count, shards in ((0, 1), (32, 1), (33, 2), (35_000, 2048)):
            self.assertEqual(cairn.data_shards(count), (shards, max(1, shards // 16)))


if __name__ == "__main__":
    unittest.main()
