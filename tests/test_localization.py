"""Global rollout tests. No network, tenant credentials, or employee records."""

from unittest.mock import patch

import pytest

from sf_mcp import consultant as c
from sf_mcp import localization as loc
from sf_mcp.tools import consultant as t
from sf_mcp.tools import ec_related, employee, time_off

AUTH = dict(instance="example", data_center="DC55", environment="preview", auth_user_id="demo", auth_password="dummy")


def invoke(tool, **kwargs):
    return tool.fn(**AUTH, **kwargs)


def doc(entities):
    types = []
    for entity in entities:
        props = [
            {"@Name": "common", "@Type": "Edm.String", "@sap:required": "true"},
            {"@Name": "code", "@Type": "Edm.String", "@MaxLength": "4" if entity.endswith("AFG") else "8"},
        ]
        if entity.endswith("AFG"):
            props.append({"@Name": "local", "@Type": "Edm.Boolean", "@sap:picklist": "flag"})
        types.append({"@Name": entity, "Property": props})
    return {"Edmx": {"DataServices": {"Schema": {"EntityType": types}}}}


@pytest.fixture(autouse=True)
def offline():
    with patch("sf_mcp.client.get_session", side_effect=AssertionError("Unexpected HTTP")):
        yield


@pytest.fixture
def catalog():
    items = ["JobClassification" + code for code in sorted(loc.ISO3)]
    with (
        patch.object(c, "make_service_doc_request", return_value={"EntitySets": items}) as service,
        patch.object(c, "make_metadata_request", return_value=doc(items)) as metadata,
    ):
        yield service, metadata


def test_entire_iso_in_one_call(catalog):
    svc, meta = catalog
    r = invoke(t.compare_country_fields, family="JobClassification", top=1)
    assert r["requested_count"] == r["compared_count"] == len(loc.ISO3) > 200
    assert r["layout"] == "grouped" and r["shared_names"] == 2 and r["complete"]
    assert r["different_fields"] == r["total"] == 2 and r["distinct_fields"] == 3
    assert r["rows"][0]["field"] == "code" and r["next_skip"] == 1
    assert {c for group in r["rows"][0]["variants"] for c in group["countries"]} == loc.ISO3
    svc.assert_called_once()
    meta.assert_called_once()
    r = invoke(t.compare_country_fields, family="JobClassification", skip=r["next_skip"])
    assert r["rows"][0]["absent"] == sorted(loc.ISO3 - {"AFG"}) and r["next_skip"] is None
    assert r["rows"][0]["variants"][0]["countries"] == ["AFG"]


def test_family_export_all_countries(catalog):
    svc, meta = catalog
    result = invoke(t.export_data_dictionary, family="JobClassification", view="required", top=5)
    assert result["total"] == len(loc.ISO3) and result["next_skip"] == 5
    assert len(result["field_counts"]) == len(loc.ISO3)
    svc.assert_called_once()
    meta.assert_called_once()
    assert "error" in invoke(t.export_data_dictionary, family="Test", entities=["Other"])


def test_scope_keeps_countries_without_matches():
    items = [
        "TimeTypeNLD",
        "TimeTypeDEU",
        "JobClassificationUKR",
        "cust_BenefitKEN",
        "FOJobClassLocalDEFLT",
        "Department",
        "EmployeeTimeCalendar",
        "cust_FOO_TRACKING",
        "PerGlobalInfo_Lookup",
        "cust_AuditXKX",
        "JobClassificationCountry",
        "IndicatorUSAOther",
    ]
    result = loc.coverage(items)
    assert result["count"] == 4 and result["entity_count"] == 4
    assert result["country_counts"] == {"TimeType": 2, "JobClassification": 1, "cust_Benefit": 1}
    result = loc.coverage(items, [" nl ", "NLD", "KE", "bg", "xkx"], ["TimeType", "cust_Audit"])
    assert result["countries"] == {
        "NLD": {"TimeType": "TimeTypeNLD"},
        "KEN": {},
        "BGR": {},
        "XKX": {"cust_Audit": "cust_AuditXKX"},
    }
    assert result["not_found"] == ["KEN", "BGR"] and result["non_iso_codes"] == ["XKX"]
    assert result["matched_count"] == 2
    all_codes = loc.coverage(items, include_all_iso=True)
    assert len(all_codes["not_found"]) == len(loc.ISO3) - 4 and "XKX" not in all_codes["countries"]


@pytest.mark.parametrize("bad", [[], [""], ["one/two"], ["ＵＳ"], ["ZZ"], ["A"], ["123"], ["A B"]])
def test_reject_malformed_codes(bad):
    with pytest.raises(c.InputError):
        loc.normalize(bad)


def test_scope_modes_and_exact_prefix():
    with pytest.raises(c.InputError):
        loc.coverage([], ["DE"], include_all_iso=True)
    assert loc.coverage(["PayABCCAN"], families=["PayABC"])["count"] == 1
    assert loc.coverage(["PayABCCAN"])["count"] == 0
    assert loc.coverage(["TimeTypeNLD"], families=["Time"])["count"] == 0
    assert loc.coverage(["TimeTypeNLD"], families=["Time"])["country_counts"] == {"Time": 0}
    assert "error" in invoke(t.compare_country_fields, family="Foo/bar")
    assert "error" in invoke(t.compare_country_fields, countries=["nl", "NLD"])
    assert "error" in invoke(t.compare_country_fields, countries=["USA", "US", "Usa"])


