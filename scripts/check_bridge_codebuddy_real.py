"""真机冒烟：真实云端 + 真实连通器 + 真实 CodeBuddy CLI。

不需要手机：脚本自己建一个测试用户、生成配对码、跑 `bridge pair/run`，
然后按手机的方式 `POST /bridge/tasks` 指派一条不需要工具的小任务，
断言终态 `succeeded`、事件里出现真实回复、`session_ref` 写回，并把测试用户清理干净。

前置：
- 云端 API 已起且已迁移（默认 http://127.0.0.1:8000/api/v1）；
- 本机已装 CodeBuddy Code（全局 npm 包 @tencent-ai/codebuddy-code）；
- 若 npm shim 指向的 node 版本过低，本机有 ≥18 的 node（脚本会在
  %APPDATA%/nvm 里找最新的 v18+，找不到会让 npm 全局 node 顶上）。

用法：
    python scripts/check_bridge_codebuddy_real.py [--api URL] [--dsn DSN] [--prompt 文本]

退出码：0 通过；1 断言失败（打印原因）；2 环境不满足（缺依赖/缺 CLI）。
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

API_DEFAULT = "http://127.0.0.1:8000/api/v1"
DSN_DEFAULT = "postgresql://jiawoheng:local-development-only@127.0.0.1:55432/jiawoheng"
PASSWORD = "jiaowoheng"

# 测试用户密码哈希（scrypt，与 identity 的 security 校验兼容）。
PASSWORD_HASH = (
    "scrypt:131072:8:1:ec057556f867b37918fe43b8739de97c:"
    "32d5845d0fa625408643066f2b6e25e3b5a540fc115da03ccdcc258a043b988982"
    "47157b5be5a086934af3f2a2203a8d09cfc7efca38bf209ca3e09d4885d1ad"
)

CONFIG_TEMPLATE = """server_url = "{api}"
transport = "websocket"
device_name = "真机冒烟"
max_parallel = 2
timeout_minutes = 10
require_approval = false

