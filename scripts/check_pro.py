"""Verify local stdio and optionally read SAP metadata. No access to business rows."""

import argparse
import asyncio
import getpass
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = set(
    [
        "get_tenant_overview",
        "check_tool_compatibility",
        "export_data_dictionary",
        "get_entity_relationships",
        "list_supported_countries",
        "get_localization_matrix",
        "compare_country_fields",
        "compare_tenant_configuration",
        "validate_import_data",
        "profile_data_quality",
        "check_effective_date_gaps",
    ]
)


async def main(options):
    config = StdioServerParameters(
        command=sys.executable,
        args=[str(ROOT / "main.py")],
        env={"PORT": "", "SF_ALLOW_WRITE": "false", "FASTMCP_SHOW_SERVER_BANNER": "false"},
    )
    async with stdio_client(config) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        registered = {t.name: t for t in (await session.list_tools()).tools}
        assert registered.keys() >= EXPECTED
        for name in EXPECTED:
            tool = registered[name]
            assert tool.annotations.readOnlyHint
            assert not {"api_host", "start_time", "request_id"} & tool.inputSchema["properties"].keys()
        for name in ("list_supported_countries", "get_localization_matrix", "compare_country_fields"):
            schema = registered[name].inputSchema
            assert "countries" in schema["properties"] and "countries" not in schema["required"]
        print("Registered", len(registered), "including", len(EXPECTED), "read-only Pro tools", flush=True)
        auth = {}

        async def call(name, **params):
            reply = await session.call_tool(name, {**auth, **params})
            result = reply.structuredContent
            if reply.isError or not result or "error" in result:
                raise RuntimeError(name + ": " + str((result or {}).get("error", "MCP failure")))
            return result

        gaps = await call(
            "check_effective_date_gaps",
            rows=[
                dict(k=1, startDate="2025-01-01", endDate="2025-01-02"),
                dict(k=1, startDate="2025-01-05", endDate=""),
            ],
            key_fields=["k"],
        )
        assert gaps["issues"][0]["days"] == 2
        print("Offline interval check passed", flush=True)
        if not options.instance:
            return
        if not sys.stdin.isatty():
            raise RuntimeError("Use a terminal for the hidden password prompt.")
        auth.update(
            instance=options.instance,
            data_center=options.dc,
            environment=options.env,
            auth_user_id=options.user,
            auth_password=getpass.getpass("SAP password (hidden): "),
        )
        info = await call("get_tenant_overview")
        print("Entities", info["entity_count"], "country families", info["country_counts"], flush=True)
        audit = await call("check_tool_compatibility")
        print("Static paths checked", audit["checked_tools"], "flagged", audit["flagged_tools"], flush=True)
        countries = await call("list_supported_countries")
        print("Country suffixes", countries["count"], flush=True)
        entities = ["Position", "EmpJob", "FOCompany"]
        fields = await call("export_data_dictionary", entities=entities, top=1)
        print("Field counts", fields["field_counts"], "unavailable", fields["unavailable"], flush=True)
        assert fields["rows"] and fields["next_skip"] == 1
        rel = await call("get_entity_relationships", entities=entities, top=1)
        print("Links", rel["total"], "unresolved", rel["unresolved"], flush=True)
        summary = await call("get_localization_matrix", top=2)
        assert summary["total"] == countries["count"]
        assert summary["metadata_available"] + summary["metadata_unavailable"] == countries["entity_count"]
        print(
            "Families",
            len(summary["country_counts"]),
            "localized objects",
            summary["entity_count"],
            "metadata available",
            summary["metadata_available"],
            "unavailable",
            summary["metadata_unavailable"],
            flush=True,
        )
        world = await call("list_supported_countries", include_all_iso=True)
        print("ISO catalog", world["count"], "matched", world["matched_count"], flush=True)
        for family, count in sorted(summary["country_counts"].items()):
            if count < 2:
                continue
            result = await call("compare_country_fields", family=family, layout="summary", top=1)
            assert result["requested_count"] == count
            print(
                family,
                "compared",
                result["compared_count"],
                "different fields",
                result["different_fields"],
                "unavailable",
                len(result["unavailable"]),
                flush=True,
            )
        if summary["country_counts"]:
            largest = max(summary["country_counts"], key=summary["country_counts"].get)
            dictionary = await call("export_data_dictionary", family=largest, view="scalar", top=1)
            print("Full dictionary", largest, "scalar fields", dictionary["total"], flush=True)
            assert (
                len(dictionary["field_counts"]) + len(dictionary["unavailable"]) == summary["country_counts"][largest]
            )
        comparison = await call(
            "compare_tenant_configuration", entities=entities, **{"target_" + k: v for k, v in auth.items()}
        )
        print("Self comparison", comparison["counts"], flush=True)
        assert comparison["identical"] is True
        checked = await call(
            "validate_import_data",
            entity="Position",
            rows=[{"code": "CHECK_ONLY"}, {"code": "CHECK_ONLY"}],
            key_fields=["code"],
        )
        assert checked["by_issue"]["duplicate_key"] == 1
        print("Synthetic import check passed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--instance")
    parser.add_argument("--dc")
    parser.add_argument("--env")
    parser.add_argument("--user")
    args = parser.parse_args()
    if args.instance and not all((args.dc, args.env, args.user)):
        parser.error("Supply --dc, --env and --user for a metadata-only check")
    asyncio.run(main(args))
