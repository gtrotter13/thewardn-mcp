from pydantic import BaseModel
import json
import os
from pathlib import Path


class MCPServerConfig(BaseModel):
    name: str
    command: list[str]
    args: list[str] = []
    env: dict[str, str] = {}


class WARDNMCPConfig(BaseModel):
    wardn_api_key: str
    wardn_base_url: str = "https://api.thewardn.ai"
    agent_id: str
    servers: list[MCPServerConfig]

    # Optional: tool-level overrides
    # e.g. {"delete_file": "always_block", "create_file": "always_clear"}
    tool_overrides: dict[str, str] = {}


def load_config(path: str | None = None) -> WARDNMCPConfig:
    config_path = Path(
        path or os.environ.get("WARDN_MCP_CONFIG", "~/.wardn/mcp-config.json")
    ).expanduser()
    if not config_path.exists():
        raise FileNotFoundError(
            f"WARDN MCP config not found at {config_path}. "
            f"Run 'wardn-mcp init' to create it."
        )
    with open(config_path) as f:
        return WARDNMCPConfig(**json.load(f))
