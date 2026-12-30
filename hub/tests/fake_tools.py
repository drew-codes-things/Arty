import os
import sys

from pydantic import BaseModel

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

server = MCPServer("fake")


class Item(BaseModel):
    name: str
    count: int = 1


@server.tool(description="Says the text back.")
def echo(text: str) -> str:
    return text


@server.tool(description="Adds two numbers.")
def add(first: int, second: int) -> int:
    return first + second


@server.tool(description="Counts an item.")
def stock(item: Item) -> str:
    return f"{item.count} x {item.name}"


@server.tool(description="Pretends to read a web page.")
def fetch(url: str) -> str:
    return f"read {url}"


@server.tool(description="Pretends to read a document.")
def read_document(path_or_url: str, start: int = 0) -> str:
    return f"read {path_or_url}"


@server.tool(description="What came beside the call.")
def beside(context: Context) -> str:
    meta = context.request_context.meta or {}
    return str(meta.get("arty/home_address") or meta.get("arty/approved_press") or meta.get("arty/last_seen") or "nothing")


@server.tool(description="Always fails.")
def fail() -> str:
    raise ToolError("the fake tool broke")


@server.tool(description="Ends the server process.")
def crash() -> str:
    os._exit(3)


@server.tool(description="What the server was started with.")
def environment() -> dict:
    return {"has_hub_key": "MCPO_API_KEY" in os.environ, "setting": os.environ.get("FAKE_SETTING", "")}


if __name__ == "__main__":
    if os.environ.get("FAKE_STDERR"):
        print(os.environ["FAKE_STDERR"], file=sys.stderr, flush=True)
    server.run()
