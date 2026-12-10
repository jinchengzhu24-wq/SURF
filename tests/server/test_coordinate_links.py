"""Map links are derived by the server and can never fail a reply or a translation.

REPLY_RELIABILITY.md 「回复与地图事实」: the model no longer emits `coordinateLinks` or
`coordinateLinkTexts`. The server derives links from the validated body, a translated body
inherits the source turn's links by map label, and any failure in this optional component
is logged and audited instead of retrying the model.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from server.application.sessions.read_model.projections import sanitize_turn_guidance
from server.core.clock import FakeClock
from server.core.grid import parse_grid
from server.llm import grounding
from server.llm.grounding import (
    coordinate_link_stats,
    extract_coordinate_links,
    find_push_route,
    find_walk_route,
    project_coordinate_links,
    safe_extract_coordinate_links,
)
from server.llm.pipelines.chat import ChatPipeline
from server.llm.prompts.chat import build_chat_messages
from server.llm.prompts.translation import build_translation_messages, is_plain_translation_batch
from server.llm.schemas import (
    OrdinaryChatReplyPayload,
    StageOpeningPayload,
    TranslatedTurnItemPayload,
)
from server.persistence.database import load_json
from server.tools.reliability_report import render_text, summarize
from tests.conftest import (
    BASE_ROWS,
    FakeLLMTransport,
    make_chat_json,
    make_routing_json,
)
from tests.server.test_policy2_lifecycle_regressions import _bootstrap_formal_stage1

# P (3,3), B1 (3,6), B2 (8,5), T1 (5,7) inside a water pocket open to the south, T2 (8,10).
ROWS = [
    "############",
    "#..........#",
    "#.p..s.....#",
    "#....@@@...#",
    "#....@t@...#",
    "#....@.@...#",
    "#..........#",
    "#...s....t.#",
    "#..........#",
    "############",
]


def _ends(link: dict[str, Any]) -> tuple[tuple[int, int], tuple[int, int]]:
    return (
        (link["from"]["row"], link["from"]["column"]),
        (link["to"]["row"], link["to"]["column"]),
    )


def _kinds(body: str, rows: list[str] | None = None) -> list[tuple[str, str]]:
    return [
        (link["kind"], link["text"]) for link in extract_coordinate_links(body, rows or ROWS)
    ]


B2_TO_T2 = {
    "text": "B2 to T2",
    "from": {"row": 8, "column": 5},
    "to": {"row": 8, "column": 10},
    "kind": "push",
    "path": [[8, 5], [8, 6], [8, 7], [8, 8], [8, 9], [8, 10]],
}


def _chat_payload(message: str, **extra: Any) -> dict[str, Any]:
    return {
        "assistantMessage": message,
        "move": "offer_perspective",
        "intentDecision": {"classification": "none", "claims": [], "cardText": ""},
        "intentConfidence": None,
        "uiCues": [],
        **extra,
    }


def test_link_text_is_the_span_between_the_two_anchors() -> None:
    body = "你可以从 P 走到 B2，然后把 B2 推到 T2，这样右下角就完成了。"
    links = extract_coordinate_links(body, ROWS)
    assert [link["text"] for link in links] == ["P 走到 B2", "B2 推到 T2"]
    assert [_ends(link) for link in links] == [((3, 3), (8, 5)), ((8, 5), (8, 10))]
    # Every link text is a verbatim substring the browser can underline.
    assert all(link["text"] in body for link in links)

    coords = extract_coordinate_links("从 (3,3) 走到 (8,5) 这条路很宽敞。", ROWS)
    assert [link["text"] for link in coords] == ["(3,3) 走到 (8,5)"]


def test_repeated_phrase_is_linked_once_and_limit_is_respected() -> None:
    body = "Push B2 to T2 first. Later you push B2 to T2 again."
    links = extract_coordinate_links(body, ROWS)
    assert [link["text"] for link in links] == ["B2 to T2"]
    assert extract_coordinate_links(body, ROWS, limit=0) == []


def test_no_link_without_two_anchors_and_a_connector() -> None:
    assert extract_coordinate_links("P 和 B1 都在上方，而 T1 被水围住。", ROWS) == []
    assert extract_coordinate_links("B1 is beside the water.", ROWS) == []
    assert extract_coordinate_links("", ROWS) == []


def test_walk_and_push_links_carry_a_verified_route() -> None:
    walk, push = extract_coordinate_links("Walk from P to B2, then push B2 to T2.", ROWS)
    assert (walk["kind"], walk["text"]) == ("walk", "P to B2")
    assert walk["path"][0] == [3, 3] and walk["path"][-1] == [8, 5]
    assert push == B2_TO_T2
    # Chinese word order puts the verb between the two labels.
    assert _kinds("你可以从 P 走到 B2，然后把 B2 推到 T2。") == [
        ("walk", "P 走到 B2"),
        ("push", "B2 推到 T2"),
    ]
    # A label with its own coordinate is one anchor, and stays inside the link text.
    assert _kinds("B1 (3,6) 推到 T1 (5,7) 需要从下方进入。") == [
        ("push", "B1 (3,6) 推到 T1 (5,7)")
    ]
    # A repeated mention is a new anchor: the two links do not swallow each other.
    assert _kinds("Walk from P to B2. B2 goes to T2 if you push B2 to T2.")[0] == (
        "walk",
        "P to B2",
    )


def test_push_route_is_the_real_box_route_not_a_walking_shortcut() -> None:
    # T1 sits in a water pocket that opens to the south only. On foot B1's cell and T1 are
    # 11 steps apart around the pocket; the box has to take the same detour and enter from
    # below, and every step of the route is a legal single push.
    (link,) = extract_coordinate_links("把 B1 推到 T1。", ROWS)
    assert link["kind"] == "push"
    route = [tuple(cell) for cell in link["path"]]
    assert route[0] == (3, 6) and route[-1] == (5, 7) and route[-2] == (6, 7)
    assert all(
        abs(a[0] - b[0]) + abs(a[1] - b[1]) == 1
        for a, b in zip(route, route[1:], strict=False)
    )
    assert all(ROWS[r - 1][c - 1] in ".pst" for r, c in route)
    assert find_push_route(ROWS, (3, 6), (5, 7)) == route

    # A box in a corner cannot be pushed anywhere although the cells are connected on foot.
    cornered = [row for row in ROWS]
    cornered[1] = "#s.........#"
    cornered[2] = "#.p........#"
    assert find_walk_route(cornered, (2, 2), (8, 10)) is not None
    assert find_push_route(cornered, (2, 2), (8, 10)) is None
    assert _kinds("Push B1 to T2.", cornered) == [("locate", "B1 to T2")]
    # The route is the one with the fewest pushes: on this map the fewest player steps
    # would drag the box through a 14-push loop, the shortest box route needs 8.
    looped = [
        " #########  ",
        " #@@@....## ",
        " #@@@.....# ",
        "##.....#..# ",
        "#..#...##s##",
        "#..##...sp.#",
        "##.@@..#.t.#",
        " #.@@..##.##",
        " ##@@....t# ",
        "  ######### ",
    ]
    assert find_push_route(looped, (6, 9), (9, 10)) == [
        (6, 9), (6, 8), (6, 7), (7, 7), (8, 7), (9, 7), (9, 8), (9, 9), (9, 10)
    ]  # fmt: skip
    # The other box is an obstacle, a non-box start has no push route, walls are no goal.
    assert find_push_route(ROWS, (3, 6), (8, 5)) is None
    assert find_push_route(ROWS, (3, 3), (3, 4)) is None
    assert find_push_route(ROWS, (3, 6), (1, 1)) is None


def test_push_route_may_pass_the_start_cell_again() -> None:
    # Mock browser check 2026-12-08: the player cannot get behind B1 until it has been
    # pushed away from the doorway, so the real route goes left first and comes back
    # through the start cell. The workbench must draw this route, not hide the link.
    rows = [
        "  ########  ",
        " ##......## ",
        " #...###@@# ",
        "##....#.@@##",
        "#.......s.t#",
        "#.@@@###.t.#",
        "##@@@.#...##",
        " #@@@.ps..# ",
        " ##......## ",
        "  ########  ",
    ]
    route = find_push_route(parse_grid(rows), (5, 9), (5, 11))
    assert route is not None
    assert route[0] == (5, 9) and route[-1] == (5, 11)
    assert route.count((5, 9)) == 2
    assert route == [(5, c) for c in (9, 8, 7, 6, 5, 6, 7, 8, 9, 10, 11)]


def test_static_and_blocked_wording_only_marks_the_two_places() -> None:
    for body in (
        "B1 到 T1 的距离比较远。",
        "P 到 B1 只隔两格。",
        "T1 到 B1 之间隔着一圈水。",
        "B1 往 T1 方向被水挡住了。",
        "B1 next to T1 looks tight.",
        "The distance from B1 to T1 is long.",
        # A walking or pushing verb does not help when the sentence says it cannot be done.
        "从 P 走不到 T1。",
        "You can't push B1 to T1 directly.",
        "把 B1 推到 T1 的路被水堵住了。",
        "P cannot reach B2 from here.",
    ):
        links = extract_coordinate_links(body, ROWS)
        assert [link["kind"] for link in links] == ["locate"], body
        assert "path" not in links[0], body
    # Live sample 2026-12-08: two anchors on different sides of a comma are often
    # unrelated places, so the pair keeps its link but never draws an arrow.
    for body in (
        "Head past T1 to loop around its northern edge, and reaching T2 takes a while.",
        "P 多次绕到其另一侧调整推力方向，先解决 B1。",
        "Push B2 east first to create space, then maneuver it toward T2.",
    ):
        links = extract_coordinate_links(body, ROWS)
        assert [link["kind"] for link in links] == ["locate"], body
        assert "path" not in links[0], body
    assert _kinds("Push B2 east toward T2.") == [("push", "B2 east toward T2")]
    # A route that does not exist is downgraded, not dropped: the link count stays.
    sealed = [row.replace("#....@.@...#", "#....@@@...#") for row in ROWS]
    assert _kinds("Push B1 to T1.", sealed) == [("locate", "B1 to T1")]
    assert _kinds("Walk from P to T1.", sealed) == [("locate", "P to T1")]


def test_a_link_that_starts_on_a_box_is_never_a_walking_route() -> None:
    # Live sample 2026-12-08: "B1 needs to reach T1" was drawn as a blue walking route
    # starting on the box. A box only moves by being pushed, whatever verb the prose uses.
    for body in ("B2 needs to reach T2.", "B2 must travel to T2.", "B2 需要到达 T2。"):
        (link,) = extract_coordinate_links(body, ROWS)
        assert link["kind"] == "push", body
        assert [tuple(cell) for cell in link["path"]] == [(8, col) for col in range(5, 11)], body
    # No push route: mark the two places, never fall back to a walking route.
    sealed = [row.replace("#....@.@...#", "#....@@@...#") for row in ROWS]
    assert _kinds("B1 needs to reach T1.", sealed) == [("locate", "B1 needs to reach T1")]
    # The player still walks to a box, and away from one: "from B2" names where the
    # player sets off, and nothing in the wording pushes the box.
    assert _kinds("P needs to reach B2.")[0][0] == "walk"
    for body in ("你可以从 B2 走到 T2 看看这段路。", "Walk from B2 over to T2."):
        (link,) = extract_coordinate_links(body, ROWS)
        assert link["kind"] == "walk", body
    # "from" after the box as subject, or together with a pushing verb, is still a push.
    for body in (
        "B2 must travel from (8,5) east to T2.",
        "把 B2 从 (8,5) 推到 T2。",
        "从 B2 推到 T2。",
    ):
        (link,) = extract_coordinate_links(body, ROWS)
        assert link["kind"] == "push", body


def test_link_count_matches_the_previous_rules_on_the_probe_sentences() -> None:
    # The same sentences and counts as measured on the previous implementation (15 links):
    # the rework changes what a link shows, not how many there are.
    probes = {
        "把 B1 推到 T1 需要绕过水域。": 1,
        "B1 到 T1 的距离比较远。": 1,
        "P 到 B1 只隔两格。": 1,
        "B1 往 T1 方向被水挡住了。": 1,
        "P 和 B1 都在上方，而 T1 被水围住。": 0,
        "T1 到 B1 之间隔着一圈水。": 1,
        "玩家先走到 B1，再把它推到 T1。": 1,
        "你可以从 P 走到 B2，然后把 B2 推到 T2，这样右下角就完成了。": 2,
        "B2 推到 T2 很轻松，但 B1 推到 T1 要绕一大圈，这是这关的主要难点。": 2,
        "从 (3,3) 走到 (8,5) 这条路很宽敞。": 1,
        "B1 next to T1 looks tight.": 1,
        "The distance from B1 to T1 is long.": 1,
        "T2 leads nowhere near B1 to my eye.": 1,
        "B1 向下三格就是 T1 的入口。": 1,
    }
    counts = {body: len(extract_coordinate_links(body, ROWS)) for body in probes}
    assert counts == probes
    assert sum(counts.values()) == 15


def test_schemas_ignore_link_fields_a_model_still_emits() -> None:
    broken_links = [
        {"text": "x" * 500, "from": {"row": 0, "column": 99}, "to": "nowhere", "extra": 1}
    ] * 20
    chat = OrdinaryChatReplyPayload.model_validate(
        _chat_payload("Push B1 to T1.", coordinateLinks=broken_links)
    )
    assert chat.assistant_message == "Push B1 to T1."
    opening = StageOpeningPayload.model_validate(
        {
            "assistantMessage": "Stage ready.",
            "coordinateLinks": "not even a list",
            "assessment": {"solutionSummary": "Solvable.", "difficultyOpinion": "Fine."},
        }
    )
    assert opening.assistant_message == "Stage ready."
    item = TranslatedTurnItemPayload.model_validate(
        {"turnId": "t1", "body": "正文", "coordinateLinkTexts": [1, None, "x"]}
    )
    assert item.body == "正文"
    for model in (OrdinaryChatReplyPayload, StageOpeningPayload, TranslatedTurnItemPayload):
        props = model.model_json_schema()["properties"]
        assert "coordinateLinks" not in props and "coordinateLinkTexts" not in props
    # Other unknown fields are dropped too (logged by name), never costing a retry.
    other = OrdinaryChatReplyPayload.model_validate(_chat_payload("Hi.", somethingElse=1))
    assert "somethingElse" not in other.model_dump(by_alias=True)


def test_prompts_keep_route_wording_guidance_without_a_link_field() -> None:
    system = build_chat_messages(
        conversation=[{"role": "user", "content": "hi"}],
        stage_snapshot={},
        language="en",
    )[0]["content"]
    assert "push B1 to T1" in system and "把 B1 推到 T1" in system
    assert "emit coordinateLinks" not in system
    translation_system = build_translation_messages(
        items=[{"turnId": "t1", "body": "Push B1 to T1.", "uiCueTexts": ["cue"]}],
        target_language="zh-CN",
    )[0]["content"]
    assert "coordinateLink" not in translation_system
    # A body-only turn is a plain batch even when its source turn has links.
    assert is_plain_translation_batch([{"turnId": "t1", "body": "Push B1 to T1."}])


async def test_chat_reply_gets_server_links_and_ignores_model_links() -> None:
    grid = parse_grid(ROWS)
    transport = FakeLLMTransport(
        [
            json.dumps(
                _chat_payload(
                    "Push B2 to T2 along the bottom lane.",
                    coordinateLinks=[
                        {
                            "text": "made up",
                            "from": {"row": 1, "column": 1},
                            "to": {"row": 99, "column": 99},
                        }
                    ],
                )
            )
        ]
    )
    pipeline = ChatPipeline(transport, model="kimi-k2.6", clock=FakeClock())
    reply = await pipeline.generate_chat_reply(
        conversation=[{"role": "user", "content": "How do I finish the bottom?"}],
        grid_or_rows=grid,
        language="en",
    )
    assert reply.attempts_used == 1 and reply.attempt_failures == ()
    assert reply.guidance["coordinateLinks"] == [B2_TO_T2]
    assert reply.link_stats == {
        "count": 1,
        "error": False,
        "kinds": {"walk": 0, "push": 1, "locate": 0},
    }


async def test_link_failure_never_fails_or_retries_the_reply(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def _boom(*_args: Any, **_kwargs: Any) -> list[dict[str, Any]]:
        raise RuntimeError("link bug")

    monkeypatch.setattr(grounding, "extract_coordinate_links", _boom)
    assert safe_extract_coordinate_links("Push B2 to T2.", ROWS) == ([], True)

    transport = FakeLLMTransport([json.dumps(_chat_payload("Push B2 to T2."))])
    pipeline = ChatPipeline(transport, model="kimi-k2.6", clock=FakeClock())
    with caplog.at_level("ERROR"):
        reply = await pipeline.generate_chat_reply(
            conversation=[{"role": "user", "content": "And then?"}],
            grid_or_rows=parse_grid(ROWS),
            language="en",
        )
    assert reply.assistant_message == "Push B2 to T2."
    assert reply.attempts_used == 1 and len(transport.calls) == 1
    assert reply.guidance["coordinateLinks"] == []
    assert reply.link_stats == {
        "count": 0,
        "error": True,
        "kinds": {"walk": 0, "push": 0, "locate": 0},
    }
    assert "Coordinate link extraction failed" in caplog.text


def test_translation_inherits_source_links_by_map_label() -> None:
    source = extract_coordinate_links("先从 P 走到 B2，再把 B2 推到 T2。", ROWS)
    assert [link["text"] for link in source] == ["P 走到 B2", "B2 推到 T2"]
    assert [link["kind"] for link in source] == ["walk", "push"]

    # Wording without any verb the English rules know, and anchors in the opposite order:
    # the pair is found by its labels either way.
    translated = "From P over toward B2 first. T2 is where B2 ends up."
    projected = project_coordinate_links(translated, ROWS, source)
    assert [link["text"] for link in projected] == ["P over toward B2", "T2 is where B2"]
    # Endpoints and every other field come from the source link, not from the translation.
    assert [_ends(link) for link in projected] == [_ends(link) for link in source]
    # Neither sentence has a walking or pushing verb the rules know: kind and route are
    # the source link's, decided once on the original text.
    assert [link["kind"] for link in projected] == ["walk", "push"]
    assert [link["path"] for link in projected] == [link["path"] for link in source]
    assert [link["kind"] for link in extract_coordinate_links(translated, ROWS)] == ["locate"]

    # Live sample 2026-12-08: an earlier sentence that merely names both places must not
    # take the link from the sentence that describes the move.
    (push,) = extract_coordinate_links("把 B2 推到 T2。", ROWS)
    wordy = "B2 and its goal T2 share a row. Later, B2 is pushed to T2."
    (kept,) = project_coordinate_links(wordy, ROWS, [push])
    assert kept["text"] == "B2 is pushed to T2"
    assert kept["kind"] == "push" and kept["path"] == push["path"]

    # A link whose anchors are missing in the translation is dropped; nothing raises.
    partial = project_coordinate_links("Walk from P to B2 first.", ROWS, source)
    assert [link["text"] for link in partial] == ["P to B2"]
    assert project_coordinate_links("No map labels here.", ROWS, source) == []
    assert project_coordinate_links(translated, ROWS, [{"text": "x"}, "junk", None]) == []


def test_read_model_derives_links_and_ignores_stored_ones() -> None:
    stored = {
        "coordinateLinks": [
            {
                "text": "Push B2 to T2 along the bottom lane.",
                "from": {"row": 1, "column": 1},
                "to": {"row": 2, "column": 2},
            }
        ]
    }
    body = "Push B2 to T2 along the bottom lane."
    public = sanitize_turn_guidance(stored, body, ROWS, None)
    assert public["coordinateLinks"] == [B2_TO_T2]
    # Repeated reads reuse the derived links but never share one mutable object.
    public["coordinateLinks"][0]["path"].clear()
    public = sanitize_turn_guidance(stored, body, ROWS, None)
    assert public["coordinateLinks"] == [B2_TO_T2]
    translated = sanitize_turn_guidance(
        {}, "沿着底部通道把 B2 送去 T2。", ROWS, None, source_links=public["coordinateLinks"]
    )
    assert [link["text"] for link in translated["coordinateLinks"]] == ["B2 送去 T2"]
    assert _ends(translated["coordinateLinks"][0]) == ((8, 5), (8, 10))
    assert translated["coordinateLinks"][0]["kind"] == "push"
    assert translated["coordinateLinks"][0]["path"] == B2_TO_T2["path"]
    # No rows, invalid rows or no source links: the turn simply has no links.
    assert "coordinateLinks" not in sanitize_turn_guidance(stored, body, [], None)
    assert "coordinateLinks" not in sanitize_turn_guidance(stored, body, ["bad"], None)
    assert "coordinateLinks" not in sanitize_turn_guidance({}, body, ROWS, None, source_links=[])


def test_read_model_survives_a_link_bug(monkeypatch: pytest.MonkeyPatch) -> None:
    from server.application.sessions.read_model import projections

    def _boom(*_args: Any, **_kwargs: Any) -> list[dict[str, Any]]:
        raise RuntimeError("link bug")

    monkeypatch.setattr(projections, "extract_coordinate_links", _boom)
    projections._derived_links.cache_clear()
    public = sanitize_turn_guidance({"move": "offer_perspective"}, "Push B2 to T2.", ROWS, None)
    assert "coordinateLinks" not in public and public["move"] == "offer_perspective"


def _audit(bundle: Any, sid: str, event_type: str) -> list[dict[str, Any]]:
    with bundle.container.db.read_conn() as conn:
        rows = conn.execute(
            "SELECT payload_json FROM audit_events WHERE session_id = ? AND event_type = ? "
            "ORDER BY id",
            (sid, event_type),
        ).fetchall()
    return [load_json(row["payload_json"], {}) for row in rows]


@pytest.mark.asyncio
async def test_reply_outcome_audits_link_count_and_translation_keeps_links(
    app_bundle_factory,
) -> None:
    assert BASE_ROWS[2] == "#..p..s..t.#"  # P (3,4), B1 (3,7), T1 (3,10)
    bundle = app_bundle_factory()
    async with bundle.client() as client:
        sid, v1 = await _bootstrap_formal_stage1(client)
        message = "I like the center. You can push B1 to T1 along the top lane."
        bundle.cocreation_transport.queue(
            make_routing_json("ordinary"), make_chat_json(message, evidence_span="the center")
        )
        res = await client.post(
            f"/api/sessions/{sid}/messages",
            json={
                "content": "I like the center of this level",
                "baseVersionId": v1,
                "idempotencyKey": "msg-links-1",
                "action": "send",
            },
        )
        assert res.status_code == 200, res.text
        turn = res.json()["turns"][-1]
        assert turn["content"] == message
        b1_route = [[3, 7], [3, 8], [3, 9], [3, 10]]
        assert turn["guidance"]["coordinateLinks"] == [
            {
                "text": "B1 to T1",
                "from": {"row": 3, "column": 7},
                "to": {"row": 3, "column": 10},
                "kind": "push",
                "path": b1_route,
            }
        ]
        (outcome,) = [
            o
            for o in _audit(bundle, sid, "reply_delivery_outcome")
            if o.get("messageKey") == "msg-links-1"
        ]
        assert outcome["coordinateLinks"] == {
            "count": 1,
            "error": False,
            "kinds": {"walk": 0, "push": 1, "locate": 0},
        }
        assert outcome["fullQualityPassed"] is True

        # The translation request carries no link field, and a translation that reorders the
        # two labels still gets the source link back from the read model.
        calls_before = len(bundle.cocreation_transport.calls)
        bundle.cocreation_transport.queue(
            json.dumps(
                {
                    "translations": [
                        {
                            "turnId": turn["turnId"],
                            "body": "我喜欢中间。沿着上方通道，T1 就是 B1 该去的地方。",
                            "coordinateLinkTexts": ["模型习惯性多写的字段"],
                        }
                    ]
                },
                ensure_ascii=False,
            )
        )
        tr = await client.post(
            f"/api/sessions/{sid}/translations/zh-CN", json={"turnIds": [turn["turnId"]]}
        )
        assert tr.status_code == 200, tr.text
        assert len(bundle.cocreation_transport.calls) == calls_before + 1
        prompt = json.dumps(bundle.cocreation_transport.calls[-1]["messages"])
        assert "coordinateLink" not in prompt
        translated = next(t for t in tr.json()["turns"] if t["turnId"] == turn["turnId"])
        zh = translated["translations"]["zh-CN"]
        assert zh["guidance"]["coordinateLinks"] == [
            {
                "text": "T1 就是 B1",
                "from": {"row": 3, "column": 7},
                "to": {"row": 3, "column": 10},
                "kind": "push",
                "path": b1_route,
            }
        ]


def test_reliability_report_counts_links_and_link_errors() -> None:
    def _outcome(key: str, task: str, stats: dict[str, Any] | None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "messageKey": key,
            "task": task,
            "reliableBodyDelivered": True,
            "attemptsUsed": 1,
            "attemptFailures": [],
        }
        if stats is not None:
            payload["coordinateLinks"] = stats
        return {
            "sessionId": "s1",
            "eventType": "reply_delivery_outcome",
            "createdAt": "2026-12-08T00:00:00Z",
            "payload": payload,
        }

    report = summarize(
        [
            _outcome(
                "m1",
                "ordinary_chat",
                coordinate_link_stats([{"kind": "walk"}, {"kind": "locate"}], error=False),
            ),
            _outcome("m2", "ordinary_chat", coordinate_link_stats([], error=False)),
            _outcome("m3", "ordinary_chat", coordinate_link_stats([], error=True)),
            _outcome("m4", "stage_opening", coordinate_link_stats([{"kind": "push"}], error=False)),
            # Written before links had a kind: counted, without a kind breakdown.
            _outcome("m6", "stage_opening", {"count": 2, "error": False}),
            _outcome("m5", "binary_discovery", None),  # no links recorded: not counted
        ]
    )
    links = report["coordinateLinks"]
    assert {k: links[k] for k in ("replies", "repliesWithLinks", "links", "errors")} == {
        "replies": 5,
        "repliesWithLinks": 3,
        "links": 5,
        "errors": 1,
    }
    assert links["kinds"] == {"walk": 1, "push": 1, "locate": 1}
    assert links["byTask"]["ordinary_chat"] == {
        "replies": 3,
        "repliesWithLinks": 1,
        "links": 2,
        "errors": 1,
    }
    assert (
        "地图链接（服务端生成）：3/5 条回复带链接，共 5 条"
        "（走路 1、推箱子 1、标位置 1）；生成出错 1 次"
    ) in render_text(report)
