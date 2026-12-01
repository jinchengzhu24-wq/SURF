"""One-command E2E stack: isolated server + mock LLM + fake Unity host.

    python -m tests.e2e_browser.harness.stack up [--llm mock|live] [--env KEY=VALUE ...]
    python -m tests.e2e_browser.harness.stack status
    python -m tests.e2e_browser.harness.stack down

`up` writes tests/e2e_browser/runs/<run_id>/run.json (git-ignored) with ports, URLs,
process ids, and the generated test secrets. Every run gets a fresh SQLite database.

--llm mock (default): both model base URLs point at the local mock and every API key
    variable is replaced with a random fake, so no real model can be reached.
--llm live: the model settings from the root .env are used unchanged (paid calls);
    only storage, ports, and dashboard secrets are isolated.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[3]
E2E_DIR = REPO / "tests" / "e2e_browser"
RUNS_DIR = E2E_DIR / "runs"
CURRENT = RUNS_DIR / "current.json"
FAKE_HOST_SRC = Path(__file__).resolve().parent / "fake_host"
TEMPLATE_DIR = REPO / "Assets" / "WebGLTemplates" / "SokobanPixel"
WEB_DIST = REPO / "web" / "dist"
WEB_SOURCES = (REPO / "web" / "apps", REPO / "web" / "packages")
WEB_APPS = ("dashboard", "cocreation", "survey", "tutorial")

# Every variable that can carry a model credential (primary names and fallback aliases).
MODEL_KEY_VARS = ("DEEPSEEK_API_KEY", "COCREATION_LLM_API_KEY", "KIMI_API_KEY", "MOONSHOT_API_KEY")

TEMPLATE_VALUES = {
    "PRODUCT_NAME": "Sokoban",
    "WIDTH": "960",
    "HEIGHT": "600",
    "LOADER_FILENAME": "WebGLBuild.loader.js",
    "DATA_FILENAME": "WebGLBuild.data",
    "FRAMEWORK_FILENAME": "WebGLBuild.framework.js",
    "JSON.stringify(COMPANY_NAME)": '"E2E"',
    "JSON.stringify(PRODUCT_NAME)": '"Sokoban"',
    "JSON.stringify(PRODUCT_VERSION)": '"e2e"',
}


class StackError(RuntimeError):
    pass


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _newest_mtime(paths: tuple[Path, ...], skip: tuple[str, ...] = ()) -> float:
    newest = 0.0
    for root in paths:
        for path in root.rglob("*"):
            if any(part in skip for part in path.parts) or not path.is_file():
                continue
            newest = max(newest, path.stat().st_mtime)
    return newest


def check_web_dist(static_dir: Path) -> None:
    """Fail when a built app is missing or older than its sources (stale UI under test)."""
    missing = [app for app in WEB_APPS if not (static_dir / app / "index.html").exists()]
    if missing:
        raise StackError(f"{static_dir} missing {missing}: run `npm --prefix web run build`")
    source_mtime = _newest_mtime(WEB_SOURCES, skip=("node_modules", "__tests__", "dist"))
    built_mtime = min((static_dir / app / "index.html").stat().st_mtime for app in WEB_APPS)
    if built_mtime < source_mtime:
        raise StackError(f"{static_dir} is older than web sources: rebuild the web apps")


def render_fake_host(target: Path, run_id: str = "dev") -> None:
    """Render the real WebGL template + real bridge with a stub Unity loader.

    The controller URL carries the run id so a browser never reuses a stale copy.
    """
    html = (TEMPLATE_DIR / "index.html").read_text(encoding="utf-8")
    html = re.sub(r"^#if .*?^#endif\n", "", html, flags=re.S | re.M)

    def substitute(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        if key not in TEMPLATE_VALUES:
            raise StackError(f"unknown Unity template placeholder: {key}")
        return TEMPLATE_VALUES[key]

    html = re.sub(r"\{\{\{(.*?)\}\}\}", substitute, html)
    bridge_tag = '<script src="TemplateData/sokoban-bridge.js"></script>'
    if bridge_tag not in html:
        raise StackError("template no longer loads TemplateData/sokoban-bridge.js")
    controller_tag = f'<script src="e2e/host-controller.js?run={run_id}"></script>'
    html = html.replace(bridge_tag, f"{controller_tag}\n    {bridge_tag}")

    if target.exists():
        shutil.rmtree(target)
    (target / "Build").mkdir(parents=True)
    (target / "e2e").mkdir()
    shutil.copytree(
        TEMPLATE_DIR / "TemplateData",
        target / "TemplateData",
        ignore=shutil.ignore_patterns("*.meta"),
    )
    shutil.copy(FAKE_HOST_SRC / "WebGLBuild.loader.js", target / "Build" / "WebGLBuild.loader.js")
    shutil.copy(FAKE_HOST_SRC / "host-controller.js", target / "e2e" / "host-controller.js")
    (target / "index.html").write_text(html, encoding="utf-8")


def _wait_http(url: str, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except Exception as exc:  # noqa: BLE001 - retried until deadline
            last_error = exc
        time.sleep(0.25)
    raise StackError(f"{url} not ready after {timeout}s: {last_error!r}")


def _spawn(args: list[str], env: dict[str, str], log_path: Path) -> subprocess.Popen[bytes]:
    log = open(log_path, "wb")  # noqa: SIM115 - handed to the child process
    kwargs: dict[str, Any] = {"cwd": REPO, "env": env, "stdout": log, "stderr": subprocess.STDOUT}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(args, **kwargs)


def _base_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def up(llm: str, extra_env: dict[str, str], static_dir: Path = WEB_DIST) -> dict[str, Any]:
    if CURRENT.exists():
        raise StackError("a stack is already running: run `stack down` first")
    check_web_dist(static_dir)

    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True)
    server_port, mock_port = _free_port(), _free_port()
    origin = f"http://127.0.0.1:{server_port}"
    mock_origin = f"http://127.0.0.1:{mock_port}"
    test_secrets = {
        "tokenSecret": secrets.token_urlsafe(32),
        "deletePassword": secrets.token_urlsafe(16),
        "deepseekKey": f"mock-deepseek-{secrets.token_hex(8)}",
        "kimiKey": f"mock-kimi-{secrets.token_hex(8)}",
    }
    render_fake_host(run_dir / "game", run_id)

    server_env = _base_env()
    server_env.update(
        {
            "SOKOBAN_DATA_DIR": str(run_dir / "data"),
            "SOKOBAN_DB_PATH": str(run_dir / "data" / "sokoban.sqlite3"),
            "SOKOBAN_STATIC_DIR": str(static_dir),
            "SOKOBAN_WEBGL_BUILD_DIR": str(run_dir / "game"),
            "COCREATION_PUBLIC_BASE_URL": f"{origin}/cocreation",
            "COCREATION_WEBGL_BASE_URL": f"{origin}/game/",
            "ALLOWED_ORIGINS": origin,
            "TOKEN_SECRET": test_secrets["tokenSecret"],
            "DASHBOARD_DELETE_PASSWORD": test_secrets["deletePassword"],
        }
    )
    processes: dict[str, int] = {}
    if llm == "mock":
        keys_file = run_dir / "mock_keys.json"
        keys_file.write_text(
            json.dumps({"deepseek": test_secrets["deepseekKey"], "kimi": test_secrets["kimiKey"]}),
            encoding="utf-8",
        )
        for var in MODEL_KEY_VARS:
            server_env[var] = test_secrets["kimiKey"]
        server_env["DEEPSEEK_API_KEY"] = test_secrets["deepseekKey"]
        server_env["DEEPSEEK_BASE_URL"] = f"{mock_origin}/deepseek"
        server_env["COCREATION_LLM_BASE_URL"] = f"{mock_origin}/kimi"
        mock = _spawn(
            [
                sys.executable,
                "-m",
                "tests.e2e_browser.harness.mock_llm",
                "--port",
                str(mock_port),
                "--keys-file",
                str(keys_file),
            ],
            _base_env(),
            run_dir / "mock.log",
        )
        processes["mock"] = mock.pid
    server_env.update(extra_env)

    server = _spawn(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "server.main:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(server_port),
        ],
        server_env,
        run_dir / "server.log",
    )
    processes["server"] = server.pid

    run = {
        "runId": run_id,
        "llm": llm,
        "runDir": str(run_dir),
        "origin": origin,
        "mockOrigin": mock_origin if llm == "mock" else None,
        "urls": {
            "game": f"{origin}/game/",
            "cocreation": f"{origin}/cocreation/",
            "dashboard": f"{origin}/frontend/",
            "survey": f"{origin}/survey/",
            "tutorial": f"{origin}/tutorial/",
        },
        "processes": processes,
        "secrets": test_secrets,
        "envOverrides": sorted(extra_env),
        "startedAt": run_id,
    }
    (run_dir / "run.json").write_text(json.dumps(run, indent=2), encoding="utf-8")
    CURRENT.write_text(json.dumps({"runDir": str(run_dir)}), encoding="utf-8")
    try:
        if llm == "mock":
            _wait_http(f"{mock_origin}/__mock/health")
        _wait_http(f"{origin}/health")
    except StackError:
        down()
        raise
    return run


def load_current() -> dict[str, Any]:
    if not CURRENT.exists():
        raise StackError("no running stack: run `stack up` first")
    run_dir = Path(json.loads(CURRENT.read_text(encoding="utf-8"))["runDir"])
    return json.loads((run_dir / "run.json").read_text(encoding="utf-8"))


def _stop(pid: int) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        else:
            os.killpg(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass


def down() -> None:
    if not CURRENT.exists():
        return
    run = load_current()
    for pid in run["processes"].values():
        _stop(int(pid))
    CURRENT.unlink(missing_ok=True)


def _public_view(run: dict[str, Any]) -> dict[str, Any]:
    """run.json without secrets, safe to print in a transcript."""
    view = {key: value for key, value in run.items() if key != "secrets"}
    view["secrets"] = "see run.json (not printed)"
    return view


def main() -> None:
    parser = argparse.ArgumentParser(description="E2E stack control")
    sub = parser.add_subparsers(dest="command", required=True)
    up_cmd = sub.add_parser("up")
    up_cmd.add_argument("--llm", choices=("mock", "live"), default="mock")
    up_cmd.add_argument("--env", action="append", default=[], help="extra KEY=VALUE for server")
    up_cmd.add_argument(
        "--static-dir", type=Path, default=WEB_DIST, help="built web apps (default web/dist)"
    )
    sub.add_parser("status")
    sub.add_parser("down")
    args = parser.parse_args()

    try:
        if args.command == "up":
            extra = dict(item.split("=", 1) for item in args.env)
            run = up(args.llm, extra, args.static_dir.resolve())
            print(json.dumps(_public_view(run), indent=2))
        elif args.command == "status":
            print(json.dumps(_public_view(load_current()), indent=2))
        else:
            down()
            print("stack stopped")
    except StackError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
