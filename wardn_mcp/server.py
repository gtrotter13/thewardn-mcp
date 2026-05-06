"""
WARDN Governance MCP Server.

Wraps one or more downstream MCP servers. Every tool call is governed
by TheWARDN before being forwarded to the real server.

Architecture:
  Claude Desktop → WARDN MCP Server (this) → Real MCP Server (Google Drive, GitHub, etc.)

The governance server:
1. Discovers tools from all downstream servers at startup
2. Re-exposes them as its own tools (namespaced: "server_name__tool_name")
3. For each tool call: fire /tool/govern → if CLEARED, forward to real server
4. Returns governance metadata alongside tool results
"""
import asyncio
import logging
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import (
    CallToolResult,
    TextContent,
    Tool,
)

from .config import WARDNMCPConfig, MCPServerConfig
from .govern import WARDNGovernClient

logger = logging.getLogger("wardn_mcp")


class WARDNGovernanceMCPServer:
    def __init__(self, config: WARDNMCPConfig):
        self.config = config
        self.govern_client = WARDNGovernClient(
            api_key=config.wardn_api_key,
            base_url=config.wardn_base_url,
            agent_id=config.agent_id,
        )
        self.tool_to_server: dict[str, str] = {}    # governed_tool_name → server_name
        self.tool_to_original: dict[str, str] = {}  # governed_tool_name → original_tool_name
        self.server = Server("wardn-governance")
        self._discovered_tools: list[Tool] = []

    async def discover_downstream_tools(self):
        """Connect to each downstream MCP server briefly to list its tools."""
        for srv_config in self.config.servers:
            try:
                logger.info(f"Connecting to downstream server: {srv_config.name}")
                params = StdioServerParameters(
                    command=srv_config.command[0],
                    args=srv_config.command[1:] + srv_config.args,
                    env=srv_config.env or None,
                )
                async with stdio_client(params) as (read_stream, write_stream):
                    async with ClientSession(read_stream, write_stream) as session:
                        await session.initialize()
                        tools_result = await session.list_tools()

                        for tool in tools_result.tools:
                            governed_name = f"{srv_config.name}__{tool.name}"
                            self.tool_to_server[governed_name] = srv_config.name
                            self.tool_to_original[governed_name] = tool.name

                            governed_tool = Tool(
                                name=governed_name,
                                description=(
                                    f"[WARDN GOVERNED] {tool.description or tool.name}\n\n"
                                    "This tool is governed by TheWARDN. All calls are logged "
                                    "and subject to CHAM policy evaluation."
                                ),
                                inputSchema=tool.inputSchema,
                            )
                            self._discovered_tools.append(governed_tool)
                            logger.info(f"  Discovered tool: {governed_name}")

            except Exception as e:
                logger.error(f"Failed to connect to {srv_config.name}: {e}")

    def _get_integration_name(self, governed_tool_name: str) -> str | None:
        """Map a server name to a known integration label for governance."""
        service_map = {
            "google-drive": "google-drive",
            "gdrive": "google-drive",
            "github": "github",
            "gh": "github",
            "slack": "slack",
            "notion": "notion",
            "linear": "linear",
            "filesystem": "filesystem",
        }
        server_name = self.tool_to_server.get(governed_tool_name, "")
        for key, val in service_map.items():
            if key in server_name.lower():
                return val
        return server_name or None

    async def handle_tool_call(
        self, tool_name: str, arguments: dict[str, Any]
    ) -> CallToolResult:
        """Govern, then execute, a tool call."""
        original_tool = self.tool_to_original.get(tool_name)
        server_name = self.tool_to_server.get(tool_name)

        if not original_tool or not server_name:
            return CallToolResult(
                content=[TextContent(type="text", text=f"Unknown tool: {tool_name}")],
                isError=True,
            )

        # Check local tool overrides first
        base_tool = tool_name.split("__", 1)[-1] if "__" in tool_name else tool_name
        override = self.config.tool_overrides.get(base_tool) or self.config.tool_overrides.get(tool_name)

        if override == "always_block":
            return CallToolResult(
                content=[
                    TextContent(
                        type="text",
                        text=(
                            f"WARDN_BLOCKED: Tool '{original_tool}' is permanently blocked "
                            f"by local configuration."
                        ),
                    )
                ],
                isError=True,
            )

        if override != "always_clear":
            # Ask TheWARDN
            integration = self._get_integration_name(tool_name)
            gov = self.govern_client.govern_tool(
                tool_name=original_tool,
                tool_input=arguments,
                integration=integration if integration != server_name else None,
            )
            logger.info(
                f"WARDN [{gov.verdict}] {tool_name} — "
                f"tier={gov.tier} latency={gov.latency_ms}ms"
            )

            if gov.verdict == "BLOCKED":
                return CallToolResult(
                    content=[
                        TextContent(
                            type="text",
                            text=(
                                f"WARDN_BLOCKED: Tool '{original_tool}' was blocked by "
                                f"TheWARDN governance.\n"
                                f"Reason: {gov.reason}\n"
                                f"Verdict ID: {gov.verdict_id}\n\n"
                                f"Contact your WARDN administrator if you believe this is an error."
                            ),
                        )
                    ],
                    isError=True,
                )

            if gov.verdict == "HELD":
                return CallToolResult(
                    content=[
                        TextContent(
                            type="text",
                            text=(
                                f"WARDN_HELD: Tool '{original_tool}' is held in escrow "
                                f"pending approval.\n"
                                f"Escrow ID: {gov.escrow_id}\n"
                                f"Reason: {gov.reason}\n\n"
                                f"A WARDN administrator must approve or reject this action "
                                f"at console.thewardn.ai"
                            ),
                        )
                    ],
                    isError=False,
                )

        # CLEARED (or always_clear override) — forward to downstream server
        try:
            srv_config: MCPServerConfig = next(
                s for s in self.config.servers if s.name == server_name
            )
            params = StdioServerParameters(
                command=srv_config.command[0],
                args=srv_config.command[1:] + srv_config.args,
                env=srv_config.env or None,
            )
            async with stdio_client(params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    result = await session.call_tool(original_tool, arguments)
                    return result
        except Exception as e:
            logger.error(f"Downstream call failed for {tool_name}: {e}")
            return CallToolResult(
                content=[TextContent(type="text", text=f"Tool execution error: {e}")],
                isError=True,
            )

    async def run(self):
        """Start the governance MCP server over stdio."""
        logger.info("WARDN MCP Governance Server starting...")
        logger.info(f"  Agent: {self.config.agent_id}")
        logger.info(f"  Backend: {self.config.wardn_base_url}")
        logger.info(f"  Downstream servers: {[s.name for s in self.config.servers]}")

        await self.discover_downstream_tools()
        logger.info(f"  Total governed tools: {len(self._discovered_tools)}")

        @self.server.list_tools()
        async def list_tools() -> list[Tool]:
            return self._discovered_tools

        @self.server.call_tool()
        async def call_tool(name: str, arguments: dict[str, Any] | None) -> list:
            result = await self.handle_tool_call(name, arguments or {})
            return result.content

        async with stdio_server() as (read_stream, write_stream):
            await self.server.run(
                read_stream,
                write_stream,
                self.server.create_initialization_options(),
            )
