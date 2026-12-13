import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


class TestDemo(unittest.TestCase):
    def test_files_exist(self):
        for parts in (("index.html",), ("web", "index.html"), ("web", "windmill.js")):
            self.assertTrue(os.path.exists(os.path.join(ROOT, *parts)), parts)

    def test_no_external_urls(self):
        for parts in (("index.html",), ("web", "index.html"), ("web", "windmill.js")):
            text = read(*parts)
            for needle in ("http://", "https://", "//cdn", 'src="//', "url(http"):
                self.assertNotIn(needle, text, f"{needle} in {parts}")

    def test_simulation_label_present(self):
        self.assertIn("in-browser simulation", read("web", "index.html").lower())
        self.assertIn("in-browser simulation", read("web", "windmill.js").lower())

    def test_root_redirect_present(self):
        text = read("index.html")
        self.assertIn("web/", text)
        self.assertTrue("refresh" in text or "location.replace" in text)

    def test_demo_features_present(self):
        html = read("web", "index.html").lower()
        js = read("web", "windmill.js").lower()
        for needle in ("steady", "variable", "calm", "stormy", "seasonal",
                       "windmill", "hybrid", "grid", "loading",
                       "prefers-reduced-motion"):
            self.assertIn(needle, html + js, needle)
        # Contract constants mirrored in miniature.
        for needle in ("cut_in = 3", "rated_wind = 11", "storm_wind = 16",
                       "store_cap = 240", "demand = 2.2"):
            self.assertIn(needle, js, needle)


if __name__ == "__main__":
    unittest.main()
