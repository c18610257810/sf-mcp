"""Read-only inventory and metadata operations for implementation projects."""

import ast
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from sf_mcp.client import make_metadata_request, make_service_doc_request
from sf_mcp.config import get_api_host
from sf_mcp.metadata_parse import MetadataExtractionError, _nodes, extract_indexed_fields, index_entity_types
from sf_mcp.validation import validate_identifier

SCOPE = "OData metadata only. UI rules, MDF definitions, permissions and legal requirements are not inferred."
IDENT = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]{0,159}")


class InputError(ValueError):
    """Safe to surface without echoing tenant data."""


def names(items, limit=20):
    if not 1 <= len(items) <= limit or any(not IDENT.fullmatch(x) for x in items):
        raise InputError(f"Expected 1 to {limit} valid OData identifiers.")
    return list(dict.fromkeys(items))


def page(rows, skip, top):
    if skip < 0 or not 1 <= top <= 100:
        raise InputError("Use skip >= 0 and top between 1 and 100.")
    return dict(
        total=len(rows),
        rows=rows[skip : skip + top],
        skip=skip,
        next_skip=skip + top if skip + top < len(rows) else None,
    )


@dataclass
class Tenant:
    instance: str
    dc: str
    env: str
    user: str = field(repr=False)
    password: str = field(repr=False)
    request: str = field(repr=False)

    def __post_init__(self):
        validate_identifier(self.instance, "instance")
        get_api_host(self.dc, self.env)
        if not self.user.strip() or not self.password:
            raise InputError("Missing tenant credentials.")

    def inventory(self):
        doc = make_service_doc_request(self.instance, self.dc, self.env, self.user, self.password, self.request)
        if not isinstance(doc, dict) or "error" in doc:
            raise InputError("Service document unavailable. Check connection and access.")
        inner = doc.get("d", doc)
        items = inner.get("EntitySets") if isinstance(inner, dict) else None
        if not isinstance(items, list) or not all(isinstance(x, str) and x for x in items):
            raise InputError("Invalid service document.")
        return sorted(set(items))

    def schemas(self, entities, *, limit=20):
        entities = names(entities, limit)
        # The upstream client retrieves the full service document at /$metadata once.
        doc = make_metadata_request(
            self.instance, entities[0], self.dc, self.env, self.user, self.password, self.request
        )
        if not isinstance(doc, dict) or "error" in doc:
            raise InputError("Metadata unavailable. Check connection and access.")
        return schemas(doc, entities)


def schemas(doc, entities):
    fields: dict[str, dict[str, dict[str, Any]]] = {}
    errors: dict[str, str] = {}
    try:
        index = index_entity_types(doc)
    except MetadataExtractionError as exc:
        return {}, dict.fromkeys(entities, exc.code)
    schemas_ = [
        s
        for r in _nodes(doc, "Edmx")
        for d in _nodes(r, "DataServices")
        for s in _nodes(d, "Schema")
        if isinstance(s, dict)
    ]
    wanted = set(entities)
    keys = {}
    ends = {}
    for s in schemas_:
        for et in _nodes(s, "EntityType"):
            if isinstance(et, dict) and et.get("@Name") in wanted:
                keys[et["@Name"]] = {
                    k.get("@Name")
                    for key in _nodes(et, "Key")
                    for k in _nodes(key, "PropertyRef")
                    if isinstance(k, dict)
                }
        for a in _nodes(s, "Association"):
            if not isinstance(a, dict):
                continue
            for end in _nodes(a, "End"):
                if not isinstance(end, dict) or not end.get("@Role") or not a.get("@Name"):
                    continue
                for ns in ("", s.get("@Namespace"), s.get("@Alias")):
                    rel = f"{ns}.{a['@Name']}" if ns else a["@Name"]
                    ends[rel, end["@Role"]] = (end.get("@Type"), end.get("@Multiplicity"))
    for entity in entities:
        try:
            raw = extract_indexed_fields(index, entity)
        except MetadataExtractionError as exc:
            errors[entity] = exc.code
            continue
        fields[entity] = {}
        for name, f in sorted(raw.items()):
            item = {
                "type": f["type"],
                "kind": f["kind"],
                "key": name in keys.get(entity, set()),
                "max_length": f["maxLength"],
                "nullable": f["nullable"],
                **f["sap"],
                "api_required": f["api_odata"]["status"],
                "basis": f["api_odata"]["basis"],
            }
            if f["kind"] == "NavigationProperty":
                target, multiplicity = ends.get((f["relationship"], f["to_role"]), (None, None))
                item.update(relationship=f["relationship"], target=target, multiplicity=multiplicity)
            fields[entity][name] = item
    return fields, errors


