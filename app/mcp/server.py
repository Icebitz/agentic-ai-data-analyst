"""MCP server (stdio) exposing governed data tools.

Run: AGENT_USER_ID=ana.analyst AGENT_ROLE=analyst python -m app.mcp.server
The backend spawns one server per agent run with the authenticated principal in the environment.
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from app.core.logging import configure_logging
from app.mcp.tools import TOOLS
from app.mcp.tools.runtime import init_correlation

INSTRUCTIONS = """Governed enterprise data tools. Start with list_datasets / get_dataset_schema,
prefer execute_sql for questions and the dedicated tools for comparisons, drift and quality.
All access is checked against the caller's role; denied results must be reported, not worked around."""

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)


def build_server() -> MCPServer:
    server = MCPServer(
        name="agentic-data-analyst", instructions=INSTRUCTIONS, version="0.1.0", log_level="WARNING"
    )
    for fn in TOOLS:
        annotations = None if fn.__name__ in ("request_data_export", "run_spark_job") else READ_ONLY
        server.tool(name=fn.__name__, annotations=annotations, structured_output=True)(fn)
    return server


def main() -> None:
    configure_logging("WARNING")
    init_correlation()
    build_server().run("stdio")


if __name__ == "__main__":
    main()
