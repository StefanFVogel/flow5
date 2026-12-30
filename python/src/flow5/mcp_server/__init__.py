"""MCP server (stdio) for flow5; needs the optional dependency ``flow5[mcp]``."""

from flow5.mcp_server.server import create_server, main

__all__ = ["create_server", "main"]
