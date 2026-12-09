"""Revision challenge handler (schema-v2 disagreement + challengeState on the challenge row).

The challenge row holds the disagreement state; the player's reason and a "No"/revise choice are
recorded as design notes (`challenge_reason`, and `rejected` for the challenged proposal).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from server.application.sessions import (
    RoomSyncWriter,
    append_audit_event_tx,
    build_disagreement_audit_summary,
    solve_stage_async,
)
from server.application.sessions.design_notes import (
    challenge_review_notes,
    proposal_prompt_notes,
    record_challenge_reason_tx,
    record_proposal_decision_tx,
    related_note_badge,
)
from server.application.sessions.disagreements import AI_CHALLENGE
from server.core.clock import Clock
from server.core.grid import map_fingerprint
from server.core.llm_client import LLMError, attempt_failure_records
from server.domain.errors import ConflictError, NotFoundError, ValidationError
from server.domain.notes import version_lineage
from server.domain.proposals import ProposalSearchExhausted
from server.domain.sessions import describe_diff
from server.i18n.messages import format_solver_delta_notice
from server.llm.pipelines.proposal import ProposalPipeline
from server.llm.pipelines.understanding import UnderstandingPipeline
from server.persistence.database import SQLiteDatabase, dump_json, load_json
from server.persistence.models import (
    ChangeProposalRecord,
    ConversationTurnRecord,
    LevelVersionRecord,
    RevisionChallengeRecord,
    SessionReadModel,
)
from server.persistence.repositories.operational_repo import OperationalRepository

from .._shared import (
    apply_transitions_to_rows,
    build_proposal_offer_and_binding,
    classify_failure,
    generate_safe_failure_analysis,
    insert_turn_tx,
    proposal_display_reason,
    require_current_version_tx,
    stored_proposal_diff,
)
from .revision_card import _collect_excluded_fingerprints, _proposal_review_guidance

CHALLENGE_CARD_SCHEMA_VERSION = 2


def _update_turn_binding_status_tx(
    conn: Any,
    *,
    session_id: str,
    turn_id: str,
    status: str,
) -> None:
    row = conn.execute(
        "SELECT proposal_binding_json FROM conversation_turns "
        "WHERE session_id = ? AND turn_id = ?",
        (session_id, turn_id),
    ).fetchone()
    if row is None or not row["proposal_binding_json"]:
        return
    binding = load_json(row["proposal_binding_json"], None)
    if not isinstance(binding, dict):
        return
    binding["status"] = status
    conn.execute(
        "UPDATE conversation_turns SET proposal_binding_json = ? "
        "WHERE session_id = ? AND turn_id = ?",
        (dump_json(binding), session_id, turn_id),
    )


def _challenge_choices(language: str) -> list[dict[str, str]]:
    return [
        {
            "choice": "keep_proposal",
            "label": "Yes" if language != "zh-CN" else "是",
        },
        {
            "choice": "revise_proposal",
            "label": "No" if language != "zh-CN" else "否",
        },
    ]


def _challenge_state(
    challenge_id: str,
    status: str,
    source_turn_id: str,
    choices: list[dict[str, str]],
) -> dict[str, Any]:
    return {
        "challengeId": challenge_id,
        "status": status,
        "sourceTurnId": source_turn_id,
        "choices": choices,
    }


def _challenge_disagreement_audit_summary(
    disagreement: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """Return structured metadata for challenge audits without duplicating long prose."""
    return build_disagreement_audit_summary(disagreement)


def _challenged_changes(
    base_rows: list[str],
    binding: Mapping[str, Any],
    proposal: ChangeProposalRecord | None,
) -> list[dict[str, Any]]:
    """Tile changes of the challenged proposal, from its bound transitions or stored rows."""
    transitions = list((binding.get("executionBrief") or {}).get("requiredTransitions") or ())
    if transitions:
        return [
            {"before": str(t.get("from") or ""), "after": str(t.get("to") or "")}
            for t in transitions
            if isinstance(t, Mapping) and t.get("from") and t.get("to")
        ]
    if proposal is None:
        return []
    return stored_proposal_diff(base_rows, proposal.proposal.get("proposedRows"))


class ChallengeHandler:
    """Handles proposal challenges and schema-v2 reason/choice flows."""

    def __init__(
        self,
        db: SQLiteDatabase,
        understanding_pipeline: UnderstandingPipeline | None,
        *,
        proposal_pipeline: ProposalPipeline | None = None,
        room_sync: RoomSyncWriter | None = None,
        clock: Clock,
    ) -> None:
        self._db = db
        self._understanding_pipeline = understanding_pipeline
        self._proposal_pipeline = proposal_pipeline
        self._room_sync = room_sync
        self._clock = clock

    def _resolve_start_target(
        self,
        read_model: SessionReadModel,
        current_ver: LevelVersionRecord,
        *,
        assistant_turn_id: str | None,
        proposal_id: str | None,
    ) -> tuple[str, str, ChangeProposalRecord | None]:
        """Resolve the challenged purple offer turn (or explicit pending proposal)."""
        proposal: ChangeProposalRecord | None = None
        if proposal_id:
            proposal = next(
                (p for p in read_model.proposals if p.proposal_id == proposal_id), None
            )
            if proposal is None or proposal.status != "pending":
                raise NotFoundError("PROPOSAL_NOT_FOUND", "error.version_conflict")
            if proposal.base_version_id != current_ver.version_id:
                raise ConflictError("VERSION_CONFLICT", "error.version_conflict")
            source_turn = next(
                (t for t in read_model.turns if t.turn_id == proposal.assistant_turn_id), None
            )
            summary = str(
                proposal.proposal.get("summary")
                or (
                    ((source_turn.guidance or {}).get("proposalOffer") or {}).get("summary")
                    if source_turn is not None
                    else ""
                )
                or ""
            )
            return proposal.assistant_turn_id, summary, proposal

        if not assistant_turn_id:
            raise ValidationError("MISSING_CHALLENGE_SOURCE", "error.validation_failed")
        source_turn = next(
            (t for t in read_model.turns if t.turn_id == assistant_turn_id), None
        )
        if source_turn is None:
            raise NotFoundError("TURN_NOT_FOUND", "error.version_conflict")
        target_offer = (source_turn.guidance or {}).get("proposalOffer")
        binding = source_turn.proposal_binding
        if (
            source_turn.role != "assistant"
            or not isinstance(target_offer, Mapping)
            or not str(target_offer.get("summary") or "").strip()
            or not isinstance(binding, Mapping)
            or not isinstance(binding.get("executionBrief"), Mapping)
        ):
            raise ConflictError("INVALID_CARD_SOURCE", "error.version_conflict")
        available_actions = target_offer.get("availableActions")
        if isinstance(available_actions, list) and "challenge_revision" not in available_actions:
            raise ConflictError("INVALID_CARD_SOURCE", "error.version_conflict")
        brief = binding["executionBrief"]
        if not list(brief.get("requiredTransitions") or ()):
            raise ConflictError("INVALID_CARD_SOURCE", "error.version_conflict")

        latest_offer_turn_id = next(
            (
                t.turn_id
                for t in reversed(read_model.turns)
                if t.role == "assistant"
                and t.version_id == current_ver.version_id
                and isinstance((t.guidance or {}).get("proposalOffer"), Mapping)
                and str((t.guidance or {}).get("proposalOffer", {}).get("summary") or "").strip()
            ),
            None,
        )
        if (
            source_turn.version_id != current_ver.version_id
            or source_turn.turn_id != latest_offer_turn_id
        ):
            raise ConflictError("PROPOSAL_STALE", "error.version_conflict")
        if binding.get("baseVersionId") != current_ver.version_id:
            raise ConflictError("STALE_REVISION_BINDING", "error.version_conflict")
        expected_fp = binding.get("mapFingerprint")
        if expected_fp and map_fingerprint(current_ver.rows) != expected_fp:
            raise ConflictError("STALE_REVISION_BINDING", "error.version_conflict")
        expected_bfp = binding.get("entityBindingFingerprint")
        actual_bfp = (current_ver.entity_bindings or {}).get("bindingFingerprint")
        if not expected_bfp or not actual_bfp or expected_bfp != actual_bfp:
            raise ConflictError("STALE_REVISION_BINDING", "error.version_conflict")
        if str(binding.get("status") or "active") not in {"active", "ready"}:
            raise ConflictError("PROPOSAL_STALE", "error.version_conflict")

        matching_prop = next(
            (
                p
                for p in reversed(read_model.proposals)
                if p.assistant_turn_id == source_turn.turn_id
                and p.base_version_id == current_ver.version_id
                and p.status == "pending"
            ),
            None,
        )
        summary = str(target_offer.get("summary") or brief.get("summary") or "")
        return source_turn.turn_id, summary, matching_prop

    async def start_challenge(
        self,
        *,
        read_model: SessionReadModel,
        user_text: str,
        idempotency_key: str,
        assistant_turn_id: str | None = None,
        proposal_id: str | None = None,
        complete_idempotency_scope: str | None = None,
    ) -> dict[str, Any]:
        """Start a challenge against an active purple proposal offer (or pending proposal)."""
        session = read_model.session
        current_ver = next(
            (v for v in read_model.versions if v.version_id == session.current_version_id), None
        )
        if current_ver is None:
            raise ConflictError("VERSION_CONFLICT", "error.version_conflict")
        source_turn_id, proposal_summary, proposal = self._resolve_start_target(
            read_model,
            current_ver,
            assistant_turn_id=assistant_turn_id,
            proposal_id=proposal_id,
        )

        challenge_id = f"chg_{uuid.uuid4().hex[:16]}"
        now_iso = self._clock.utc_now()
        user_turn_id = uuid.uuid4().hex
        new_assistant_turn_id = uuid.uuid4().hex
        user_pos = user_text.strip()[:400] or (
            "Challenge this proposal" if session.language != "zh-CN" else "质疑当前修改方案"
        )
        ai_pos = proposal_summary[:400]
        core_dis = (
            f"You questioned the current proposal ({proposal_summary})."
            if session.language != "zh-CN"
            else f"你对当前修改方案（{proposal_summary}）提出了质疑。"
        )
        next_q = (
            "Tell me why you want to challenge this proposal so I can compare both directions."
            if session.language != "zh-CN"
            else "请说明你质疑当前修改方案的原因，我会把你的观点与当前方案做对比。"
        )
        disagreement = {
            "status": "active",
            "subject": "ai_revision_challenge",
            "phase": "reason_pending",
            "challengeId": challenge_id,
            "disagreementId": challenge_id,
            "userPosition": user_pos,
            "aiPosition": ai_pos,
            "coreDisagreement": core_dis,
            "nextQuestion": next_q,
            "proposalSummary": proposal_summary,
            "displayCard": True,
            "resolution": None,
        }
        challenge_state = _challenge_state(challenge_id, "awaiting_reason", source_turn_id, [])
        challenge_card: dict[str, Any] = {
            "challengeId": challenge_id,
            "sourceTurnId": source_turn_id,
            "challengeCardSchemaVersion": CHALLENGE_CARD_SCHEMA_VERSION,
            "status": "awaiting_reason",
            "choices": [],
            **({"proposalId": proposal.proposal_id} if proposal is not None else {}),
        }
        guidance = {
            "move": "offer_perspective",
            "disagreement": disagreement,
            "challengeState": challenge_state,
            "challengeCardSchemaVersion": CHALLENGE_CARD_SCHEMA_VERSION,
            "challengeCard": challenge_card,
        }
        result_payload: dict[str, Any] = {
            "challengeId": challenge_id,
            "assistantTurnId": new_assistant_turn_id,
        }

        with self._db.write_tx() as conn:
            cur_session, cur_ver = require_current_version_tx(
                conn, session.session_id, current_ver.version_id, clock=self._clock
            )
            _update_turn_binding_status_tx(
                conn,
                session_id=cur_session.session_id,
                turn_id=source_turn_id,
                status="challenged",
            )
            insert_turn_tx(
                conn,
                turn_id=user_turn_id,
                session_id=cur_session.session_id,
                request_id=idempotency_key,
                role="user",
                content=user_text,
                language=cur_session.language,
                version_id=cur_ver.version_id,
                created_at=now_iso,
            )
            insert_turn_tx(
                conn,
                turn_id=new_assistant_turn_id,
                session_id=cur_session.session_id,
                request_id=idempotency_key,
                role="assistant",
                content=next_q,
                language=cur_session.language,
                version_id=cur_ver.version_id,
                created_at=now_iso,
                guidance=guidance,
            )
            conn.execute(
                "INSERT INTO revision_challenges("
                "challenge_id, session_id, base_version_id, source_proposal_turn_id, "
                "challenge_turn_id, status, current_reason_turn_id, reviews_json, "
                "created_at, updated_at, subject, disagreement_json"
                ") VALUES (?, ?, ?, ?, ?, 'awaiting_reason', NULL, '[]', ?, ?, ?, ?)",
                (
                    challenge_id,
                    cur_session.session_id,
                    cur_ver.version_id,
                    source_turn_id,
                    new_assistant_turn_id,
                    now_iso,
                    now_iso,
                    AI_CHALLENGE,
                    dump_json({**disagreement, "phase": "reason_review"}),
                ),
            )
            append_audit_event_tx(
                conn,
                cur_session.session_id,
                "disagreement_started",
                {
                    "challengeId": challenge_id,
                    "sourceTurnId": source_turn_id,
                    **({"proposalId": proposal.proposal_id} if proposal is not None else {}),
                    "versionId": cur_ver.version_id,
                    "subject": "ai_revision_challenge",
                    "disagreement": _challenge_disagreement_audit_summary(disagreement),
                },
                now_iso,
            )
            if complete_idempotency_scope:
                OperationalRepository.complete_key_tx(
                    conn,
                    cur_session.session_id,
                    complete_idempotency_scope,
                    idempotency_key,
                    response=result_payload,
                )
        if complete_idempotency_scope:
            return {**result_payload, "_idempotencyCompleted": True}
        return result_payload

    async def continue_challenge(
        self,
        *,
        read_model: SessionReadModel,
        challenge: RevisionChallengeRecord,
        user_text: str,
        choice: str | None,
        idempotency_key: str,
        request_id: str,
        deadline: float | None = None,
        exit_challenge: bool = False,
        proposal_pipeline: ProposalPipeline | None = None,
        complete_idempotency_scope: str | None = None,
    ) -> dict[str, Any]:
        """Review challenge reason, resolve keep/cancel, or build replacement offer on revise."""
        session = read_model.session
        current_ver = next(
            (v for v in read_model.versions if v.version_id == challenge.base_version_id), None
        )
        if current_ver is None:
            raise ConflictError("VERSION_CONFLICT", "error.version_conflict")

        source_turn: ConversationTurnRecord | None = next(
            (t for t in read_model.turns if t.turn_id == challenge.source_proposal_turn_id),
            None,
        )
        proposal = next(
            (
                p
                for p in reversed(read_model.proposals)
                if p.assistant_turn_id == challenge.source_proposal_turn_id
                and p.base_version_id == challenge.base_version_id
            ),
            None,
        )
        if source_turn is None and proposal is None:
            proposal = next(
                (
                    p
                    for p in reversed(read_model.proposals)
                    if p.base_version_id == challenge.base_version_id
                ),
                None,
            )
        if source_turn is None and proposal is None:
            raise NotFoundError("PROPOSAL_NOT_FOUND", "error.version_conflict")

        source_offer = (source_turn.guidance or {}).get("proposalOffer") if source_turn else None
        source_binding = (source_turn.proposal_binding if source_turn else None) or {}
        now_iso = self._clock.utc_now()
        user_turn_id = uuid.uuid4().hex
        assistant_turn_id = uuid.uuid4().hex
        model, attempts_used, latency_ms = "", 0, 0
        attempt_records: list[dict[str, Any]] = []
        search_exhausted = False
        reviews = list(challenge.reviews or ())
        proposal_summary = str(
            (source_offer.get("summary") if isinstance(source_offer, Mapping) else None)
            or ((source_binding.get("executionBrief") or {}).get("summary"))
            or (proposal.proposal.get("summary") if proposal is not None else "")
            or ""
        )
        active_dis_ctx: Mapping[str, Any] = challenge.disagreement or {}
        effective_choice = "cancel_challenge" if exit_challenge else choice
        executed_proposal_payload: dict[str, Any] | None = None
        replacement_offer_generated = False
        new_binding: dict[str, Any] | None = None
        disagreement_event_type = "disagreement_updated"
        prop_id_extra = {"proposalId": proposal.proposal_id} if proposal is not None else {}

        if effective_choice:
            if effective_choice not in {"keep_proposal", "revise_proposal", "cancel_challenge"}:
                raise ValidationError("INVALID_CHALLENGE_CHOICE", "error.validation_failed")
            next_status = "resolved"
            disagreement_event_type = "disagreement_resolved"

            if effective_choice == "keep_proposal":
                if challenge.status not in {"awaiting_choice", "choice_pending"}:
                    raise ConflictError("CHALLENGE_NOT_READY", "error.version_conflict")
                transitions = list(
                    ((source_binding.get("executionBrief") or {}).get("requiredTransitions"))
                    or ()
                )
                proposed_rows = (
                    list(proposal.proposal.get("proposedRows") or ()) if proposal else []
                )
                if transitions:
                    replay_rows = apply_transitions_to_rows(current_ver.rows, transitions)
                elif proposed_rows:
                    replay_rows = proposed_rows
                else:
                    raise ConflictError("INVALID_CARD_SOURCE", "error.version_conflict")
                solved = await solve_stage_async(replay_rows, clock=self._clock)
                diff = describe_diff(current_ver.rows, solved.rows)
                notice = format_solver_delta_notice(current_ver.solver, solved, session.language)
                model = "deterministic"
                executed_proposal_payload = {
                    "proposedRows": list(solved.rows),
                    "summary": proposal_summary or "Revision proposal",
                    "diff": diff,
                    "validation": solved.as_dict(),
                    "requirementRecord": (
                        source_binding.get("requirementRecord")
                        if source_binding.get("requirementRecord") is not None
                        else (
                            proposal.proposal.get("requirementRecord")
                            if proposal is not None
                            else None
                        )
                    ),
                    "revisionPlan": (
                        source_binding.get("revisionPlan")
                        if source_binding.get("revisionPlan") is not None
                        else (
                            proposal.proposal.get("revisionPlan")
                            if proposal is not None
                            else None
                        )
                    ),
                    "tradeoffNotice": notice,
                    "source": "challenge_keep_proposal",
                }
                if source_binding:
                    new_binding = {
                        **dict(source_binding),
                        "sourceOfferTurnId": challenge.source_proposal_turn_id,
                        "status": "active",
                    }
                assistant_text = notice or (
                    "Understood. I drafted the original suggestion for your review."
                    if session.language != "zh-CN"
                    else "明白，我已按原方案生成待确认修改供你审查。"
                )
                review_guidance = _proposal_review_guidance(session.language)
                guidance: dict[str, Any] = {
                    **review_guidance,
                    "disagreement": {
                        **dict(active_dis_ctx),
                        "status": "resolved",
                        "subject": "ai_revision_challenge",
                        "challengeId": challenge.challenge_id,
                        "resolution": "ai",
                        "displayCard": False,
                        "nextQuestion": None,
                    },
                    "challengeState": _challenge_state(
                        challenge.challenge_id,
                        "resolved",
                        challenge.source_proposal_turn_id,
                        [],
                    ),
                    "challengeCardSchemaVersion": CHALLENGE_CARD_SCHEMA_VERSION,
                    "challengeCard": {
                        "challengeId": challenge.challenge_id,
                        **prop_id_extra,
                        "sourceTurnId": challenge.source_proposal_turn_id,
                        "challengeCardSchemaVersion": CHALLENGE_CARD_SCHEMA_VERSION,
                        "status": "resolved",
                        "selectedChoice": effective_choice,
                        "choices": [],
                    },
                }
            elif effective_choice == "revise_proposal":
                if challenge.status not in {"awaiting_choice", "choice_pending"}:
                    raise ConflictError("CHALLENGE_NOT_READY", "error.version_conflict")
                active_prop_pipe = proposal_pipeline or self._proposal_pipeline
                if active_prop_pipe is None:
                    raise ConflictError("LLM_UNAVAILABLE", "error.configuration")
                excluded_fps = _collect_excluded_fingerprints(read_model, current_ver)
                if proposal is not None and proposal.proposal.get("proposedRows"):
                    challenged_fp = map_fingerprint(proposal.proposal["proposedRows"])
                    if challenged_fp not in excluded_fps:
                        excluded_fps.append(challenged_fp)
                reason_bits = [
                    str(r.get("reason") or "").strip()
                    for r in reviews
                    if isinstance(r, Mapping) and str(r.get("reason") or "").strip()
                ]
                if user_text.strip() and user_text.strip().lower() not in {"no", "否"}:
                    reason_bits.append(user_text.strip())
                brief = "; ".join(reason_bits) or f"Revise proposal excluding: {proposal_summary}"
                user_turns = [
                    {"id": t.turn_id, "content": t.content}
                    for t in read_model.turns
                    if t.version_id == current_ver.version_id and t.role == "user"
                ]
                if user_text.strip() and user_text.strip().lower() not in {"no", "否"}:
                    user_turns.append({"id": user_turn_id, "content": user_text.strip()})
                if not user_turns:
                    user_turns = [{"id": user_turn_id, "content": brief}]
                resolution_label = "user"
                try:
                    prop_res = await active_prop_pipe.generate_proposal(
                        grid_or_rows=current_ver.rows,
                        authorized_brief=brief,
                        designer_turns=user_turns,
                        excluded_fingerprints=excluded_fps,
                        design_notes=proposal_prompt_notes(
                            read_model.design_notes, read_model.versions, current_ver.version_id
                        ),
                        entity_bindings=current_ver.entity_bindings,
                        language=session.language,
                        deadline=deadline,
                        request_id=request_id or idempotency_key,
                    )
                except ProposalSearchExhausted as exc:
                    search_exhausted = True
                    model = active_prop_pipe.model
                    attempts_used = int((exc.diagnostics or {}).get("attemptsUsed") or 0)
                    attempt_records = list((exc.diagnostics or {}).get("attemptFailures") or [])
                    assistant_text = await generate_safe_failure_analysis(
                        active_prop_pipe,
                        rows=current_ver.rows,
                        designer_turns=user_turns,
                        failure_code="PROPOSAL_SEARCH_EXHAUSTED",
                        failure_summary=str(exc.diagnostics.get("failureReasons") or exc),
                        requirements=None,
                        entity_bindings=current_ver.entity_bindings,
                        language=session.language,
                        deadline=deadline,
                        request_id=request_id or idempotency_key,
                    )
                    guidance = {
                        "move": "offer_perspective",
                        "disagreement": {
                            **dict(active_dis_ctx),
                            "status": "resolved",
                            "subject": "ai_revision_challenge",
                            "challengeId": challenge.challenge_id,
                            "resolution": resolution_label,
                            "displayCard": False,
                            "nextQuestion": None,
                        },
                        "challengeState": _challenge_state(
                            challenge.challenge_id,
                            "resolved",
                            challenge.source_proposal_turn_id,
                            [],
                        ),
                        "challengeCardSchemaVersion": CHALLENGE_CARD_SCHEMA_VERSION,
                        "challengeCard": {
                            "challengeId": challenge.challenge_id,
                            **prop_id_extra,
                            "sourceTurnId": challenge.source_proposal_turn_id,
                            "challengeCardSchemaVersion": CHALLENGE_CARD_SCHEMA_VERSION,
                            "status": "resolved",
                            "selectedChoice": effective_choice,
                            "choices": [],
                        },
                    }
                else:
                    candidate_rows = list(prop_res.candidate_grid.rows)
                    notice = prop_res.tradeoff_notice or format_solver_delta_notice(
                        current_ver.solver, prop_res.solve_result, session.language
                    )
                    offer, new_binding = build_proposal_offer_and_binding(
                        base_version=current_ver,
                        candidate_rows=candidate_rows,
                        reason=proposal_display_reason(
                            prop_res.revision_plan, prop_res.diagnostics, session.language
                        ),
                        rationale=notice,
                        language=session.language,
                        available_actions=["execute_revision"],
                        solve_result=prop_res.solve_result.as_dict(),
                        request_text=brief,
                    )
                    new_binding["requirementRecord"] = prop_res.requirement_record
                    new_binding["revisionPlan"] = prop_res.revision_plan
                    assistant_text = notice or offer["summary"]
                    replacement_offer_generated = True
                    model = active_prop_pipe.model
                    attempts_used = prop_res.attempts_used
                    latency_ms = prop_res.latency_ms
                    attempt_records = attempt_failure_records(prop_res.attempt_failures)
                    guidance = {
                        "move": "offer_revision",
                        "proposalOffer": offer,
                        "disagreement": {
                            **dict(active_dis_ctx),
                            "status": "resolved",
                            "subject": "ai_revision_challenge",
                            "challengeId": challenge.challenge_id,
                            "resolution": resolution_label,
                            "displayCard": False,
                            "nextQuestion": None,
                        },
                        "challengeState": _challenge_state(
                            challenge.challenge_id,
                            "resolved",
                            challenge.source_proposal_turn_id,
                            [],
                        ),
                        "challengeCardSchemaVersion": CHALLENGE_CARD_SCHEMA_VERSION,
                        "challengeCard": {
                            "challengeId": challenge.challenge_id,
                            **prop_id_extra,
                            "sourceTurnId": challenge.source_proposal_turn_id,
                            "challengeCardSchemaVersion": CHALLENGE_CARD_SCHEMA_VERSION,
                            "status": "resolved",
                            "selectedChoice": effective_choice,
                            "choices": [],
                        },
                    }
            else:
                model = "deterministic"
                assistant_text = (
                    "Understood. Let's continue with your selected direction."
                    if session.language != "zh-CN"
                    else "明白，我将按你选择的方向继续。"
                )
                guidance = {
                    "move": "offer_perspective",
                    "disagreement": {
                        **dict(active_dis_ctx),
                        "status": "resolved",
                        "subject": "ai_revision_challenge",
                        "challengeId": challenge.challenge_id,
                        "resolution": "retain_current",
                        "displayCard": False,
                        "nextQuestion": None,
                    },
                    "challengeState": _challenge_state(
                        challenge.challenge_id,
                        "resolved",
                        challenge.source_proposal_turn_id,
                        [],
                    ),
                    "challengeCardSchemaVersion": CHALLENGE_CARD_SCHEMA_VERSION,
                    "challengeCard": {
                        "challengeId": challenge.challenge_id,
                        **prop_id_extra,
                        "sourceTurnId": challenge.source_proposal_turn_id,
                        "challengeCardSchemaVersion": CHALLENGE_CARD_SCHEMA_VERSION,
                        "status": "resolved",
                        "selectedChoice": effective_choice,
                        "choices": [],
                    },
                }
        else:
            if self._understanding_pipeline is None:
                raise ConflictError("LLM_UNAVAILABLE", "error.configuration")
            review_notes = challenge_review_notes(
                read_model.design_notes,
                lineage=version_lineage(
                    current_ver.version_id,
                    {v.version_id: v.parent_version_id for v in read_model.versions},
                ),
                exclude_source_ref=challenge.challenge_id,
            )
            try:
                review = await self._understanding_pipeline.review_challenge_reason(
                    user_reason=user_text,
                    proposal_summary=proposal_summary,
                    design_notes=[note.text for note in review_notes],
                    language=session.language,
                    deadline=deadline,
                    request_id=request_id or idempotency_key,
                )
            except (LLMError, TimeoutError) as exc:
                code, _, details = classify_failure(exc)
                with self._db.write_tx() as conn:
                    append_audit_event_tx(
                        conn,
                        session.session_id,
                        "challenge_reason_review_pending",
                        {
                            "challengeId": challenge.challenge_id,
                            "messageKey": idempotency_key,
                            "baseVersionId": challenge.base_version_id,
                            "code": code,
                            "requestId": request_id or idempotency_key,
                            "details": details,
                        },
                        now_iso,
                    )
                raise
            next_status = "awaiting_choice"
            assistant_text = review.reply
            # The note a primary/secondary relation refers to is shown as a badge under the
            # reply; an invalid or missing index only drops the badge.
            related_badge = related_note_badge(review.related_note, review_notes, review.relation)
            reviews.append(
                {
                    "reasonTurnId": user_turn_id,
                    "reason": user_text,
                    "relation": review.relation,
                    "merit": review.merit,
                    "comparison": review.comparison,
                    "reply": review.reply,
                    "notesCompared": len(review_notes),
                    "relatedNoteId": related_badge["noteId"] if related_badge else None,
                    "createdAt": now_iso,
                }
            )
            choices = _challenge_choices(session.language)
            next_q = (
                "Do you still want to keep the current proposal direction?"
                if session.language != "zh-CN"
                else "你是否仍希望保留当前方案方向？"
            )
            disagreement = {
                "status": "active",
                "subject": "ai_revision_challenge",
                "phase": "choice_pending",
                "challengeId": challenge.challenge_id,
                "disagreementId": challenge.challenge_id,
                "userPosition": user_text.strip()[:400],
                "aiPosition": proposal_summary[:400],
                "coreDisagreement": review.reply,
                "nextQuestion": next_q,
                "proposalSummary": proposal_summary,
                "acceptedReason": user_text.strip()[:1200],
                "displayCard": True,
                "resolution": None,
            }
            challenge_state = _challenge_state(
                challenge.challenge_id,
                "choice_pending",
                challenge.source_proposal_turn_id,
                choices,
            )
            challenge_card = {
                "challengeId": challenge.challenge_id,
                **prop_id_extra,
                "sourceTurnId": challenge.source_proposal_turn_id,
                "challengeCardSchemaVersion": CHALLENGE_CARD_SCHEMA_VERSION,
                "status": "choice_pending",
                "relation": review.relation,
                "merit": review.merit,
                "comparison": review.comparison,
                "choices": choices,
            }
            guidance = {
                "move": "offer_perspective",
                "disagreement": disagreement,
                "challengeState": challenge_state,
                "challengeCardSchemaVersion": CHALLENGE_CARD_SCHEMA_VERSION,
                "challengeCard": challenge_card,
                **({"sourceNotes": [related_badge]} if related_badge else {}),
            }
            model = self._understanding_pipeline.model
            attempts_used = review.attempts_used
            latency_ms = review.latency_ms
            attempt_records = attempt_failure_records(review.attempt_failures)

        with self._db.write_tx() as conn:
            cur_session, cur_ver = require_current_version_tx(
                conn, session.session_id, challenge.base_version_id, clock=self._clock
            )
            if effective_choice is None:
                record_challenge_reason_tx(
                    conn,
                    session_id=cur_session.session_id,
                    challenge_id=challenge.challenge_id,
                    reason=user_text,
                    origin_version_id=cur_ver.version_id,
                    origin_stage_number=cur_ver.version_number,
                    now_iso=now_iso,
                )
            elif effective_choice == "revise_proposal":
                record_proposal_decision_tx(
                    conn,
                    session_id=cur_session.session_id,
                    proposal_id=(
                        proposal.proposal_id
                        if proposal is not None
                        else challenge.source_proposal_turn_id
                    ),
                    decision="reject",
                    changes=_challenged_changes(cur_ver.rows, source_binding, proposal),
                    language=cur_session.language,
                    origin_version_id=cur_ver.version_id,
                    origin_stage_number=cur_ver.version_number,
                    now_iso=now_iso,
                )
            if effective_choice in {"keep_proposal", "cancel_challenge", "revise_proposal"}:
                conn.execute(
                    "UPDATE change_proposals SET status = 'superseded', decided_at = ? "
                    "WHERE session_id = ? AND status = 'pending'",
                    (now_iso, cur_session.session_id),
                )
                _update_turn_binding_status_tx(
                    conn,
                    session_id=cur_session.session_id,
                    turn_id=challenge.source_proposal_turn_id,
                    status="stale",
                )
            visible_user = user_text or str(effective_choice)
            insert_turn_tx(
                conn,
                turn_id=user_turn_id,
                session_id=cur_session.session_id,
                request_id=idempotency_key,
                role="user",
                content=visible_user,
                language=cur_session.language,
                version_id=cur_ver.version_id,
                created_at=now_iso,
            )
            insert_turn_tx(
                conn,
                turn_id=assistant_turn_id,
                session_id=cur_session.session_id,
                request_id=idempotency_key,
                role="assistant",
                content=assistant_text,
                language=cur_session.language,
                version_id=cur_ver.version_id,
                created_at=now_iso,
                guidance=guidance,
                proposal_binding=new_binding,
                model=model,
                attempts_used=attempts_used,
                latency_ms=latency_ms,
            )
            new_proposal_id: str | None = None
            if executed_proposal_payload is not None:
                new_proposal_id = uuid.uuid4().hex
                conn.execute(
                    "INSERT INTO change_proposals("
                    "proposal_id, session_id, base_version_id, assistant_turn_id, status, "
                    "proposal_json, created_at"
                    ") VALUES (?, ?, ?, ?, 'pending', ?, ?)",
                    (
                        new_proposal_id,
                        cur_session.session_id,
                        cur_ver.version_id,
                        assistant_turn_id,
                        dump_json(executed_proposal_payload),
                        now_iso,
                    ),
                )
            reason_turn_id = (
                user_turn_id if effective_choice is None else challenge.current_reason_turn_id
            )
            conn.execute(
                "UPDATE revision_challenges SET status = ?, current_reason_turn_id = ?, "
                "reviews_json = ?, disagreement_json = ?, updated_at = ? WHERE challenge_id = ?",
                (
                    next_status,
                    reason_turn_id,
                    dump_json(reviews),
                    dump_json(guidance.get("disagreement")),
                    now_iso,
                    challenge.challenge_id,
                ),
            )
            append_audit_event_tx(
                conn,
                cur_session.session_id,
                disagreement_event_type,
                {
                    "challengeId": challenge.challenge_id,
                    "versionId": cur_ver.version_id,
                    "status": next_status,
                    "choice": effective_choice,
                    "subject": "ai_revision_challenge",
                    "disagreement": _challenge_disagreement_audit_summary(
                        guidance.get("disagreement")
                    ),
                    **({"proposalId": new_proposal_id} if new_proposal_id else {}),
                },
                now_iso,
            )
            verified_proposal = (
                new_proposal_id is not None or replacement_offer_generated
            )
            proposal_requested = effective_choice in {"keep_proposal", "revise_proposal"}
            deterministic_receipt = effective_choice in {"keep_proposal", "cancel_challenge"}
            append_audit_event_tx(
                conn,
                cur_session.session_id,
                "reply_delivery_outcome",
                {
                    "messageKey": idempotency_key,
                    "requestId": request_id or idempotency_key,
                    "task": "challenge",
                    "baseVersionId": cur_ver.version_id,
                    "challengeId": challenge.challenge_id,
                    "modelGenerationSucceeded": not search_exhausted and not deterministic_receipt,
                    "deterministicReceipt": deterministic_receipt,
                    "reliableBodyDelivered": True,
                    "fullQualityPassed": not search_exhausted,
                    "verifiedProposal": verified_proposal,
                    "proposalRequested": proposal_requested,
                    "attemptsUsed": attempts_used,
                    "latencyMs": latency_ms,
                    "attemptFailures": attempt_records,
                    **(
                        {"failureCode": "PROPOSAL_SEARCH_EXHAUSTED"}
                        if search_exhausted
                        else {}
                    ),
                },
                now_iso,
            )
            result_payload = {
                "challengeId": challenge.challenge_id,
                "status": next_status,
                **({"proposalId": new_proposal_id} if new_proposal_id else {}),
            }
            if complete_idempotency_scope:
                OperationalRepository.complete_key_tx(
                    conn,
                    cur_session.session_id,
                    complete_idempotency_scope,
                    idempotency_key,
                    response=result_payload,
                )
        if complete_idempotency_scope:
            return {**result_payload, "_idempotencyCompleted": True}
        return result_payload
