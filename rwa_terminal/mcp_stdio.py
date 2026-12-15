"""Local MCP server over stdio, for AI agents that launch tools as a subprocess.

Same seven tools as the remote ``/mcp`` endpoint, no web server needed:

    uvx --from git+https://github.com/butterfly8039-png/solana-rwa-terminal rwa-terminal-mcp

Messages are newline-delimited JSON-RPC 2.0 on stdin/stdout (the MCP stdio
transport). Logs go to stderr so they never corrupt the protocol stream.
API keys are read from the environment (COINGECKO_API_KEY, SOLANA_RPC_URL,
JUPITER_API_KEY) or a ``.env`` file in the working directory; all are optional.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys

from . import mcp_server
from .http_utils import close_client


def _write(obj) -> None:
    sys.stdout.write(json.dumps(obj, separators=(",", ":"), default=str) + "\n")
    sys.stdout.flush()


async def _handle_line(line: str) -> None:
    try:
        msg = json.loads(line)
    except ValueError:
        _write({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
        return
    if isinstance(msg, list):  # JSON-RPC batch (older protocol revisions)
        replies = [r for r in await asyncio.gather(*(mcp_server.handle_message(m) for m in msg)) if r is not None]
        if replies:
            _write(replies)
        return
    reply = await mcp_server.handle_message(msg)
    if reply is not None:
        _write(reply)


async def serve() -> None:
    loop = asyncio.get_running_loop()
    pending: set[asyncio.Task] = set()
    try:
        while True:
            line = await loop.run_in_executor(None, sys.stdin.readline)
            if not line:  # client closed stdin: shut down
                break
            if not line.strip():
                continue
            # Handle requests concurrently so a slow backtest doesn't block a ping.
            task = asyncio.create_task(_handle_line(line))
            pending.add(task)
            task.add_done_callback(pending.discard)
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
    finally:
        await close_client()


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s", force=True)
    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
