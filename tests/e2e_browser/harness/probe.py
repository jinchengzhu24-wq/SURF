"""Scripted co-creation probe against the running stack (mock or live LLM).

    python -m tests.e2e_browser.harness.probe [--language en|zh-CN] [--max-llm-turns N]

Drives a demo session over HTTP exactly like the workbench does: opening assessment,
ordinary chat, a change request through Policy-2 A/B discovery, choice, an alternative
offer, execution, a challenge with a reason, a manual edit review, and a translation.
Each step records HTTP status, latency, the server's X-LLM-Attempts-Used,
and the visible assistant text, so a live run shows retries, slow steps, and reply
quality. Results go to <run>/probe-<language>.jsonl and a summary is printed.

Retryable LLM failures (e.g. 422 BINARY_PREFLIGHT_NOT_FOUND, 503) are retried once with
the same idempotency key, like the workbench's retry button. The probe stops when it has
used --max-llm-turns server steps that call the model (default 12; retries count),
keeping paid live runs bounded.
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
import uuid
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from server.core.solver import solve_min_steps

from tests.e2e_browser.harness.stack import load_current

MESSAGES = {
    "en": {
        "chat": "What do you think about the route in this layout?",
        "change": "Please simplify the middle area, it feels cramped",
        "alternative": "Show me a different option",
        "challenge": "I disagree with this change",
        "reason": "The obstacle near the targets is what makes the puzzle interesting",
    },
    "zh-CN": {
        "chat": "你觉得这个布局的路线怎么样？",
        "change": "请把中间区域简化一点，感觉太挤了",
        "alternative": "给我换一个方案",
        "challenge": "我不同意这个修改",
        "reason": "目标附近的障碍才是这个谜题有意思的地方",
    },
}


class Probe:
    def __init__(self, run: dict[str, Any], language: str, max_llm_turns: int) -> None:
        self.run = run
        self.language = language
        self.max_llm_turns = max_llm_turns
        self.llm_turns = 0
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        self.out = Path(run["runDir"]) / f"probe-{language}.jsonl"
        self.steps: list[dict[str, Any]] = []
        self.sid = ""
        self.version = ""
        self.session: dict[str, Any] = {}

    # ---- transport ----

    def call(
        self, step: str, method: str, path: str, body: Any = None, *, llm: bool = False
    ) -> dict[str, Any] | None:
        """One API step. Retryable LLM failures are retried once with the same request body
        (same idempotency key), mirroring the workbench's retry button."""
        attempts = 2 if llm else 1
        for attempt in range(1, attempts + 1):
            label = step if attempt == 1 else f"{step} (retry)"
            if llm and self.llm_turns >= self.max_llm_turns:
                self._record(label, None, 0.0, {}, note="skipped: LLM turn budget reached")
                return None
            if llm:
                self.llm_turns += 1
            status, payload = self._send(label, method, path, body)
            if status == 200:
                if isinstance(payload, dict) and "sessionId" in payload:
                    self.session = payload
                    self.version = payload.get("currentVersionId") or self.version
                return payload
            retryable = isinstance(payload, dict) and bool(payload.get("retryable"))
            if not retryable:
                return None
        return None

    def _send(
        self, label: str, method: str, path: str, body: Any
    ) -> tuple[int | None, dict[str, Any] | None]:
        request = urllib.request.Request(
            f"{self.run['origin']}{path}",
            data=None if body is None else json.dumps(body).encode("utf-8"),
            method=method,
            headers={"Content-Type": "application/json"},
        )
        started = time.monotonic()
        try:
            with self.opener.open(request, timeout=180) as response:
                status, headers = response.status, dict(response.headers)
                payload = json.loads(response.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            status, headers = exc.code, dict(exc.headers)
            payload = json.loads(exc.read().decode("utf-8") or "{}")
        except TimeoutError:
            self._record(label, None, time.monotonic() - started, {}, note="client timeout 180s")
            return None, None
        self._record(label, status, time.monotonic() - started, headers, payload=payload)
        return status, payload

    def _record(
        self,
        step: str,
        status: int | None,
        elapsed: float,
        headers: dict[str, str],
        *,
        payload: Any = None,
        note: str = "",
    ) -> None:
        entry: dict[str, Any] = {
            "step": step,
            "status": status,
            "seconds": round(elapsed, 2),
            "llmAttempts": headers.get("X-LLM-Attempts-Used") or headers.get("x-llm-attempts-used"),
            "note": note,
        }
        if isinstance(payload, dict):
            if status != 200:
                entry["error"] = {k: payload.get(k) for k in ("code", "message", "retryable")}
            turns = payload.get("turns") or []
            last = turns[-1] if turns else None
            if last and last.get("role") == "assistant":
                guidance = last.get("guidance") or {}
                entry["assistant"] = str(last.get("content") or "")[:400]
                entry["replyType"] = guidance.get("replyType") or guidance.get("move")
                question = guidance.get("proposalQuestion")
                if question:
                    entry["question"] = question.get("question")
                    entry["choices"] = [c.get("label") for c in question.get("choices") or []]
                offer = guidance.get("proposalOffer")
                if isinstance(offer, dict):
                    entry["offer"] = offer.get("summary")
        self.steps.append(entry)
        with open(self.out, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def send(self, step: str, content: str, **extra: Any) -> dict[str, Any] | None:
        body = {
            "content": content,
            "baseVersionId": self.version,
            "idempotencyKey": f"probe-{uuid.uuid4().hex[:12]}",
            **extra,
        }
        return self.call(step, "POST", f"/api/sessions/{self.sid}/messages", body, llm=True)

    # ---- scenario ----

    def run_all(self) -> None:
        text = MESSAGES[self.language]
        created = self.call(
            "create_demo",
            "POST",
            "/api/demo-sessions",
            {"language": self.language, "idempotencyKey": f"probe-{uuid.uuid4().hex[:12]}"},
        )
        if not created:
            return
        self.sid = created["sessionId"]
        fragment = parse_qs(urlparse(created["launchUrl"]).fragment)
        self.call(
            "browser_access",
            "POST",
            f"/api/sessions/{self.sid}/browser-access",
            {"bootstrapToken": fragment["bootstrap"][0]},
        )
        if not self.call(
            "lock_language",
            "PATCH",
            f"/api/sessions/{self.sid}/language",
            {"language": self.language},
        ):
            return
        self.call(
            "stage_opening",
            "POST",
            f"/api/sessions/{self.sid}/versions/{self.version}/assessments",
            {"idempotencyKey": f"probe-{uuid.uuid4().hex[:12]}"},
            llm=True,
        )
        self.send("ordinary_chat", text["chat"])
        asked = self.send("change_request", text["change"])
        question = _latest(asked, "proposalQuestion")
        if question:
            planned = self.call(
                "choose_a",
                "POST",
                f"/api/sessions/{self.sid}/proposal-discovery/choices",
                {
                    "topicId": question["topicId"],
                    "questionId": question["questionId"],
                    "choiceId": question["choices"][0]["choiceId"],
                    "baseVersionId": self.version,
                    "idempotencyKey": f"probe-{uuid.uuid4().hex[:12]}",
                },
                llm=True,
            )
            offer_turn = _latest_turn(planned, "proposalOffer")
            # Alternatives are refused once a challenge disagreement is active, so ask first.
            alternative = self.send(
                "alternative", text["alternative"], action="alternative_revision"
            )
            offer_turn = _latest_turn(alternative, "proposalOffer") or offer_turn
            if offer_turn:
                executed = self.send(
                    "execute_offer",
                    "Draft it",
                    action="execute_revision",
                    sourceTurnId=offer_turn["turnId"],
                )
                if executed and executed.get("proposals"):
                    proposal = executed["proposals"][-1]
                    challenged = self.send(
                        "challenge", text["challenge"], action="challenge_revision",
                        proposalId=proposal["proposalId"],
                    )
                    state = (_latest_turn(challenged, "challengeState") or {}).get("guidance", {})
                    challenge_id = (state.get("challengeState") or {}).get("challengeId")
                    if challenge_id:
                        self.send(
                            "challenge_reason",
                            text["reason"],
                            action="continue_challenge",
                            challengeId=challenge_id,
                        )
        self._manual_edit()
        # Mirror the workbench (translationQueue.ts): assistant turns only, batches of 8.
        target = "zh-CN" if self.language == "en" else "en"
        turn_ids = [
            t["turnId"] for t in self.session.get("turns") or [] if t.get("role") == "assistant"
        ]
        for index in range(0, len(turn_ids), 8):
            self.call(
                f"translate_{index // 8 + 1}",
                "POST",
                f"/api/sessions/{self.sid}/translations/{target}",
                {"turnIds": turn_ids[index : index + 8]},
                llm=True,
            )

    def _manual_edit(self) -> None:
        self.call("refresh_for_edit", "GET", f"/api/sessions/{self.sid}")
        current = self.session.get("currentVersionId")
        rows = next(
            (v["rows"] for v in self.session.get("versions") or [] if v["versionId"] == current),
            None,
        )
        if not rows:
            return
        edited = _add_solvable_wall(rows)
        if edited is None:
            self._record("manual_edit", None, 0.0, {}, note="no solvable single-wall edit")
            return
        saved = self.call(
            "manual_save",
            "POST",
            f"/api/sessions/{self.sid}/versions",
            {
                "rows": edited,
                "baseVersionId": current,
                "idempotencyKey": f"probe-{uuid.uuid4().hex[:12]}",
                "summary": "Probe manual wall",
            },
        )
        if saved:
            self.call(
                "manual_review",
                "POST",
                f"/api/sessions/{self.sid}/versions/{self.version}/assessments",
                {"idempotencyKey": f"probe-{uuid.uuid4().hex[:12]}"},
                llm=True,
            )


def _latest_turn(payload: dict[str, Any] | None, guidance_key: str) -> dict[str, Any] | None:
    for turn in reversed((payload or {}).get("turns") or []):
        if (turn.get("guidance") or {}).get(guidance_key):
            return turn
    return None


def _latest(payload: dict[str, Any] | None, guidance_key: str) -> Any:
    turn = _latest_turn(payload, guidance_key)
    return (turn or {}).get("guidance", {}).get(guidance_key)


def _add_solvable_wall(rows: list[str]) -> list[str] | None:
    for r in range(len(rows) - 2, 0, -1):
        for c in range(len(rows[r]) - 2, 0, -1):
            if rows[r][c] != ".":
                continue
            candidate = list(rows)
            candidate[r] = rows[r][:c] + "#" + rows[r][c + 1 :]
            try:
                solve_min_steps(candidate, deadline_seconds=2.0)
            except Exception:  # noqa: BLE001 - unsolvable candidates are skipped
                continue
            return candidate
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Scripted co-creation probe")
    parser.add_argument("--language", choices=("en", "zh-CN"), default="en")
    parser.add_argument("--max-llm-turns", type=int, default=12)
    args = parser.parse_args()
    probe = Probe(load_current(), args.language, args.max_llm_turns)
    probe.run_all()
    for step in probe.steps:
        flag = "OK " if step["status"] == 200 else "ERR"
        print(
            f"{flag} {step['step']:<18} {step['status']!s:<4} {step['seconds']:>6}s "
            f"attempts={step['llmAttempts'] or '-'} {step.get('replyType') or ''} "
            f"{step.get('error') or step.get('note') or ''}"
        )
    print(f"LLM-calling steps used: {probe.llm_turns}; details: {probe.out}")


if __name__ == "__main__":
    main()
