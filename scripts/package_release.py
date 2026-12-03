"""Build Flutter Web/APK and assemble a self-contained Docker server archive."""

import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from package_bridge import deployment_url
from package_landing import assemble as assemble_landing

ROOT = Path(__file__).resolve().parents[1]
CLIENT = ROOT / "apps/client"
DIST = ROOT / "dist"


def build_client(flutter: str, client: Path, args: argparse.Namespace) -> None:
    subprocess.run(
        [flutter, "pub", "get", *(["--offline"] if args.offline else [])], cwd=client, check=True
    )
    if args.offline:
        # Flutter does not forward Gradle's --offline option; invoke its wrapper
        # against the same release target and copy the conventional Flutter output.
        gradle = client / "android" / ("gradlew.bat" if os.name == "nt" else "gradlew")
        command = [
            str(gradle),
            "--offline",
            "assembleRelease",
            "--console=plain",
            "-Ptarget-platform=android-arm,android-arm64,android-x64",
            "-Ptarget=lib/main.dart",
            "-Pdart-obfuscation=false",
            "-Ptree-shake-icons=true",
        ]
        if args.api_base_url:
            value = base64.b64encode(f"API_BASE_URL={args.api_base_url}".encode()).decode()
            command.append(f"-Pdart-defines={value}")
        subprocess.run(command, cwd=client / "android", check=True)
        output = client / "build/app/outputs/flutter-apk"
        output.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(
            client / "build/app/outputs/apk/release/app-release.apk", output / "app-release.apk"
        )
    else:
        define = [f"--dart-define=API_BASE_URL={args.api_base_url}"] if args.api_base_url else []
        subprocess.run(
            [flutter, "build", "apk", "--release", "--no-pub", *define], cwd=client, check=True
        )
    if not args.apk_only:
        subprocess.run(
            [flutter, "build", "web", "--no-pub", "--no-web-resources-cdn"], cwd=client, check=True
        )