[agents.codebuddy]
binary = "{binary}"
prefix_args = ["{entry}"]
enabled = true
"""


def log(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


def find_node() -> tuple[str, str]:
    """返回 (node 路径, codebuddy 入口)。优先找一个 ≥18 的 node。"""
    candidates: list[tuple[int, str]] = []
    nvm_root = Path(os.environ.get("APPDATA", "")) / "nvm"
    if nvm_root.is_dir():
        for child in nvm_root.iterdir():
            match = re.fullmatch(r"v(\d+)\.\d+\.\d+", child.name)
            node = child / "node.exe"
            if match and node.is_file():
                candidates.append((int(match.group(1)), str(node)))
    which = shutil.which("node")
    if which:
        version = subprocess.run(
            [which, "--version"], capture_output=True, text=True
        ).stdout.strip()
        try:
            candidates.append((int(version.lstrip("v").split(".")[0]), which))
        except ValueError:
            pass
    for major, node in sorted(candidates, reverse=True):
        if major >= 18:
            return node, entry_for(node)
    raise SystemExit("没有找到 Node ≥18；CodeBuddy Code 要求 ≥18.20.8")


def entry_for(node: str) -> str:
    """npm 全局包里 codebuddy 的 JS 入口。"""
    guesses = []
    npm = shutil.which("npm")
    if npm:
        result = subprocess.run([npm, "root", "-g"], capture_output=True, text=True)
        if result.returncode == 0 and result.stdout.strip():
            guesses.append(Path(result.stdout.strip()) / "@tencent-ai/codebuddy-code/bin/codebuddy")
    guesses.append(Path(node).parent / "node_modules/@tencent-ai/codebuddy-code/bin/codebuddy")
    for guess in guesses:
        if guess.is_file():
            return str(guess)
    raise SystemExit(
        "找不到 @tencent-ai/codebuddy-code 的入口（先 npm i -g @tencent-ai/codebuddy-code）"
    )


def bridge_binary() -> Path:
    root = Path(__file__).resolve().parents[1]
    name = "bridge.exe" if os.name == "nt" else "bridge"
    binary = root / "apps/desktop-bridge/bin" / name
    if not binary.is_file():
        raise SystemExit(
            f"{binary} 不存在：先 cd apps/desktop-bridge && go build -o bin/{name} ./cmd/bridge"
        )
    return binary


def make_user(dsn: str) -> tuple[uuid.UUID, str]:
    import psycopg

    user = uuid.uuid4()
    username = f"smoke_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(dsn) as conn:
        conn.execute("INSERT INTO identity.users(id,display_name) VALUES (%s,'Smoke')", (user,))
        conn.execute(
            "INSERT INTO identity.credentials(user_id,username,password_hash) VALUES (%s,%s,%s)",
            (user, username, PASSWORD_HASH),
        )
        conn.commit()
    return user, username


def cleanup_user(dsn: str, user: uuid.UUID) -> None:
    import psycopg

    deletes = [
        (
            "DELETE FROM bridge.task_events WHERE task_id IN "
            "(SELECT id FROM bridge.task_runs WHERE user_id=%s)"
        ),
        (
            "DELETE FROM bridge.task_artifacts WHERE task_id IN "
            "(SELECT id FROM bridge.task_runs WHERE user_id=%s)"
        ),
        (
            "DELETE FROM bridge.task_links WHERE task_id IN "
            "(SELECT id FROM bridge.task_runs WHERE user_id=%s)"
        ),
        (
            "DELETE FROM bridge.device_connections WHERE device_id IN "
            "(SELECT id FROM bridge.devices WHERE user_id=%s)"
        ),
        "DELETE FROM bridge.task_runs WHERE user_id=%s",
        "DELETE FROM bridge.pair_codes WHERE user_id=%s",
        "DELETE FROM bridge.devices WHERE user_id=%s",
        "DELETE FROM agent.action_logs WHERE user_id=%s",
        "DELETE FROM agent.suggestions WHERE user_id=%s",
        "DELETE FROM agent.memories WHERE user_id=%s",
        "DELETE FROM agent.messages WHERE user_id=%s",
        "DELETE FROM journal.reports WHERE user_id=%s",
        "DELETE FROM journal.life_events WHERE user_id=%s",
        "DELETE FROM planning.tasks WHERE user_id=%s",
        "DELETE FROM health.meals WHERE user_id=%s",
        "DELETE FROM health.exercises WHERE user_id=%s",
        "DELETE FROM health.checkins WHERE user_id=%s",
        "DELETE FROM identity.sessions WHERE user_id=%s",
        "DELETE FROM identity.credentials WHERE user_id=%s",
        "DELETE FROM identity.users WHERE id=%s",
    ]
    with psycopg.connect(dsn) as conn:
        for sql in deletes:
            conn.execute(sql, (user,))
        conn.commit()


def run_cli(args: list[str], timeout: float = 60) -> subprocess.CompletedProcess:
    # bridge 输出 UTF-8；Windows 默认按 GBK 解码会把中文日志读炸。
    return subprocess.run(
        args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="连通器真机冒烟（真实 CodeBuddy CLI）")
    parser.add_argument("--api", default=os.environ.get("JWH_BRIDGE_API", API_DEFAULT))
    parser.add_argument("--dsn", default=os.environ.get("DATABASE_URL", DSN_DEFAULT))
    parser.add_argument(
        "--prompt", default="请只回答一句话：1+1 等于几？不要使用任何工具，不要读写文件。"
    )
    parser.add_argument("--timeout", type=float, default=300, help="等待任务终态的秒数")
    options = parser.parse_args()

    try:
        import psycopg  # noqa: F401  （环境自检）
        import requests
    except ImportError as error:
        print(f"缺少依赖：{error}（pip install requests psycopg[binary]）", file=sys.stderr)
        return 2

    binary = bridge_binary()
    node, entry = find_node()
    log(f"启动器 {node}")
    log(f"CodeBuddy 入口 {entry}")

    home = Path(tempfile.mkdtemp(prefix="jwh-bridge-smoke-"))
    workdir = home / "work"
    workdir.mkdir()
    (home / "config.toml").write_text(
        # TOML 基本字符串里反斜杠是转义符（\U 会直接报错），路径统一写正斜杠。
        CONFIG_TEMPLATE.format(
            api=options.api, binary=node.replace("\\", "/"), entry=entry.replace("\\", "/")
        ),
        encoding="utf-8",
    )

    user, username = make_user(options.dsn)
    engine = None
    try:
        session = requests.Session()
        response = session.post(
            f"{options.api}/session", json={"username": username, "password": PASSWORD}
        )
        if response.status_code != 200:
            print(f"登录失败：{response.status_code} {response.text[:200]}", file=sys.stderr)
            return 2
        session.headers["X-CSRF-Token"] = session.cookies["jwh_csrf"]

        code = session.post(
            f"{options.api}/bridge/pair-codes", json={"device_name": "冒烟机"}
        ).json()["code"]
        pair = run_cli(
            [
                str(binary),
                "pair",
                "--code",
                code,
                "--server",
                options.api,
                "--workspace",
                str(workdir),
                "--home",
                str(home),
            ]
        )
        if pair.returncode != 0:
            print(f"配对失败：\n{pair.stdout}\n{pair.stderr}", file=sys.stderr)
            return 1
        log("配对成功")

        agents = run_cli([str(binary), "agents", "--home", str(home)], timeout=60)
        line = next((row for row in agents.stdout.splitlines() if "codebuddy" in row), "")
        log(f"探测：{line.strip()}")
        if "可用" not in line:
            print("bridge agents 认为 codebuddy 不可用，先修探测再冒烟", file=sys.stderr)
            return 2

        engine = subprocess.Popen(
            [str(binary), "run", "--home", str(home), "--verbose"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        devices = []
        for _ in range(30):
            devices = session.get(f"{options.api}/bridge/devices").json()
            if any(d.get("state") == "online" for d in devices):
                break
            time.sleep(1)
        online = next((d for d in devices if d.get("state") == "online"), None)
        if online is None:
            print("设备没上线：检查 API 地址、令牌与引擎日志", file=sys.stderr)
            return 1
        log(f"设备在线 {online['id']}")

        created = session.post(
            f"{options.api}/bridge/tasks",
            json={
                "device_id": online["id"],
                "agent": "codebuddy",
                "title": "真机冒烟：一句话算术",
                "prompt": options.prompt,
                "workdir": str(workdir),
                "permission_mode": "auto",
            },
        )
        if created.status_code != 201:
            print(f"指派失败：{created.status_code} {created.text[:300]}", file=sys.stderr)
            return 1
        task_id = created.json()["id"]
        log(f"任务 {task_id} 已指派")

        deadline = time.time() + options.timeout
        detail = {}
        while time.time() < deadline:
            detail = session.get(f"{options.api}/bridge/tasks/{task_id}").json()
            if detail["task"]["state"] in ("succeeded", "failed", "cancelled", "expired"):
                break
            time.sleep(2)

        run = detail.get("task") or {}
        events = detail.get("events") or []
        log(
            f"终态 {run.get('state')} exit={run.get('exit_code')} error={run.get('error_code')!r} "
            f"events={len(events)} session_ref={run.get('session_ref')!r}"
        )
        for event in events:
            text = str((event.get("payload") or {}).get("text", ""))[:100]
            log(f"  #{event.get('seq')} {event['kind']:>16} {text}")

        messages = [e for e in events if e["kind"] == "message"]
        problems = []
        if run.get("state") != "succeeded":
            problems.append(f"终态应为 succeeded，实际 {run.get('state')}")
        if not messages:
            problems.append("没有 message 事件（真实回复没回流）")
        if not run.get("session_ref"):
            problems.append("session_ref 没写回（CLI 会话没被识别）")
        states = [
            e
            for e in events
            if e["kind"] == "state" and (e.get("payload") or {}).get("text") == "会话已建立"
        ]
        if len(states) > 1:
            problems.append(f"「会话已建立」出现 {len(states)} 次（system 复帧没去重）")
        if problems:
            print("冒烟失败：\n- " + "\n- ".join(problems), file=sys.stderr)
            return 1
        log(f"真实回复：{messages[-1]['payload'].get('text', '')[:160]}")
        log("真机冒烟通过")
        return 0
    finally:
        if engine is not None:
            engine.terminate()
            try:
                engine.wait(timeout=15)
            except subprocess.TimeoutExpired:
                engine.kill()
        cleanup_user(options.dsn, user)
        shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
