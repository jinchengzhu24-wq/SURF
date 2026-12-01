"""Machine-checkable E2E oracles for the running stack.

    python -m tests.e2e_browser.harness.oracles snapshot
    python -m tests.e2e_browser.harness.oracles check [--scenario ID] [--expect-5xx N]
    python -m tests.e2e_browser.harness.oracles probe-health --seconds 10

`check` prints one JSON object {"ok": bool, "failures": [...], "info": {...}} and appends
it to <run>/oracles.jsonl. It reads the run's SQLite database read-only, the server log,
and (in mock mode) the mock LLM request log. Secrets are never printed: leak checks
report only which secret *kind* appeared where.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from server.core.grid import diff_grids, parse_grid
from server.core.solver import solve_min_steps

from tests.e2e_browser.harness.llm_responders import DEEPSEEK_TASKS
from tests.e2e_browser.harness.stack import REPO, load_current

AI_SOURCES = frozenset({"ai_proposal", "revision_card_execute", "challenge_keep_proposal"})
ALLOWED_AI_TILES = frozenset({"#", ".", "@"})
DG_ONLY_MARKERS = ("q1Answer", "aiReflection", "dgContext", "LevelDesignPlan", "minReversePulls")
STUCK_KEY_SECONDS = 5.0


@contextmanager
def read_only_db(run: dict[str, Any]) -> Iterator[sqlite3.Connection]:
    path = Path(run["runDir"]) / "data" / "sokoban.sqlite3"
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def _get_json(url: str) -> Any:
    with urllib.request.urlopen(url, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def _secret_values(run: dict[str, Any]) -> dict[str, str]:
    """Secrets to scan for, by kind. Live runs also scan for the real .env model keys."""
    values = {f"run:{kind}": value for kind, value in run["secrets"].items() if value}
    if run["llm"] == "live":
        env_file = REPO / ".env"
        if env_file.exists():
            for line in env_file.read_text(encoding="utf-8").splitlines():
                name, _, value = line.partition("=")
                if name.strip().endswith("_API_KEY") and len(value.strip()) >= 8:
                    values[f"env:{name.strip()}"] = value.strip()
    return values


# ---------------------------------------------------------------------------
# Individual checks: each returns a list of failure strings
# ---------------------------------------------------------------------------


def check_server_log(run: dict[str, Any], expect_5xx: int) -> list[str]:
    log = (Path(run["runDir"]) / "server.log").read_text(encoding="utf-8", errors="replace")
    failures: list[str] = []
    unhandled = log.count("Unhandled request error")
    if unhandled:
        failures.append(f"server.log: {unhandled} unhandled request error(s)")
    if "Traceback (most recent call last)" in log:
        failures.append("server.log: Python traceback present")
    server_errors = sum(
        1 for line in log.splitlines() if '" 5' in line and "HTTP/1.1" in line
    )
    if server_errors > expect_5xx:
        failures.append(f"server.log: {server_errors} HTTP 5xx responses (expected {expect_5xx})")
    for kind, value in _secret_values(run).items():
        if value in log:
            failures.append(f"server.log leaks secret kind {kind}")
    return failures


def check_versions(conn: sqlite3.Connection) -> list[str]:
    failures: list[str] = []
    rows = conn.execute(
        "SELECT version_id, session_id, source, rows_json, parent_version_id FROM level_versions"
    ).fetchall()
    by_id = {row["version_id"]: row for row in rows}
    for row in rows:
        vid = row["version_id"][:8]
        stage_rows = json.loads(row["rows_json"])
        try:
            grid = parse_grid(stage_rows)
            solve_min_steps(grid, deadline_seconds=5.0)
        except Exception as exc:  # noqa: BLE001 - any failure is an invariant breach
            failures.append(f"version {vid} ({row['source']}) invalid or unsolvable: {exc}")
            continue
        parent_id = row["parent_version_id"]
        if parent_id and parent_id not in by_id:
            failures.append(f"version {vid} parent {parent_id[:8]} missing")
        if row["source"] in AI_SOURCES and parent_id in by_id:
            parent = json.loads(by_id[parent_id]["rows_json"])
            for change in diff_grids(parse_grid(parent), grid):
                before, after = change.before, change.after
                if before not in ALLOWED_AI_TILES or after not in ALLOWED_AI_TILES:
                    failures.append(
                        f"AI version {vid} changed a protected tile {before!r}->{after!r}"
                    )
    for session in conn.execute(
        "SELECT session_id, current_version_id FROM design_sessions"
    ).fetchall():
        current = session["current_version_id"]
        if current and (current not in by_id or by_id[current]["session_id"] != session[0]):
            failures.append(f"session {session[0][:8]} current version not in its versions")
    return failures


def check_idempotency(conn: sqlite3.Connection) -> list[str]:
    stuck = conn.execute(
        "SELECT scope, idempotency_key, created_at FROM idempotency_keys "
        "WHERE status = 'in_progress' AND created_at <= strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)",
        (f"-{int(STUCK_KEY_SECONDS)} seconds",),
    ).fetchall()
    return [f"idempotency key stuck in_progress: scope={row['scope']}" for row in stuck]


def check_surveys(conn: sqlite3.Connection) -> list[str]:
    seen: dict[str, int] = {}
    for row in conn.execute(
        "SELECT payload_json FROM study_records WHERE record_type = 'survey'"
    ).fetchall():
        response_id = json.loads(row["payload_json"]).get("responseId")
        if response_id:
            seen[response_id] = seen.get(response_id, 0) + 1
    return [f"survey responseId stored {n} times" for n in seen.values() if n > 1]


def check_audit_append_only(conn: sqlite3.Connection, snapshot: dict[str, Any]) -> list[str]:
    if not snapshot:
        return []
    count = conn.execute(
        "SELECT COUNT(*) FROM audit_events WHERE id <= ?", (snapshot["auditMaxId"],)
    ).fetchone()[0]
    if count != snapshot["auditCount"]:
        return [f"audit_events rows deleted: {snapshot['auditCount']} -> {count}"]
    return []


def check_mock_log(run: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    if run["llm"] != "mock":
        return [], {}
    log = _get_json(f"{run['mockOrigin']}/__mock/log")
    failures: list[str] = []
    tasks: dict[str, int] = {}
    for entry in log:
        task, provider = entry.get("task"), entry["provider"]
        tasks[f"{provider}:{task}"] = tasks.get(f"{provider}:{task}", 0) + 1
        if not entry["keyMatchesProvider"]:
            failures.append(f"request {entry['id']} to {provider} used another provider's key")
        if task is None:
            failures.append(f"request {entry['id']} to {provider} had an unrecognised schema")
            continue
        if (provider == "deepseek") != (task in DEEPSEEK_TASKS):
            failures.append(f"model isolation: task {task} was sent to {provider}")
        if provider == "kimi":
            text = json.dumps(entry.get("messages"), ensure_ascii=False)
            leaked = [marker for marker in DG_ONLY_MARKERS if marker in text]
            if leaked:
                failures.append(f"DG-only fields reached co-creation prompt: {leaked}")
    return failures, {"llmRequests": tasks}


def check_exports(run: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    with urllib.request.urlopen(f"{run['origin']}/export/matchmaking-research.jsonl") as resp:
        body = resp.read().decode("utf-8")
    for line in filter(None, body.splitlines()):
        record = json.loads(line)
        for survey in record.get("surveys") or []:
            if survey.get("entrySource") == "standalone":
                failures.append("standalone survey leaked into matchmaking export")
        for session in (record.get("cocreationSessions") or {}).values():
            if isinstance(session, dict) and session.get("isDemo"):
                failures.append("demo session leaked into matchmaking export")
    for kind, value in _secret_values(run).items():
        if value in body:
            failures.append(f"matchmaking export leaks secret kind {kind}")
    return failures


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def _snapshot_path(run: dict[str, Any]) -> Path:
    return Path(run["runDir"]) / "oracle_snapshot.json"


def snapshot(run: dict[str, Any]) -> dict[str, Any]:
    with read_only_db(run) as conn:
        row = conn.execute("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM audit_events").fetchone()
    data = {"auditCount": row[0], "auditMaxId": row[1], "at": time.time()}
    _snapshot_path(run).write_text(json.dumps(data), encoding="utf-8")
    return data


def check(run: dict[str, Any], scenario: str, expect_5xx: int) -> dict[str, Any]:
    snap_path = _snapshot_path(run)
    snap = json.loads(snap_path.read_text(encoding="utf-8")) if snap_path.exists() else {}
    failures: list[str] = []
    failures += check_server_log(run, expect_5xx)
    with read_only_db(run) as conn:
        failures += check_versions(conn)
        failures += check_idempotency(conn)
        failures += check_surveys(conn)
        failures += check_audit_append_only(conn, snap)
        info: dict[str, Any] = {
            "sessions": conn.execute("SELECT COUNT(*) FROM design_sessions").fetchone()[0],
            "versions": conn.execute("SELECT COUNT(*) FROM level_versions").fetchone()[0],
        }
    mock_failures, mock_info = check_mock_log(run)
    failures += mock_failures
    failures += check_exports(run)
    info.update(mock_info)
    result = {"scenario": scenario, "ok": not failures, "failures": failures, "info": info}
    with open(Path(run["runDir"]) / "oracles.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(result, ensure_ascii=False) + "\n")
    return result


def probe_health(run: dict[str, Any], seconds: float) -> dict[str, Any]:
    """Sample /health at 4 Hz; a blocked event loop shows up as high latency."""
    samples: list[float] = []
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        started = time.monotonic()
        try:
            urllib.request.urlopen(f"{run['origin']}/health", timeout=10).read()
            samples.append((time.monotonic() - started) * 1000)
        except Exception:  # noqa: BLE001 - a failed probe counts as a 10 s stall
            samples.append(10_000.0)
        time.sleep(max(0.0, 0.25 - (time.monotonic() - started)))
    ordered = sorted(samples)
    p95 = ordered[int(len(ordered) * 0.95) - 1] if ordered else 0.0
    return {
        "samples": len(samples),
        "p50Ms": round(statistics.median(ordered), 1) if ordered else 0.0,
        "p95Ms": round(p95, 1),
        "maxMs": round(max(ordered), 1) if ordered else 0.0,
        "ok": p95 <= 300.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="E2E oracles")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("snapshot")
    check_cmd = sub.add_parser("check")
    check_cmd.add_argument("--scenario", default="adhoc")
    check_cmd.add_argument("--expect-5xx", type=int, default=0)
    probe = sub.add_parser("probe-health")
    probe.add_argument("--seconds", type=float, default=10.0)
    args = parser.parse_args()

    run = load_current()
    if args.command == "snapshot":
        result = snapshot(run)
    elif args.command == "check":
        result = check(run, args.scenario, args.expect_5xx)
    else:
        result = probe_health(run, args.seconds)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
