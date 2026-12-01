"""OpenAI-compatible mock LLM server for browser E2E runs.

Endpoints (bind to 127.0.0.1 only):
  POST /{provider}/chat/completions   provider in {deepseek, kimi}
  POST /__mock/next    queue a one-shot fault or reply: {"task": "<task>|*", "fault": "..."}
                       or {"task": "...", "reply": {...}}; optional "provider", "times"
  GET  /__mock/log     every request: provider, task, fault, status, latency, key match
  POST /__mock/reset   clear queue and log
  GET  /__mock/level   a fresh solvable 12x10 demo level (fake Unity draft regeneration)
  GET  /__mock/health

Faults: "http:<status>", "bad_json", "schema_violation", "empty", "slow:<seconds>",
"hang" (sleeps past any client timeout).

Each request's API key is compared with the key configured for that provider, so
the isolation check can prove DeepSeek and Kimi credentials never cross.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from server.core.generator import generate_demo_level

from tests.e2e_browser.harness import llm_responders as responders

PROVIDERS = ("deepseek", "kimi")


@dataclass
class QueuedAction:
    task: str
    provider: str | None
    fault: str | None
    reply: dict[str, Any] | None
    times: int = 1


@dataclass
class MockState:
    keys: dict[str, str]
    queue: list[QueuedAction] = field(default_factory=list)
    log: list[dict[str, Any]] = field(default_factory=list)

    def take(self, provider: str, task: str) -> QueuedAction | None:
        for action in self.queue:
            if action.task not in (task, "*"):
                continue
            if action.provider not in (None, provider):
                continue
            action.times -= 1
            if action.times <= 0:
                self.queue.remove(action)
            return action
        return None


def _fingerprint(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()[:12] if secret else ""


def _completion(model: str, content: str | None) -> dict[str, Any]:
    choices = (
        []
        if content is None
        else [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ]
    )
    return {
        "id": f"mock-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": choices,
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def create_mock_app(keys: dict[str, str]) -> FastAPI:
    state = MockState(keys=keys)
    app = FastAPI(title="E2E mock LLM")
    # The fake Unity host page fetches /__mock/level cross-origin.
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"])

    @app.get("/__mock/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "queued": len(state.queue), "requests": len(state.log)}

    @app.get("/__mock/log")
    async def get_log() -> list[dict[str, Any]]:
        return state.log

    @app.post("/__mock/reset")
    async def reset() -> dict[str, bool]:
        state.queue.clear()
        state.log.clear()
        return {"ok": True}

    @app.post("/__mock/next")
    async def queue_next(request: Request) -> dict[str, Any]:
        body = await request.json()
        task = str(body.get("task") or "*")
        if task != "*" and task not in responders.TASKS:
            raise HTTPException(400, f"unknown task {task!r}; known: {responders.TASKS}")
        if not body.get("fault") and not isinstance(body.get("reply"), dict):
            raise HTTPException(400, "provide 'fault' or an object 'reply'")
        state.queue.append(
            QueuedAction(
                task=task,
                provider=body.get("provider"),
                fault=body.get("fault"),
                reply=body.get("reply"),
                times=max(1, int(body.get("times") or 1)),
            )
        )
        return {"ok": True, "queued": len(state.queue)}

    @app.get("/__mock/level")
    async def demo_level() -> dict[str, Any]:
        level = await asyncio.to_thread(generate_demo_level)
        return {"rows": list(level.rows)}

    @app.post("/{provider}/chat/completions")
    async def chat_completions(provider: str, request: Request) -> Any:
        if provider not in PROVIDERS:
            raise HTTPException(404, "unknown provider")
        started = time.monotonic()
        body = await request.json()
        messages = body.get("messages") or []
        auth = request.headers.get("authorization", "")
        supplied_key = auth.partition(" ")[2]
        entry: dict[str, Any] = {
            "id": len(state.log) + 1,
            "provider": provider,
            "model": body.get("model"),
            "keyMatchesProvider": supplied_key == state.keys.get(provider, ""),
            "keyFingerprint": _fingerprint(supplied_key),
            "fault": None,
            # Kept for leak/isolation checks; contains only synthetic test content.
            "messages": messages,
        }
        state.log.append(entry)
        try:
            schema = responders.extract_schema(messages, body.get("response_format"))
            task = responders.classify_task(schema)
        except (responders.UnknownTaskError, ValueError) as exc:
            entry.update({"task": None, "status": 422, "error": str(exc)})
            return JSONResponse({"error": {"message": str(exc)}}, status_code=422)
        entry["task"] = task

        action = state.take(provider, task)
        fault = action.fault if action is not None else None
        entry["fault"] = fault or ("scripted_reply" if action is not None else None)
        kind, _, arg = (fault or "").partition(":")
        if kind == "http":
            entry.update({"status": int(arg or 500), "latencyMs": 0})
            return JSONResponse(
                {"error": {"message": f"mock fault {fault}", "type": "mock"}},
                status_code=int(arg or 500),
            )
        if kind == "hang":
            await asyncio.sleep(3600)
        if kind == "slow":
            await asyncio.sleep(float(arg or 5))

        content: str | None
        if kind == "bad_json":
            content = "{not json"
        elif kind == "schema_violation":
            content = json.dumps({"unexpected": True})
        elif kind == "empty":
            content = None
        elif kind not in ("", "slow"):
            raise HTTPException(400, f"unknown fault {fault!r}")
        elif action is not None and action.reply is not None:
            content = json.dumps(action.reply, ensure_ascii=False)
        else:
            reply = responders.respond(task, responders.extract_payload(messages), schema)
            content = json.dumps(reply, ensure_ascii=False)

        entry.update({"status": 200, "latencyMs": round((time.monotonic() - started) * 1000)})
        return _completion(str(body.get("model") or "mock"), content)

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--keys-file", required=True, help="JSON {deepseek: key, kimi: key}")
    args = parser.parse_args()
    with open(args.keys_file, encoding="utf-8") as fh:
        keys = json.load(fh)
    uvicorn.run(
        create_mock_app(keys), host="127.0.0.1", port=args.port, log_level="warning"
    )


if __name__ == "__main__":
    main()
