"""Native-async pipeline for Policy-2 turn routing, manual edit review, and challenge review."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from server.core.clock import SYSTEM_CLOCK, Clock
from server.core.grid import HEIGHT, TILE_VOID, WIDTH, Grid, parse_structural_grid
from server.core.llm_client import (
    AttemptFailure,
    LLMTransport,
    LLMValidationError,
    call_structured,
)
from server.core.text_spans import align_span
from server.i18n.messages import normalize_language
from server.llm.grounding import (
    build_stage_facts,
    find_internal_player_terms,
    sanitize_visible_text,
    validate_visible_language,
    verify_grounding,
)
from server.llm.prompts.understanding import (
    build_challenge_reason_messages,
    build_manual_edit_conflict_messages,
    build_manual_edit_review_messages,
    build_turn_routing_messages,
)
from server.llm.schemas import (
    ChallengeReasonReviewPayload,
    ManualEditReviewNoConflictPayload,
    ManualEditReviewWithConflictPayload,
    TurnRoutingPayload,
    TurnRoutingWithHumanEditPayload,
    build_manual_edit_conflict_classification_model,
)

_PROTECTED_COMPONENTS = frozenset({"outer_shell", "player", "boxes", "targets"})

_EXPLICIT_COORD_RE = re.compile(
    r"(?:[\(（]\s*(?P<row_p>\d{1,2})\s*[,，]\s*(?P<col_p>\d{1,2})\s*[\)）]"
    r"|(?:row|line)\s*(?P<row_e>\d{1,2})\s*,?\s*(?:column|col)\.?\s*(?P<col_e>\d{1,2})"
    r"|第\s*(?P<row_z>\d{1,2})\s*行[\s,，、]*第\s*(?P<col_z>\d{1,2})\s*列)",
    re.IGNORECASE,
)
_REVIEW_PROTECT_COORD_COMMA_RE = re.compile(r"(?<=\d)[,，](?=\s*\d)")
_REVIEW_PROTECT_ROW_COL_COMMA_RE = re.compile(
    r"((?:row|line)\s*\d{1,2})\s*,\s*((?:column|col)\b)"
    r"|(第\s*\d{1,2}\s*行)\s*[,，、]\s*(第\s*\d{1,2}\s*列)",
    re.IGNORECASE,
)
_REVIEW_CLAUSE_SPLIT_RE = re.compile(r"[,，;；.!?。！？\r\n]+")
_NON_COORD_PAREN_PREFIX_RE = re.compile(
    r"(?:\b(?:dimensions?|size|grid\s+size|steps?|pushes?|moves?|delta|deltas|"
    r"scores?|counts?|totals?|ratio|bounds?|range|limits?|metrics?|stats?|solution)\b"
    r"|尺寸|维度|大小|步数|推数|推动|步/推|数量|计数)\s*[:：=]?\s*$",
    re.IGNORECASE,
)
_NON_COORD_PAREN_SUFFIX_RE = re.compile(
    r"^\s*(?:\b(?:steps?|pushes?|moves?)\b|步|推)",
    re.IGNORECASE,
)
_VOID_DESCRIPTION_CLAUSE_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:void|exterior|outside|out\s+of\s+bounds|non-playable)(?![A-Za-z0-9_])"
    r"|(?:地图外|边界外|外墙外|外壳外|外部|外侧|空白|虚空)",
    re.IGNORECASE,
)


def _extract_explicit_coords(text: str) -> list[tuple[int, int]]:
    """Extract explicit 1-based (row, col) coordinates from visible review prose."""
    protected = _REVIEW_PROTECT_COORD_COMMA_RE.sub("\x00", text)
    protected = _REVIEW_PROTECT_ROW_COL_COMMA_RE.sub(
        lambda m: (
            f"{m.group(1)}\x00 {m.group(2)}"
            if m.group(1) is not None
            else f"{m.group(3)}\x00{m.group(4)}"
        ),
        protected,
    )
    clauses = [
        piece.replace("\x00", ",").strip() for piece in _REVIEW_CLAUSE_SPLIT_RE.split(protected)
    ]
    coords: list[tuple[int, int]] = []
    for clause in clauses:
        if not clause or _VOID_DESCRIPTION_CLAUSE_RE.search(clause):
            continue
        for match in _EXPLICIT_COORD_RE.finditer(clause):
            groups = match.groupdict()
            is_bare_paren = groups.get("row_p") is not None and groups.get("col_p") is not None
            if is_bare_paren:
                prefix = clause[max(0, match.start() - 32) : match.start()]
                suffix = clause[match.end() : match.end() + 20]
                if _NON_COORD_PAREN_PREFIX_RE.search(prefix) or _NON_COORD_PAREN_SUFFIX_RE.search(
                    suffix
                ):
                    continue
            for suffix_key in ("p", "e", "z"):
                row_s, col_s = groups.get(f"row_{suffix_key}"), groups.get(f"col_{suffix_key}")
                if row_s is not None and col_s is not None:
                    coord = (int(row_s), int(col_s))
                    if coord not in coords:
                        coords.append(coord)
                    break
    return coords


def _extract_verified_diff_coords(review_context: Mapping[str, Any]) -> list[tuple[int, int]]:
    """Extract 1-based (row, col) coordinates from reviewContext diff / verifiedDiff entries."""
    raw_items: Any = review_context.get("diff")
    if not isinstance(raw_items, Sequence) or isinstance(raw_items, (str, bytes)):
        raw_items = review_context.get("verifiedDiff")
    if not isinstance(raw_items, Sequence) or isinstance(raw_items, (str, bytes)):
        return []
    coords: list[tuple[int, int]] = []
    for item in raw_items:
        if not isinstance(item, Mapping):
            continue
        row, col = item.get("row"), item.get("column")
        x, y = item.get("x"), item.get("y")
        coord: tuple[int, int] | None = None
        if (
            isinstance(row, int)
            and not isinstance(row, bool)
            and isinstance(col, int)
            and not isinstance(col, bool)
        ):
            coord = (row, col)
        elif (
            isinstance(x, int)
            and not isinstance(x, bool)
            and isinstance(y, int)
            and not isinstance(y, bool)
        ):
            coord = (y + 1, x + 1)
        if coord is not None and coord not in coords:
            coords.append(coord)
    return coords


@dataclass(frozen=True, slots=True)
class TurnRoutingResult:
    """Validated lightweight routing output with deterministic protected-edit check."""

    payload: TurnRoutingPayload
    protected_change_requested: bool
    protected_entities: tuple[str, ...]
    attempts_used: int
    request_id: str
    latency_ms: int
    usage: dict[str, int | None] = field(default_factory=dict)
    attempt_failures: tuple[AttemptFailure, ...] = ()


@dataclass(frozen=True, slots=True)
class ManualEditConflictResult:
    """Frozen conflict adjudication over confirmed directions and concrete edit evidence."""

    verdict: str
    decision_source: str
    confirmed_direction_ids: tuple[str, ...]
    effect_evidence_ids: tuple[str, ...]
    comparisons: tuple[dict[str, Any], ...]
    attempts_used: int = 0
    request_id: str = ""
    latency_ms: int = 0
    attempt_failures: tuple[AttemptFailure, ...] = ()


@dataclass(frozen=True, slots=True)
class ManualEditReviewResult:
    """Validated opening + comparison review + optional LET'S DISCUSS conflict card."""

    opening_message: str
    assessment: dict[str, Any]
    review_message: str
    conflict: dict[str, Any] | None
    attempts_used: int
    request_id: str
    latency_ms: int
    usage: dict[str, int | None] = field(default_factory=dict)
    attempt_failures: tuple[AttemptFailure, ...] = ()


