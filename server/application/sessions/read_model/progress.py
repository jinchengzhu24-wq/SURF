"""Pure progress-context and failure/interaction projection helpers for read_model."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from server.application.sessions.design_notes import project_design_notes
from server.application.sessions.disagreements import (
    active_disagreement_payload,
    find_active_disagreement,
)
from server.core.clock import parse_iso
from server.domain.memory import ensure_design_context
from server.domain.notes import version_lineage
from server.domain.proposals import BINARY_ACTIVE_STATUSES, BinaryDiscoveryState
from server.persistence.models import (
    AuditEventRecord,
    ComponentRecoveryTaskRecord,
    DesignNoteRecord,
    LevelVersionRecord,
    PlayAttemptRecord,
    SessionReadModel,
)


def serialize_play_attempt(attempt: PlayAttemptRecord) -> dict[str, Any]:
    return {
        "attemptId": attempt.attempt_id,
        "status": attempt.status,
        "issuedAt": attempt.issued_at,
        "loadedAt": attempt.loaded_at,
        "firstMoveAt": attempt.first_move_at,
        "finishedAt": attempt.finished_at,
        "durationSeconds": attempt.duration_seconds,
        "moveCount": attempt.move_count,
        "pushCount": attempt.push_count,
        "restartCount": attempt.restart_count,
        "minimumMoves": attempt.minimum_moves,
        "minimumPushes": attempt.minimum_pushes,
    }


def build_progress_context(
    version: LevelVersionRecord,
    *,
    context: Mapping[str, Any],
    notes: Sequence[DesignNoteRecord],
    stage_numbers: Mapping[str, int],
    parent_by_version: Mapping[str, str | None],
    turn_created_at: Mapping[str, str],
) -> dict[str, Any]:
    """Progress drawer for one Stage: session design notes plus this Stage's open questions."""
    state = ensure_design_context(context)

    def _stage_num(vid: str | None) -> int:
        return stage_numbers.get(vid or "", version.version_number)

    return {
        "versionId": version.version_id,
        "stageNumber": version.version_number,
        "parentVersionId": version.parent_version_id,
        "designNotes": project_design_notes(
            notes, lineage=version_lineage(version.version_id, parent_by_version)
        ),
        "questionRecords": [
            {
                "questionId": q.id,
                "question": q.question,
                "status": (
                    "answered"
                    if q.status == "answered"
                    else "ignored"
                    if q.status == "ignored"
                    else "unanswered"
                ),
                "askedAtStageNumber": _stage_num(q.source_stage_id),
                "answeredAtStageNumber": (
                    _stage_num(q.answered_at_stage_id) if q.answered_at_stage_id else None
                ),
                "ignoredAtStageNumber": (
                    _stage_num(q.ignored_at_stage_id) if q.ignored_at_stage_id else None
                ),
                "sourceTurnId": q.source_turn_id,
                "answeredByTurnId": q.resolved_by_turn_id,
                "updatedAt": q.ignored_at
                or turn_created_at.get(
                    q.resolved_by_turn_id or q.updated_from_turn_id or q.source_turn_id or ""
                ),
            }
            for q in state.open_questions
            if q.source_kind in {"visible_output", "legacy"}
        ],
    }