def add_tree(archive: ZipFile, source: Path, target: str) -> None:
    for path in sorted(source.rglob("*")):
        if path.name in {
            ".flutter-plugins-dependencies",
            "local.properties",
            "key.properties",
        } or path.suffix in {".jks", ".keystore"}:
            continue
        if path.is_file() and not any(
            part
            in {
                "__pycache__",
                ".pytest_cache",
                ".ruff_cache",
                "build",
                ".dart_tool",
                ".gradle",
                ".git",
            }
            for part in path.relative_to(source).parts
        ):
            archive.write(path, f"{target}/{path.relative_to(source).as_posix()}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flutter", default="flutter", help="Flutter executable path")
    parser.add_argument("--api-base-url", help="Android backend origin (Web uses same origin)")
    parser.add_argument(
        "--apk-only",
        action="store_true",
        help="Build only Android; upload dist/android/jiawoheng.apk separately",
    )
    parser.add_argument(
        "--offline", action="store_true", help="Use cached Flutter packages and Gradle dependencies"
    )
    parser.add_argument(
        "--skip-build", action="store_true", help="Package existing Web and release APK builds"
    )
    args = parser.parse_args()
    if not args.skip_build:
        if not args.api_base_url:
            try:
                args.api_base_url = deployment_url().removesuffix("/api/v1")
            except ValueError as exc:
                parser.error(str(exc))
        subprocess.run([sys.executable, str(ROOT / "scripts/make_brand_assets.py")], check=True)
        flutter = shutil.which(args.flutter)
        if not flutter:
            parser.error("Flutter not found; use --flutter PATH or add it to PATH")
        if os.name == "nt" and not str(CLIENT).isascii():
            # Windows gen_snapshot cannot read app.dill from some Unicode paths.
            # Build from an isolated ASCII path; never alter the project's SDK setup.
            with tempfile.TemporaryDirectory(prefix="jwh-flutter-") as temporary:
                client = Path(temporary) / "client"
                if not str(client).isascii():
                    parser.error("Set TEMP to an ASCII-only path for Windows Flutter builds")
                shutil.copytree(
                    CLIENT,
                    client,
                    ignore=shutil.ignore_patterns(
                        "build",
                        ".dart_tool",
                        ".gradle",
                        ".git",
                        ".flutter-plugins-dependencies",
                    ),
                )
                build_client(flutter, client, args)
                if not args.apk_only:
                    shutil.copytree(client / "build/web", CLIENT / "build/web", dirs_exist_ok=True)
                target = CLIENT / "build/app/outputs/flutter-apk"
                target.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(
                    client / "build/app/outputs/flutter-apk/app-release.apk",
                    target / "app-release.apk",
                )
        else:
            build_client(flutter, CLIENT, args)
    elif args.api_base_url:
        parser.error("--api-base-url requires a fresh build; remove --skip-build")

    web = CLIENT / "build/web"
    apk = CLIENT / "build/app/outputs/flutter-apk/app-release.apk"
    if (not args.apk_only and not (web / "index.html").is_file()) or not apk.is_file():
        parser.error("Web or release APK build is missing; run without --skip-build")

    with apk.open("rb") as stream:
        apk_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
    manifest = {
        "apk": "downloads/jiawoheng.apk",
        "bytes": apk.stat().st_size,
        "sha256": apk_sha256,
        "signing": "debug key (current Android release configuration)",
    }
    DIST.mkdir(exist_ok=True)
    for downloads in (DIST / "android", ROOT / "downloads"):
        downloads.mkdir(exist_ok=True)
        shutil.copyfile(apk, downloads / "jiawoheng.apk")
        (downloads / "android.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )
    if args.apk_only:
        print(f"Android APK: {DIST / 'android/jiawoheng.apk'}")
        print("Upload it to downloads/jiawoheng.apk in the server checkout; no restart is needed.")
        return
    downloads = web / "downloads"
    assemble_landing(web)
    downloads.mkdir(exist_ok=True)
    shutil.copyfile(apk, downloads / "jiawoheng.apk")
    (downloads / "android.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    # Stage first so a failed archive build leaves the previous dist intact.
    with tempfile.TemporaryDirectory(prefix=".jwh-release-", dir=DIST) as temporary:
        stage = Path(temporary)
        shutil.copytree(
            web,
            stage / "web",
            ignore=shutil.ignore_patterns("phone-watch-preview.html", "recording-todo-demo.html"),
        )
        with ZipFile(stage / "jiawoheng-server.zip", "w", ZIP_DEFLATED) as archive:
            add_tree(archive, CLIENT, "apps/client")
            add_tree(archive, ROOT / "apps/api/app", "apps/api/app")
            add_tree(archive, ROOT / "database", "database")
            # Ship only the approved public page, never personal HTML demos or QA captures.
            for folder in ("assets", "vendor"):
                add_tree(
                    archive,
                    ROOT / "demos/landing-scroll" / folder,
                    f"demos/landing-scroll/{folder}",
                )
            add_tree(archive, ROOT / "demos/landing-scroll/stories", "demos/landing-scroll/stories")
            for name in ("index.html", "THIRD_PARTY_NOTICES.md"):
                archive.write(ROOT / "demos/landing-scroll" / name, f"demos/landing-scroll/{name}")
            archive.write(ROOT / "scripts/package_landing.py", "scripts/package_landing.py")
            for name in (
                "apps/api/requirements.txt",
                "infra/docker/api.Dockerfile",
                "infra/docker/flutter-web.Dockerfile",
                "infra/nginx/default.conf",
                "downloads/.gitkeep",
                "compose.yaml",
                ".dockerignore",
                ".env.example",
            ):
                archive.write(ROOT / name, name)
            for name in ("start.sh", "stop.sh", "restart.sh"):
                info = ZipInfo(name)
                info.create_system = 3
                info.external_attr = 0o100755 << 16
                archive.writestr(info, (ROOT / name).read_bytes(), ZIP_DEFLATED)
            archive.write(ROOT / "docs/runbooks/server-deployment.md", "DEPLOY.md")
        target = DIST / "web"
        # Only replace this script's exact output directory, never arbitrary paths.
        if target.exists():
            if target.is_symlink() or target.resolve().parent != DIST.resolve():
                raise ValueError("Refusing to replace a redirected dist/web directory")
            shutil.rmtree(target)
        shutil.copytree(stage / "web", target)
        os.replace(stage / "jiawoheng-server.zip", DIST / "jiawoheng-server.zip")
    print(f"Web + Android download: {DIST / 'web'}")
    print(f"Server bundle: {DIST / 'jiawoheng-server.zip'}")
    print("Upload the archive, extract it, configure .env, then run: sh start.sh")
    print("For --prebuilt: also upload dist/web to the server's apps/client/build/web;")
    print("otherwise start.sh builds Web.")
    print("Android APKs are separate: upload dist/android/jiawoheng.apk to downloads/jiawoheng.apk")


if __name__ == "__main__":
    main()