def plans(items):
    return {
        p: sorted(int(x[len(p) + 1 :]) for x in items if re.fullmatch(p + "_[0-9]+", x)) for p in ("Goal", "DevGoal")
    }


@lru_cache(maxsize=1)
def dependencies():
    """Inspect only this package's constant, top-level entity routes. Never execute source."""
    result = {}
    for path in sorted(Path(__file__).with_name("tools").glob("*.py")):
        for fn in ast.parse(path.read_text(encoding="utf-8")).body:
            if not isinstance(fn, ast.FunctionDef) or not any(
                isinstance(d, ast.Call) and ast.unparse(d.func) == "mcp.tool" for d in fn.decorator_list
            ):
                continue
            entities = {
                x.value.split("/")[-1]
                for x in ast.walk(fn)
                if isinstance(x, ast.Constant)
                and isinstance(x.value, str)
                and re.fullmatch("/odata/v2/[A-Z][A-Za-z0-9_]*", x.value)
            }
            if entities:
                result[fn.name] = sorted(entities)
    return result


def compatibility(items) -> dict[str, Any]:
    visible = set(items)
    candidates = {"Goal": "Goal_", "DevGoal": "DevGoal_", "PayRange": "FOPayRange"}
    gaps = []
    for tool, routes in dependencies().items():
        for route in routes:
            if route in visible:
                continue
            hint = candidates.get(route)
            matches = [x for x in items if hint and (x == hint or (hint.endswith("_") and x.startswith(hint)))]
            gaps.append(dict(tool=tool, missing=route, candidate_count=len(matches), examples=matches[:4]))
    return {
        "checked_tools": len(dependencies()),
        "flagged_tools": len({g["tool"] for g in gaps}),
        "gaps": gaps,
        "scope": "Static default entity paths only. Candidates need field checks. "
        "Visibility does not prove permissions, runtime success or failure.",
    }


def dictionary(data, errors, view, search, skip, top) -> dict[str, Any]:
    views = {
        "all": lambda n, f: True,
        "required": lambda n, f: f["api_required"] == "required",
        "keys": lambda n, f: f["key"],
        "picklists": lambda n, f: bool(f["picklist"]),
        "custom": lambda n, f: n.lower().startswith(("cust_", "custom")),
        "navigation": lambda n, f: f["kind"] == "NavigationProperty",
        "scalar": lambda n, f: f["kind"] == "Property",
    }
    if view not in views:
        raise InputError("Unknown dictionary view.")
    rows = [
        {"entity": e, "field": n, **f}
        for e, fields in data.items()
        for n, f in fields.items()
        if views[view](n, f) and search.casefold() in f"{n} {f['label'] or ''}".casefold()
    ]
    return {
        **page(rows, skip, top),
        "unavailable": errors,
        "scope": SCOPE,
        "view": view,
        "field_counts": {e: len(fields) for e, fields in data.items()},
    }


def differences(left, right, entities, skip, top) -> dict[str, Any]:
    (a, ae), (b, be) = left, right
    rows, counts = [], {}
    for entity in entities:
        if entity not in a or entity not in b:
            continue
        before, after = a[entity], b[entity]
        counts[entity] = {"added": 0, "removed": 0, "changed": 0}
        for name in sorted(before.keys() | after.keys()):
            x, y = before.get(name), after.get(name)
            if x == y:
                continue
            kind = "added" if x is None else "removed" if y is None else "changed"
            counts[entity][kind] += 1
            row = dict(entity=entity, field=name, change=kind)
            if x and y:
                row["attributes"] = {
                    k: {"before": x.get(k), "after": y.get(k)}
                    for k in sorted(x.keys() | y.keys())
                    if x.get(k) != y.get(k)
                }
            else:
                row["definition"] = x or y
            rows.append(row)
    return {
        **page(rows, skip, top),
        "counts": counts,
        "unavailable": {"source": ae, "target": be},
        "complete": not (ae or be),
        "identical": False if rows else None if ae or be else True,
        "scope": SCOPE,
    }
