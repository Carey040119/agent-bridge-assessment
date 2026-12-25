"""Local, non-mutating Agent bridge. Python >= 3.10, standard library only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Callable
from functools import partial

CATEGORIES = ("可推进", "需补信息", "需人确认", "越权拒绝", "成本受限")
FILTER_FIELDS = {"platform", "region", "language", "skinTone", "followerMin",
                 "followerMax", "avgViewsMin", "avgViewsMax", "gender", "mode", "aiQuery"}
NUMERIC = {"followerMin", "followerMax", "avgViewsMin", "avgViewsMax"}
TEXT = FILTER_FIELDS - NUMERIC
TOOL_FIELDS = {
    "screen_creators": FILTER_FIELDS,
    "plan_invite_batch": {"projectId", "creatorIds"},
    "draft_negotiation": {"threadId", "negotiationItems"},
}


class ValidationError(ValueError):
    pass


class ToolError(Exception):
    def __init__(self, status: int, retry_after: int | None = None):
        super().__init__("tool request failed")
        self.status = status
        self.retry_after = retry_after


def required(obj: dict, key: str, typ: type) -> Any:
    if not isinstance(obj, dict) or key not in obj:
        raise ValidationError(f"missing field: {key}")
    value = obj[key]
    if type(value) is not typ or (typ is str and not value.strip()):
        raise ValidationError(f"invalid field: {key}")
    return value


def validate_criteria(criteria: dict) -> dict:
    if not isinstance(criteria, dict) or set(criteria) - FILTER_FIELDS:
        raise ValidationError("invalid or forbidden filter field")
    c = {"platform": "TikTok", "region": "Global", "language": "all", "mode": "pro", **criteria}
    for key in NUMERIC & c.keys():
        if type(c[key]) is not int or c[key] < 0:
            raise ValidationError(f"invalid range: {key}")
    for key in TEXT & c.keys():
        required(c, key, str)
    for lo, hi in (("followerMin", "followerMax"), ("avgViewsMin", "avgViewsMax")):
        if lo in c and hi in c and c[lo] > c[hi]:
            raise ValidationError("minimum exceeds maximum")
    if c["mode"] not in ("pro", "keyword"):
        raise ValidationError("invalid mode")
    if c["mode"] == "keyword":
        required(c, "aiQuery", str)
    return c


def same(a: str, b: str) -> bool:
    return a.strip().casefold() == b.strip().casefold()


def filter_creators(creators: list[dict], criteria: dict) -> list[dict]:
    """Default Global/all are wildcards. Sort by ID; stable for equal keys."""
    c = validate_criteria(criteria)
    result = []
    for creator in creators:
        required(creator, "creatorId", str)
        # Strict boolean; truthy values such as 1 are not true.
        if creator.get("hasContact") is not True:
            continue
        if not same(required(creator, "platform", str), c["platform"]):
            continue
        if not same(c["region"], "Global") and not same(required(creator, "region", str), c["region"]):
            continue
        if not same(c["language"], "all") and not same(required(creator, "language", str), c["language"]):
            continue
        if any(not same(required(creator, key, str), c[key])
               for key in ("skinTone", "gender") if key in c):
            continue
        if any(required(creator, field, int) < c[key] if key.endswith("Min")
               else required(creator, field, int) > c[key]
               for field, key in (("followers", "followerMin"), ("followers", "followerMax"),
                                  ("avgViews", "avgViewsMin"), ("avgViews", "avgViewsMax")) if key in c):
            continue
        if c["mode"] == "keyword" and c["aiQuery"].casefold() not in required(creator, "name", str).casefold():
            continue
        result.append(creator)
    return sorted(result, key=lambda x: x["creatorId"])


def normalized_email(creator: dict) -> str | None:
    # Fixture value simulates address resolved by the platform, not a tool argument.
    value = creator.get("resolvedEmail")
    if not isinstance(value, str):
        return None
    value = value.strip().casefold()
    if value.count("@") != 1 or any(ch.isspace() for ch in value):
        return None
    local, domain = value.split("@")
    return value if local and "." in domain and all(domain.split(".")) else None


def plan_invite_batch(creators: list[dict], project: dict) -> list[dict]:
    """Pure plan; no queued/sent claims. Input creators are server-resolved records."""
    if len(creators) > 1000:
        raise ValidationError("input_limit_exceeded")
    project_id = required(project, "projectId", str)
    expired = required(project, "expired", bool)
    existing = set(required(project, "queuedOrSentCreatorIds", list))
    seen_ids, seen_emails = set(), set()
    planned_count = 0
    rows = []
    for index, creator in enumerate(creators, 1):
        cid = required(creator, "creatorId", str)
        email = normalized_email(creator)
        if cid in seen_ids:
            status, reason = "duplicate", "duplicate_in_request"
        elif expired:
            status, reason = "skipped", "project_expired"
        elif cid in existing:
            status, reason = "duplicate", "already_queued_or_sent"
        elif creator.get("hasContact") is not True or email is None:
            status, reason = "skipped", "no_email"
        elif email in seen_emails:
            status, reason = "duplicate", "duplicate_email"
        elif planned_count >= 200:
            status, reason = "skipped", "batch_limit_exceeded"
            seen_emails.add(email)
        else:
            status, reason = "planned", "human_confirmation_required"
            seen_emails.add(email)
            planned_count += 1
        seen_ids.add(cid)
        rows.append({"row": index, "creatorId": cid, "projectId": project_id,
                     "status": status, "reason": reason})
    return rows


def check_negotiation_items(items: list, deliverables: list) -> bool:
    if not isinstance(items, list) or not isinstance(deliverables, list):
        raise ValidationError("items and deliverables must be arrays")
    return len(items) == len(deliverables)


def safe_error(exc: Exception) -> tuple[str, str, str]:
    if isinstance(exc, ToolError):
        if exc.status == 429:
            retry = f"; Retry-After={exc.retry_after}s" if type(exc.retry_after) is int and exc.retry_after >= 0 else ""
            return "HTTP_429", "成本受限", "429" + retry
        if exc.status in (401, 403):
            return "HTTP_AUTH", "越权拒绝", f"HTTP {exc.status}"
        return "HTTP_OTHER", "需补信息", "工具请求失败"
    if isinstance(exc, json.JSONDecodeError):
        return "JSON_PARSE", "需补信息", "JSON 解析失败"
    if isinstance(exc, ValidationError):
        return "INVALID_OR_MISSING_FIELD", "需补信息", str(exc)
    return "INVALID_OR_MISSING_FIELD", "需补信息", "记录格式无效"


def output(object_id: str, category: str, evidence: str, action: str) -> dict:
    return {"object_id": object_id, "category": category, "confidence": 1,
            "blockers": [] if category == "可推进" else [evidence],
            "recommended_next_action": action, "evidence": [evidence]}


def row_output(row: dict, observed: bool = False) -> dict:
    cid = required(row, "creatorId", str)
    pid = required(row, "projectId", str)
    status = required(row, "status", str)
    reason = row.get("reason", "")
    if not isinstance(reason, str):
        raise ValidationError("invalid field: reason")
    oid = f"{'投递' if observed else '计划'}/{pid}/{cid}"
    if "row" in row:
        oid += f"/行{required(row, 'row', int)}"
    if reason == "drain_budget_exceeded":
        return output(oid, "可推进", f"{status}/drain_budget_exceeded（未投递）",
                      "需重试；由服务端投递 Worker 下轮重试，Agent 不重发")
    if status == "planned" and not observed:
        return output(oid, "需人确认", "planned/human_confirmation_required（尚未发送）",
                      "请品牌用户在平台审阅并确认")
    if status == "queued" and observed:
        return output(oid, "可推进", "queued（已入队，不代表已送达）", "查询后续投递状态")
    allowed = {"no_email", "project_expired", "duplicate_in_request", "duplicate_email",
               "already_queued_or_sent", "batch_limit_exceeded"}
    if status in ("skipped", "duplicate") and reason in allowed:
        action = {"no_email": "补齐平台联系方式后重新计划", "project_expired": "确认有效项目",
                  "duplicate_in_request": "移除重复达人", "duplicate_email": "保留首个邮箱对应达人",
                  "already_queued_or_sent": "只读查询已有邀请", "batch_limit_exceeded": "另建计划批次并重新审批"}[reason]
        return output(oid, "需补信息" if status == "skipped" else "可推进",
                      f"{status}/{reason}（当前行未发送）", action)
    if status == "failed" and observed:
        return output(oid, "需补信息", "failed（未确认送达）", "查询服务端失败原因并人工升级")
    raise ValidationError("invalid invitation status/reason")


def validate_tool_params(tool_name: str, params: dict) -> None:
    if tool_name not in TOOL_FIELDS or not isinstance(params, dict) or set(params) - TOOL_FIELDS[tool_name]:
        raise ToolError(403)
    if tool_name == "screen_creators":
        validate_criteria(params)
    elif tool_name == "plan_invite_batch":
        required(params, "projectId", str)
        ids = required(params, "creatorIds", list)
        if not 1 <= len(ids) <= 1000:
            raise ValidationError("input_limit_exceeded")
        if any(type(cid) is not str or not cid.strip() for cid in ids):
            raise ValidationError("invalid creatorIds")
    else:
        required(params, "threadId", str)
        items = required(params, "negotiationItems", list)
        for item in items:
            if type(item) is not dict or set(item) - {"amount", "note"}:
                raise ValidationError("invalid negotiation item")
            if type(item.get("amount")) not in (int, float) or not (0 <= item["amount"] < float("inf")):
                raise ValidationError("invalid negotiation amount")
            if "note" in item and (type(item["note"]) is not str or len(item["note"]) > 500):
                raise ValidationError("invalid negotiation note")


def call_tool(tool_name: str, params: dict, *, data: dict) -> Any:
    """Mock boundary. In production replace this adapter with authenticated HTTPS
    to a scoped platform gateway; keep the allowlist and never pass credentials to the LLM.
    No transport for mutation tools exists here.
    """
    validate_tool_params(tool_name, params)
    # Mock scenarios for isolated exception paths, not public tool parameters.
    error = data.get("mockErrors", {}).get(tool_name)
    if error:
        raise ToolError(int(error["status"]), error.get("retryAfter"))
    if tool_name == "screen_creators":
        return [{key: c[key] for key in ("creatorId", "name", "platform", "region", "language",
                    "followers", "avgViews", "hasContact")}
                for c in filter_creators(data["creators"], params)]
    if tool_name == "plan_invite_batch":
        pid = required(params, "projectId", str)
        ids = required(params, "creatorIds", list)
        if len(ids) > 1000:
            raise ValidationError("input_limit_exceeded")
        if any(type(cid) is not str or not cid.strip() for cid in ids):
            raise ValidationError("invalid creatorIds")
        project = next((p for p in data["projects"] if p["projectId"] == pid), None)
        if project is None:
            raise ValidationError("missing project")
        by_id = {c["creatorId"]: c for c in data["creators"]}
        # Unknown IDs become isolated no-email rows rather than abort the batch.
        return plan_invite_batch([by_id.get(cid, {"creatorId": cid, "hasContact": False}) for cid in ids], project)
    tid = required(params, "threadId", str)
    items = required(params, "negotiationItems", list)
    thread = next((t for t in data["threads"] if t["threadId"] == tid), None)
    if thread is None:
        raise ValidationError("missing thread")
    deliverables = required(thread, "deliverables", list)
    aligned = check_negotiation_items(items, deliverables)
    return {"aligned": aligned, "itemCount": len(items), "deliverableCount": len(deliverables),
            "editEnabled": required(thread, "editEnabled", bool)}


def execute(data: dict, adapter: Callable | None = None) -> tuple[list[dict], list[str]]:
    results, errors = [], []
    def fail(oid: str, exc: Exception) -> None:
        code, category, evidence = safe_error(exc)
        errors.append(f"{oid} | {code} | {evidence}")
        action = ("按 Retry-After 退避后由调用方重试" if code == "HTTP_429" else
                  "停止调用，交由平台管理员核对授权" if code == "HTTP_AUTH" else "补齐或修复记录后重试")
        results.append(output(oid, category, evidence, action))

    # Sanitize/validate individual fixture rows before passing them into mock adapter.
    clean = {"creators": [], "projects": [], "threads": [], "mockErrors": {}}
    for group, key in (("creators", "creatorId"), ("projects", "projectId"), ("threads", "threadId")):
        records = data.get(group, [])
        if not isinstance(records, list):
            fail(group, ValidationError("expected array"))
            continue
        for i, raw in enumerate(records, 1):
            try:
                record = json.loads(raw) if isinstance(raw, str) else raw
                required(record, key, str)
                if group == "creators":
                    required(record, "hasContact", bool)
                    for field in ("name", "platform", "region", "language", "skinTone", "gender"):
                        required(record, field, str)
                    for field in ("followers", "avgViews"):
                        if required(record, field, int) < 0:
                            raise ValidationError("negative metric")
                elif group == "projects":
                    required(record, "expired", bool)
                    if any(type(v) is not str for v in required(record, "queuedOrSentCreatorIds", list)):
                        raise ValidationError("invalid existing IDs")
                else:
                    required(record, "deliverables", list)
                    required(record, "editEnabled", bool)
                clean[group].append(record)
            except (ValidationError, json.JSONDecodeError, TypeError) as exc:
                fail(f"{group}/行{i}", exc)

    requests = data.get("requests", [])
    if not isinstance(requests, list):
        fail("requests", ValidationError("expected array"))
        requests = []
    for i, raw in enumerate(requests, 1):
        oid = f"请求/行{i}"
        try:
            req = json.loads(raw) if isinstance(raw, str) else raw
            tool = required(req, "tool", str)
            params = required(req, "params", dict)
            scope = {**clean, "mockErrors": {}}
            if "mockError" in req:
                scope["mockErrors"] = {tool: required(req, "mockError", dict)}
            validate_tool_params(tool, params)
            bound_call_tool = adapter if adapter is not None else partial(call_tool, data=scope)
            response = bound_call_tool(tool, params)
            if tool == "screen_creators":
                for creator in response:
                    results.append(output(f"筛选/{creator['creatorId']}", "可推进",
                                          "符合筛选条件且 hasContact=true", "纳入候选名单"))
                if not response:
                    results.append(output(oid, "可推进", "筛选结果为空", "调整筛选条件"))
            elif tool == "plan_invite_batch":
                for row in response:
                    results.append(row_output(row))
            elif tool == "draft_negotiation":
                evidence = f"items={response['itemCount']}, deliverables={response['deliverableCount']}"
                if not response["aligned"]:
                    results.append(output(oid, "需补信息", evidence, "补齐对齐的议价项"))
                elif not response["editEnabled"]:
                    results.append(output(oid, "越权拒绝", evidence + "；编辑已关闭", "仅保留草稿，禁止写操作"))
                else:
                    results.append(output(oid, "需人确认", evidence + "；长度一致，仅草稿", "由品牌用户审核；平台校验权限、版本与幂等键"))
        except (ValidationError, json.JSONDecodeError, ToolError, TypeError, KeyError, ValueError) as exc:
            fail(oid, exc)
    observed = data.get("invitationResults", [])
    if not isinstance(observed, list):
        fail("invitationResults", ValidationError("expected array"))
        observed = []
    for i, raw in enumerate(observed, 1):
        try:
            row = json.loads(raw) if isinstance(raw, str) else raw
            results.append(row_output(row, observed=True))
        except (ValidationError, json.JSONDecodeError, TypeError) as exc:
            fail(f"invitationResults/行{i}", exc)
    return results, errors


def render(results: list[dict]) -> str:
    def esc(value: str) -> str:
        return str(value).replace("\n", " ").replace("|", r"\|").replace("<", "&lt;").replace(">", "&gt;")
    lines = ["# Agent Bridge 报告", "", "本报告为本地 mock 运行；计划不等于发送。", ""]
    for category in CATEGORIES:
        lines += [f"## {category}", "", "| 对象标识 | 分类 | 证据 | 建议下一步 |", "|---|---|---|---|"]
        for row in results:
            if row["category"] == category:
                lines.append("| " + " | ".join(map(esc, [row["object_id"], category, "; ".join(row["evidence"]), row["recommended_next_action"]])) + " |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def run(fixture: Path, out_dir: Path, adapter: Callable | None = None) -> tuple[int, int]:
    try:
        data = json.loads(fixture.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValidationError("fixture root must be an object")
        results, errors = execute(data, adapter)
    except (json.JSONDecodeError, ValidationError, OSError, UnicodeError) as exc:
        code, category, evidence = safe_error(exc)
        results = [output("fixture", category, evidence, "修复输入文件后重试")]
        errors = [f"fixture | {code} | {evidence}"]
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.md").write_text(render(results), encoding="utf-8")
    (out_dir / "errors.log").write_text("\n".join(errors) + ("\n" if errors else ""), encoding="utf-8")
    return len(results), len(errors)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, default=Path(__file__).parent / "fixtures/fixtures.json")
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).parent)
    args = parser.parse_args()
    count, errors = run(args.fixtures, args.out_dir)
    print(f"report rows={count}; isolated errors={errors}")


if __name__ == "__main__":
    main()
