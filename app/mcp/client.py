"""MCP stdio client. Spawns `python -m app.mcp.server` with the authenticated principal and
correlation IDs in its environment (the same command the Claude Agent SDK uses)."""

from __future__ import annotations

import json
import os
import sys
from contextlib import asynccontextmanager
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.core.config import ROOT_DIR
from app.core.logging import request_id_var, run_id_var
from app.security.policies import Principal

SERVER_NAME = "analyst"


def server_env(principal: Principal) -> dict[str, str]:
    keep = ("PATH", "HOME", "JAVA_HOME", "PYTHONPATH", "LANG", "TZ", "VIRTUAL_ENV", "SPARK_HOME")
    env = {
        k: v
        for k, v in os.environ.items()
        if k in keep
        or k.startswith(("EXECUTION_", "DATA_", "AWS_", "MAX_", "TOOL_", "SPARK_", "EXPORT_", "REFERENCE_"))
    }
    env.update(
        {
            "AGENT_USER_ID": principal.user_id,
            "AGENT_ROLE": principal.role,
            "AGENT_RUN_ID": run_id_var.get(),
            "AGENT_REQUEST_ID": request_id_var.get(),
            "PYTHONPATH": str(ROOT_DIR),
        }
    )
    return env


def server_command() -> tuple[str, list[str]]:
    return sys.executable, ["-m", "app.mcp.server"]


def stdio_config(principal: Principal) -> dict[str, Any]:
    """Server config in the shape accepted by ClaudeAgentOptions.mcp_servers."""
    cmd, args = server_command()
    return {"type": "stdio", "command": cmd, "args": args, "env": server_env(principal)}


def parse_result(result: Any) -> dict[str, Any]:
    if getattr(result, "structured_content", None):
        return result.structured_content
    for block in getattr(result, "content", []) or []:
        text = getattr(block, "text", None)
        if text:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"ok": False, "error": {"code": "invalid_output", "message": text[:500]}}
    return {"ok": False, "error": {"code": "empty_result", "message": "tool returned no content"}}


class MCPToolClient:
    def __init__(self, session: ClientSession):
        self.session = session

    async def list_tools(self) -> list[dict[str, Any]]:
        res = await self.session.list_tools()
        return [
            {"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in res.tools
        ]

    async def call(
        self, name: str, arguments: dict[str, Any], timeout: float | None = None
    ) -> dict[str, Any]:
        res = await self.session.call_tool(name, arguments, read_timeout_seconds=timeout)
        if getattr(res, "is_error", False):
            text = " ".join(getattr(b, "text", "") for b in res.content or [])
            return {"ok": False, "tool": name, "error": {"code": "invalid_arguments", "message": text[:500]}}
        return parse_result(res)


@asynccontextmanager
async def mcp_session(principal: Principal):
    cmd, args = server_command()
    params = StdioServerParameters(command=cmd, args=args, env=server_env(principal), cwd=str(ROOT_DIR))
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        yield MCPToolClient(session)
