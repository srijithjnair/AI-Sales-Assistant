
import os
from typing import Any

from mcp import Client
from mcp.types import TextContent


CRM_MCP_URL = os.getenv(
    "CRM_MCP_URL",
    "http://127.0.0.1:8001/mcp",
)


async def call_crm_tool(
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any] | list[Any]:
    """Discover and invoke a CRM tool through the MCP server."""

    async with Client(CRM_MCP_URL) as client:

        # 1. Discover the tools exposed by the CRM MCP server.
        discovered = await client.list_tools()

        available_tools = {
            tool.name
            for tool in discovered.tools
        }

        # 2. Verify that the requested tool exists.
        if tool_name not in available_tools:
            raise RuntimeError(
                f"CRM MCP tool '{tool_name}' is unavailable. "
                f"Available tools: {sorted(available_tools)}"
            )

        # 3. Invoke the requested tool.
        result = await client.call_tool(
            tool_name,
            arguments,
        )

    # 4. Handle tool execution errors.
    if result.is_error:
        messages = [
            block.text
            for block in result.content
            if isinstance(block, TextContent)
        ]

        details = "; ".join(messages) or repr(result.content)

        raise RuntimeError(
            f"CRM tool '{tool_name}' failed: {details}"
        )

    # 5. Retrieve the structured response.
    response = result.structured_content

    if response is None:
        raise RuntimeError(
            f"CRM tool '{tool_name}' returned no structured output."
        )

    if not isinstance(response, (dict, list)):
        raise RuntimeError(
            f"Unexpected CRM result type: "
            f"{type(response).__name__}"
        )

    return response
