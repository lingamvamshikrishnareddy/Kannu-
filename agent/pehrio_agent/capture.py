"""Reads one camera stream, always keeping only the newest picture, and explains failures in plain words."""

import base64
import hashlib
import logging
import os
import re
import socket
import ssl
import threading
import time
from urllib.parse import unquote, urlsplit

os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
import cv2  # noqa: E402

log = logging.getLogger("pehrio.capture")


def hide_login(url: str) -> str:
    return re.sub(r"//[^@/]*@", "//", url)


def diagnose(url: str, timeout: float = 6.0) -> str:
    """Speaks just enough RTSP to tell a wrong password from a wrong address or channel. "" when it looks fine."""
    u = urlsplit(url)
    if u.scheme not in ("rtsp", "rtsps"):
        return ""
    host, port = u.hostname, u.port or (322 if u.scheme == "rtsps" else 554)
    clean = f"{u.scheme}://{u.netloc.split('@')[-1]}{u.path or '/'}{'?' + u.query if u.query else ''}"
    user, password = unquote(u.username or ""), unquote(u.password or "")
    try:
        s = socket.create_connection((host, port), timeout)
    except socket.gaierror:
        return f"The address {host} was not found"
    except ConnectionRefusedError:
        return f"{host} is there, but nothing answers on port {port}. Check the RTSP port."
    except OSError:
        return f"{host} did not answer. Check the address and that this computer is on the same network."
    try:
        if u.scheme == "rtsps":
            ctx = ssl.create_default_context()
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE  # recorders have self-signed certificates
            s = ctx.wrap_socket(s)

        def ask(seq: int, auth: str = "") -> tuple[int, str]:
            s.sendall(
                f"DESCRIBE {clean} RTSP/1.0\r\nCSeq: {seq}\r\nAccept: application/sdp\r\n{auth}\r\n".encode(
                    "latin1", "replace"
                )
            )
            data = b""
            while b"\r\n\r\n" not in data and len(data) < 20000:
                chunk = s.recv(4096)
                if not chunk:
                    break
                data += chunk
            head = data.split(b"\r\n\r\n")[0].decode("latin1")
            m = re.match(r"RTSP/\d\.\d (\d{3})", head)
            return int(m[1]) if m else 0, head

        code, head = ask(1)
        if code == 401 and user:
            digest = re.search(r"WWW-Authenticate:\s*Digest (.*)", head, re.I)
            if digest:
                f = dict(re.findall(r'(\w+)="?([^",]*)"?', digest[1]))

                def md5(x):
                    return hashlib.md5(x.encode()).hexdigest()

                ha1, ha2 = md5(f"{user}:{f.get('realm', '')}:{password}"), md5(f"DESCRIBE:{clean}")
                answer = md5(f"{ha1}:{f.get('nonce', '')}:{ha2}")
                auth = (
                    f'Authorization: Digest username="{user}", realm="{f.get("realm", "")}", '
                    f'nonce="{f.get("nonce", "")}", uri="{clean}", response="{answer}"\r\n'
                )
            else:
                auth = f"Authorization: Basic {base64.b64encode(f'{user}:{password}'.encode()).decode()}\r\n"
            code, head = ask(2, auth)
        return {
            200: "",
            401: "The user name or password is wrong" if user else "This stream needs a user name and password",
            403: "This user may not view live video. Allow it in the recorder's user settings.",
            404: "The recorder has no such channel. Check the channel number and brand.",
            453: "The recorder is out of bandwidth. Close other viewers.",
        }.get(code, f"The recorder answered with error {code}" if code else "What answered is not a video stream")
    except OSError:
        return "The connection broke off while asking for video"
    finally:
        s.close()


def open_stream(url: str) -> cv2.VideoCapture:
    return cv2.VideoCapture(
        url, cv2.CAP_FFMPEG, [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 10000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, 10000]
    )


def grab_one(url: str):
    """Opens a stream and returns (frame, error). Used by the "Test connection" button."""
    why = diagnose(url)
    if why:
        return None, why
    cap = open_stream(url)
    try:
        frame = None
        for _ in range(10):  # the first pictures of a stream can be grey until a full one arrives
            ok, f = cap.read()
            if ok:
                frame = f
                if f.std() > 5:
                    break
        return (frame, "") if frame is not None else (None, "The recorder answered but sent no picture")
    finally:
        cap.release()


class Capture:
    def __init__(self, url: str, name: str):
        self.url, self.name = url, name
        self.frame = None
        self.count = 0
        self.stamp = 0.0  # monotonic time of the newest picture
        self.error = ""
        self.started = time.monotonic()
        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name=f"capture-{name}", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def next(self, after: int, timeout: float):
        """Waits for a picture newer than number `after`. Returns (number, time, frame) or None."""
        with self._cond:
            self._cond.wait_for(lambda: self.count > after or self._stop.is_set(), timeout)
            return (self.count, self.stamp, self.frame) if self.count > after else None

    def _run(self):
        wait = 2.0
        while not self._stop.is_set():
            got = 0
            try:
                cap = open_stream(self.url)
                try:
                    while not self._stop.is_set():
                        ok, frame = cap.read()
                        if not ok or frame is None:
                            break
                        got += 1
                        with self._cond:
                            self.frame, self.stamp, self.error = frame, time.monotonic(), ""
                            self.count += 1
                            self._cond.notify_all()
                finally:
                    cap.release()
            except cv2.error as e:
                log.warning("%s: %s", self.name, e)
            if self._stop.is_set():
                break
            wait = 2.0 if got > 50 else min(wait * 1.6, 30.0)
            self.error = diagnose(self.url) or "The video stopped. Trying again."
            log.warning("%s (%s): %s Next try in %.0f s", self.name, hide_login(self.url), self.error, wait)
            self._stop.wait(wait)
