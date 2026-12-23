"""Local stdio MCP server using one configured Orbit workspace access key."""

import os
from collections.abc import Mapping
from typing import Annotated, Any, cast
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from orbit.experiments.contracts import Provenance

Limit = Annotated[int, Field(ge=1, le=50)]
Offset = Annotated[int, Field(ge=0, le=100_000)]
READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


class OrbitAPI:
    def __init__(self, base_url: str, access_key: str) -> None:
        url = urlsplit(base_url)
        if (
            url.scheme != "http"
            or url.hostname not in {"api", "localhost", "127.0.0.1", "::1"}
            or url.username
            or url.password
            or url.path not in {"", "/"}
            or url.query
            or url.fragment
        ):
            raise ValueError("ORBIT_MCP_API_URL must refer to the local Orbit API.")
        if len(access_key) != 43 or not access_key.isascii():
            raise ValueError("Set ORBIT_MCP_ACCESS_KEY to the Orbit workspace access key.")
        self.base_url = base_url.rstrip("/") + "/api/v1/"
        self.access_key = access_key

    @staticmethod
    def check(response: httpx.Response) -> None:
        if response.is_success:
            return
        trace = response.headers.get("X-Trace-ID")
        message = {
            401: "The configured workspace access key was rejected.",
            404: "The resource was not found in the configured workspace.",
            409: "The requested operation is blocked by the current campaign or approval state.",
            422: "Orbit rejected the supplied input.",
        }.get(response.status_code, f"Orbit API failed with HTTP {response.status_code}.")
        raise ToolError(f"{message} Trace ID: {trace}" if trace else message)

    async def request(
        self,
        path: str,
        *,
        params: Mapping[str, str | int] | None = None,
        payload: dict[str, str] | None = None,
    ) -> Any:
        async with httpx.AsyncClient(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {self.access_key}"},
            timeout=10,
            trust_env=False,
        ) as client:
            try:
                current = await client.get("workspaces/current")
                self.check(current)
                workspace = UUID(current.json()["id"])
                response = await client.request(
                    "POST" if payload is not None else "GET",
                    f"workspaces/{workspace}/{path}",
                    params=params,
                    json=payload,
                )
                self.check(response)
                return response.json()
            except httpx.RequestError as exc:
                raise ToolError("The local Orbit API is unavailable.") from exc


def create_server(api: OrbitAPI, *, allow_proposals: bool = False) -> FastMCP:
    server = FastMCP(
        "Orbit", instructions="Access campaign planning data for the configured workspace."
    )

    @server.tool(annotations=READ)
    async def product_context(
        product_id: UUID | None = None, limit: Limit = 25, offset: Offset = 0
    ) -> dict[str, Any]:
        """List scoped products or show a product and its active claims with source revisions."""
        path = "context/products" + (f"/{product_id}" if product_id else "")
        return cast(
            dict[str, Any], await api.request(path, params={"limit": limit, "offset": offset})
        )

    @server.tool(annotations=READ)
    async def campaign_status(
        campaign_id: UUID | None = None, limit: Limit = 25, offset: Offset = 0
    ) -> dict[str, Any]:
        """List scoped campaigns or return a campaign's current status, objective, and budget."""
        path = "campaigns" + (f"/{campaign_id}" if campaign_id else "")
        params = None if campaign_id else {"limit": limit, "offset": offset}
        return cast(dict[str, Any], await api.request(path, params=params))

    @server.tool(annotations=READ)
    async def campaign_analytics(
        campaign_id: UUID,
        provenance: Provenance = "observed_local",
        experiment_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Read aggregate campaign analytics for observed or simulated activity."""
        params: dict[str, str] = {"provenance": provenance}
        if experiment_id:
            params["experiment_id"] = str(experiment_id)
        result = await api.request(f"campaigns/{campaign_id}/analytics", params=params)
        return {"analytics": result}

    @server.tool(annotations=READ)
    async def evaluation_summaries(
        campaign_id: UUID, limit: Limit = 10, offset: Offset = 0
    ) -> dict[str, Any]:
        """List recent campaign evaluation outcomes and aggregate hard-gate results."""
        rows = await api.request(
            f"campaigns/{campaign_id}/evaluations", params={"limit": limit, "offset": offset}
        )
        return {
            "evaluations": [
                {
                    "id": row["id"],
                    "campaign_version_id": row["campaign_version_id"],
                    "created_at": row["created_at"],
                    "passed": row["passed"],
                    "gates": row["gates"],
                }
                for row in rows
            ]
        }

    if allow_proposals:

        @server.tool(
            annotations=ToolAnnotations(
                readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
            )
        )
        async def propose_optimization(campaign_id: UUID, experiment_id: UUID) -> dict[str, Any]:
            """Assess measured evidence and create a proposal for human review."""
            proposal = await api.request(
                f"campaigns/{campaign_id}/optimize", payload={"experiment_id": str(experiment_id)}
            )
            return {
                "id": proposal["id"],
                "status": proposal["status"],
                "experiment_id": proposal["experiment_id"],
                "change": proposal["change"],
            }

    return server


def main() -> None:
    api = OrbitAPI(
        os.getenv("ORBIT_MCP_API_URL", "http://127.0.0.1:8000"),
        os.getenv("ORBIT_MCP_ACCESS_KEY", ""),
    )
    create_server(api, allow_proposals=os.getenv("ORBIT_MCP_ALLOW_PROPOSALS") == "1").run()


if __name__ == "__main__":
    main()
