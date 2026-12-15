"""Optional numbered Goal/DevGoal routes. Never guess a template or its state codes."""

from collections import Counter
from typing import Any

from sf_mcp.client import make_odata_request
from sf_mcp.consultant import InputError, Tenant
from sf_mcp.validation import sanitize_odata_string


def plan_query(tenant: Tenant, family, plan_id, user_id, status, top) -> dict[str, Any]:
    if not 1 <= plan_id <= 2147483647 or family not in ("Goal", "DevGoal"):
        return {"error": "Use a positive plan ID from get_tenant_overview."}
    if status:
        return {"error": "Numbered plans use tenant-specific states. Omit status and use returned state labels."}
    entity = f"{family}_{plan_id}"
    try:
        data, errors = tenant.schemas([entity])
    except InputError as exc:
        return {"error": str(exc)}
    if errors:
        return {"error": "Plan metadata unavailable. Check get_tenant_overview.", "unavailable": errors}
    fields = {k for k, v in data[entity].items() if v["kind"] == "Property"}
    if not {"userId", "name"} <= fields:
        return {"error": "This template does not expose userId and name."}
    candidates = {
        "goal_id": ("objId", "id"),
        "name": ("name",),
        "category": ("category",),
        "state": ("stateLabel", "state"),
        "start_date": ("startDate", "startDateInUTC", "start"),
        "due_date": ("dueDate", "dueDateInUTC", "due"),
        "plan_id": ("planId",),
        "last_modified": ("lastModifiedDate", "lastModified"),
    }
    if family == "Goal":
        candidates.update(weight=("weight",), completion_percent=("metricsGoalPct",))
    else:
        candidates.update(description=("description",))
    mapping = {k: next((v for v in opts if v in fields), None) for k, opts in candidates.items()}
    params = {
        "$filter": f"userId eq '{sanitize_odata_string(user_id)}'",
        "$select": ",".join(v for v in mapping.values() if v),
        "$top": str(top),
        "$format": "json",
    }
    response = make_odata_request(
        tenant.instance,
        "/odata/v2/" + entity,
        tenant.dc,
        tenant.env,
        tenant.user,
        tenant.password,
        params,
        tenant.request,
    )
    envelope = response.get("d") if isinstance(response, dict) else None
    records = envelope.get("results") if isinstance(envelope, dict) else None
    if not isinstance(envelope, dict) or not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        return {"error": "Plan query failed. Check read access and template fields."}
    rows = [{k: r.get(v) if v else None for k, v in mapping.items()} for r in records]
    key = "goals" if family == "Goal" else "development_goals"
    result: dict[str, Any] = {
        "user_id": user_id,
        "entity": entity,
        key: rows,
        "count": len(rows),
        "field_mapping": mapping,
        "by_state": dict(Counter(str(r["state"]) if r["state"] is not None else "unknown" for r in rows)),
        "has_next_link": bool(envelope.get("__next")),
        "filters_applied": {"status": "all", "plan_id": plan_id},
    }
    if family == "Goal":
        result["overall_weighted_completion_percent"] = None
        result["note"] = "No aggregate assumed for plan-specific metrics. Missing fields remain null."
    return result
