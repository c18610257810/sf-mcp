"""Deterministic Pro regression tests. All tenant I/O is mocked."""

import json
from unittest.mock import patch

import pytest

from sf_mcp import consultant as c
from sf_mcp import quality as q
from sf_mcp.tools import consultant as t
from sf_mcp.tools import talent
from sf_mcp.xml_utils import xml_to_dict

AUTH = dict(
    instance="demo", data_center="DC57", environment="sales_demo", auth_user_id="user", auth_password="test-only"
)
XML = """<Edmx xmlns:sap="http://www.successfactors.com/edm/sap"><DataServices><Schema Namespace="A">
<EntityType Name="Item"><Key><PropertyRef Name="code"/></Key>
<Property Name="code" Type="Edm.String" MaxLength="4" sap:label="ID"/>
<Property Name="name" Type="Edm.String" sap:required="true" sap:label="Title"/>
<Property Name="cust_status" Type="Edm.Int32" sap:picklist="Labels"/>
<NavigationProperty Name="ownerNav" Relationship="A.owner" ToRole="owner" FromRole="item"/>
</EntityType>
<Association Name="owner"><End Role="owner" Type="A.User" Multiplicity="0..1"/></Association>
<EntityType Name="PerGlobalInfoTHA"><Property Name="name" Type="Edm.String"/>
<Property Name="thai" Type="Edm.String"/><NavigationProperty Name="ignoreNav"/></EntityType>
<EntityType Name="PerGlobalInfoCHN"><Property Name="name" Type="Edm.String"/></EntityType>
<EntityType Name="Goal_1"><Property Name="userId"/><Property Name="name"/><Property Name="id"/>
<Property Name="dueDateInUTC"/><Property Name="stateLabel"/></EntityType>
</Schema></DataServices></Edmx>"""
DOC = xml_to_dict(XML.encode())


def run(tool, **kwargs):
    return tool.fn(**AUTH, **kwargs)


@pytest.fixture(autouse=True)
def metadata():
    with (
        patch.object(c, "make_metadata_request", return_value=DOC) as fn,
        patch("sf_mcp.client.get_session", side_effect=AssertionError("network")),
    ):
        yield fn


@pytest.mark.parametrize(
    "view,expected",
    [("all", 4), ("custom", 1), ("required", 1), ("keys", 1), ("picklists", 1), ("scalar", 3), ("navigation", 1)],
)
def test_dictionary(view, expected, metadata):
    result = run(t.export_data_dictionary, entities=["Item", "Absent", "Item"], view=view, top=1)
    assert result["total"] == expected and result["unavailable"] == {"Absent": "entity_not_found"}
    assert result["next_skip"] == (1 if expected > 1 else None)
    assert metadata.call_count == 1


def test_labels_and_relationship():
    assert run(t.export_data_dictionary, entities=["Item"], search="TiTle")["rows"][0]["field"] == "name"
    r = run(t.get_entity_relationships, entities=["Item", "PerGlobalInfoTHA"])
    assert r["unresolved"] == 1 and r["rows"][0]["target"] == "A.User"
    assert r["rows"][0]["multiplicity"] == "0..1"


@pytest.mark.parametrize("bad", [[], ["No/Path"], ["Bad name"], ["x"] * 21])
def test_invalid_entity_never_fetches(bad, metadata):
    assert "error" in run(t.export_data_dictionary, entities=bad)
    metadata.assert_not_called()


def test_inventory():
    items = [
        "Goal_2",
        "Goal_1",
        "DevGoal_9",
        "Goal_Bad",
        "cust_test",
        "PerGlobalInfoTHA",
        "PerGlobalInfoTHA",
        "EmployeeTimeCHN",
        "EmployeeTimeCalendar",
    ]
    with patch.object(c, "make_service_doc_request", return_value={"d": {"EntitySets": items}}):
        r = run(t.get_tenant_overview)
        assert r["entity_count"] == 8 and r["plans"] == {"Goal": [1, 2], "DevGoal": [9]}
        assert run(t.list_supported_countries)["count"] == 2
        audit = run(t.check_tool_compatibility)
        assert any(x["tool"] == "get_goal_summary" and x["missing"] == "Goal" for x in audit["gaps"])
    with patch.object(c, "make_service_doc_request", return_value={"d": None}):
        assert "error" in run(t.get_tenant_overview)


def test_countries():
    r = run(t.compare_country_fields, countries=["tha", "CHN", "XXX"])
    assert r["total"] == 1 and r["shared_names"] == 1 and r["rows"][0]["countries"]["CHN"] is None
    assert "PerGlobalInfoXXX" in r["unavailable"]
    assert "error" in run(t.compare_country_fields, countries=["THA", "XXX"])
    assert "error" in run(t.compare_country_fields, countries=["TH", "thA"])


