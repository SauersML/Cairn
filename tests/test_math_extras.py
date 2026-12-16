"""The optional math files a project keeps beside its copy of cairn.py."""
import importlib.util
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

CAIRN = Path(__file__).resolve().parents[1] / "cairn.py"
EXTRAS = {"math_explainer.css": ".explainer { color: red }",
          "math_macros.js": "window.CAIRN_MATH_MACROS = {'\\\\Rad': 'Rad'};",
          "math_explainer.js": "window.explained = 'π';"}


class MathExtrasTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))
        self.tools = self.root / "tools"
        (self.root / "research").mkdir()
        self.tools.mkdir()
        shutil.copy(CAIRN, self.tools)
        for nid in ("one", "two"):
            (self.root / "research" / f"{nid}.md").write_text(
                f"---\nrg: 2\nid: {nid}\nkind: claim\ntitle: {nid}\nroot: true\n---\n$x$\n")

    def build(self, site="site"):
        """The site a new process would make: {file: text}."""
        env = {"CAIRN_ROOT": str(self.root), "CAIRN_STATE": str(self.root / "state")}
        with mock.patch.dict(os.environ, env):
            spec = importlib.util.spec_from_file_location("cairn_math", self.tools / "cairn.py")
            cairn = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cairn)
        with mock.patch.multiple(cairn, SITE_DIR=str(self.root / site),
                                 CACHE_DIR=str(self.root / f"{site}-cache")):
            cairn.generate_site(cairn.compile_graph()[0], {})
        return {p.name: p.read_text(encoding="utf-8")
                for p in (self.root / site).iterdir() if p.is_file()}

    def test_without_them_nothing_refers_to_them(self):
        site = self.build()
        self.assertEqual({"index.html", "nodes.html", "one.html", "two.html"}, set(site))
        for text in site.values():
            for name in EXTRAS:
                self.assertNotIn(name, text)

    def test_every_page_shares_one_copy_in_the_right_order(self):
        for name, text in EXTRAS.items():
            (self.tools / name).write_text(text, encoding="utf-8")
        site = self.build()
        for name, text in EXTRAS.items():
            self.assertEqual(text, site.pop(name))
        self.assertEqual({"index.html", "nodes.html", "one.html", "two.html"}, set(site))
        for name, text in site.items():
            at = [text.index(mark) for mark in (
                '<link rel="stylesheet" href="math_explainer.css">',
                "katex.min.js", '<script src="math_macros.js"></script>',
                "window.cairnTypeset=", '<script src="math_explainer.js"></script>',
                "<body>" if name != "index.html" else "<header>")]
            self.assertEqual(sorted(at), at, name)
            self.assertNotIn("window.explained", text)

    def test_pages_follow_files_that_come_change_and_go(self):
        path = self.tools / "math_macros.js"
        for text in (None, "one", "two", None):
            if text is not None:
                path.write_text(text)
            elif path.exists():
                os.unlink(path)
            site = self.build()
            fresh = self.build(f"fresh-{text}")
            for name in ("index.html", "nodes.html", "one.html", "two.html"):
                self.assertEqual(text is not None, "math_macros.js" in site[name])
                self.assertEqual(fresh[name], site[name])
            if text is not None:
                self.assertEqual(text, site["math_macros.js"])


if __name__ == "__main__":
    unittest.main()
