"""Ordinary Policy-2 conversation handler (LLM chat + DesignContext + protected refusal)."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from server.application.sessions import (
    RoomSyncWriter,
    append_audit_event_tx,
    build_disagreement_audit_summary,
)
from server.application.sessions.design_notes import (
    PromptNotes,
    UsedNotes,
    answer_open_questions_tx,
    build_prompt_notes,
    record_edit_response_tx,
    record_open_question_tx,
    resolve_used_notes,
)
from server.application.sessions.disagreements import (
    HUMAN_EDIT,
    close_human_edit_disagreement_tx,
)
from server.core.clock import Clock
from server.core.llm_client import AttemptFailure, attempt_failures_field
from server.domain.errors import ConflictError
from server.domain.notes import version_lineage
from server.domain.proposals import render_protected_refusal
from server.llm.pipelines.chat import ChatPipeline
from server.llm.pipelines.understanding import TurnRoutingResult
from server.persistence.database import SQLiteDatabase, dump_json
from server.persistence.models import SessionReadModel
from server.persistence.repositories.operational_repo import OperationalRepository

from .._shared import (
    apply_turn_intent_hypothesis,
    build_play_summary,
    insert_turn_tx,
    require_current_version_tx,
    serialize_turns_for_llm,
)


class OrdinaryChatHandler:
    """Handles non-proposal Policy-2 dialogue turns and deterministic protected refusals."""

    def __init__(
        self,
        db: SQLiteDatabase,
        chat_pipeline: ChatPipeline | None,
        *,
        room_sync: RoomSyncWriter | None = None,
        clock: Clock,
    ) -> None:
        self._db = db
        self._chat_pipeline = chat_pipeline
        self._room_sync = room_sync
        self._clock = clock

    async def handle(
        self,
        *,
        read_model: SessionReadModel,
        user_text: str,
        idempotency_key: str,
        request_id: str,
        routing: TurnRoutingResult | None = None,
        deadline: float | None = None,
        human_edit_engaged: bool = False,
        human_edit_recovery_needed: bool = False,
        active_disagreement: Mapping[str, Any] | None = None,
        recovery_task: Mapping[str, Any] | None = None,
        complete_idempotency_scope: str | None = None,
        routing_fallback_code: str | None = None,
        routing_fallback_failures: tuple[AttemptFailure, ...] = (),
    ) -> dict[str, Any]:
        """Run ChatPipeline OUTSIDE write_tx (or emit deterministic refusal), then commit.

        `routing_fallback_code` marks a turn whose routing failed: the reply is generated
        without a routing hint and audited as not full quality, with the routing failures.
        """
        session = read_model.session
        base_vid = session.current_version_id
        if not base_vid:
            raise ConflictError("STAGE_NOT_INITIALIZED", "error.version_conflict")
        current_ver = next((v for v in read_model.versions if v.version_id == base_vid), None)
        if current_ver is None:
            raise ConflictError("VERSION_CONFLICT", "error.version_conflict")

        # Failed model attempts of this turn (routing plus reply), for the audit (L13).
        attempt_failures = (
            tuple(routing.attempt_failures)
            if routing is not None
            else tuple(routing_fallback_failures)
        )
        if routing is not None and routing.protected_change_requested:
            reply_text = render_protected_refusal(
                routing.protected_entities, user_text, session.language
            )
            guidance: dict[str, Any] = {
                "replyType": "protected_refusal",
                "protectedEntities": list(routing.protected_entities),
            }
            model, attempts_used, latency_ms = "deterministic", 0, 0
            link_stats: dict[str, Any] | None = None
            used_notes: UsedNotes | None = None
        else:
            if self._chat_pipeline is None:
                raise ConflictError("LLM_UNAVAILABLE", "error.configuration")
            stage_by_version = {v.version_id: v.version_number for v in read_model.versions}
            conversation = [
                *serialize_turns_for_llm(read_model.turns, stage_by_version),
                {
                    "role": "user",
                    "content": user_text,
                    "language": session.language,
                    "versionId": base_vid,
                    "stageNumber": current_ver.version_number,
                },
            ]
            prompt_notes: PromptNotes = build_prompt_notes(
                read_model.design_notes,
                lineage=version_lineage(
                    base_vid, {v.version_id: v.parent_version_id for v in read_model.versions}
                ),
                with_ids=True,
                include_questions=True,
            )
            routing_hint = (
                routing.payload.model_dump(by_alias=True) if routing is not None else None
            )
            chat_res = await self._chat_pipeline.generate_chat_reply(
                conversation=conversation,
                grid_or_rows=current_ver.rows,
                language=session.language,
                solver_metrics=current_ver.solver,
                play_summary=build_play_summary(read_model.play_attempts, base_vid),
                design_notes=prompt_notes.entries,
                stage_number=current_ver.version_number,
                active_disagreement=active_disagreement,
                routing_hint=routing_hint,
                entity_bindings=current_ver.entity_bindings,
                deadline=deadline,
                request_id=request_id or idempotency_key,
            )
            reply_text = chat_res.assistant_message
            guidance = dict(chat_res.guidance or {})
            guidance.pop("proposalOffer", None)
            used_notes = resolve_used_notes(chat_res.used_notes, prompt_notes)
            if used_notes.badges:
                guidance["sourceNotes"] = used_notes.badges
            model = chat_res.model
            attempts_used = chat_res.attempts_used
            latency_ms = chat_res.latency_ms
            link_stats = dict(chat_res.link_stats)
            attempt_failures = (*attempt_failures, *chat_res.attempt_failures)

        now_iso = self._clock.utc_now()
        user_turn_id = uuid.uuid4().hex
        assistant_turn_id = uuid.uuid4().hex
        claims = (guidance.get("_intentDecision") or {}).get("claims")
        rec_id: str | None = None

        with self._db.write_tx() as conn:
            cur_session, cur_ver = require_current_version_tx(
                conn, session.session_id, current_ver.version_id, clock=self._clock
            )
            updated_ctx, intent_audit = apply_turn_intent_hypothesis(
                cur_ver.design_context,
                version_id=cur_ver.version_id,
                user_turn_id=user_turn_id,
                assistant_turn_id=assistant_turn_id,
                guidance=guidance,
                semantic_claims=claims,
            )
            dis_acknowledged_payload: dict[str, Any] | None = None
            if (
                human_edit_engaged
                and isinstance(active_disagreement, Mapping)
                and active_disagreement.get("subject") == HUMAN_EDIT
            ):
                ack_payload = {
                    **dict(active_disagreement),
                    "status": "acknowledged",
                    "displayCard": False,
                    "resolution": None,
                }
                if close_human_edit_disagreement_tx(
                    conn,
                    session_id=cur_session.session_id,
                    disagreement_id=str(active_disagreement.get("disagreementId") or ""),
                    status="acknowledged",
                    disagreement=ack_payload,
                    now_iso=now_iso,
                ):
                    dis_acknowledged_payload = ack_payload
                    guidance["disagreement"] = ack_payload
                    engagement = (
                        getattr(routing.payload, "human_edit_engagement", None)
                        if routing is not None
                        else None
                    )
                    record_edit_response_tx(
                        conn,
                        session_id=cur_session.session_id,
                        disagreement_id=str(active_disagreement.get("disagreementId") or ""),
                        response_span=engagement.evidence_span if engagement is not None else "",
                        origin_version_id=cur_ver.version_id,
                        origin_stage_number=cur_ver.version_number,
                        now_iso=now_iso,
                    )
                    answer_open_questions_tx(
                        conn,
                        session_id=cur_session.session_id,
                        version_id=cur_ver.version_id,
                        now_iso=now_iso,
                    )
            follow_up = str(guidance.get("followUpQuestion") or "").strip()
            if follow_up:
                record_open_question_tx(
                    conn,
                    session_id=cur_session.session_id,
                    turn_id=assistant_turn_id,
                    question=follow_up,
                    origin_version_id=cur_ver.version_id,
                    origin_stage_number=cur_ver.version_number,
                    now_iso=now_iso,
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
                turn_id=assistant_turn_id,
                session_id=cur_session.session_id,
                request_id=idempotency_key,
                role="assistant",
                content=reply_text,
                language=cur_session.language,
                version_id=cur_ver.version_id,
                created_at=now_iso,
                guidance=guidance,
                model=model,
                attempts_used=attempts_used,
                latency_ms=latency_ms,
            )
            if updated_ctx != (cur_ver.design_context or {}):
                conn.execute(
                    "UPDATE level_versions SET design_context_json = ? "
                    "WHERE session_id = ? AND version_id = ?",
                    (dump_json(updated_ctx), cur_session.session_id, cur_ver.version_id),
                )
            if dis_acknowledged_payload is not None:
                append_audit_event_tx(
                    conn,
                    cur_session.session_id,
                    "disagreement_acknowledged",
                    {
                        "versionId": cur_ver.version_id,
                        "turnId": assistant_turn_id,
                        "subject": "human_edit",
                        "disagreement": build_disagreement_audit_summary(
                            dis_acknowledged_payload
                        ),
                    },
                    now_iso,
                )
            if intent_audit is not None:
                append_audit_event_tx(
                    conn,
                    cur_session.session_id,
                    "intent_hypothesis_recorded",
                    {
                        "versionId": cur_ver.version_id,
                        "turnId": assistant_turn_id,
                        **intent_audit,
                    },
                    now_iso,
                )
                if intent_audit.get("evidenceId"):
                    append_audit_event_tx(
                        conn,
                        cur_session.session_id,
                        "intent_evidence_recorded",
                        {
                            "evidenceId": intent_audit["evidenceId"],
                            "kind": "expressed_direction",
                            "versionId": cur_ver.version_id,
                            "turnId": user_turn_id,
                            "observation": user_text[:500],
                        },
                        now_iso,
                    )
            append_audit_event_tx(
                conn,
                cur_session.session_id,
                "reply_delivery_outcome",
                {
                    "messageKey": idempotency_key,
                    "requestId": request_id or idempotency_key,
                    "task": "ordinary_chat",
                    "baseVersionId": cur_ver.version_id,
                    "modelGenerationSucceeded": model != "deterministic",
                    "deterministicReceipt": model == "deterministic",
                    "reliableBodyDelivered": True,
                    "fullQualityPassed": not (
                        human_edit_recovery_needed or routing_fallback_code is not None
                    ),
                    "attemptsUsed": attempts_used,
                    "latencyMs": latency_ms,
                    **attempt_failures_field(attempt_failures),
                    **({"coordinateLinks": link_stats} if link_stats is not None else {}),
                    **({"usedNotes": used_notes.audit()} if used_notes is not None else {}),
                    **(
                        {"routingFallback": {"code": routing_fallback_code}}
                        if routing_fallback_code is not None
                        else {}
                    ),
                    **(
                        {"component": "human_edit_engagement"}
                        if human_edit_recovery_needed
                        else {}
                    ),
                },
                now_iso,
            )
            if recovery_task is not None:
                rec_id = str(recovery_task["recoveryId"])
                rec_state = {
                    **dict(recovery_task["state"]),
                    "createdAt": str(recovery_task["state"].get("createdAt") or now_iso),
                    "sourceUserTurnId": user_turn_id,
                    "deliveredAssistantTurnId": assistant_turn_id,
                }
                conn.execute(
                    "INSERT INTO component_recovery_tasks("
                    "recovery_id, session_id, target_kind, target_id, state_json, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(recovery_id) DO UPDATE SET "
                    "target_kind = excluded.target_kind, "
                    "target_id = excluded.target_id, "
                    "state_json = excluded.state_json, "
                    "updated_at = excluded.updated_at",
                    (
                        rec_id,
                        cur_session.session_id,
                        str(recovery_task["targetKind"]),
                        str(recovery_task["targetId"]),
                        dump_json(rec_state),
                        now_iso,
                    ),
                )

            result_payload: dict[str, Any] = {
                "userTurnId": user_turn_id,
                "assistantTurnId": assistant_turn_id,
                "versionId": current_ver.version_id,
            }
            if rec_id is not None:
                result_payload["recoveryId"] = rec_id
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
