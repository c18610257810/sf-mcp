"""Tenant-wide localization discovery. Country codes are data, never separate tools."""

import json
import re
from collections import defaultdict
from typing import Any

from pycountry import countries as iso_countries

from sf_mcp import consultant as c

ISO2 = {country.alpha_2: country.alpha_3 for country in iso_countries}
ISO3 = frozenset(ISO2.values())
DISCOVERY_SCOPE = (
    "Candidate localizations inferred from visible entity names ending in ISO alpha-3. "
    "Shared entities and UI rules may also provide localization. Activation and legal coverage are unknown."
)
ATTRS = ("label", "type", "api_required", "max_length", "picklist", "key")


def normalize(values: list[str] | None) -> list[str] | None:
    """Reads accept ISO2 and literal three-letter tenant suffixes, even if not standardized."""
    if values is None:
        return None
    if not values:
        raise c.InputError("Omit countries for automatic discovery or supply a nonempty list.")
    result: dict[str, None] = {}
    for raw in values:
        code = raw.strip()
        if not re.fullmatch("[a-zA-Z]{2,3}", code):
            raise c.InputError("Use ISO alpha-2 or three-letter country codes.")
        code = code.upper()
        if len(code) == 2:
            if code not in ISO2:
                raise c.InputError("Unknown two-letter code. Use an ISO code or the exact three-letter tenant suffix.")
            code = ISO2[code]
        result[code] = None
    return list(result)


def families_of(index: dict[str, dict[str, str]]) -> list[str]:
    return sorted({family for entities in index.values() for family in entities})


def discover(
    items: list[str], families: list[str] | None = None, codes: list[str] | None = None
) -> dict[str, dict[str, str]]:
    """Match complete suffixes, not arbitrary substrings such as DEFLT, TRACKING or unrelated acronyms."""
    allowed = set(c.names(families, 1000)) if families is not None else None
    wanted = set(codes) if codes is not None else ISO3
    by_country: defaultdict[str, dict[str, str]] = defaultdict(dict)
    for item in sorted(items):
        prefix, code = item[:-3], item[-3:]
        if not prefix or code not in wanted or not c.IDENT.fullmatch(item):
            continue
        if allowed is not None:
            if prefix not in allowed:
                continue
        elif prefix[-1].isupper():
            # No clear boundary before the suffix. A supplied exact prefix can disambiguate.
            continue
        by_country[code][prefix] = item
    return dict(sorted(by_country.items()))


def coverage(items, countries=None, families=None, include_all_iso=False) -> dict[str, Any]:
    codes = normalize(countries)
    if include_all_iso:
        if codes is not None:
            raise c.InputError("Choose either countries or include_all_iso.")
        codes = sorted(ISO3)
    # Determine families before filtering countries so unsupported project countries remain visible.
    all_visible = discover(items, families)
    selected = discover(items, families, codes) if codes is not None else all_visible
    prefixes = (
        sorted(set(families))
        if families is not None
        else sorted(set(families_of(all_visible)) | set(families_of(selected)))
    )
    by_country = {code: selected.get(code, {}) for code in (codes if codes is not None else list(selected))}
    return {
        "count": len(by_country),
        "matched_count": len(selected),
        "countries": by_country,
        "not_found": [code for code, objects in by_country.items() if not objects],
        "non_iso_codes": [code for code in by_country if code not in ISO3],
        "country_counts": {f: sum(f in m for m in by_country.values()) for f in prefixes},
        "entity_count": sum(map(len, by_country.values())),
        "scope": DISCOVERY_SCOPE,
    }


def resolve_family(tenant: c.Tenant, family: str, countries: list[str] | None) -> list[str]:
    c.names([family])
    codes = normalize(countries)
    if codes is None:
        codes = list(discover(tenant.inventory(), [family]))
    if not codes:
        raise c.InputError(
            "No matching country entities found. Check list_supported_countries or specify country codes."
        )
    return [family + code for code in codes]


def localized_schemas(tenant: c.Tenant, entities: list[str]):
    # One full $metadata read, even for a rollout covering the full ISO catalog.
    return tenant.schemas(entities, limit=max(1, len(entities)))