@dataclass(frozen=True, slots=True)
class ChallengeReasonResult:
    """Structured classification of a player's challenge reason."""

    relation: str
    merit: str
    comparison: str
    reply: str
    attempts_used: int
    request_id: str
    latency_ms: int
    attempt_failures: tuple[AttemptFailure, ...] = ()
    # Optional 1-based designNotes index the relation refers to (unchecked; see callers).
    related_note: int | None = None


class UnderstandingPipeline:
    """Native-async understanding, routing, manual-edit review, and challenge review pipeline."""

    def __init__(
        self,
        transport: LLMTransport,
        *,
        model: str,
        clock: Clock | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> None:
        self.transport = transport
        self.model = model
        self.clock = clock if clock is not None else SYSTEM_CLOCK
        self.extra_body = dict(extra_body) if extra_body is not None else None

    async def route_turn(
        self,
        latest_user_message: str,
        *,
        previous_user_messages: Sequence[str] = (),
        active_disagreement: Mapping[str, Any] | None = None,
        has_active_proposal: bool = False,
        deadline: float | None = None,
        request_id: str = "",
        max_attempts: int = 2,
    ) -> TurnRoutingResult:
        """Run Policy-2 lightweight routing (15s cap) with verbatim evidenceSpan checks."""
        latest = str(latest_user_message or "").strip()
        if not latest:
            raise ValueError("A non-empty user message is required for turn routing.")

        active_human_edit = (
            isinstance(active_disagreement, Mapping)
            and active_disagreement.get("subject") == "human_edit"
            and active_disagreement.get("status", "active") == "active"
        )
        response_model: type[TurnRoutingPayload] = (
            TurnRoutingWithHumanEditPayload if active_human_edit else TurnRoutingPayload
        )
        messages = build_turn_routing_messages(
            latest_user_message=latest,
            previous_user_messages=previous_user_messages,
            active_disagreement=active_disagreement,
            has_active_proposal=has_active_proposal,
        )

        def _validate(parsed: TurnRoutingPayload) -> TurnRoutingPayload:
            # Spans differing from the message only in spacing, full/half width or case are
            # snapped back to the player's own characters (`align_span`).
            if parsed.evidence_span:
                aligned = align_span(parsed.evidence_span, latest)
                if aligned is None:
                    raise LLMValidationError(
                        "EVIDENCE_SPAN_MISMATCH",
                        f"evidenceSpan {parsed.evidence_span!r} must appear verbatim in "
                        "latestUserMessage.",
                    )
                parsed.evidence_span = aligned
            for idx, change in enumerate(parsed.changes):
                aligned = align_span(change.evidence_span, latest)
                if aligned is None:
                    raise LLMValidationError(
                        "CHANGE_EVIDENCE_MISMATCH",
                        f"changes[{idx}].evidenceSpan {change.evidence_span!r} must appear "
                        "verbatim in latestUserMessage.",
                    )
                change.evidence_span = aligned
            if isinstance(parsed, TurnRoutingWithHumanEditPayload):
                eng = parsed.human_edit_engagement
                if eng.decision == "engage":
                    aligned = align_span(eng.evidence_span, latest)
                    if aligned is None:
                        raise LLMValidationError(
                            "ENGAGEMENT_EVIDENCE_MISMATCH",
                            f"humanEditEngagement.evidenceSpan {eng.evidence_span!r} must "
                            "appear verbatim in latestUserMessage when decision='engage'.",
                        )
                    eng.evidence_span = aligned
            return parsed

        result = await call_structured(
            self.transport,
            task="turn_routing",
            model=self.model,
            messages=messages,
            response_model=response_model,
            validator=_validate,
            deadline=deadline,
            max_attempts=max_attempts,
            temperature=0.0,
            max_tokens=1024,
            attempt_timeout_seconds=15.0,
            extra_body=self.extra_body,
            clock=self.clock,
            request_id=request_id,
        )
        protected_hits = tuple(
            dict.fromkeys(
                c.component
                for c in result.parsed.changes
                if c.operation == "change" and c.component in _PROTECTED_COMPONENTS
            )
        )
        return TurnRoutingResult(
            result.parsed,
            bool(protected_hits),
            protected_hits,
            result.attempts_used,
            result.request_id,
            result.latency_ms,
            result.usage,
            result.attempt_failures,
        )

    async def classify_manual_edit_conflict(
        self,
        *,
        directions: Sequence[Mapping[str, Any]],
        effect_evidence: Sequence[Mapping[str, Any]],
        language: str = "en",
        deadline: float | None = None,
        request_id: str = "",
        max_attempts: int = 2,
    ) -> ManualEditConflictResult:
        """Adjudicate whether a verified manual edit conflicts with confirmed directions."""
        effect_ids = tuple(str(e["id"]) for e in effect_evidence if e.get("id"))
        expected_ids = list(dict.fromkeys(str(d["id"]) for d in directions if d.get("id")))
        if not expected_ids or not effect_ids:
            return ManualEditConflictResult(
                verdict="unrelated",
                decision_source="deterministic_no_comparable_evidence",
                confirmed_direction_ids=(),
                effect_evidence_ids=(),
                comparisons=(),
                request_id=request_id,
            )

        expected_set = set(expected_ids)
        response_model = build_manual_edit_conflict_classification_model(expected_ids)
        messages = build_manual_edit_conflict_messages(
            directions=directions, effect_evidence=effect_evidence, language=language
        )

        def _validate(parsed: Any) -> Any:
            returned = [item.direction_id for item in parsed.comparisons]
            counts = Counter(returned)
            missing = [did for did in expected_ids if did not in counts]
            unexpected = [did for did in dict.fromkeys(returned) if did not in expected_set]
            duplicates = [did for did, count in counts.items() if count > 1]
            if missing or unexpected or duplicates:
                details: list[str] = []
                if missing:
                    details.append(f"missing={missing}")
                if unexpected:
                    details.append(f"unexpected={unexpected}")
                if duplicates:
                    details.append(f"duplicates={duplicates}")
                raise LLMValidationError(
                    "DIRECTION_SLOTS_MISMATCH",
                    "comparisons must cover every supplied directionId exactly once "
                    f"({', '.join(details)}).",
                )
            return parsed

        result = await call_structured(
            self.transport,
            task="manual_edit_conflict_classification",
            model=self.model,
            messages=messages,
            response_model=response_model,
            validator=_validate,
            deadline=deadline,
            max_attempts=max_attempts,
            temperature=0.0,
            max_tokens=2400,
            attempt_timeout_seconds=25.0,
            extra_body=self.extra_body,
            clock=self.clock,
            request_id=request_id,
        )
        comparisons = tuple(
            {
                "confirmedDirectionId": item.direction_id,
                "relation": item.relation,
                "evidenceIds": list(effect_ids),
                "explanation": item.explanation.strip()[:800],
            }
            for item in result.parsed.comparisons
        )
        conflicts = [c for c in comparisons if c["relation"] == "conflict"]
        verdict = (
            "conflict"
            if conflicts
            else "unclear"
            if any(c["relation"] == "unclear" for c in comparisons)
            else "no_conflict"
        )
        relevant = conflicts or list(comparisons)
        return ManualEditConflictResult(
            verdict,
            "llm_adjudication",
            tuple(c["confirmedDirectionId"] for c in relevant),
            effect_ids,
            comparisons,
            result.attempts_used,
            result.request_id,
            result.latency_ms,
            result.attempt_failures,
        )

    async def generate_manual_edit_review(
        self,
        *,
        grid_or_rows: Grid | Sequence[str],
        conflict_decision: ManualEditConflictResult,
        review_context: Mapping[str, Any],
        language: str = "en",
        entity_bindings: Mapping[str, Any] | None = None,
        deadline: float | None = None,
        request_id: str = "",
        max_attempts: int = 2,
    ) -> ManualEditReviewResult:
        """Generate grounded manual-edit opening + comparison + optional LET'S DISCUSS card."""
        locale = normalize_language(language)
        grid = parse_structural_grid(grid_or_rows)
        requires_conflict = conflict_decision.verdict == "conflict"
        response_model: type[ManualEditReviewNoConflictPayload] = (
            ManualEditReviewWithConflictPayload
            if requires_conflict
            else ManualEditReviewNoConflictPayload
        )
        messages = build_manual_edit_review_messages(
            stage_snapshot=build_stage_facts(grid, entity_bindings).to_prompt_dict(),
            conflict_verdict=conflict_decision.verdict,
            review_context=review_context,
            language=locale,
        )

        verified_diff_coords = _extract_verified_diff_coords(review_context)
        verified_diff_coord_set = frozenset(verified_diff_coords)
        verified_diff_label = ", ".join(
            f"row {r}, column {c}" for r, c in verified_diff_coords[:8]
        )

        def _validate(
            parsed: ManualEditReviewNoConflictPayload,
        ) -> ManualEditReviewNoConflictPayload:
            opening_clean = sanitize_visible_text(parsed.opening_message, locale)
            review_clean = sanitize_visible_text(parsed.review_message, locale)
            if not opening_clean:
                raise LLMValidationError(
                    "EMPTY_BODY", "openingMessage cannot be empty after sanitization."
                )
            if not review_clean:
                raise LLMValidationError(
                    "EMPTY_BODY", "reviewMessage cannot be empty after sanitization."
                )
            if opening_clean.count("?") + opening_clean.count("？") > 0:
                raise LLMValidationError(
                    "REVIEW_MUST_BE_DECLARATIVE",
                    "openingMessage must be declarative and contain no '?' or '？'.",
                )
            if review_clean.count("?") + review_clean.count("？") > 0:
                raise LLMValidationError(
                    "REVIEW_MUST_BE_DECLARATIVE",
                    "reviewMessage must be declarative and contain no '?' or '？'.",
                )
            labeled_texts: list[tuple[str, str]] = [
                ("openingMessage", opening_clean),
                ("reviewMessage", review_clean),
            ]
            conflict = getattr(parsed, "conflict", None)
            if conflict is not None:
                c_user = sanitize_visible_text(conflict.user_position, locale)
                c_ai = sanitize_visible_text(conflict.ai_position, locale)
                c_core = sanitize_visible_text(conflict.core_disagreement, locale)
                c_next = sanitize_visible_text(conflict.next_question, locale)
                for field_name, value in (
                    ("conflict.userPosition", c_user),
                    ("conflict.aiPosition", c_ai),
                    ("conflict.coreDisagreement", c_core),
                    ("conflict.nextQuestion", c_next),
                ):
                    if not value:
                        raise LLMValidationError(
                            "EMPTY_BODY", f"{field_name} cannot be empty after sanitization."
                        )
                q_count = c_next.count("?") + c_next.count("？")
                if q_count != 1:
                    raise LLMValidationError(
                        "CONFLICT_QUESTION_COUNT",
                        f"conflict.nextQuestion must contain exactly one '?' or '？' "
                        f"(found {q_count}).",
                    )
                labeled_texts.extend(
                    (
                        ("conflict.userPosition", c_user),
                        ("conflict.aiPosition", c_ai),
                        ("conflict.coreDisagreement", c_core),
                        ("conflict.nextQuestion", c_next),
                    )
                )
            for field_name, text in labeled_texts:
                internal_terms = find_internal_player_terms(text)
                if internal_terms:
                    raise LLMValidationError(
                        "PLAYER_TEXT_INTERNAL_TERMS",
                        f"{field_name} is shown to the player and must not contain internal "
                        f"analysis terms {internal_terms}; address the player as 'you'.",
                    )
            grounding_msgs: list[str] = []
            leak_msgs: list[str] = []
            for field_name, text in labeled_texts:
                if verified_diff_coords:
                    for cited_row, cited_col in _extract_explicit_coords(text):
                        if not (1 <= cited_row <= HEIGHT and 1 <= cited_col <= WIDTH):
                            msg = (
                                f"{field_name}: Cited out-of-bounds coordinate "
                                f"row {cited_row}, column {cited_col}. Use exact 1-based "
                                f"coordinates from reviewContext.diff: {verified_diff_label}."
                            )
                            if msg not in grounding_msgs:
                                grounding_msgs.append(msg)
                            continue
                        if (
                            grid.tile_at(cited_col - 1, cited_row - 1) == TILE_VOID
                            and (cited_row, cited_col) not in verified_diff_coord_set
                        ):
                            msg = (
                                f"{field_name}: Cited row {cited_row}, column {cited_col} "
                                "is void (' ') outside the playable map, not a changed cell. "
                                "Cite the exact 1-based changed coordinates from "
                                f"reviewContext.diff: {verified_diff_label}."
                            )
                            if msg not in grounding_msgs:
                                grounding_msgs.append(msg)
                for issue in verify_grounding(text, grid, entity_bindings):
                    msg = f"{field_name}: {issue.message}"
                    if msg not in grounding_msgs:
                        grounding_msgs.append(msg)
                for leak in validate_visible_language(text, locale):
                    msg = f"{field_name}: {leak}"
                    if msg not in leak_msgs:
                        leak_msgs.append(msg)
            if grounding_msgs:
                raise LLMValidationError(
                    "GROUNDING_MISMATCH", "; ".join(grounding_msgs[:4])
                )
            if leak_msgs:
                raise LLMValidationError("INTERNAL_TOKEN_LEAK", "; ".join(leak_msgs[:4]))
            return parsed

        result = await call_structured(
            self.transport,
            task="manual_edit_review",
            model=self.model,
            messages=messages,
            response_model=response_model,
            validator=_validate,
            deadline=deadline,
            max_attempts=max_attempts,
            temperature=0.3,
            max_tokens=2600,
            attempt_timeout_seconds=55.0,
            extra_body=self.extra_body,
            clock=self.clock,
            request_id=request_id,
        )
        conflict_dict: dict[str, Any] | None = None
        parsed_conflict = getattr(result.parsed, "conflict", None)
        if parsed_conflict is not None:
            conflict_dict = {
                "status": "active",
                "subject": "human_edit",
                "userPosition": sanitize_visible_text(parsed_conflict.user_position, locale),
                "aiPosition": sanitize_visible_text(parsed_conflict.ai_position, locale),
                "coreDisagreement": sanitize_visible_text(
                    parsed_conflict.core_disagreement, locale
                ),
                "nextQuestion": sanitize_visible_text(parsed_conflict.next_question, locale),
                "resolution": None,
            }
        return ManualEditReviewResult(
            sanitize_visible_text(result.parsed.opening_message, locale),
            result.parsed.assessment.model_dump(by_alias=True),
            sanitize_visible_text(result.parsed.review_message, locale),
            conflict_dict,
            result.attempts_used,
            result.request_id,
            result.latency_ms,
            result.usage,
            result.attempt_failures,
        )

    async def review_challenge_reason(
        self,
        *,
        user_reason: str,
        proposal_summary: str,
        design_notes: Sequence[str] = (),
        language: str = "en",
        deadline: float | None = None,
        request_id: str = "",
        max_attempts: int = 2,
    ) -> ChallengeReasonResult:
        """Classify a designer's challenge reason against an active proposal and earlier notes."""
        locale = normalize_language(language)
        messages = build_challenge_reason_messages(
            user_reason=user_reason,
            proposal_summary=proposal_summary,
            design_notes=design_notes,
            language=locale,
        )

        def _validate_challenge(
            parsed: ChallengeReasonReviewPayload,
        ) -> ChallengeReasonReviewPayload:
            cleaned = sanitize_visible_text(parsed.comparison, locale)
            if not cleaned:
                raise LLMValidationError(
                    "EMPTY_BODY", "comparison cannot be empty after sanitization."
                )
            leaks = validate_visible_language(cleaned, locale)
            if leaks:
                joined = "; ".join(dict.fromkeys(leaks[:4]))
                raise LLMValidationError("INTERNAL_TOKEN_LEAK", f"comparison: {joined}")
            reply = sanitize_visible_text(parsed.reply, locale)
            if not reply:
                raise LLMValidationError("EMPTY_BODY", "reply cannot be empty after sanitization.")
            internal_terms = find_internal_player_terms(reply)
            if internal_terms:
                raise LLMValidationError(
                    "PLAYER_TEXT_INTERNAL_TERMS",
                    "reply is shown to the player and must not contain internal analysis "
                    f"terms {internal_terms}; address the player as 'you'.",
                )
            if "?" in reply or "？" in reply:
                raise LLMValidationError(
                    "PLAYER_TEXT_QUESTION",
                    "reply must not ask a question; the interface asks the follow-up.",
                )
            return parsed

        result = await call_structured(
            self.transport,
            task="challenge_reason_review",
            model=self.model,
            messages=messages,
            response_model=ChallengeReasonReviewPayload,
            validator=_validate_challenge,
            deadline=deadline,
            max_attempts=max_attempts,
            temperature=0.0,
            max_tokens=500,
            attempt_timeout_seconds=18.0,
            extra_body=self.extra_body,
            clock=self.clock,
            request_id=request_id,
        )
        return ChallengeReasonResult(
            result.parsed.relation,
            result.parsed.merit,
            sanitize_visible_text(result.parsed.comparison, locale),
            sanitize_visible_text(result.parsed.reply, locale),
            result.attempts_used,
            result.request_id,
            result.latency_ms,
            result.attempt_failures,
            result.parsed.related_note,
        )
