"""Integration tests over the real MCP stdio transport."""

import pytest

from app.core import store
from app.mcp.client import mcp_session
from app.mcp.tools import TOOL_NAMES
from app.security.policies import Principal

EXPECTED = {
    "list_datasets",
    "get_dataset_schema",
    "execute_sql",
    "run_spark_job",
    "compare_datasets",
    "detect_schema_drift",
    "get_data_quality_report",
    "request_data_export",
}


async def test_tool_discovery_and_schemas():
    async with mcp_session(Principal("ana.analyst", "analyst")) as c:
        tools = {t["name"]: t for t in await c.list_tools()}
    assert set(tools) == EXPECTED == set(TOOL_NAMES)
    sql_schema = tools["execute_sql"]["input_schema"]
    assert sql_schema["required"] == ["sql"]
    assert sql_schema["properties"]["max_rows"]["maximum"] == 500
    assert tools["compare_datasets"]["input_schema"]["properties"]["base"]["pattern"]


async def test_tool_calls_structured_output_and_authorization():
    async with mcp_session(Principal("victor.viewer", "viewer")) as c:
        listed = await c.call("list_datasets", {})
        assert listed["ok"] and "customers" not in {d["name"] for d in listed["data"]["datasets"]}

        denied = await c.call("execute_sql", {"sql": "SELECT email FROM customers"})
        assert not denied["ok"] and denied["error"]["code"] == "permission_denied"

        rejected = await c.call("execute_sql", {"sql": "SELECT 1; DROP TABLE orders"})
        assert rejected["error"]["code"] == "query_rejected"

        invalid = await c.call("get_dataset_schema", {"dataset": "../etc/passwd"})
        assert not invalid["ok"] and invalid["error"]["code"] == "invalid_arguments"

        export = await c.call("request_data_export", {"sql": "SELECT * FROM products", "reason": "review"})
        assert export["error"]["code"] == "permission_denied"

        good = await c.call("execute_sql", {"sql": "SELECT COUNT(*) AS n FROM transactions"})
        assert good["ok"] and good["data"]["rows"] == [[10000]] and good["duration_ms"] >= 0

    tool_events = [e for e in store.list_audit(50) if e["action"].startswith("tool.")]
    assert any(e["decision"] == "deny" and e["user_id"] == "victor.viewer" for e in tool_events)


async def test_server_fails_closed_without_principal(monkeypatch):
    from app.core.errors import AuthenticationFailed
    from app.mcp.tools.runtime import current_principal

    monkeypatch.delenv("AGENT_ROLE", raising=False)
    with pytest.raises(AuthenticationFailed):
        current_principal()


async def test_tool_timeout(monkeypatch):
    """Tool execution is bounded even if the underlying service hangs."""
    import time

    from app.core.config import get_settings
    from app.mcp.tools import runtime

    monkeypatch.setenv("AGENT_USER_ID", "ana.analyst")
    monkeypatch.setenv("AGENT_ROLE", "analyst")
    monkeypatch.setattr(get_settings(), "tool_timeout_seconds", 0.2)

    @runtime.governed("slow_tool")
    def slow(principal):
        time.sleep(1)
        return {}

    result = await slow()
    assert not result.ok and result.error.code == "timeout"
