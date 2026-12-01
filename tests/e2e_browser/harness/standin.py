"""Unity stand-in CLI: performs the HTTP calls the Unity client makes, in Unity's order.

State (match id, player tokens, session ids, integration tokens) is kept in
<run>/standin.json so later commands can continue the same match. Every command prints
JSON; tokens are never printed (host URLs carry them only in the URL fragment).

    python -m tests.e2e_browser.harness.standin match [--language en]
        Create a room, join it, ready both players, run DG for both, record both drafts.
    python -m tests.e2e_browser.harness.standin formal --player 1 [--language en]
        Create player N's formal co-creation session.
    python -m tests.e2e_browser.harness.standin host-url --player 1
        The fake-host URL that opens player N's lab (tokens only in the URL fragment).
    python -m tests.e2e_browser.harness.standin challenge --player 1
        Read player N's finalized Stage via the integration API and submit it.
    python -m tests.e2e_browser.harness.standin result --player 2 --outcome completed|timed_out
    python -m tests.e2e_browser.harness.standin survey-url --phase pre|post --player 1
    python -m tests.e2e_browser.harness.standin room --player 1
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from server.core.generator import generate_demo_level
from server.core.solver import solve_min_steps

from tests.e2e_browser.harness.stack import load_current

DG_ANSWERS = {
    "firstMovePreference": "observe_then_decide",
    "pushPlanningPreference": "consider_order",
    "spacePreference": "connected_areas",
    "routeRhythmPreference": "occasional_detours",
}


class StandinError(RuntimeError):
    pass


class Standin:
    def __init__(self, run: dict[str, Any]) -> None:
        self.run = run
        self.path = Path(run["runDir"]) / "standin.json"
        self.state: dict[str, Any] = (
            json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        )

    def save(self) -> None:
        self.path.write_text(json.dumps(self.state, indent=2), encoding="utf-8")

    def call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        request = urllib.request.Request(
            f"{self.run['origin']}{path}",
            data=None if body is None else json.dumps(body).encode("utf-8"),
            method=method,
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                return json.loads(response.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:400]
            raise StandinError(f"{method} {path} -> {exc.code}: {detail}") from exc

    def player(self, number: int) -> dict[str, Any]:
        players = self.state.get("players") or {}
        if str(number) not in players:
            raise StandinError("no match yet: run `standin match` first")
        return players[str(number)]

    def player_headers(self, number: int) -> dict[str, str]:
        return {"X-Player-Token": self.player(number)["playerToken"]}

    # ---- commands ----

    def match(self, language: str) -> dict[str, Any]:
        tag = uuid.uuid4().hex[:6]
        created = self.call(
            "POST", "/online/rooms", {"studySessionId": f"e2e-p1-{tag}", "menuStartedFlow": True}
        )
        joined = self.call(
            "POST",
            "/online/rooms/join",
            {
                "roomCode": created["roomCode"],
                "studySessionId": f"e2e-p2-{tag}",
                "menuStartedFlow": True,
            },
        )
        self.state = {
            "matchId": created["matchId"],
            "roomCode": created["roomCode"],
            "players": {
                "1": {"playerToken": created["playerToken"], "studySessionId": f"e2e-p1-{tag}"},
                "2": {"playerToken": joined["playerToken"], "studySessionId": f"e2e-p2-{tag}"},
            },
        }
        match_id = created["matchId"]
        for number in (1, 2):
            self.call(
                "POST",
                f"/online/rooms/{match_id}/ready",
                {"ready": True},
                self.player_headers(number),
            )
            dg = self.call("POST", "/dg/guide/summary", {**DG_ANSWERS, "language": language})
            self.call(
                "POST",
                f"/online/rooms/{match_id}/draft",
                {
                    "finalDifficulty": dg["recommendedDifficulty"],
                    "finalLayout": dg["recommendedLayout"],
                    "q1Answer": DG_ANSWERS["firstMovePreference"],
                    "q2Answer": DG_ANSWERS["pushPlanningPreference"],
                    "q3Answer": DG_ANSWERS["spacePreference"],
                    "q4Answer": DG_ANSWERS["routeRhythmPreference"],
                    "aiReflection": dg["summary"],
                    "aiRecommendedDifficulty": dg["recommendedDifficulty"],
                    "aiRecommendedLayout": dg["recommendedLayout"],
                    "aiRecommendationSource": "llm",
                },
                self.player_headers(number),
            )
        self.save()
        return {"matchId": match_id, "roomCode": created["roomCode"], "playersReady": 2}

    def formal(self, number: int, language: str) -> dict[str, Any]:
        self.player(number)
        rows = list(generate_demo_level().rows)
        created = self.call(
            "POST",
            "/api/sessions",
            {
                "rows": rows,
                "initialDraftMethod": "description_generation",
                "language": language,
                "idempotencyKey": f"e2e-formal-{number}-{uuid.uuid4().hex[:8]}",
                "matchId": self.state["matchId"],
                "playerNumber": number,
            },
        )
        fragment = urlencode(
            {
                "launch": created["launchUrl"],
                "sid": created["sessionId"],
                "itok": created["integrationToken"],
                "mock": self.run.get("mockOrigin") or "",
            },
            quote_via=quote,
        )
        self.player(number).update(
            {
                "sessionId": created["sessionId"],
                "integrationToken": created["integrationToken"],
                # One-time bootstrap link; kept only in the git-ignored run directory.
                "hostUrl": f"{self.run['urls']['game']}#{fragment}",
            }
        )
        self.save()
        return {
            "player": number,
            "sessionId": created["sessionId"],
            "next": f"standin host-url --player {number}, then open it in this player's browser",
        }

    def host_url(self, number: int) -> dict[str, Any]:
        url = self.player(number).get("hostUrl")
        if not url:
            raise StandinError(f"player {number} has no formal session yet")
        return {"openInBrowser": url}

    def integration(self, number: int) -> dict[str, Any]:
        player = self.player(number)
        return self.call(
            "GET",
            f"/api/integrations/sessions/{player['sessionId']}",
            headers={"Authorization": f"Bearer {player['integrationToken']}"},
        )

    def challenge(self, number: int) -> dict[str, Any]:
        status = self.integration(number)
        rows = status.get("finalRows") or status.get("rows")
        if not rows:
            raise StandinError(f"player {number} has no finalized Stage yet: {sorted(status)}")
        result = self.call(
            "POST",
            f"/online/rooms/{self.state['matchId']}/challenge",
            {"rows": rows},
            self.player_headers(number),
        )
        return {"player": number, "roomStatus": result.get("status")}

    def result(self, number: int, outcome: str) -> dict[str, Any]:
        room = self.call(
            "GET", f"/online/rooms/{self.state['matchId']}", headers=self.player_headers(number)
        )
        opponent_rows = _opponent_rows(room, number)
        minimum = solve_min_steps(opponent_rows, deadline_seconds=5.0).solution_steps
        moves = minimum + 4 if outcome == "completed" else minimum // 2
        result = self.call(
            "POST",
            f"/online/rooms/{self.state['matchId']}/result",
            {
                "durationSeconds": 21.5 if outcome == "completed" else 30.0,
                "moveCount": moves,
                "minimumMoves": minimum,
                "restartCount": 1,
                "outcome": outcome,
            },
            self.player_headers(number),
        )
        return {"player": number, "outcome": outcome, "roomStatus": result.get("status")}

    def room(self, number: int) -> dict[str, Any]:
        return self.call(
            "GET", f"/online/rooms/{self.state['matchId']}", headers=self.player_headers(number)
        )

    def survey_url(self, phase: str, number: int) -> dict[str, Any]:
        player = self.player(number)
        params = {"type": phase, "source": "unity", "studySessionId": player["studySessionId"]}
        if phase == "post":
            params.update(
                {
                    "matchId": self.state["matchId"],
                    "roomCode": self.state["roomCode"],
                    "playerNumber": str(number),
                }
            )
        return {"openInBrowser": f"{self.run['urls']['survey']}?{urlencode(params)}"}


def _opponent_rows(room: dict[str, Any], number: int) -> list[str]:
    for player in room.get("players") or []:
        if int(player.get("playerNumber") or 0) != number and player.get("challengeRows"):
            return list(player["challengeRows"])
    raise StandinError("opponent has not submitted a challenge yet")


def main() -> None:
    parser = argparse.ArgumentParser(description="Unity stand-in")
    sub = parser.add_subparsers(dest="command", required=True)
    m = sub.add_parser("match")
    m.add_argument("--language", default="en", choices=("en", "zh-CN"))
    f = sub.add_parser("formal")
    f.add_argument("--player", type=int, choices=(1, 2), required=True)
    f.add_argument("--language", default="en", choices=("en", "zh-CN"))
    c = sub.add_parser("challenge")
    c.add_argument("--player", type=int, choices=(1, 2), required=True)
    r = sub.add_parser("result")
    r.add_argument("--player", type=int, choices=(1, 2), required=True)
    r.add_argument("--outcome", choices=("completed", "timed_out"), default="completed")
    s = sub.add_parser("survey-url")
    s.add_argument("--phase", choices=("pre", "post"), required=True)
    s.add_argument("--player", type=int, choices=(1, 2), required=True)
    h = sub.add_parser("host-url")
    h.add_argument("--player", type=int, choices=(1, 2), required=True)
    g = sub.add_parser("room")
    g.add_argument("--player", type=int, choices=(1, 2), required=True)
    args = parser.parse_args()

    standin = Standin(load_current())
    try:
        if args.command == "match":
            out = standin.match(args.language)
        elif args.command == "formal":
            out = standin.formal(args.player, args.language)
        elif args.command == "challenge":
            out = standin.challenge(args.player)
        elif args.command == "result":
            out = standin.result(args.player, args.outcome)
        elif args.command == "host-url":
            out = standin.host_url(args.player)
        elif args.command == "survey-url":
            out = standin.survey_url(args.phase, args.player)
        else:
            out = standin.room(args.player)
    except StandinError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
