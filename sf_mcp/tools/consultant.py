"""SF-MCP Pro consultant tools. No mutations or filesystem outputs."""

from functools import wraps
from typing import Any, Literal

from sf_mcp import consultant as c
from sf_mcp import localization as loc
from sf_mcp import quality as q
from sf_mcp.client import make_odata_request
from sf_mcp.decorators import sf_tool
from sf_mcp.dependencies import ApiHost, RequestId, StartTime
from sf_mcp.server import mcp

READ_ONLY = {"readOnlyHint": True, "destructiveHint": False}


def consultant_tool(fn):
    @wraps(fn)
    def safe(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except c.InputError as exc:
            return {"error": str(exc)}

    return mcp.tool(annotations=READ_ONLY)(sf_tool(fn.__name__, log_parameters=False)(safe))


@consultant_tool
def get_tenant_overview(
    instance: str,
    data_center: str,
    environment: str,
    auth_user_id: str,
    auth_password: str,
    *,
    request_id: str = RequestId(),
    start_time: float = StartTime(),
    api_host: str = ApiHost(),
) -> dict[str, Any]:
    """Summarize visible entity sets, numbered goal plans, custom entities and country families. No employee records."""
    items = c.Tenant(instance, data_center, environment, auth_user_id, auth_password, request_id).inventory()
    catalog = loc.coverage(items)
    return {
        "instance": instance,
        "entity_count": len(items),
        "custom_prefix_count": sum(x.startswith("cust_") for x in items),
        "country_counts": catalog["country_counts"],
        "country_count": catalog["count"],
        "localized_entities": catalog["entity_count"],
        "plans": c.plans(items),
        "scope": "Service document, based on entity names. Visibility does not prove access.",
    }


@consultant_tool
def check_tool_compatibility(
    instance: str,
    data_center: str,
    environment: str,
    auth_user_id: str,
    auth_password: str,
    *,
    request_id: str = RequestId(),
    start_time: float = StartTime(),
    api_host: str = ApiHost(),
) -> dict[str, Any]:
    """Compare this installation's fixed OData routes with visible entity names. No business records or writes."""
    return c.compatibility(
        c.Tenant(instance, data_center, environment, auth_user_id, auth_password, request_id).inventory()
    )


@consultant_tool
def export_data_dictionary(
    instance: str,
    data_center: str,
    environment: str,
    auth_user_id: str,
    auth_password: str,
    entities: list[str] | None = None,
    view: Literal["all", "keys", "required", "picklists", "custom", "navigation", "scalar"] = "all",
    search: str = "",
    skip: int = 0,
    top: int = 30,
    family: str | None = None,
    countries: list[str] | None = None,
    *,
    request_id: str = RequestId(),
    start_time: float = StartTime(),
    api_host: str = ApiHost(),
) -> dict[str, Any]:
    """Page field definitions. Supply 1–20 entities OR a localized family prefix with optional ISO2/ISO3 countries.
    A family without countries selects all visible country variants. Search matches names or labels.
    Custom uses cust_ or custom prefixes. Follow next_skip until null. No files or records are written."""
    tenant = c.Tenant(instance, data_center, environment, auth_user_id, auth_password, request_id)
    if family is not None and entities is None:
        data, errors = loc.localized_schemas(tenant, loc.resolve_family(tenant, family, countries))
    elif entities is not None and family is None and countries is None:
        data, errors = tenant.schemas(entities)
    else:
        raise c.InputError("Choose entities or family. Countries require a family.")
    return c.dictionary(data, errors, view, search, skip, top)


@consultant_tool
def get_entity_relationships(
    instance: str,
    data_center: str,
    environment: str,
    auth_user_id: str,
    auth_password: str,
    entities: list[str],
    skip: int = 0,
    top: int = 50,
    *,
    request_id: str = RequestId(),
    start_time: float = StartTime(),
    api_host: str = ApiHost(),
) -> dict[str, Any]:
    """List outgoing navigation links and association target types/multiplicities for up to 20 entities."""
    data, errors = c.Tenant(instance, data_center, environment, auth_user_id, auth_password, request_id).schemas(
        entities
    )
    rows = [
        dict(entity=e, field=n, relationship=f["relationship"], target=f["target"], multiplicity=f["multiplicity"])
        for e, d in data.items()
        for n, f in d.items()
        if f["kind"] == "NavigationProperty"
    ]
    return {**c.page(rows, skip, top), "unavailable": errors, "unresolved": sum(not r["target"] for r in rows)}


@consultant_tool
def list_supported_countries(
    instance: str,
    data_center: str,
    environment: str,
    auth_user_id: str,
    auth_password: str,
    countries: list[str] | None = None,
    families: list[str] | None = None,
    include_all_iso: bool = False,
    *,
    request_id: str = RequestId(),
    start_time: float = StartTime(),
    api_host: str = ApiHost(),
) -> dict[str, Any]:
    """Discover country-specific entities across all visible object families. No business data.
    Omit countries for tenant-wide discovery, pass a project list (ISO2/ISO3) or set include_all_iso.
    Optional families are exact case-sensitive prefixes. Countries with no visible match stay in not_found."""
    tenant = c.Tenant(instance, data_center, environment, auth_user_id, auth_password, request_id)
    return loc.coverage(tenant.inventory(), countries, families, include_all_iso)


@consultant_tool
def get_localization_matrix(
    instance: str,
    data_center: str,
    environment: str,
    auth_user_id: str,
    auth_password: str,
    countries: list[str] | None = None,
    families: list[str] | None = None,
    include_all_iso: bool = False,
    skip: int = 0,
    top: int = 20,
    *,
    request_id: str = RequestId(),
    start_time: float = StartTime(),
    api_host: str = ApiHost(),
) -> dict[str, Any]:
    """Summarize scalar fields, API requirements and picklists by country and object family. Metadata only.
    Default to all discovered countries and families, or filter by project ISO2/ISO3 codes and exact prefixes.
    include_all_iso keeps every ISO country or territory, even with no matches. Follow next_skip by country.
    not_listed and metadata errors are distinct. Neither implies a missing business configuration."""
    tenant = c.Tenant(instance, data_center, environment, auth_user_id, auth_password, request_id)
    return loc.overview(tenant, countries, families, include_all_iso, skip, top)


@consultant_tool
def compare_country_fields(
    instance: str,
    data_center: str,
    environment: str,
    auth_user_id: str,
    auth_password: str,
    countries: list[str] | None = None,
    family: str = "PerGlobalInfo",
    differences_only: bool = True,
    skip: int = 0,
    top: int = 20,
    layout: Literal["auto", "matrix", "grouped", "summary"] = "auto",
    *,
    request_id: str = RequestId(),
    start_time: float = StartTime(),
    api_host: str = ApiHost(),
) -> dict[str, Any]:
    """Compare scalar properties across all visible countries for any localized family, or an ISO2/ISO3 list.
    Use list_supported_countries to discover family prefixes. Needs two readable schemas. No record sampling.
    Auto groups identical definitions for wide comparisons. Summary gives counts. Follow next_skip by field.
    Unreadable schemas are excluded and reported separately. Results compare technical names, not business meanings."""
    tenant = c.Tenant(instance, data_center, environment, auth_user_id, auth_password, request_id)
    entities = loc.resolve_family(tenant, family, countries)
    if len(entities) < 2:
        raise c.InputError("Need two distinct countries. For one country use export_data_dictionary with family.")
    data, errors = loc.localized_schemas(tenant, entities)
    scalars = {}
    for entity, fields in data.items():
        props = {k: v for k, v in fields.items() if v["kind"] == "Property"}
        if props:
            scalars[entity] = props
        else:
            errors[entity] = "no_scalar_properties"
    return {
        "family": family,
        "requested_count": len(entities),
        **loc.compare(scalars, errors, differences_only, skip, top, layout),
    }


@consultant_tool
def compare_tenant_configuration(
    instance: str,
    data_center: str,
    environment: str,
    auth_user_id: str,
    auth_password: str,
    entities: list[str] | None = None,
    *,
    target_instance: str,
    target_data_center: str,
    target_environment: str,
    target_auth_user_id: str,
    target_auth_password: str,
    skip: int = 0,
    top: int = 25,
    family: str | None = None,
    countries: list[str] | None = None,
    request_id: str = RequestId(),
    start_time: float = StartTime(),
    api_host: str = ApiHost(),
) -> dict[str, Any]:
    """Compare two tenants. Supply 1–20 entities OR a localized family and optional ISO2/ISO3 countries.
    With only family, compare the union of country variants in both catalogs. Unavailable metadata is separate."""
    source = c.Tenant(instance, data_center, environment, auth_user_id, auth_password, request_id)
    try:
        target = c.Tenant(
            target_instance,
            target_data_center,
            target_environment,
            target_auth_user_id,
            target_auth_password,
            request_id,
        )
    except ValueError:
        raise c.InputError("Invalid target tenant settings.") from None
    if family is not None and entities is None:
        c.names([family])
        codes = loc.normalize(countries)
        if codes is None:
            combined = sorted(set(source.inventory()) | set(target.inventory()))
            codes = list(loc.discover(combined, [family]))
        if not codes:
            raise c.InputError("No matching country entities found in either tenant.")
        entities = [family + code for code in codes]
        a = loc.localized_schemas(source, entities)
        b = loc.localized_schemas(target, entities)
    elif entities is not None and family is None and countries is None:
        entities = c.names(entities)
        a = source.schemas(entities)
        b = target.schemas(entities)
    else:
        raise c.InputError("Choose entities or family. Countries require a family.")
    return {"source_instance": instance, "target_instance": target_instance, **c.differences(a, b, entities, skip, top)}


@consultant_tool
def validate_import_data(
    instance: str,
    data_center: str,
    environment: str,
    auth_user_id: str,
    auth_password: str,
    entity: str,
    rows: list[dict[str, Any]],
    key_fields: list[str] | None = None,
    required_fields: list[str] | None = None,
    *,
    request_id: str = RequestId(),
    start_time: float = StartTime(),
    api_host: str = ApiHost(),
) -> dict[str, Any]:
    """Preflight 1–500 supplied full rows against tenant metadata. Checks duplicate composite keys, API required
    properties, unknown columns, length and common types. No row data sent to SAP. Use synthetic or redacted values."""
    q.validate_rows(rows)
    data, errors = c.Tenant(instance, data_center, environment, auth_user_id, auth_password, request_id).schemas(
        [entity]
    )
    if errors:
        return {"error": "Entity metadata unavailable.", "unavailable": errors}
    return q.check_import(rows, data[entity], key_fields, required_fields)


@consultant_tool
def profile_data_quality(
    instance: str,
    data_center: str,
    environment: str,
    auth_user_id: str,
    auth_password: str,
    entity: str,
    fields: list[str],
    key_fields: list[str] | None = None,
    sample_size: int = 50,
    *,
    request_id: str = RequestId(),
    start_time: float = StartTime(),
    api_host: str = ApiHost(),
) -> dict[str, Any]:
    """Read one page of 1–200 tenant rows for up to 30 explicit scalar fields including optional composite keys.
    Return only aggregate missing and duplicate counts. Use only when business record sampling is authorized."""
    columns = c.names(fields, 30)
    keys = c.names(key_fields) if key_fields else []
    columns = c.names(columns + keys, 30)
    if not 1 <= sample_size <= 200:
        raise c.InputError("Sample size must be 1–200.")
    data, errors = c.Tenant(instance, data_center, environment, auth_user_id, auth_password, request_id).schemas(
        [entity]
    )
    if errors:
        return {"error": "Entity metadata unavailable.", "unavailable": errors}
    if any(data[entity].get(k, {}).get("kind") != "Property" for k in columns):
        raise c.InputError("All selected fields and keys must be known scalar properties.")
    params = {"$select": ",".join(columns), "$top": str(sample_size), "$format": "json"}
    result = make_odata_request(
        instance, "/odata/v2/" + entity, data_center, environment, auth_user_id, auth_password, params, request_id
    )
    d = result.get("d") if isinstance(result, dict) and "error" not in result else None
    rows = d.get("results") if isinstance(d, dict) else None
    if not isinstance(d, dict) or not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return {"error": "No valid sample received. Check entity access and selected properties."}
    return {"entity": entity, "has_next_link": bool(d.get("__next")), **q.profile(rows[:sample_size], columns, keys)}


@mcp.tool(annotations=READ_ONLY)
def check_effective_date_gaps(
    rows: list[dict[str, Any]], key_fields: list[str], start_field: str = "startDate", end_field: str = "endDate"
) -> dict[str, Any]:
    """Offline check of 1–500 supplied effective-dated rows grouped by key_fields. Dates are inclusive YYYY-MM-DD.
    Use a blank end for an open interval. Returns 1-based row numbers for gaps, overlaps and invalid ranges."""
    try:
        return q.intervals(rows, key_fields, start_field, end_field)
    except c.InputError as exc:
        return {"error": str(exc)}
