"""Finds ONVIF cameras and recorders on the local network with WS-Discovery."""

import re
import socket
import time
import uuid
from html import unescape
from urllib.parse import unquote, urlsplit

GROUP = ("239.255.255.250", 3702)
PROBE = """<?xml version="1.0" encoding="UTF-8"?>
<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing"
 xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" xmlns:dn="http://www.onvif.org/ver10/network/wsdl">
<e:Header><w:MessageID>uuid:{id}</w:MessageID><w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>
<w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header>
<e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body></e:Envelope>"""


def parse(xml: str, sender: str) -> dict | None:
    m = re.search(r"<[\w:]*XAddrs[^>]*>([^<]+)<", xml)
    if not m:
        return None
    hosts = [h for a in unescape(m[1]).split() if (h := urlsplit(a).hostname)]
    scopes = re.search(r"<[\w:]*Scopes[^>]*>([^<]*)<", xml)
    found = dict(re.findall(r"onvif://www\.onvif\.org/(name|hardware)/(\S+)", unescape(scopes[1]) if scopes else ""))
    return {
        "host": sender if sender in hosts or not hosts else hosts[0],
        "name": unquote(found.get("name", ""))[:80],
        "model": unquote(found.get("hardware", ""))[:80],
    }


def local_addresses() -> list[str]:
    ips = set()
    try:
        ips |= {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        pass
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # sends nothing; only asks which address would be used
            ips.add(s.getsockname()[0])
        except OSError:
            pass
    return [i for i in ips if not i.startswith("127.")] or [""]


def discover(seconds: float = 5.0) -> list[dict]:
    socks = []
    for ip in local_addresses():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.bind((ip, 0))
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
            s.setblocking(False)
            s.sendto(PROBE.format(id=uuid.uuid4()).encode(), GROUP)
            socks.append(s)
        except OSError:
            s.close()
    found, end = {}, time.monotonic() + seconds
    while time.monotonic() < end and socks:
        for s in socks:
            try:
                data, (sender, _) = s.recvfrom(65535)
            except OSError:
                continue
            device = parse(data.decode("utf-8", "replace"), sender)
            if device:
                found[device["host"]] = device
        time.sleep(0.05)
    for s in socks:
        s.close()
    return sorted(found.values(), key=lambda d: d["host"])
