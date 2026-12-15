"""``rwa-terminal``: run the web terminal locally (UI, REST API and remote /mcp)."""

from __future__ import annotations

import argparse


def main() -> None:
    import uvicorn

    ap = argparse.ArgumentParser(description="Run the xStocks & RWA Spread Terminal")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()
    uvicorn.run("rwa_terminal.app:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
