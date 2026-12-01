"""MCP server exposing the agent's tools to any MCP client (Claude Code, Claude Desktop, IDEs).

The tools delegate to the same ``Toolbox`` the API's agent uses, so arguments are
validated by the same Pydantic models and results have the same shape.

Run:
    uv run python -m app.mcp_server                     # stdio (local clients)
    uv run python -m app.mcp_server --transport http    # streamable HTTP on :8001/mcp, JWT bearer auth
"""

from __future__ import annotations

import argparse
import json
from typing import Annotated, Any, Literal

from fastapi import HTTPException
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from app.agent.service import build_toolbox
from app.agent.tools import DESCRIPTIONS
from app.auth import decode_token
from app.config import get_settings
from app.db import get_sessionmaker
from app.schemas import RetrievalMode
from app.tracing import configure_tracing, tracer

INSTRUCTIONS = (
    "Tools over the Quokka Cloud customer handbook (fictional company). Search first, then read a section "
    "with get_document if you need the full text. Use calculate_sla_credit for SLA credit arithmetic."
)


class JwtTokenVerifier:
    """Accept the same JWTs the HTTP API issues (POST /auth/token)."""

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            principal = decode_token(token)
        except HTTPException:
            return None
        return AccessToken(
            token=token,
            client_id=principal.email,
            subject=principal.email,
            scopes=["kb:read"],
            claims={"role": principal.role},
        )


async def _run(name: str, args: dict[str, Any], mode: RetrievalMode = "hybrid") -> dict[str, Any]:
    with tracer.start_as_current_span(f"mcp.call_tool {name}"):
        async with get_sessionmaker()() as session:
            outcome = await build_toolbox(session, mode=mode).execute(name, args)
    if outcome.is_error:
        raise ToolError(outcome.summary)
    return json.loads(outcome.content)


def build_server(http: bool = False, public_url: str = "http://localhost:8001") -> MCPServer:
    settings = get_settings()
    kwargs: dict[str, Any] = {}
    if http:
        kwargs = {
            "token_verifier": JwtTokenVerifier(),
            "auth": AuthSettings.model_validate(
                {
                    "issuer_url": settings.mcp_issuer_url,
                    "resource_server_url": f"{public_url}/mcp",
                    "required_scopes": ["kb:read"],
                }
            ),
        }
    server = MCPServer(name="quokka-kb", version="0.1.0", instructions=INSTRUCTIONS, **kwargs)

    @server.tool(description=DESCRIPTIONS["search_knowledge_base"])
    async def search_knowledge_base(
        query: Annotated[str, Field(min_length=2, max_length=500, description="search query")],
        top_k: Annotated[int, Field(ge=1, le=10, description="number of chunks to return")] = 5,
        mode: Annotated[Literal["hybrid", "vector", "keyword"], Field(description="retrieval mode")] = "hybrid",
    ) -> dict[str, Any]:
        return await _run("search_knowledge_base", {"query": query, "top_k": top_k}, mode=mode)

    @server.tool(description=DESCRIPTIONS["get_document"])
    async def get_document(
        doc_id: Annotated[str, Field(description="doc_id from a search hit")],
        section: Annotated[str | None, Field(description="section anchor; omit for the outline")] = None,
    ) -> dict[str, Any]:
        return await _run("get_document", {"doc_id": doc_id, "section": section})

    @server.tool(description=DESCRIPTIONS["calculate_sla_credit"])
    async def calculate_sla_credit(
        plan: Annotated[Literal["starter", "team", "business", "enterprise"], Field(description="plan")],
        downtime_minutes: Annotated[float, Field(ge=0, description="qualifying downtime minutes")],
        days_in_month: Annotated[int, Field(ge=28, le=31, description="days in the month")] = 30,
        monthly_fee_usd: Annotated[float | None, Field(ge=0, description="monthly fee in USD")] = None,
    ) -> dict[str, Any]:
        return await _run(
            "calculate_sla_credit",
            {
                "plan": plan,
                "downtime_minutes": downtime_minutes,
                "days_in_month": days_in_month,
                "monthly_fee_usd": monthly_fee_usd,
            },
        )

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Quokka knowledge-base MCP server")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--public-url", default=None, help="externally reachable base URL (for auth metadata)")
    args = parser.parse_args()
    configure_tracing(get_settings())
    if args.transport == "stdio":
        build_server().run("stdio")
        return
    public_url = args.public_url or f"http://localhost:{args.port}"
    build_server(http=True, public_url=public_url).run(
        "streamable-http", host=args.host, port=args.port, stateless_http=True
    )


if __name__ == "__main__":
    main()
