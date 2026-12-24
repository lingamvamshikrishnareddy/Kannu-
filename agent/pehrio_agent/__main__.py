import argparse
import ipaddress
import logging
import logging.handlers
import platform
import signal
import sys
from urllib.parse import urlsplit

import httpx

from . import __version__
from .state import state_dir, write_private


def clean_server(url: str) -> str:
    url = url.strip().rstrip("/")
    if "://" not in url:
        url = "https://" + url
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        sys.exit("The server address should look like https://pehrio.example.com")
    if u.scheme == "http":
        # Camera passwords travel over this link, so plain http stays inside the building.
        try:
            local = ipaddress.ip_address(u.hostname).is_private
        except ValueError:
            local = "." not in u.hostname or u.hostname.endswith((".local", ".lan", ".internal"))
        if not local:
            sys.exit("Use https:// for a server on the internet")
    return url


def pair(args) -> int:
    server = clean_server(args.server or input("Pehrio address: "))
    key = args.key or input("Pairing key: ")
    body = {"key": key.strip(), "version": __version__, "platform": f"{platform.system()} {platform.release()}"[:120]}
    try:
        r = httpx.post(f"{server}/api/agent/pair", json=body, timeout=20)
    except httpx.HTTPError as e:
        sys.exit(f"Can't reach {server}: {e}")
    try:
        data = r.json()
    except ValueError:
        sys.exit(f"{server} is not a Pehrio server (answer {r.status_code})")
    if r.status_code != 200:
        sys.exit(data.get("detail", f"Pairing failed ({r.status_code})"))
    write_private(
        state_dir() / "credentials.json", {"server": server, "token": data["token"], "agent_id": data["agent_id"]}
    )
    print(f'Paired as "{data["name"]}". Start it with: pehrio-connector run')
    return 0


def models(_args) -> int:
    from .models import model_path

    for name in ("yolox_tiny", "scene", "yunet", "sface"):
        print(name, model_path(name))
    return 0


def run(_args) -> int:
    from .service import NotPaired, Service

    try:
        service = Service()
    except NotPaired as e:
        sys.exit(str(e))
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, lambda *_: service.stop())
    return service.run()


def main():
    p = argparse.ArgumentParser(prog="pehrio-connector", description="Watches the cameras on this site for Pehrio.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("pair", help="Connect this computer to your Pehrio account")
    s.add_argument("--server")
    s.add_argument("--key")
    s.set_defaults(fn=pair)
    sub.add_parser("run", help="Start watching").set_defaults(fn=run)
    sub.add_parser("models", help="Download the AI models now").set_defaults(fn=models)
    a = p.parse_args()
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO, format=fmt)
    if a.cmd == "run":
        file = logging.handlers.RotatingFileHandler(state_dir() / "connector.log", maxBytes=2_000_000, backupCount=3)
        file.setFormatter(logging.Formatter(fmt))
        logging.getLogger().addHandler(file)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
