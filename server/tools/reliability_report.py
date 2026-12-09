"""Read-only reliability audit CLI for the unified SQLite WAL database."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from server.persistence.database import DEFAULT_DATABASE_PATH

EVENT_TYPES = (
    "message_generation_failed",
    "reply_generation_failed",
    "challenge_reason_review_pending",
    "reply_delivery_outcome",
    "component_recovery",
    "reply_pipeline_diagnostic",
)

CATEGORY_LABELS = {
    "upstream_timeout": "请求时间预算或模型/网络超时",
    "upstream_service": "模型上游连接、限流或服务错误",
    "validation_rejected": "输出或证据验证未通过（需人工判断原因）",
    "no_feasible_candidate": "没有找到合格候选",
    "permission_or_contract": "权限或执行合同限制",
    "state_or_delivery": "版本、幂等或交付状态问题",
    "configuration": "服务配置问题",
    "component_quality": "辅助组件或表达质量问题",
    "component_review_validation": "组件复核技术故障（不代表模型理解错误）",
    "component_repair": "局部补丁格式、边界或依据验证失败",
    "unknown": "记录不足，原因未确定",
}


def _safe_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _safe_key_part(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _safe_nonneg_int(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return max(0, value)


def failure_category(code: Any, details: Any = None) -> str:
    if _safe_dict(details).get("failureKind") == "review_validation":
        return "component_review_validation"
    upper = str(code or "").upper()
    if upper.startswith("PATCH_"):
        return "component_repair"
    if (
        "SESSION_" in upper
        or "COCREATION_EXPIRED" in upper
        or upper in {"STATE_UNVERIFIED", "CONCURRENT_CHANGE"}
    ):
        return "state_or_delivery"
    if "TIMEOUT" in upper or "DEADLINE" in upper:
        return "upstream_timeout"
    if upper.startswith("UPSTREAM_"):
        return "upstream_service"
    if upper in {"CONFIGURATION_ERROR", "AUTHENTICATION_ERROR", "LLM_NOT_CONFIGURED"}:
        return "configuration"
    if any(
        part in upper
        for part in (
            "SEARCH_EXHAUSTED",
            "NO_CANDIDATE",
            "UNSOLVABLE",
            "CANDIDATE_DUPLICATED",
            "OBJECTIVE_NOT_MET",
            "SEMANTIC_CONSTRAINT_NOT_MET",
            "SOFT_OBJECTIVE_EVIDENCE_MISSING",
        )
    ):
        return "no_feasible_candidate"
    if any(
        part in upper
        for part in (
            "INVALID_CARD",
            "VERSION_CONFLICT",
            "IDEMPOTENCY",
            "DELIVERY",
            "RESPONSE_CONTRACT",
        )
    ):
        return "state_or_delivery"
    if any(
        part in upper
        for part in (
            "PERMISSION",
            "PROTECTED",
            "EXECUTION_CONTRACT",
            "SEMANTIC_CONTRACT",
            "REVISION_CONTRACT",
        )
    ):
        return "permission_or_contract"
    if upper.startswith("OPTIONAL_") or upper in {
        "PRESENTATION_QUALITY",
        "QUALITY_REVIEW_ISSUES",
    }:
        return "component_quality"
    if any(
        part in upper
        for part in ("MODEL_", "GROUNDING", "REQUIREMENT_", "EVIDENCE", "VALIDATION")
    ):
        return "validation_rejected"
    return "unknown"


DIALOGUE_MESSAGE_TASKS: frozenset[str] = frozenset(
    {
        "",
        "message",
        "ordinary_chat",
        "binary_discovery",
        "binary_choice",
        "challenge",
        "challenge_review",
        "proposal_clarification",
        "revision_card_execute",
        "alternative_revision",
        "llm_operations",
        "deterministic_beam_search",
    }
)


def _task(event: dict[str, Any]) -> str:
    payload = _safe_dict(event.get("payload"))
    task = payload.get("task")
    task_str = "" if task is None else str(task).strip()
    if (
        event.get("eventType") in {"message_generation_failed", "challenge_reason_review_pending"}
        or task_str in DIALOGUE_MESSAGE_TASKS
    ):
        return "message"
    return task_str


def _timestamps_close(ts_a: Any, ts_b: Any, max_seconds: float = 5.0) -> bool:
    if ts_a == ts_b:
        return True
    if not isinstance(ts_a, str) or not isinstance(ts_b, str):
        return False
    try:
        dt_a = datetime.fromisoformat(ts_a.replace("Z", "+00:00"))
        dt_b = datetime.fromisoformat(ts_b.replace("Z", "+00:00"))
        if dt_a.tzinfo is None:
            dt_a = dt_a.replace(tzinfo=UTC)
        if dt_b.tzinfo is None:
            dt_b = dt_b.replace(tzinfo=UTC)
        return abs((dt_a - dt_b).total_seconds()) <= max_seconds
    except ValueError:
        return False


def _is_paired_failure_record(
    prev: dict[str, Any],
    sample: dict[str, Any],
    ev_type: str,
) -> bool:
    if prev.get("_success"):
        return False
    if ev_type in prev.get("_eventTypes", set()):
        return False
    prev_code = prev.get("failureCode") or prev.get("code")
    curr_code = sample.get("failureCode") or sample.get("code")
    if prev_code and curr_code and str(prev_code) != str(curr_code):
        return False
    prev_req = prev.get("requestId")
    curr_req = sample.get("requestId")
    msg_key = sample.get("messageKey")
    if prev_req and curr_req and prev_req == curr_req and prev_req != msg_key:
        return True
    return prev_req == curr_req and _timestamps_close(
        prev.get("createdAt"), sample.get("createdAt")
    )


def _merge_paired_failure(prev: dict[str, Any], sample: dict[str, Any], ev_type: str) -> None:
    for key, value in sample.items():
        if key.startswith("_"):
            continue
        if key == "details" and isinstance(value, dict) and isinstance(prev.get("details"), dict):
            prev["details"] = {**prev["details"], **value}
        elif key == "proposalRequested":
            prev[key] = bool(prev.get(key) or value)
        elif prev.get(key) is None and value is not None:
            prev[key] = value
    prev["_eventTypes"].add(ev_type)


def _record_attempts_used(record: dict[str, Any]) -> int | None:
    raw = record.get("attemptsUsed")
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
        return raw
    details = _safe_dict(record.get("details"))
    nested = details.get("attemptsUsed")
    if isinstance(nested, int) and not isinstance(nested, bool) and nested >= 0:
        return nested
    return None


def _latencies(samples: list[dict[str, Any]]) -> dict[str, Any]:
    values = sorted(
        float(item["latencyMs"])
        for item in samples
        if isinstance(item.get("latencyMs"), (int, float))
        and not isinstance(item["latencyMs"], bool)
        and math.isfinite(item["latencyMs"])
        and item["latencyMs"] >= 0
    )

    def percentile(fraction: float) -> float | None:
        if not values:
            return None
        return round(values[max(0, math.ceil(len(values) * fraction) - 1)], 2)

    return {
        "samples": len(values),
        "missing": len(samples) - len(values),
        "p50Ms": percentile(0.5),
        "p95Ms": percentile(0.95),
        "maxMs": max(values) if values else None,
        "scope": "recorded generation latency; not browser end-to-end latency",
    }


def _model_attempts(records: list[dict[str, Any]]) -> dict[str, Any]:
    """First-attempt success and per-attempt failure codes (L13).

    Counts every recorded outcome (success or failure) of a model-generated reply. Only
    records carrying `attemptFailures` (written since per-attempt tracking) enter the
    first-attempt rate; older ones are reported as `untracked`.
    """
    model_records = [
        item
        for item in records
        if not item.get("deterministicReceipt") and not item.get("snapshotFallback")
    ]
    histogram: Counter[str] = Counter()
    codes: Counter[str] = Counter()
    tracked = 0
    first_pass = 0
    for item in model_records:
        attempts = _record_attempts_used(item)
        if attempts is not None:
            histogram[str(attempts)] += 1
        failures = item.get("attemptFailures")
        if failures is None:
            failures = _safe_dict(item.get("details")).get("attemptFailures")
        if not isinstance(failures, list):
            continue
        tracked += 1
        for failure in failures:
            failure_dict = _safe_dict(failure)
            codes[f"{failure_dict.get('task') or '?'}:{failure_dict.get('code') or '?'}"] += 1
        if item.get("_success") and not failures:
            first_pass += 1
    return {
        "attemptsHistogram": dict(sorted(histogram.items())),
        "firstAttemptSuccess": {
            "passed": first_pass,
            "tracked": tracked,
            "untracked": len(model_records) - tracked,
            "rate": first_pass / tracked if tracked else None,
        },
        "attemptFailureCodes": dict(codes.most_common()),
    }


def _coordinate_link_stats(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Server-derived map links per delivered reply (counts only).

    Only outcomes carrying `coordinateLinks` (written since links are derived by the
    server) are counted. `errors` are replies delivered without links because the
    derivation itself failed, so a silently vanished feature shows up here.
    """
    by_task: dict[str, dict[str, int]] = {}
    kinds = {"walk": 0, "push": 0, "locate": 0}
    for item in records:
        stats = item.get("coordinateLinks")
        if not item.get("_success") or not isinstance(stats, dict):
            continue
        bucket = by_task.setdefault(
            str(item.get("_rawTask") or "?"),
            {"replies": 0, "repliesWithLinks": 0, "links": 0, "errors": 0},
        )
        count = _safe_nonneg_int(stats.get("count"))
        bucket["replies"] += 1
        bucket["repliesWithLinks"] += int(count > 0)
        bucket["links"] += count
        bucket["errors"] += int(stats.get("error") is True)
        for kind, amount in _safe_dict(stats.get("kinds")).items():
            if kind in kinds:
                kinds[kind] += _safe_nonneg_int(amount)
    total = {
        key: sum(bucket[key] for bucket in by_task.values())
        for key in ("replies", "repliesWithLinks", "links", "errors")
    }
    return {**total, "kinds": kinds, "byTask": dict(sorted(by_task.items()))}