def test_compare(metadata):
    other = xml_to_dict(
        XML.replace('MaxLength="4"', 'MaxLength="8"').replace('Name="cust_status"', 'Name="other"').encode()
    )
    metadata.side_effect = [DOC, other]
    with patch("sf_mcp.decorators.audit_log") as audit:
        result = run(
            t.compare_tenant_configuration,
            entities=["Item", "Missing"],
            target_instance="another",
            target_data_center="DC55",
            target_environment="preview",
            target_auth_user_id="other",
            target_auth_password="target-test-only",
        )
        assert "test-only" not in str(audit.call_args_list)
    assert result["counts"]["Item"] == {"changed": 1, "added": 1, "removed": 1}
    assert result["complete"] is False and result["identical"] is False
    assert result["rows"][0]["attributes"]["max_length"] == {"before": "4", "after": "8"}
    assert metadata.call_args.args[0] == "another" and metadata.call_args.args[5] == "target-test-only"


def test_incomplete_diff():
    r = c.differences(({}, {"X": "unavailable"}), ({"X": {"a": {}}}, {}), ["X"], 0, 10)
    assert r["identical"] is None and r["rows"] == [] and not r["complete"]


def test_preflight():
    rows = [
        {"code": "abc", "name": "PRIVATE", "cust_status": 0},
        {"code": "abc", "name": " ", "cust_status": "x"},
        {"code": "longer", "ownerNav": "value", "unknown": "x"},
    ]
    with patch("sf_mcp.decorators.audit_log") as audit:
        r = run(t.validate_import_data, entity="Item", rows=rows)
        assert "PRIVATE" not in str(audit.call_args_list) + json.dumps(r)
    assert r["by_issue"] == {
        "missing": 2,
        "duplicate_key": 1,
        "too_long": 1,
        "invalid_type": 1,
        "navigation": 1,
        "unknown_column": 1,
    }
    assert r["rows_flagged"] == 2 and r["keys"] == ["code"]


@pytest.mark.parametrize(
    "value,kind,expected",
    [
        ("2023-02-29", "Edm.DateTime", True),
        ("2024-02-29", "Edm.DateTime", False),
        ("nan", "Edm.Decimal", True),
        (False, "Edm.Boolean", False),
        (32768, "Edm.Int16", True),
        (-32768, "Edm.Int16", False),
    ],
)
def test_types(value, kind, expected):
    assert q.bad_type(value, kind) == expected


def test_profile():
    sample = {"d": {"results": [{"code": "A", "name": "PRIVATE"}, {"code": "A", "name": ""}, {}], "__next": "hidden"}}
    with patch.object(t, "make_odata_request", return_value=sample) as req:
        r = run(t.profile_data_quality, entity="Item", fields=["name"], key_fields=["code"], sample_size=3)
        assert req.call_args.args[6] == {"$select": "name,code", "$format": "json", "$top": "3"}
        assert r["fields"]["name"] == {"missing": 2, "missing_pct": 66.67, "not_returned": 1}
        assert r["duplicate_key_groups"] == 1 and r["incomplete_keys"] == 1 and "PRIVATE" not in str(r)
        assert r["has_next_link"] and "hidden" not in str(r)
        for col in ["ownerNav", "bad", "name,code"]:
            assert "error" in run(t.profile_data_quality, entity="Item", fields=[col])
        req.assert_called_once()


def test_intervals():
    def row(a, b):
        return dict(k="PRIVATE", startDate=a, endDate=b)

    r = t.check_effective_date_gaps.fn(
        rows=[
            row("2025-02-03", ""),
            row("2025-01-01", "2025-01-31"),
            row("2025-01-03", "2025-01-04"),
            row("2025-02-06", "2025-02-07"),
            row("2025-02-30", ""),
            row("2025-03-02", "2025-03-01"),
            {},
        ],
        key_fields=["k"],
    )
    assert r["by_issue"] == dict(overlap=2, gap=1, invalid_date=1, reversed_dates=1, missing_key=1)
    assert next(i["days"] for i in r["issues"] if i["code"] == "gap") == 2
    assert "PRIVATE" not in str(r)


@pytest.mark.parametrize("rows", [[], [{}] * 501, [{"name": {"sub": 1}}]])
def test_size_and_shape(rows, metadata):
    assert "error" in run(t.validate_import_data, entity="Item", rows=rows)
    metadata.assert_not_called()


@pytest.mark.parametrize(
    "tool,prefix,key",
    [(talent.get_goal_summary, "Goal", "goals"), (talent.get_development_plans, "DevGoal", "development_goals")],
)
def test_plans(tool, prefix, key, metadata):
    metadata.return_value = xml_to_dict(XML.replace("Goal_1", prefix + "_1").encode())
    with patch(
        "sf_mcp.plan_queries.make_odata_request", return_value={"d": {"results": [{"id": "A", "stateLabel": "Open"}]}}
    ) as req:
        r = run(tool, user_id="O'Neil", plan_id=1)
        assert req.call_args.args[1] == "/odata/v2/" + prefix + "_1"
        assert req.call_args.args[6]["$filter"] == "userId eq 'O''Neil'"
        assert r[key][0]["goal_id"] == "A" and r[key][0]["state"] == "Open"
        assert r["field_mapping"]["due_date"] == "dueDateInUTC"
        assert "error" in run(tool, user_id="abc", plan_id=99)
        assert "error" in run(tool, user_id="abc", plan_id=1, status="completed")
        req.assert_called_once()
