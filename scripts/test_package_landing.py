"""Release integration checks for the public site and preserved Flutter entry."""

import hashlib
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from package_landing import assemble


class References(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []

    def handle_starttag(self, tag, attrs):
        self.paths.extend(value for name, value in attrs if name in {"href", "src"} and value)


class LandingReleaseTest(unittest.TestCase):
    def test_assembly_preserves_app_assets_and_is_repeatable(self):
        with tempfile.TemporaryDirectory() as temporary:
            web = Path(temporary)
            original = '<base href="/"><script src="flutter_bootstrap.js"></script>'
            (web / "index.html").write_text(original)
            (web / "flutter_bootstrap.js").write_text('{"mainJsPath":"main.dart.js"}')
            (web / "main.dart.js").write_bytes(b"compiled-app")
            (web / "assets").mkdir()
            (web / "assets/app.bin").write_bytes(b"app-assets")
            assemble(web)
            first = (web / "index.html").read_bytes()
            assemble(web)
            self.assertEqual(first, (web / "index.html").read_bytes())
            revision = hashlib.sha256(b"compiled-app").hexdigest()[:16]
            self.assertEqual(
                original.replace("flutter_bootstrap.js", f"flutter_bootstrap.js?v={revision}"),
                (web / "app.html").read_text(),
            )
            self.assertIn(f"main.dart.js?v={revision}", (web / "flutter_bootstrap.js").read_text())
            self.assertEqual(b"app-assets", (web / "assets/app.bin").read_bytes())
            html = first.decode()
            self.assertNotIn("本地概念预览", html)
            self.assertIn('href="/app"', html)
            self.assertEqual(2, html.count('href="/app?auth=register"'))
            self.assertIn('href="/downloads/jiawoheng.apk"', html)
            self.assertIn('href="/downloads/jiawoheng-bridge-windows.exe"', html)
            for slug in ("undergraduate", "research", "faculty"):
                article = web / "stories" / f"{slug}.html"
                self.assertTrue(article.is_file())
                self.assertIn("/landing-assets/", article.read_text(encoding="utf-8"))
                self.assertNotIn("../assets/", article.read_text(encoding="utf-8"))
            parser = References()
            parser.feed(html)
            for path in parser.paths:
                if not path.startswith(("/", "#", "https://", "http://", "data:")):
                    self.assertTrue((web / path).is_file(), path)
            self.assertFalse((web / "phone-watch-preview.html").exists())
            self.assertFalse((web / "preview-desktop.jpg").exists())


if __name__ == "__main__":
    unittest.main()
