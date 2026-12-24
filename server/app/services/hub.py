"""Live connections: agents on one side, open browsers on the other.

State lives in this process, so the API runs as ONE worker (see docs/ARCHITECTURE.md for scaling out).
Binary frames are: 32 ASCII bytes of camera id, then a JPEG.
"""

import asyncio
import json
import logging
import uuid
from collections import defaultdict

from fastapi import WebSocket

log = logging.getLogger("pehrio.hub")
FRAME_HEADER = 32


class Browser:
    def __init__(self, ws: WebSocket, org_id: str):
        self.ws = ws
        self.org_id = org_id
        self.watching: set[str] = set()
        self.events: asyncio.Queue[str] = asyncio.Queue(maxsize=500)
        self.frames: dict[str, bytes] = {}  # newest frame per camera: slow links skip frames, never lag
        self.wake = asyncio.Event()

    def push_event(self, text: str):
        try:
            self.events.put_nowait(text)
        except asyncio.QueueFull:
            log.warning("browser too slow, event dropped")
        self.wake.set()

    def push_frame(self, camera_id: str, data: bytes):
        self.frames[camera_id] = data
        self.wake.set()

    async def pump(self):
        while True:
            await self.wake.wait()
            self.wake.clear()
            while not self.events.empty():
                await self.ws.send_text(self.events.get_nowait())
            frames, self.frames = self.frames, {}
            for data in frames.values():
                await self.ws.send_bytes(data)


class AgentLink:
    def __init__(self, ws: WebSocket, agent_id: str, org_id: str):
        self.ws = ws
        self.agent_id = agent_id
        self.org_id = org_id
        self.cameras: set[str] = set()
        self.replies: dict[str, asyncio.Future] = {}
        self._lock = asyncio.Lock()

    async def send(self, msg: dict):
        async with self._lock:
            await self.ws.send_text(json.dumps(msg))


class AgentUnavailable(Exception):
    pass


class Hub:
    def __init__(self):
        self.loop: asyncio.AbstractEventLoop | None = None
        self.agents: dict[str, AgentLink] = {}
        self.browsers: dict[str, set[Browser]] = defaultdict(set)

    # --- called from any thread -------------------------------------------------
    def publish(self, org_id: str, type_: str, **data):
        text = json.dumps({"type": type_, **data}, default=str)
        self._soon(lambda: [b.push_event(text) for b in list(self.browsers.get(org_id, ()))])

    def tell_agent(self, agent_id: str, type_: str, **data):
        def go():
            link = self.agents.get(agent_id)
            if link:
                asyncio.ensure_future(self._safe_send(link, {"type": type_, **data}))

        self._soon(go)

    def drop_agent(self, agent_id: str):
        def go():
            link = self.agents.pop(agent_id, None)
            if link:
                asyncio.ensure_future(self._safe_close(link))

        self._soon(go)

    def agent_online(self, agent_id: str) -> bool:
        return agent_id in self.agents

    def _soon(self, fn):
        if self.loop and self.loop.is_running():
            self.loop.call_soon_threadsafe(fn)

    # --- event loop only --------------------------------------------------------
    async def _safe_send(self, link: AgentLink, msg: dict):
        try:
            await link.send(msg)
        except Exception as e:  # the receive loop notices the closed socket and cleans up
            log.info("send to agent %s failed: %s", link.agent_id, e)

    async def _safe_close(self, link: AgentLink):
        try:
            await link.ws.close(code=4401)
        except Exception as e:
            log.info("closing agent %s: %s", link.agent_id, e)

    async def request(self, agent_id: str, type_: str, timeout: float, **data) -> dict:
        """Sends a message to an agent and waits for its reply."""
        link = self.agents.get(agent_id)
        if not link:
            raise AgentUnavailable("The connector is offline. Start it on the site computer and try again.")
        rid = uuid.uuid4().hex
        fut = asyncio.get_running_loop().create_future()
        link.replies[rid] = fut
        try:
            await link.send({"type": type_, "request_id": rid, **data})
            return await asyncio.wait_for(fut, timeout)
        except TimeoutError:
            raise AgentUnavailable("The connector did not answer in time. Try again.") from None
        except AgentUnavailable:
            raise
        except Exception as e:
            raise AgentUnavailable("The connector disconnected. Try again.") from e
        finally:
            link.replies.pop(rid, None)

    async def refresh_watch(self, agent_id: str):
        """Tells an agent which cameras people are looking at now. It streams only those."""
        link = self.agents.get(agent_id)
        if not link:
            return
        wanted = set()
        for b in self.browsers.get(link.org_id, ()):
            wanted |= b.watching & link.cameras
        await self._safe_send(link, {"type": "watch", "cameras": sorted(wanted)})

    async def refresh_org(self, org_id: str):
        for link in list(self.agents.values()):
            if link.org_id == org_id:
                await self.refresh_watch(link.agent_id)

    def relay_frame(self, link: AgentLink, data: bytes):
        if len(data) <= FRAME_HEADER or len(data) > 3_000_000:
            return
        camera_id = data[:FRAME_HEADER].decode("ascii", "replace")
        if camera_id not in link.cameras:
            return
        for b in self.browsers.get(link.org_id, ()):
            if camera_id in b.watching:
                b.push_frame(camera_id, data)


hub = Hub()
