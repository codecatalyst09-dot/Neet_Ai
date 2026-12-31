"""How many requests one server process works on at the same time. The rest wait in line without holding anything.

A request needs a worker thread several times (to check the account, to run, to write the reply) and a database connection in between.
If everything that arrives is let in, a crowd can leave every connection with requests that wait for a thread, and every thread with
requests that wait for a connection. Fewer places than threads means there is always a thread left to finish with."""

import asyncio
from weakref import WeakKeyDictionary

THREADS = 40  # what the web framework gives one process
PLACES = 24
AI_PLACES = 12  # their own line: an explanation can take a minute and must not keep tests waiting


class Places:
    def __init__(self, app):
        self.app = app
        self._lines: WeakKeyDictionary = WeakKeyDictionary()  # one set for each event loop; a server has one, the tests several

    def _line(self, path: str) -> asyncio.Semaphore:
        lines = self._lines.setdefault(asyncio.get_running_loop(), (asyncio.Semaphore(PLACES), asyncio.Semaphore(AI_PLACES)))
        return lines[path.startswith("/api/ai/")]

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] == "/api/health":  # health must answer when the site is at its busiest
            return await self.app(scope, receive, send)
        line = self._line(scope["path"])
        await line.acquire()
        inside = True

        def leave() -> None:
            nonlocal inside
            if inside:
                inside = False
                line.release()

        async def on_send(message) -> None:
            if message["type"] == "http.response.start":
                leave()  # the work is done; a slow phone may take its time to download the reply
            await send(message)

        try:
            await self.app(scope, receive, on_send)
        finally:
            leave()