def _used_note_stats(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Optional design-note citations per delivered reply (counts only).

    Only outcomes carrying `usedNotes` (ordinary chat and Stage openings that were offered
    notes) are counted. `ignored` ids were unknown or over the limit; they never cost a retry,
    so a model that keeps citing bad ids shows up here rather than in failures.
    """
    by_task: dict[str, dict[str, int]] = {}
    for item in records:
        stats = item.get("usedNotes")
        if not item.get("_success") or not isinstance(stats, dict):
            continue
        offered = _safe_nonneg_int(stats.get("offered"))
        if offered == 0:
            continue
        bucket = by_task.setdefault(
            str(item.get("_rawTask") or "?"),
            {"repliesWithNotes": 0, "repliesCiting": 0, "validIds": 0, "ignoredIds": 0},
        )
        valid = _safe_nonneg_int(stats.get("valid"))
        bucket["repliesWithNotes"] += 1
        bucket["repliesCiting"] += int(valid > 0)
        bucket["validIds"] += valid
        bucket["ignoredIds"] += _safe_nonneg_int(stats.get("ignored"))
    total = {
        key: sum(bucket[key] for bucket in by_task.values())
        for key in ("repliesWithNotes", "repliesCiting", "validIds", "ignoredIds")
    }
    return {**total, "byTask": dict(sorted(by_task.items()))}


def summarize(events: list[dict[str, Any]], example_limit: int = 3) -> dict[str, Any]:
    requests: dict[tuple[Any, Any, Any], dict[str, Any]] = {}
    skipped: Counter[str] = Counter()
    recoveries: dict[tuple[Any, Any], dict[str, Any]] = {}
    pipeline_attempts: dict[tuple[Any, Any], dict[str, Any]] = {}

    for event in events:
        if not isinstance(event, dict):
            continue
        session_ref = _safe_key_part(event.get("sessionId"))
        ev_type = event.get("eventType")
        if ev_type == "reply_pipeline_diagnostic":
            value = _safe_dict(event.get("payload"))
            val_req_id = _safe_key_part(value.get("requestId"))
            if val_req_id:
                pipeline_attempts[(session_ref, val_req_id)] = value
            continue
        if ev_type == "component_recovery":
            payload = _safe_dict(event.get("payload"))
            rec_id = _safe_key_part(payload.get("recoveryId"))
            if rec_id:
                recoveries[(session_ref, rec_id)] = payload
            continue
        if ev_type not in EVENT_TYPES:
            continue
        payload = event.get("payload")
        if not isinstance(payload, dict) or not payload.get("messageKey"):
            skipped["missingMessageKeyOrPayload"] += 1
            continue
        task = _task(event)
        key = (session_ref, _safe_key_part(task), _safe_key_part(payload["messageKey"]))
        success = ev_type == "reply_delivery_outcome"
        delivered = (
            payload.get("reliableBodyDelivered")
            if isinstance(payload.get("reliableBodyDelivered"), bool)
            else None
        )
        sample = {
            **payload,
            "task": task,
            # Un-normalized task, so per-attempt stats can tell binary from chat replies.
            "_rawTask": str(payload.get("task") or task),
            "createdAt": event.get("createdAt"),
            "reliableBodyDelivered": delivered if success else False,
            "_success": success,
            "_eventTypes": {str(ev_type)},
        }
        bucket = requests.get(key)
        if bucket is None:
            bucket = {"first": sample, "last": sample, "records": [sample], "issues": set()}
            requests[key] = bucket
        elif not success and _is_paired_failure_record(bucket["records"][-1], sample, str(ev_type)):
            _merge_paired_failure(bucket["records"][-1], sample, str(ev_type))
            bucket["last"] = bucket["records"][-1]
        else:
            bucket["last"] = sample
            bucket["records"].append(sample)
        code = payload.get("failureCode") or payload.get("code")
        if not success or code:
            bucket["issues"].add(
                (failure_category(code, payload.get("details")), str(code or "UNKNOWN"))
            )

    def counts(samples: list[dict[str, Any]]) -> dict[str, Any]:
        eligible = [
            item
            for item in samples
            if not item.get("deterministicReceipt") and not item.get("snapshotFallback")
        ]
        result: dict[str, Any] = {}
        for field in (
            "modelGenerationSucceeded",
            "reliableBodyDelivered",
            "fullQualityPassed",
        ):
            observed = [item for item in eligible if isinstance(item.get(field), bool)]
            passed = sum(bool(item[field]) for item in observed)
            result[field] = {
                "passed": passed,
                "total": len(eligible),
                "observed": len(observed),
                "missing": len(eligible) - len(observed),
                "rate": passed / len(observed) if observed else None,
            }
        return result

    first = [item["first"] for item in requests.values()]
    last = [item["last"] for item in requests.values()]
    proposals = [
        item
        for item in requests.values()
        if any(record.get("proposalRequested") for record in item["records"])
    ]
    groups: dict[str, dict[str, Any]] = {}
    for key, bucket in requests.items():
        for category in sorted({issue[0] for issue in bucket["issues"]}):
            group = groups.setdefault(
                category,
                {
                    "category": category,
                    "label": CATEGORY_LABELS.get(category, CATEGORY_LABELS["unknown"]),
                    "affectedRequests": 0,
                    "bodyDeliveredAfterIssue": 0,
                    "withoutBodyAtEnd": 0,
                    "bodyUnknownAtEnd": 0,
                    "codes": Counter(),
                    "examples": [],
                },
            )
            group["affectedRequests"] += 1
            delivered = bucket["last"]["reliableBodyDelivered"]
            group["bodyDeliveredAfterIssue"] += int(delivered is True)
            group["withoutBodyAtEnd"] += int(delivered is False)
            group["bodyUnknownAtEnd"] += int(delivered is None)
            group["codes"].update(
                {issue[1] for issue in bucket["issues"] if issue[0] == category}
            )
            if len(group["examples"]) < max(0, example_limit):
                group["examples"].append(
                    {
                        "requestRef": hashlib.sha256(
                            json.dumps(key, ensure_ascii=False).encode()
                        ).hexdigest()[:12],
                        "task": key[1],
                        "bodyDeliveredAtEnd": delivered,
                        "firstObservedAt": bucket["first"].get("createdAt"),
                        "codes": sorted(
                            {issue[1] for issue in bucket["issues"] if issue[0] == category}
                        ),
                    }
                )

    ranked = sorted(
        groups.values(),
        key=lambda item: (-item["withoutBodyAtEnd"], -item["affectedRequests"], item["category"]),
    )
    for group in ranked:
        group["codes"] = dict(sorted(group["codes"].items()))
    tasks = sorted({item["task"] for item in last})
    all_records = [record for bucket in requests.values() for record in bucket["records"]]
    verified = sum(bool(item["last"].get("verifiedProposal")) for item in proposals)
    observed_attempts = [
        attempts
        for bucket in requests.values()
        for record in bucket["records"]
        if (attempts := _record_attempts_used(record)) is not None
    ]
    legacy_diag_count = len(pipeline_attempts)
    recorded_attempts_total = sum(observed_attempts)
    return {
        "logicalRequests": len(requests),
        "pipelineDiagnostics": {
            "httpAttempts": max(legacy_diag_count, recorded_attempts_total),
            "legacyDiagnosticEvents": legacy_diag_count,
            "recordedModelAttempts": recorded_attempts_total,
            "recordedAttemptSamples": len(observed_attempts),
        },
        "stateRecoveries": {
            "tasks": len(recoveries),
            "attemptsUsed": sum(
                _safe_nonneg_int(item.get("attemptsUsed")) for item in recoveries.values()
            ),
            "byStatus": dict(
                Counter(str(item.get("status") or "unknown") for item in recoveries.values())
            ),
        },
        "retriedRequests": sum(len(item["records"]) > 1 for item in requests.values()),
        "recordedOutcomes": sum(len(item["records"]) for item in requests.values()),
        "firstAttempt": counts(first),
        "afterRetries": counts(last),
        "verifiedProposalCount": sum(bool(item.get("verifiedProposal")) for item in last),
        "verifiedProposalRate": {
            "passed": verified,
            "total": len(proposals),
            "rate": verified / len(proposals) if proposals else None,
        },
        "failureGroups": ranked,
        "topIssues": ranked[:3],
        "latency": _latencies(last),
        "modelAttempts": _model_attempts(all_records),
        "modelAttemptsByTask": {
            raw_task: _model_attempts(
                [item for item in all_records if item["_rawTask"] == raw_task]
            )
            for raw_task in sorted({item["_rawTask"] for item in all_records})
        },
        "coordinateLinks": _coordinate_link_stats(all_records),
        "usedNotes": _used_note_stats(all_records),
        "byTask": {
            task: {
                "logicalRequests": sum(item["task"] == task for item in last),
                "afterRetries": counts([item for item in last if item["task"] == task]),
                "latency": _latencies([item for item in last if item["task"] == task]),
            }
            for task in tasks
        },
        "skippedRecords": dict(skipped),
    }


def utc_timestamp(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")


def read_events(path: Path, since: str, until: str | None = None) -> list[dict[str, Any]]:
    uri = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as database:
        sql = (
            "SELECT session_id, event_type, payload_json, created_at FROM audit_events "
            "WHERE julianday(created_at) >= julianday(?)"
        )
        parameters: list[Any] = [since]
        if until:
            sql += " AND julianday(created_at) < julianday(?)"
            parameters.append(until)
        sql += (
            " AND event_type IN ("
            + ",".join("?" for _ in EVENT_TYPES)
            + ") ORDER BY julianday(created_at), id"
        )
        parameters.extend(EVENT_TYPES)
        result: list[dict[str, Any]] = []
        for session_id, event_type, payload, created_at in database.execute(sql, parameters):
            try:
                parsed = json.loads(payload)
            except (TypeError, json.JSONDecodeError):
                parsed = None
            result.append(
                {
                    "sessionId": session_id,
                    "eventType": event_type,
                    "payload": parsed,
                    "createdAt": created_at,
                }
            )

        # Also include operational recovery tasks from component_recovery_tasks when present
        tables = {
            row[0]
            for row in database.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "component_recovery_tasks" in tables:
            rec_cols = {
                row[1]
                for row in database.execute(
                    "PRAGMA table_info(component_recovery_tasks)"
                ).fetchall()
            }
            state_created = (
                "CASE WHEN json_valid(state_json) "
                "THEN NULLIF(json_extract(state_json, '$.createdAt'), '') "
                "ELSE NULL END"
            )
            created_expr = (
                f"COALESCE(NULLIF(created_at, ''), {state_created}, updated_at)"
                if "created_at" in rec_cols
                else f"COALESCE({state_created}, updated_at)"
            )
            if until:
                rec_sql = (
                    "SELECT session_id, recovery_id, state_json, updated_at "
                    "FROM component_recovery_tasks WHERE "
                    f"(julianday({created_expr}) >= julianday(?) "
                    f"AND julianday({created_expr}) < julianday(?)) "
                    "OR (julianday(updated_at) >= julianday(?) "
                    "AND julianday(updated_at) < julianday(?))"
                )
                rec_params: list[Any] = [since, until, since, until]
            else:
                rec_sql = (
                    "SELECT session_id, recovery_id, state_json, updated_at "
                    "FROM component_recovery_tasks WHERE "
                    f"julianday({created_expr}) >= julianday(?) "
                    "OR julianday(updated_at) >= julianday(?)"
                )
                rec_params = [since, since]
            for session_id, recovery_id, state_json, updated_at in database.execute(
                rec_sql, rec_params
            ):
                try:
                    parsed_state = json.loads(state_json)
                except (TypeError, json.JSONDecodeError):
                    parsed_state = {}
                if isinstance(parsed_state, dict):
                    result.append(
                        {
                            "sessionId": session_id,
                            "eventType": "component_recovery",
                            "payload": {"recoveryId": recovery_id, **parsed_state},
                            "createdAt": updated_at,
                        }
                    )
        return result


def render_text(report: dict[str, Any]) -> str:
    recovery = report.get("stateRecoveries") or {}
    lines = [
        f"逻辑请求：{report['logicalRequests']}；多条结果记录的请求：{report['retriedRequests']}",
        (
            f"必要状态补齐：{recovery.get('tasks', 0)} 项；"
            f"尝试 {recovery.get('attemptsUsed', 0)} 次；"
            f"状态 {recovery.get('byStatus', {})}（不计入正文成功率）"
        ),
        f"验证提案：{report['verifiedProposalRate']['passed']}/{report['verifiedProposalRate']['total']}",
        (
            f"已记录生成耗时 P50/P95（毫秒）：{report['latency']['p50Ms']}/"
            f"{report['latency']['p95Ms']}；缺失 {report['latency']['missing']}"
        ),
    ]
    lines.append("按任务的一次成功率（只含带逐次失败记录的结果）：")
    for task, attempts in (report.get("modelAttemptsByTask") or {}).items():
        first = attempts.get("firstAttemptSuccess") or {}
        if not first.get("tracked") and not first.get("untracked"):
            continue
        rate = first.get("rate")
        rate_text = f"{rate:.0%}" if isinstance(rate, (int, float)) else "无记录"
        top_codes = list((attempts.get("attemptFailureCodes") or {}).items())[:3]
        codes_text = "，".join(f"{code}×{count}" for code, count in top_codes) or "无"
        lines.append(
            f"- {task}：{first.get('passed', 0)}/{first.get('tracked', 0)}（{rate_text}）；"
            f"未记录 {first.get('untracked', 0)}；尝试次数分布 "
            f"{attempts.get('attemptsHistogram', {})}；常见失败 {codes_text}"
        )
    links = report.get("coordinateLinks") or {}
    kinds = links.get("kinds") or {}
    if links.get("replies"):
        lines.append(
            f"地图链接（服务端生成）：{links['repliesWithLinks']}/{links['replies']} 条回复带链接，"
            f"共 {links['links']} 条（走路 {kinds.get('walk', 0)}、推箱子 {kinds.get('push', 0)}、"
            f"标位置 {kinds.get('locate', 0)}）；生成出错 {links['errors']} 次"
        )
    notes = report.get("usedNotes") or {}
    if notes.get("repliesWithNotes"):
        lines.append(
            f"设计笔记引用：{notes['repliesCiting']}/{notes['repliesWithNotes']} 条带笔记的回复"
            f"引用了笔记，有效 {notes['validIds']} 个，忽略 {notes['ignoredIds']} 个"
        )
    lines.append("优先检查的三类问题（按最终未交付正文数排序）：")
    for item in report["topIssues"]:
        lines.append(
            f"- {item['label']}：涉及 {item['affectedRequests']}；"
            f"最终无正文 {item['withoutBodyAtEnd']}；最终有正文 {item['bodyDeliveredAfterIssue']}；"
            f"交付未知 {item['bodyUnknownAtEnd']}；代码 {','.join(item['codes'])}"
        )
    if not report["topIssues"]:
        lines.append("- 当前记录没有问题证据；不代表系统没有失败。")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", nargs="?", type=Path, default=DEFAULT_DATABASE_PATH)
    parser.add_argument("--since", required=True, type=utc_timestamp)
    parser.add_argument("--until", type=utc_timestamp)
    parser.add_argument("--format", choices=("json", "text"), default="json")
    args = parser.parse_args()
    if args.until:
        until_dt = datetime.fromisoformat(args.until.replace("Z", "+00:00"))
        since_dt = datetime.fromisoformat(args.since.replace("Z", "+00:00"))
        if until_dt <= since_dt:
            parser.error("--until must be after --since")
    report = summarize(read_events(args.database, args.since, args.until))
    report["window"] = {"since": args.since, "until": args.until}
    output = (
        render_text(report)
        if args.format == "text"
        else json.dumps(report, ensure_ascii=False, indent=2)
    )
    print(output)


if __name__ == "__main__":
    main()
