"""MCP server that exposes the guarded calculation tools over stdio.

  python -m petropi.agent.mcp_server

A client (an MCP-capable chat application or an agent framework) then sees the tools of
petropi.agent.tools. The server holds no model and makes no network call: the language model that
reads the question lives in the client, and all it can do here is ask for checks and for
calculations by allow-listed equations. Every tool only reads, so each is announced as read-only.

Works with the `mcp` package in versions 1.x and 2.x (the server class was renamed in 2.0).
"""

from __future__ import annotations

from mcp.types import ToolAnnotations

from petropi.agent.tools import TOOLS

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer
except ImportError:  # mcp 1.x: the same class under its earlier name
    from mcp.server.fastmcp import FastMCP as MCPServer

INSTRUCTIONS = """Petroleum engineering calculations with applicability checks: the productivity \
index of a vertical oil well, and the rate from a productivity index.

Use these tools for every number in this domain; do not compute by yourself. Workflow:
1. list_vocabulary, to map the words of the question to symbols and situation values.
2. solve, with the symbol asked for, the values the question states (each quantity once, in the \
unit the question uses; never a value the question does not state) and the situation it states \
(leave out what it does not state).
3. Report the result as returned: a value with its unit, source, cautions and any assumption that \
was applied; or the question that has to be asked first ("needs_input"); or the refusal with its \
reason ("refused").

A refusal means that the question as posed has no valid answer by these equations. Do not replace \
it with your own number, and do not fill in a missing value yourself to get past it. If the \
question states two different values for one quantity, say so instead of choosing one."""

READ_ONLY = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False)


def build_server() -> MCPServer:
    server = MCPServer("petro-ontology-rag", instructions=INSTRUCTIONS)
    for tool in TOOLS:
        server.add_tool(tool, annotations=READ_ONLY)
    return server


def main() -> None:
    build_server().run()  # stdio transport


if __name__ == "__main__":
    main()
