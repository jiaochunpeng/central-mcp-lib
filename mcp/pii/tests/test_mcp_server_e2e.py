"""End-to-end test that spawns the MCP server and calls each tool over stdio.

Run with: pytest tests/test_mcp_server_e2e.py -v -m integration
"""
import asyncio
import os
import sys

import pytest

pytestmark = pytest.mark.integration


@pytest.fixture
def server_cmd():
    return [sys.executable, "server.py"]


@pytest.mark.asyncio
async def test_scan_pii_tool(server_cmd):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=server_cmd[0], args=server_cmd[1:], env=dict(os.environ))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool("scan_pii", arguments={"text": "Email john@example.com"})
            assert result.content
            # Content may be json text; assert it mentions EMAIL_ADDRESS
            assert "EMAIL_ADDRESS" in str(result.content)


@pytest.mark.asyncio
async def test_contains_pii_tool(server_cmd):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=server_cmd[0], args=server_cmd[1:], env=dict(os.environ))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            r1 = await session.call_tool("contains_pii", arguments={"text": "john@example.com"})
            r2 = await session.call_tool("contains_pii", arguments={"text": "hello world"})
            assert "true" in str(r1.content).lower()
            assert "false" in str(r2.content).lower()