def build_last_message_failure(
    read_model: SessionReadModel,
    events: list[AuditEventRecord],
    topic_state: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    version_id = read_model.session.current_version_id
    failure = next(
        (
            ev
            for ev in reversed(events)
            if ev.event_type == "message_generation_failed"
            and ev.payload.get("baseVersionId") == version_id
        ),
        None,
    )
    if failure is None:
        return None
    key = failure.payload.get("messageKey")
    current_turns = [t for t in read_model.turns if t.version_id == version_id]
    if not key or any(t.role == "assistant" and t.request_id == key for t in current_turns):
        return None
    if current_turns and max(t.created_at for t in current_turns) > failure.created_at:
        return None
    if topic_state and topic_state.get("versionId") == version_id:
        if topic_state.get("status") in {"cancelled", "proposal_ready"}:
            topic_keys = {
                topic_state.get("initialMessageKey"),
                (topic_state.get("retryAction") or {}).get("idempotencyKey"),
            }
            if key in topic_keys:
                return None
    details = failure.payload.get("details") or {}
    allowed = (
        "task",
        "failureStage",
        "failureKind",
        "failureCode",
        "attemptsUsed",
        "maximumAttempts",
        "recoveryState",
        "component",
        "repairAttemptsUsed",
        "maximumRepairAttempts",
    )
    return {
        "messageKey": key,
        "baseVersionId": version_id,
        "code": failure.payload.get("code"),
        "requestId": failure.payload.get("requestId"),
        "retryable": bool(failure.payload.get("retryable", True)),
        "committed": False,
        "details": {name: details[name] for name in allowed if name in details},
    }


def build_interaction_state(
    read_model: SessionReadModel,
    events: list[AuditEventRecord],
    recovery_tasks: list[ComponentRecoveryTaskRecord],
    *,
    now: datetime,
) -> dict[str, Any]:
    version_id = read_model.session.current_version_id
    current_ver = next((v for v in read_model.versions if v.version_id == version_id), None)
    active_dis = active_disagreement_payload(
        find_active_disagreement(read_model.challenges, version_id or "") if current_ver else None
    )
    revision = max(
        (
            ev.id
            for ev in events
            if ev.event_type.startswith("disagreement_") or ev.event_type == "component_recovery"
        ),
        default=0,
    )
    recoveries: list[dict[str, Any]] = []
    for task_rec in recovery_tasks:
        state = task_rec.state
        if state.get("baseVersionId") != version_id:
            continue
        status = str(state.get("status") or "pending")
        if (
            status == "claimed"
            and state.get("leaseUntil")
            and parse_iso(state["leaseUntil"]) <= now
        ):
            status = "retry_pending"
        attempts_used = int(state.get("attemptsUsed") or 0)
        recoveries.append(
            {
                "recoveryId": task_rec.recovery_id,
                "component": state.get("component") or task_rec.target_kind,
                "status": status,
                "attemptsUsed": attempts_used,
                "baseVersionId": version_id,
                "nextAttemptKey": f"{task_rec.recovery_id}-{attempts_used + 1}",
                "leaseUntil": state.get("leaseUntil"),
            }
        )
    dis_id = active_dis.get("disagreementId") if isinstance(active_dis, Mapping) else None
    return {
        "versionId": version_id,
        "revision": revision,
        "disagreementId": dis_id,
        "disagreementStatus": "active" if active_dis else None,
        "proposalBlocked": bool(active_dis and active_dis.get("status") == "active"),
        "recoveries": recoveries,
    }


def build_proposal_flow_state(
    read_model: SessionReadModel,
    topic_state: Mapping[str, Any] | None,
) -> dict[str, Any]:
    if (
        isinstance(topic_state, Mapping)
        and topic_state.get("versionId") == read_model.session.current_version_id
    ):
        try:
            model = BinaryDiscoveryState.model_validate(
                {**topic_state, "sessionId": read_model.session.session_id}
            )
            return model.public_flow()
        except ValueError:
            if topic_state.get("status") in BINARY_ACTIVE_STATUSES:
                raw_pq = topic_state.get("pendingQuestion")
                safe_pq: dict[str, Any] | None = None
                if isinstance(raw_pq, Mapping):
                    safe_pq = {
                        k: v
                        for k, v in raw_pq.items()
                        if k != "_internalChoices" and not str(k).startswith("_")
                    }
                    if isinstance(safe_pq.get("choices"), list):
                        safe_pq["choices"] = [
                            {
                                "choiceId": c.get("choiceId"),
                                "letter": c.get("letter"),
                                "label": c.get("label"),
                            }
                            for c in safe_pq["choices"]
                            if isinstance(c, Mapping)
                        ]
                raw_count = topic_state.get("questionCount")
                if isinstance(raw_count, int) and not isinstance(raw_count, bool) and raw_count > 0:
                    q_count = raw_count
                else:
                    pq_num = (
                        int(safe_pq.get("number") or 0)
                        if isinstance(safe_pq, Mapping)
                        and isinstance(safe_pq.get("number"), int)
                        and not isinstance(safe_pq.get("number"), bool)
                        else 0
                    )
                    q_count = max(len(topic_state.get("choices") or ()), pq_num)
                return {
                    "active": True,
                    "status": topic_state.get("status"),
                    "topicId": topic_state.get("topicId"),
                    "interactionMode": "binary_choice",
                    "clarificationQuestionCount": q_count,
                    "pendingQuestion": safe_pq,
                    "retryAction": topic_state.get("retryAction"),
                    "retryable": topic_state.get("status") == "retry_pending",
                    "failureCategory": topic_state.get("failureCode"),
                    "canSupplement": False,
                    "recoverySuggestions": [],
                }
    return {
        "active": False,
        "status": "inactive",
        "topicId": None,
        "clarificationQuestionCount": 0,
        "canSupplement": False,
        "retryable": False,
        "failureCategory": None,
        "recoverySuggestions": [],
    }


def build_draft_preview(read_model: SessionReadModel) -> dict[str, Any] | None:
    session = read_model.session
    if not session.draft_rows:
        return None
    latest_regen = read_model.draft_regenerations[0] if read_model.draft_regenerations else None
    return {
        "rows": list(session.draft_rows),
        "validation": session.draft_validation,
        "generation": session.draft_generation,
        "regenerationStatus": latest_regen.status if latest_regen else None,
        "regenerationRequestId": latest_regen.request_id if latest_regen else None,
        "regenerationRequestedAt": latest_regen.requested_at if latest_regen else None,
        "regenerationUpdatedAt": latest_regen.updated_at if latest_regen else None,
        "failureCode": latest_regen.failure_code if latest_regen else None,
        "mutable": session.current_version_id is None,
    }
