"""Call the MCP server over streamable HTTP with a JWT from the API.

uv run python scripts/mcp_http_demo.py            # against `docker compose up`
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--mcp", default="http://localhost:8001/mcp")
    parser.add_argument("--email", default="demo@quokka.example")
    parser.add_argument("--password", default=os.environ.get("DEMO_USER_PASSWORD", "demo-password"))
    parser.add_argument("--query", default="How do I verify a webhook signature?")
    args = parser.parse_args()

    async with httpx2.AsyncClient() as http:
        token = (
            await http.post(f"{args.api}/auth/token", data={"username": args.email, "password": args.password})
        ).json()["access_token"]

    headers = {"Authorization": f"Bearer {token}"}
    async with httpx2.AsyncClient(headers=headers, timeout=30) as http:
        async with Client(streamable_http_client(args.mcp, http_client=http)) as mcp:
            tools = (await mcp.list_tools()).tools
            print("tools:", [t.name for t in tools])
            result = await mcp.call_tool("search_knowledge_base", {"query": args.query, "top_k": 3})
            for hit in result.structured_content["results"]:
                print(f"- {hit['chunk_id']}  score={hit['score']}")
            credit = await mcp.call_tool("calculate_sla_credit", {"plan": "enterprise", "downtime_minutes": 30})
            print("sla:", json.dumps(credit.structured_content["explanation"]))


if __name__ == "__main__":
    asyncio.run(main())
