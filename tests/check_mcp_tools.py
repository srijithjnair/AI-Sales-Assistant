
import asyncio

from mcp import Client


CRM_MCP_URL = "http://127.0.0.1:8001/mcp"


async def main():
    async with Client(CRM_MCP_URL) as client:

        # Ask the MCP server to list its registered tools.
        result = await client.list_tools()

        print("\nCONNECTED TO:", client.server_info.name)
        print("\nEXPOSED CRM TOOLS:")

        for index, tool in enumerate(result.tools, start=1):
            print(f"\n{index}. {tool.name}")
            print(f"   Title: {tool.title}")
            print(f"   Description: {tool.description}")
            print(f"   Input schema: {tool.input_schema}")

        print(f"\nTotal tools exposed: {len(result.tools)}")


if __name__ == "__main__":
    asyncio.run(main())
