import asyncio
import time

from mcp.server.mcpserver import MCPServer

server = MCPServer("busy")


@server.tool(description="Keeps the server's event loop busy for a while, as a blocking tool does.")
async def hold_the_loop(seconds: float) -> str:
    time.sleep(seconds)
    return f"held {seconds:g}"


@server.tool(description="Returns at once, then keeps the server's event loop busy with no call running.")
async def freeze_later(seconds: float) -> str:
    asyncio.get_running_loop().call_later(0.2, time.sleep, seconds)
    return "frozen soon"


if __name__ == "__main__":
    server.run()
