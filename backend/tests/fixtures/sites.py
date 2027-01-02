"""The websites the browser tests fill in and a Chrome to fill them in with."""

import asyncio
import contextlib
import functools
import shutil
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SITES = Path(__file__).parent / "sites"
STUB = Path(__file__).parent / "chrome_stub.mjs"
EXTENSION = Path(__file__).resolve().parents[3] / "chrome-extension" / "background.js"
# A screenshot is one line of the stub's stdout.
LINE_LIMIT = 64 * 1024 * 1024


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


@contextlib.contextmanager
def served():
    """``(port, other_port)``, both serving ``sites/`` on 127.0.0.1."""
    servers = [ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(SITES))) for _ in range(2)]
    for s in servers:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        yield tuple(s.server_address[1] for s in servers)
    finally:
        for s in servers:
            s.shutdown()
            s.server_close()


def node() -> str:
    return shutil.which("node") or next((p for p in ("/opt/homebrew/bin/node", "/usr/local/bin/node") if Path(p).exists()), "")


class StubChrome:
    """``async with StubChrome(shell): …`` — the hands' extension link, up."""

    def __init__(self, shell: Path, *flags: str, script: Path = EXTENSION):
        self.argv = [node(), str(STUB), str(shell), str(script), *flags]
        self.proc = None
        self.task = None

    async def receive_text(self) -> str:
        line = await self.proc.stdout.readline()
        if not line:
            raise ConnectionError("the stub is gone")
        return line.decode()

    async def send_text(self, text: str) -> None:
        self.proc.stdin.write(text.encode() + b"\n")
        await self.proc.stdin.drain()

    async def close(self, code: int = 1000) -> None:
        if self.proc.returncode is None:
            self.proc.stdin.close()
            await asyncio.wait_for(self.proc.wait(), 10)

    async def __aenter__(self) -> "StubChrome":
        from services import browser_ext_service as bx
        from services import browser_hands as bh

        self.proc = await asyncio.create_subprocess_exec(*self.argv, stdin=asyncio.subprocess.PIPE,
                                                         stdout=asyncio.subprocess.PIPE, limit=LINE_LIMIT)
        bx.add_listener(bh.on_event)
        self.task = asyncio.create_task(bx.serve(self))
        for _ in range(200):
            if bx.connected() and bx.link().tabs:
                return self
            await asyncio.sleep(0.05)
        await self.__aexit__()
        raise RuntimeError("the stubbed extension never said hello")

    async def __aexit__(self, *_exc) -> None:
        await self.close()
        await asyncio.wait_for(self.task, 10)
