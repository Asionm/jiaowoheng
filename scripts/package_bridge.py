"""Build the Windows desktop assistant as one NSIS installer for a deployment.

The default server is embedded from --server-url, PUBLIC_ORIGIN, or .env.
No device credentials or local task data are included in the package.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "apps/desktop-ui"
BRIDGE = ROOT / "apps/desktop-bridge"
NAME = "jiawoheng-bridge-windows.exe"


def deployment_url(explicit=None, *, environ=None, env_file=None):
    env = os.environ if environ is None else environ
    value = explicit or env.get("PUBLIC_ORIGIN")
    source = ROOT / ".env" if env_file is None else env_file
    if not value and source.exists():
        for line in source.read_text(encoding="utf-8-sig").splitlines():
            key, sep, raw = line.strip().partition("=")
            if sep and key.strip() == "PUBLIC_ORIGIN":
                value = raw.strip().strip("\"'")
                break
    if not value:
        raise ValueError("Set PUBLIC_ORIGIN or use --server-url with the deployed Web origin")
    parsed = urlsplit(value.strip())
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path.rstrip("/") not in {"", "/api/v1"}
        or any(char.isspace() for char in value)
    ):
        raise ValueError(
            "Server must be an http(s) deployment origin, optionally ending in /api/v1"
        )
    _ = parsed.port  # validates malformed ports before building
    return urlunsplit((parsed.scheme, parsed.netloc, "/api/v1", "", ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-url", help="Deployment Web origin; defaults to PUBLIC_ORIGIN")
    parser.add_argument("--node", default="node", help="Node.js 22.12+ executable")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "downloads",
        help="Publish folder; use a staging directory when the current EXE is running",
    )
    parser.add_argument(
        "--build", action="store_true", help="Compatibility option; releases always rebuild"
    )
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("Build the Windows EXE on Windows")
    try:
        server = deployment_url(args.server_url)
    except ValueError as exc:
        parser.error(str(exc))
    node = shutil.which(args.node)
    if not node:
        parser.error("Node.js not found; use --node PATH")
    version = subprocess.check_output([node, "-p", "process.versions.node"], text=True).strip()
    if tuple(map(int, version.split(".")[:2])) < (22, 12):
        parser.error("Node.js 22.12+ required; use --node PATH")
    builder = UI / "node_modules/electron-builder/cli.js"
    if not builder.exists():
        parser.error("Run npm ci in apps/desktop-ui first")
    subprocess.run([sys.executable, str(ROOT / "scripts/make_brand_assets.py")], check=True)
    with tempfile.TemporaryDirectory(prefix="jwh-desktop-") as temporary:
        stage = Path(temporary)
        app_dir = stage / "app"
        app_dir.mkdir()
        for name in ["main.cjs", "preload.cjs", "package.json"]:
            shutil.copyfile(UI / name, app_dir / name)
        for name in ["renderer", "assets"]:
            shutil.copytree(UI / name, app_dir / name)
        engine = stage / "bridge.exe"
        env = os.environ.copy()
        env.setdefault(
            "ELECTRON_BUILDER_BINARIES_MIRROR",
            "https://npmmirror.com/mirrors/electron-builder-binaries/",
        )
        env.update({"GOOS": "windows", "GOARCH": "amd64", "CGO_ENABLED": "0"})
        subprocess.run(
            [
                "go",
                "build",
                "-trimpath",
                "-ldflags",
                f"-s -w -X jiawoheng/desktop-bridge/internal/config.DefaultServerURL={server}",
                "-o",
                str(engine),
                "./cmd/bridge",
            ],
            cwd=BRIDGE,
            env=env,
            check=True,
        )
        # Validate the actual binary's effective default without login or network execution.
        probe = subprocess.check_output(
            [str(engine), "config", "--home", str(stage / "probe")], text=True, encoding="utf-8"
        )
        if server not in probe:
            raise RuntimeError("Built engine does not contain the deployment server")
        env.update(
            {
                "JWH_APP_STAGE": str(app_dir),
                "JWH_ENGINE_BINARY": str(engine),
                "JWH_DESKTOP_OUTPUT": str(stage / "output"),
                "CSC_IDENTITY_AUTO_DISCOVERY": "false",
            }
        )
        subprocess.run(
            [
                node,
                str(builder),
                "--config",
                str(UI / "electron-builder.cjs"),
                "--win",
                "nsis",
                "--x64",
                "--publish",
                "never",
            ],
            cwd=UI,
            env=env,
            check=True,
        )
        artifact = stage / "output" / NAME
        target = args.output_dir.resolve() / NAME
        target.parent.mkdir(parents=True, exist_ok=True)
        # Publish only a fully built executable. Keep the previous download intact on failure.
        pending = target.with_suffix(".exe.pending")
        shutil.copyfile(artifact, pending)
        os.replace(pending, target)
        manifest = {
            "artifact": NAME,
            "version": json.loads((UI / "package.json").read_text(encoding="utf-8"))["version"],
            "platform": "windows-x64",
            "server_url": server,
            "bytes": target.stat().st_size,
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        }
        (target.parent / "bridge.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        preview = ROOT / "apps/client/build/web/downloads"
        preview.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(target, preview / NAME)
        dist = ROOT / "dist/desktop"
        dist.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(target, dist / NAME)
        shutil.copyfile(target.parent / "bridge.json", dist / "bridge.json")
        shutil.copytree(stage / "output/win-unpacked", dist / "win-unpacked", dirs_exist_ok=True)
        print(f"Built {NAME}: {manifest['bytes']} bytes; default server {server}")


if __name__ == "__main__":
    main()
