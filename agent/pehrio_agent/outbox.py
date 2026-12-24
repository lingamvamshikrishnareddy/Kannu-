"""A mailbox on disk: alerts, attendance and counts survive a cut internet line or a restart."""

import json
import logging
import sqlite3
import threading
from pathlib import Path

import httpx

log = logging.getLogger("pehrio.outbox")
LIMIT = 5000


class Outbox:
    def __init__(self, path: Path, http: httpx.Client):
        self.http = http
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS outbox "
            "(id INTEGER PRIMARY KEY, path TEXT, body TEXT, picture BLOB, tries INT DEFAULT 0)"
        )
        self.db.commit()
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self._run, name="outbox", daemon=True)
        self.thread.start()

    def put(self, path: str, body: dict, picture: bytes | None = None):
        with self.lock:
            self.db.execute(
                "INSERT INTO outbox (path, body, picture) VALUES (?, ?, ?)", (path, json.dumps(body), picture)
            )
            # A very long outage: let go of the oldest first.
            self.db.execute("DELETE FROM outbox WHERE id <= (SELECT MAX(id) FROM outbox) - ?", (LIMIT,))
            self.db.commit()
        self.wake.set()

    def waiting(self) -> int:
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]

    def stop(self):
        """Lets an upload that is under way finish, so that a restart does not send it twice."""
        self.stopping.set()
        self.wake.set()
        self.thread.join(10)

    def _send(self, path: str, body: str, picture: bytes | None) -> bool:
        """True when the row is finished with, whether accepted or refused for good."""
        if path == "/agent/alerts":
            files = {"snapshot": ("snapshot.jpg", picture, "image/jpeg")} if picture else None
            r = self.http.post(path, data={"data": body}, files=files)
        else:
            r = self.http.post(path, content=body, headers={"Content-Type": "application/json"})
        if r.is_success:
            return True
        if r.status_code in (400, 404, 409, 413, 422):
            log.error("The server refused %s: %s %s", path, r.status_code, r.text[:200])
            return True
        log.warning("The server answered %s to %s, will try again", r.status_code, path)
        return False

    def _run(self):
        pause = 1.0
        while not self.stopping.is_set():
            with self.lock:
                row = self.db.execute(
                    "SELECT id, path, body, picture, tries FROM outbox ORDER BY id LIMIT 1"
                ).fetchone()
            if not row:
                self.wake.wait(30)
                self.wake.clear()
                continue
            try:
                done = self._send(*row[1:4])
            except httpx.HTTPError as e:
                log.warning("Can't reach the server (%s), %s waiting", type(e).__name__, self.waiting())
                done = False
            with self.lock:
                if done:
                    self.db.execute("DELETE FROM outbox WHERE id = ?", (row[0],))
                else:
                    self.db.execute("UPDATE outbox SET tries = tries + 1 WHERE id = ?", (row[0],))
                self.db.commit()
            pause = 1.0 if done else min(pause * 2, 60.0)
            if not done:
                self.stopping.wait(pause)