def test_summary_and_explicit_country_scope(catalog):
    service, meta = catalog
    r = invoke(
        t.compare_country_fields, family="JobClassification", countries=["AF", "DE", "NLD", "de"], layout="summary"
    )
    assert r["compared_count"] == 3 and r["rows"][0]["varying_attributes"] == ["max_length"]
    assert r["rows"][1]["absent_count"] == 2
    assert "countries" not in r["rows"][0]
    service.assert_not_called()
    meta.assert_called_once()


def test_paged_wide_output(catalog):
    seen = []
    skip = 0
    while skip is not None:
        result = invoke(
            t.compare_country_fields,
            family="JobClassification",
            differences_only=False,
            layout="matrix",
            skip=skip,
            top=100,
        )
        assert result["total"] == 3 and result["rows"]
        seen.extend(r["field"] for r in result["rows"])
        skip = result["next_skip"]
        assert len(seen) <= 3
    assert seen == ["code", "common", "local"]


def test_metadata_failure_is_not_field_absence():
    with patch.object(c, "make_metadata_request", return_value=doc(["LocalDEU", "LocalNLD", "LocalNLD", "LocalBGR"])):
        r = invoke(t.compare_country_fields, family="Local", countries=["DE", "NL", "BG", "PL"], differences_only=False)
        assert r["unavailable"] == {"LocalNLD": "ambiguous_entity", "LocalPOL": "entity_not_found"}
        assert not r["complete"] and r["compared_count"] == 2
        assert set(r["rows"][0]["countries"]) == {"DEU", "BGR"}


def test_country_matrix_paging_and_failures():
    items = ["LocalAFG", "LocalNLD", "OtherNLD", "OtherGBR"]
    with (
        patch.object(c, "make_service_doc_request", return_value={"d": {"EntitySets": items}}),
        patch.object(c, "make_metadata_request", return_value=doc(items[:2])) as metadata,
    ):
        r = invoke(t.get_localization_matrix, countries=["AF", "NL", "KE"], top=2)
        assert r["total"] == 3 and r["matched_count"] == 2 and r["next_skip"] == 2
        assert r["entity_count"] == 3 and r["metadata_available"] == 2 and r["metadata_unavailable"] == 1
        assert r["rows"][0]["objects"]["Local"]["picklists"] == 1
        assert r["rows"][0]["objects"]["Local"]["required"] == 1
        assert r["rows"][0]["not_listed"] == ["Other"]
        assert r["rows"][1]["objects"]["Other"]["error"] == "entity_not_found"
        metadata.assert_called_once()
        r = invoke(t.get_localization_matrix, countries=["AF", "NL", "KE"], skip=2)
        assert r["rows"] == [{"country": "KEN", "objects": {}, "not_listed": ["Local", "Other"]}]
        assert r["next_skip"] is None
        r = invoke(t.get_localization_matrix, include_all_iso=True)
        assert r["total"] == len(loc.ISO3) and r["matched_count"] == 3


def test_tenant_comparison_includes_both_catalogs():
    a, b = ["TestDEU", "TestAUS"], ["TestAUS", "TestKEN"]
    with (
        patch.object(c, "make_service_doc_request", side_effect=[{"EntitySets": a}, {"EntitySets": b}]),
        patch.object(c, "make_metadata_request", side_effect=[doc(a), doc(b)]),
    ):
        r = invoke(t.compare_tenant_configuration, family="Test", **{"target_" + k: v for k, v in AUTH.items()})
        assert not r["complete"] and r["identical"] is None
        assert r["unavailable"] == {
            "source": {"TestKEN": "entity_not_found"},
            "target": {"TestDEU": "entity_not_found"},
        }
        assert set(r["counts"]) == {"TestAUS"} and r["total"] == 0


@pytest.mark.parametrize(
    "tool,family,args",
    [
        (employee.upsert_per_global_info, "PerGlobalInfo", dict(person_id_external="test", start_date="/Date(0)/")),
        (time_off.upsert_employee_time_country, "EmployeeTime", dict(external_code="test")),
        (
            ec_related.upsert_payment_detail_country,
            "PaymentInformationDetailV3",
            dict(
                worker="test",
                effective_start_date="/Date(0)/",
                payment_detail_external_code="7",
                external_code="2",
                fields={},
            ),
        ),
    ],
)
def test_country_preview_and_write_guards(tool, family, args, monkeypatch):
    with patch.object(c, "make_service_doc_request") as service:
        monkeypatch.setenv("SF_ALLOW_WRITE", "false")
        preview = invoke(tool, country_code="KEN", **args)
        assert preview["dry_run"] and preview["payload"][0]["__metadata"]["uri"] == family + "KEN"
        assert "SF_ALLOW_WRITE" in invoke(tool, country_code="KEN", dry_run=False, **args)["error"]
        service.assert_not_called()
        monkeypatch.setenv("SF_ALLOW_WRITE", "true")
        with patch("sf_mcp.tools.ec_upsert.make_odata_mutation", return_value={"mock": True}) as mutate:
            for doc_ in ({"error": "HTTP 403"}, {"EntitySets": [family + "KENExtra"]}, {"d": None}):
                service.return_value = doc_
                assert "error" in invoke(tool, country_code="KEN", dry_run=False, **args)
            mutate.assert_not_called()
            service.return_value = {"EntitySets": [family + "KEN"]}
            assert invoke(tool, country_code="KEN", dry_run=False, **args) == {"mock": True}
            mutate.assert_called_once()
