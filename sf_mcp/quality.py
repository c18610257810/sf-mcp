"""Bounded data checks. Results contain counts and row numbers, never row values."""

import re
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sf_mcp.consultant import SCOPE, InputError, names


def blank(value):
    return value is None or (isinstance(value, str) and not value.strip())


def validate_rows(rows):
    if not 1 <= len(rows) <= 500 or any(len(r) > 250 for r in rows):
        raise InputError("Provide 1–500 rows of at most 250 fields each.")
    if any(isinstance(v, (dict, list)) for r in rows for v in r.values()):
        raise InputError("Only scalar cells are supported.")


def bad_type(value, kind):
    s = str(value)
    if kind in ("Edm.Int16", "Edm.Int32", "Edm.Int64", "Edm.Byte", "Edm.SByte"):
        if not re.fullmatch(r"[+-]?[0-9]{1,20}", s):
            return True
        bits = {"Edm.Byte": 8, "Edm.SByte": 8, "Edm.Int16": 16, "Edm.Int32": 32, "Edm.Int64": 64}[kind]
        low = 0 if kind == "Edm.Byte" else -(2 ** (bits - 1))
        return not low <= int(s) < low + 2**bits
    if kind == "Edm.Boolean":
        return s.lower() not in ("true", "false", "0", "1")
    if kind in ("Edm.Decimal", "Edm.Single", "Edm.Double"):
        try:
            return not Decimal(s).is_finite()
        except InvalidOperation:
            return True
    if kind in ("Edm.DateTime", "Edm.DateTimeOffset", "Edm.Date"):
        if re.fullmatch(r"/Date\(-?[0-9]+(?:[+-][0-9]{4})?\)/", s):
            return False
        try:
            datetime.fromisoformat(s.removesuffix("Z"))
        except ValueError:
            return True
    return False


def check_import(rows, fields, keys, required) -> dict[str, Any]:
    validate_rows(rows)
    scalar = {k: v for k, v in fields.items() if v["kind"] == "Property"}
    keys = names(keys) if keys else [n for n, f in scalar.items() if f["key"]]
    mandatory = set(names(required, 100) if required else []) | set(keys)
    if mandatory - scalar.keys():
        raise InputError("Keys and required fields must be known scalar properties.")
    mandatory.update(n for n, f in scalar.items() if f["api_required"] == "required")
    issues: list[dict[str, Any]] = []
    seen: dict[tuple[str, ...], int] = {}

    def issue(index, code, **details):
        issues.append(dict(row=index, code=code, **details))

    for i, row in enumerate(rows, 1):
        for n in sorted(mandatory):
            if blank(row.get(n)):
                issue(i, "missing", field=n)
        if keys and all(not blank(row.get(k)) for k in keys):
            key = tuple(str(row[k]).strip() for k in keys)
            if key in seen:
                issue(i, "duplicate_key", first_row=seen[key])
            else:
                seen[key] = i
        for n, value in row.items():
            if n not in scalar:
                issue(i, "navigation" if n in fields else "unknown_column", column=list(row).index(n) + 1)
                continue
            if blank(value):
                continue
            f = scalar[n]
            length = str(f["max_length"])
            if length.isdecimal() and len(str(value)) > int(length):
                issue(i, "too_long", field=n)
            if bad_type(value, f["type"]):
                issue(i, "invalid_type", field=n)
    return {
        **summary(rows, issues),
        "keys": keys,
        "required": sorted(mandatory),
        "scope": SCOPE + " Full-row preflight only. No SAP validation, writes or reference checks.",
    }


def summary(rows, issues) -> dict[str, Any]:
    return {
        "rows_checked": len(rows),
        "rows_flagged": len({x["row"] for x in issues}),
        "issue_count": len(issues),
        "by_issue": dict(Counter(x["code"] for x in issues)),
        "issues": issues[:100],
        "truncated": len(issues) > 100,
    }


def intervals(rows, keys, start, end) -> dict[str, Any]:
    validate_rows(rows)
    keys = names(keys)
    if len(names([*keys, start, end], 22)) != len(keys) + 2:
        raise InputError("Dates must use distinct columns outside the group key.")
    groups = defaultdict(list)
    issues = []
    for i, row in enumerate(rows, 1):
        if any(blank(row.get(k)) for k in keys):
            issues.append(dict(row=i, code="missing_key"))
            continue
        try:
            a = date.fromisoformat(str(row[start]))
            b = date.fromisoformat(str(row[end])) if not blank(row[end]) else date.max
        except (ValueError, KeyError):
            issues.append(dict(row=i, code="invalid_date"))
            continue
        if b < a:
            issues.append(dict(row=i, code="reversed_dates"))
            continue
        groups[tuple(str(row[k]).strip() for k in keys)].append((a, b, i))
    for group in groups.values():
        edge, previous = None, None
        for a, b, i in sorted(group):
            if edge is not None:
                distance = (a - edge).days
                if distance <= 0:
                    issues.append(dict(row=i, code="overlap", previous_row=previous, days=(min(edge, b) - a).days + 1))
                elif distance > 1:
                    issues.append(dict(row=i, code="gap", previous_row=previous, days=distance - 1))
            if edge is None or b > edge:
                edge, previous = b, i
    return {
        **summary(rows, issues),
        "groups": len(groups),
        "scope": "Inclusive ISO dates. Blank end = open. Consolidate same-day sequences before checking.",
    }


def profile(rows, columns, keys) -> dict[str, Any]:
    missing = {k: sum(blank(row.get(k)) for row in rows) for k in columns}
    complete = [tuple(str(r[k]).strip() for k in keys) for r in rows if keys and all(not blank(r.get(k)) for k in keys)]
    counts = Counter(complete)
    return {
        "sample_size": len(rows),
        "fields": {
            k: {
                "missing": v,
                "missing_pct": round(v * 100 / len(rows), 2) if rows else None,
                "not_returned": sum(k not in r for r in rows),
            }
            for k, v in missing.items()
        },
        "duplicate_key_groups": sum(n > 1 for n in counts.values()) if keys else None,
        "extra_duplicate_rows": len(complete) - len(counts) if keys else None,
        "incomplete_keys": len(rows) - len(complete) if keys else None,
        "scope": "First page only. Missing includes omitted fields. Check permissions. No row values returned.",
    }
