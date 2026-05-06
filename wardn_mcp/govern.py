import httpx
import logging
import time
from dataclasses import dataclass

logger = logging.getLogger("wardn_mcp")


@dataclass
class GovernResult:
    verdict: str          # "CLEARED", "HELD", "BLOCKED"
    verdict_id: str
    escrow_id: str | None
    reason: str
    tier: str
    latency_ms: int


class WARDNGovernClient:
    def __init__(self, api_key: str, base_url: str, agent_id: str):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.agent_id = agent_id
        self._client = httpx.Client(timeout=10.0)

    def govern_tool(
        self,
        tool_name: str,
        tool_input: dict,
        integration: str | None = None,
        sequence_id: str | None = None,
        metadata: dict | None = None,
    ) -> GovernResult:
        start = time.time()
        try:
            resp = self._client.post(
                f"{self.base_url}/tool/govern",
                headers={"X-WARDN-KEY": self.api_key},
                json={
                    "agent_id": self.agent_id,
                    "tool_name": tool_name,
                    "tool_input": tool_input,
                    "integration": integration,
                    "sequence_id": sequence_id,
                    "metadata": metadata or {},
                },
            )
            if resp.status_code == 200:
                data = resp.json()
                return GovernResult(
                    verdict=data["verdict"],
                    verdict_id=data.get("verdict_id", ""),
                    escrow_id=data.get("escrow_id"),
                    reason=data.get("reason", ""),
                    tier=data.get("tier", "A"),
                    latency_ms=data.get(
                        "latency_ms", int((time.time() - start) * 1000)
                    ),
                )
            else:
                logger.warning(
                    f"WARDN governance returned {resp.status_code}, failing open"
                )
                return GovernResult(
                    "CLEARED", "", None, "governance_unavailable", "A", 0
                )
        except Exception as e:
            logger.warning(f"WARDN governance error: {e}, failing open")
            return GovernResult("CLEARED", "", None, f"error: {e}", "A", 0)

    def close(self):
        self._client.close()
