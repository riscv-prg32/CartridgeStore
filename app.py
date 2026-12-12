#!/usr/bin/env python3
"""Run the PRG32 Cartridge Store development server."""

import os

from cartridge_store import create_app


app = create_app()


if __name__ == "__main__":
    # The debugger runs code typed in the browser: only on this machine, and only when asked.
    debug = os.environ.get("PRG32_STORE_DEBUG") == "1"
    app.run(host="127.0.0.1" if debug else "0.0.0.0", port=5080, debug=debug, use_reloader=False)
