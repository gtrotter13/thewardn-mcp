import asyncio
import json
import logging
import os
from pathlib import Path

import click

from .config import WARDNMCPConfig, MCPServerConfig, load_config
from .server import WARDNGovernanceMCPServer

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)


@click.group()
def main():
    """TheWARDN MCP Governance Server — govern every Claude tool call."""
    pass


@main.command()
@click.option(
    "--config",
    "-c",
    default="~/.wardn/mcp-config.json",
    help="Path to config file",
    envvar="WARDN_MCP_CONFIG",
)
def start(config):
    """Start the WARDN MCP governance server."""
    try:
        cfg = load_config(config)
        click.echo("Starting WARDN MCP Governance Server")
        click.echo(f"  Agent: {cfg.agent_id}")
        click.echo(f"  Backend: {cfg.wardn_base_url}")
        click.echo(f"  Servers: {[s.name for s in cfg.servers]}")
        server = WARDNGovernanceMCPServer(cfg)
        asyncio.run(server.run())
    except FileNotFoundError as e:
        click.echo(f"Error: {e}", err=True)
        click.echo("Run 'wardn-mcp init' to create a config file.", err=True)
        raise SystemExit(1)


@main.command()
@click.option(
    "--config",
    "-c",
    default="~/.wardn/mcp-config.json",
    help="Config file path to create",
)
def init(config):
    """Initialize a WARDN MCP config file interactively."""
    config_path = Path(config).expanduser()
    config_path.parent.mkdir(parents=True, exist_ok=True)

    click.echo("TheWARDN MCP Governance Server — Initial Setup")
    click.echo("=" * 50)

    api_key = click.prompt("WARDN API Key (from console.thewardn.ai/settings)")
    agent_id = click.prompt("Agent ID (from console.thewardn.ai/agents)")

    cfg = {
        "wardn_api_key": api_key,
        "wardn_base_url": "https://api.thewardn.ai",
        "agent_id": agent_id,
        "servers": [],
        "tool_overrides": {},
    }

    click.echo(
        "\nAdd MCP servers to govern (press Enter with empty name when done):"
    )
    while True:
        name = click.prompt(
            "Server name (e.g. google-drive, github)",
            default="",
            show_default=False,
        )
        if not name:
            break
        command = click.prompt(
            f"Command to start '{name}' server "
            f"(e.g. npx @modelcontextprotocol/server-gdrive)"
        )
        cfg["servers"].append(
            {"name": name, "command": command.split(), "args": [], "env": {}}
        )

    with open(config_path, "w") as f:
        json.dump(cfg, f, indent=2)

    click.echo(f"\nConfig saved to {config_path}")
    click.echo(
        "\nAdd to Claude Desktop config (~/.claude/claude_desktop_config.json):"
    )
    click.echo(
        json.dumps(
            {
                "mcpServers": {
                    "wardn-governed": {
                        "command": "wardn-mcp",
                        "args": ["start", "--config", str(config_path)],
                    }
                }
            },
            indent=2,
        )
    )


@main.command()
@click.option(
    "--config",
    "-c",
    default="~/.wardn/mcp-config.json",
    envvar="WARDN_MCP_CONFIG",
)
def status(config):
    """Show governance server status and downstream connections."""
    try:
        cfg = load_config(config)
        click.echo(f"Config: {config}")
        click.echo(f"Backend: {cfg.wardn_base_url}")
        click.echo(f"Agent: {cfg.agent_id}")
        click.echo(f"Downstream servers: {len(cfg.servers)}")
        for s in cfg.servers:
            click.echo(f"  - {s.name}: {' '.join(s.command)}")
        if cfg.tool_overrides:
            click.echo(f"Tool overrides: {len(cfg.tool_overrides)}")
            for tool, action in cfg.tool_overrides.items():
                click.echo(f"  - {tool}: {action}")
    except FileNotFoundError as e:
        click.echo(f"Error: {e}", err=True)