def overview(tenant: c.Tenant, countries, families, include_all_iso, skip, top) -> dict[str, Any]:
    """One compact summary row per country. Do not manufacture zero counts for unreadable metadata."""
    c.page([], skip, top)
    catalog = coverage(tenant.inventory(), countries, families, include_all_iso)
    by_country = catalog["countries"]
    prefixes = list(catalog["country_counts"])
    entities = [name for group in by_country.values() for name in group.values()]
    data, errors = localized_schemas(tenant, entities) if entities else ({}, {})
    rows: list[dict[str, Any]] = []
    for code, group in by_country.items():
        objects = {}
        for prefix, entity in group.items():
            if entity in errors:
                objects[prefix] = {"entity": entity, "error": errors[entity]}
                continue
            props = [f for f in data[entity].values() if f["kind"] == "Property"]
            objects[prefix] = {
                "entity": entity,
                "scalar": len(props),
                "required": sum(f["api_required"] == "required" for f in props),
                "unknown": sum(f["api_required"] == "unknown" for f in props),
                "picklists": sum(bool(f["picklist"]) for f in props),
            }
        rows.append({"country": code, "objects": objects, "not_listed": [p for p in prefixes if p not in group]})
    return {
        **c.page(rows, skip, top),
        "country_counts": catalog["country_counts"],
        "matched_count": catalog["matched_count"],
        "entity_count": len(entities),
        "metadata_available": len(data),
        "metadata_unavailable": len(errors),
        "scope": DISCOVERY_SCOPE
        + " Counts describe scalar OData properties only. See row errors for unreadable schemas.",
    }


def compare(data, errors, differences_only, skip, top, layout) -> dict[str, Any]:
    """Page fields after comparing all available countries. Group identical definitions for wide matrices."""
    if len(data) < 2:
        return {
            "error": "At least two country schemas must be available.",
            "compared": list(data),
            "unavailable": errors,
        }
    c.page([], skip, top)
    if layout == "auto":
        layout = "grouped" if len(data) > 10 else "matrix"
    if layout not in ("matrix", "grouped", "summary"):
        raise c.InputError("Use auto, matrix, grouped or summary.")
    by_code = {entity[-3:]: fields for entity, fields in data.items()}
    field_names = sorted(set().union(*(fields.keys() for fields in data.values())))
    shared = 0
    different = 0
    rows: list[dict[str, Any]] = []
    total = 0
    size = 0
    full = False
    for name in field_names:
        cells: dict[str, dict[str, Any] | None] = {}
        groups: defaultdict[tuple, list[str]] = defaultdict(list)
        absent = []
        for code, fields in by_code.items():
            f = fields.get(name)
            if f is None:
                absent.append(code)
                cells[code] = None
            else:
                values = tuple(f[k] for k in ATTRS)
                groups[values].append(code)
                cells[code] = dict(zip(ATTRS, values, strict=True))
        shared += int(not absent)
        changed = bool(absent) or len(groups) > 1
        different += int(changed)
        if differences_only and not changed:
            continue
        total += 1
        if total <= skip or len(rows) >= top or full:
            continue
        row: dict[str, Any] = {"field": name, "present_count": len(data) - len(absent), "variant_count": len(groups)}
        if layout == "matrix":
            row["countries"] = cells
        elif layout == "grouped":
            row["absent"] = absent
            row["variants"] = [
                {"countries": codes, "definition": dict(zip(ATTRS, values, strict=True))}
                for values, codes in groups.items()
            ]
        else:
            row["absent_count"] = len(absent)
            row["varying_attributes"] = [key for i, key in enumerate(ATTRS) if len({v[i] for v in groups}) > 1]
        # Never cut a field in half. next_skip advances by the number actually returned.
        size += len(json.dumps(row, ensure_ascii=False).encode())
        if rows and size > 32000:
            full = True
        else:
            rows.append(row)
    return {
        "rows": rows,
        "total": total,
        "skip": skip,
        "next_skip": skip + len(rows) if skip + len(rows) < total else None,
        "layout": layout,
        "shared_names": shared,
        "distinct_fields": len(field_names),
        "different_fields": different,
        "compared": list(data),
        "compared_count": len(data),
        "unavailable": errors,
        "complete": not errors,
        "scope": c.SCOPE + " Matched by technical name. Generic fields may have different local meanings.",
    }
