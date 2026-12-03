"""Add the public landing page to a Flutter Web build without moving app assets."""

import argparse
import hashlib
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def assemble(web: Path) -> None:
    source = ROOT / "demos/landing-scroll"
    index = web / "index.html"
    if not index.is_file() or not (web / "flutter_bootstrap.js").is_file():
        raise ValueError("A complete Flutter Web build is required")
    html = index.read_text(encoding="utf-8")
    if "flutter_bootstrap.js" in html:
        shutil.copyfile(index, web / "app.html")
    elif not (web / "app.html").is_file():
        raise ValueError("Original Flutter app.html is missing")
    # Existing browsers must fetch the current app even if an older build was cached.
    revision = hashlib.sha256((web / "main.dart.js").read_bytes()).hexdigest()[:16]
    app = web / "app.html"
    app.write_text(
        re.sub(
            r"flutter_bootstrap\.js(?:\?v=[a-f0-9]+)?",
            f"flutter_bootstrap.js?v={revision}",
            app.read_text(encoding="utf-8"),
        ),
        encoding="utf-8",
    )
    bootstrap = web / "flutter_bootstrap.js"
    bootstrap.write_text(
        re.sub(
            r'"mainJsPath":"main\.dart\.js(?:\?v=[a-f0-9]+)?"',
            f'"mainJsPath":"main.dart.js?v={revision}"',
            bootstrap.read_text(encoding="utf-8"),
        ),
        encoding="utf-8",
    )
    # A dedicated namespace prevents collisions with Flutter assets and manifests.
    for folder, target in [("assets", "landing-assets"), ("vendor", "landing-vendor")]:
        shutil.copytree(source / folder, web / target, dirs_exist_ok=True)
    shutil.copyfile(source / "THIRD_PARTY_NOTICES.md", web / "landing-NOTICES.txt")
    stories = source / "stories"
    if stories.is_dir():
        for path in stories.rglob("*"):
            if not path.is_file():
                continue
            target = web / "stories" / path.relative_to(stories)
            target.parent.mkdir(parents=True, exist_ok=True)
            if path.suffix == ".html":
                target.write_text(
                    path.read_text(encoding="utf-8").replace("../assets/", "/landing-assets/"),
                    encoding="utf-8",
                )
            else:
                shutil.copyfile(path, target)
    page = (source / "index.html").read_text(encoding="utf-8")
    page = page.replace('"assets/', '"landing-assets/').replace('"vendor/', '"landing-vendor/')
    page = page.replace("交我衡官网本地滚动叙事预览", "交我衡官网")
    page = re.sub(
        r'<span class="preview-tag">本地概念预览</span\s*>', '<a href="/app">登录</a>', page
    )
    page = page.replace(
        '<a class="button" href="#day"\n          >看看怎么用',
        '<a class="button" href="/app?auth=register"\n          >开始使用',
    )
    page = page.replace(
        '<a class="button" href="#top"\n                >回到首页',
        '<a class="button" href="/app?auth=register"\n                >开始使用',
    )
    page = page.replace("本地预览 · 使用演示数据。<br />", "")
    page = page.replace(
        '<div class="footer-note">',
        """<div class="footer-note">
            <a href="/app">打开网页版</a> ·
            <a href="/downloads/jiawoheng.apk">下载 Android</a> ·
            <a href="/downloads/jiawoheng-bridge-windows.exe">下载 Windows 信风</a><br />""",
    )
    # Old bookmarks still select the same app page; the public homepage performs no API writes.
    page = page.replace(
        '<meta charset="utf-8" />',
        """<meta charset="utf-8" />
    <script>
      if (new URLSearchParams(location.search).has('page')) {
        location.replace('/app' + location.search + location.hash);
      }
    </script>""",
    )
    if "本地概念预览" in page or 'href="/app?auth=register"' not in page:
        raise ValueError("Public entry links were not assembled")
    index.write_text(page, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("web", type=Path, help="Flutter Web output directory")
    assemble(parser.parse_args().web.resolve())
