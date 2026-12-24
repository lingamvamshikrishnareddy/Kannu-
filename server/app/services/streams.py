"""RTSP addresses for the recorder brands on the list."""

from urllib.parse import quote, urlsplit, urlunsplit

from ..core.security import decrypt
from ..models import Camera, Recorder


def recorder_url(brand: str, host: str, port: int, username: str, password: str, channel: int, sub: bool) -> str:
    auth = f"{quote(username, safe='')}:{quote(password, safe='')}@" if username else ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    path = {
        "hikvision": f"/Streaming/Channels/{channel}0{2 if sub else 1}",
        "dahua": f"/cam/realmonitor?channel={channel}&subtype={1 if sub else 0}",
        "uniview": f"/unicast/c{channel}/s{1 if sub else 0}/live",
    }[brand]
    return f"rtsp://{auth}{host}:{port}{path}"


def with_login(url: str, username: str, password: str) -> str:
    p = urlsplit(url)
    if not username or "@" in p.netloc:
        return url
    return urlunsplit(p._replace(netloc=f"{quote(username, safe='')}:{quote(password, safe='')}@{p.netloc}"))


def camera_url(rec: Recorder, cam: Camera) -> str:
    password = decrypt(rec.password_enc) if rec.password_enc else ""
    if rec.brand == "custom":
        return with_login(decrypt(cam.stream_url_enc), rec.username, password)
    # Faces need detail, so attendance cameras use the main stream. The sub stream saves work for the rest.
    return recorder_url(rec.brand, rec.host, rec.port, rec.username, password, cam.channel, sub=cam.attendance == "off")
