"""What the cameras can watch for. The web app builds its forms from this, the API checks against it,
and the connector implements every kind listed here (agent/pehrio_agent/rules*.py).

"trial" marks kinds whose false alarms were measured on real recordings but whose hit rate was not, because no
suitable recordings were available. The web app says so. docs/ACCURACY.md has the numbers.
"""

import re

GROUPS = {
    "security": "Security",
    "theft": "Theft",
    "health": "Falls and health",
    "work": "Work safety",
    "fire": "Fire",
    "traffic": "Vehicles and traffic",
    "insight": "Counting and service",
    "camera": "Camera health",
    "custom": "Your own model",
}

OBJECTS = {
    "person": "Person",
    "bicycle": "Bicycle",
    "car": "Car",
    "motorcycle": "Motorcycle",
    "bus": "Bus",
    "truck": "Truck",
    "cat": "Cat",
    "dog": "Dog",
    "cow": "Cow",
    "backpack": "Backpack",
    "handbag": "Handbag",
    "suitcase": "Suitcase",
    "bottle": "Bottle",
    "cell phone": "Mobile phone",
    "laptop": "Laptop",
}


def num(key, label, default, lo, hi, unit=""):
    return {"key": key, "label": label, "type": "number", "default": default, "min": lo, "max": hi, "unit": unit}


def choice(key, label, default, options):
    return {"key": key, "label": label, "type": "choice", "default": default, "options": options}


def multi(key, label, default, options):
    return {"key": key, "label": label, "type": "multi", "default": default, "options": options}


def text(key, label, default="", hint=""):
    return {"key": key, "label": label, "type": "text", "default": default, "hint": hint}


def kind(group, label, help_, shape="area", severity="medium", params=(), trial=False):
    return {
        "group": group,
        "label": label,
        "help": help_,
        "shape": shape,  # area | line | lane | none
        "severity": severity,
        "params": list(params),
        "trial": trial,
    }


SENSITIVITY = choice(
    "sensitivity",
    "Sensitivity",
    "normal",
    {"low": "Low, fewer false alarms", "normal": "Normal", "high": "High, misses less"},
)

KINDS = {
    # --- security ---
    "intrusion": kind(
        "security",
        "Person in a restricted area",
        "Alerts when anyone, child or adult, steps into the area you draw: a perimeter, a borewell, a robot cell, "
        "high-voltage equipment. Add hours to use it as an after-closing guard.",
        severity="high",
        params=[num("seconds", "Stays for at least", 1, 0, 600, "seconds")],
    ),
    "loitering": kind(
        "security",
        "Person staying too long",
        "Alerts when the same person stays in the area past the time you set.",
        params=[num("seconds", "Stays for at least", 60, 5, 7200, "seconds")],
    ),
    "weapon": kind(
        "security",
        "Gun, knife or bat",
        "For entrances where people are close to the camera and well lit. Every alert needs a person to look at the "
        "picture first: a phone or tool can look like a weapon.",
        severity="high",
        params=[
            multi(
                "items",
                "Look for",
                ["gun", "knife", "bat"],
                {"gun": "Gun", "knife": "Knife", "bat": "Baseball bat"},
            )
        ],
    ),
    "fight": kind(
        "security",
        "Fight or attack",
        "Looks for two or more people struggling close together. It misses many fights and will sometimes flag "
        "sport or play, so use it to add eyes, not to replace guards.",
        severity="high",
        params=[SENSITIVITY, num("seconds", "Seen for at least", 2, 1, 30, "seconds")],
    ),
    "running": kind(
        "security",
        "Person running",
        "Alerts on fast movement where people normally walk. Speed is judged in body heights per second: "
        "a brisk walk is about 1, a run is 2 or more.",
        params=[
            num("speed", "Faster than", 2, 1, 6, "body heights a second"),
            num("seconds", "For at least", 1, 0.4, 10, "seconds"),
        ],
    ),
    "crowd": kind(
        "security",
        "Too many people",
        "Alerts when the area holds more people than you allow.",
        params=[
            num("max_people", "More than", 10, 1, 200, "people"),
            num("seconds", "For at least", 10, 0, 600, "seconds"),
        ],
    ),
    "surge": kind(
        "security",
        "Sudden crowd",
        "Alerts when many people gather within a short time, for schools, stations and public places.",
        severity="high",
        params=[
            num("people", "At least this many more", 6, 2, 100, "people"),
            num("seconds", "Within", 30, 5, 600, "seconds"),
        ],
    ),
    "unattended": kind(
        "security",
        "Bag left behind",
        "Alerts when a bag or suitcase stays put with nobody near it.",
        severity="high",
        params=[num("seconds", "Left for at least", 60, 5, 3600, "seconds")],
    ),
    # --- theft ---
    "removed": kind(
        "theft",
        "Item taken from its place",
        "Draw closely around fixed goods, packages, a till or equipment. Alerts when that spot changes and stays "
        "changed after people move away.",
        severity="high",
        params=[num("seconds", "Changed for at least", 10, 3, 600, "seconds")],
    ),
    "concealment": kind(
        "theft",
        "Possible hiding of goods",
        "Flags moments that look like someone putting goods into a pocket or bag, for staff to review. Never stop "
        "or accuse anyone because of this alert alone.",
        severity="low",
        trial=True,
    ),
    # --- falls and health ---
    "fall": kind(
        "health",
        "Person fallen or collapsed",
        "Alerts when someone is lying on the floor. Leave beds and sofas out of the area. It does not replace a "
        "patient monitor or call button.",
        severity="high",
        params=[num("seconds", "Down for at least", 4, 1, 120, "seconds")],
    ),
    "still": kind(
        "health",
        "No movement for too long",
        "Alerts when a person is in view but does not move at all: patients, elderly people, lone workers.",
        severity="high",
        params=[num("seconds", "Still for at least", 600, 20, 14400, "seconds")],
    ),
    # --- work safety ---
    "ppe": kind(
        "work",
        "Missing safety gear",
        "Alerts when someone in the area is not wearing the gear you pick. Goggles need a close, face-on camera "
        "and are on trial.",
        params=[
            multi(
                "items",
                "Required",
                ["helmet", "vest"],
                {"helmet": "Hard hat", "vest": "High-visibility vest", "goggles": "Safety goggles (trial)"},
            )
        ],
    ),
    "too_close": kind(
        "work",
        "Person too close to a vehicle",
        "Alerts when someone on foot is next to a truck, car or forklift. For fixed robots and electrical "
        "equipment, use a restricted area. Not a safety stop: machines still need their own guards.",
        severity="high",
        params=[
            num("distance", "Closer than", 0.5, 0.1, 3, "body heights"),
            num("seconds", "For at least", 1, 0, 30, "seconds"),
        ],
    ),
    "smoking": kind(
        "work",
        "Person smoking",
        "Flags people who seem to be smoking where it is not allowed. Works only close to the camera.",
        severity="low",
        trial=True,
    ),
    # --- fire ---
    "fire": kind(
        "fire",
        "Visible flames",
        "Looks for flickering flame colours that last. An early hint only: it does not replace certified smoke and "
        "fire alarms.",
        severity="high",
        params=[SENSITIVITY, num("seconds", "Seen for at least", 4, 2, 60, "seconds")],
    ),
    "smoke": kind(
        "fire",
        "Visible smoke",
        "Looks for smoke filling the view. An early hint only: it does not replace certified smoke and fire alarms.",
        severity="high",
        params=[num("seconds", "Seen for at least", 5, 2, 60, "seconds")],
        trial=True,
    ),
    # --- traffic ---
    "parking": kind(
        "traffic",
        "Vehicle parked where it shouldn't be",
        "Alerts when a vehicle stays in a no-parking area, gate or fire lane.",
        params=[num("seconds", "Stays for at least", 120, 5, 7200, "seconds")],
    ),
    "spaces": kind(
        "traffic",
        "Free parking spaces",
        "Counts vehicles in a parking area and shows how many spaces are free.",
        severity="low",
        params=[
            num("capacity", "Spaces in this area", 10, 1, 200, "spaces"),
            choice("alert_on", "Send an alert", "never", {"never": "Never, only show", "full": "When it is full"}),
        ],
    ),
    "wrong_way": kind(
        "traffic",
        "Vehicle going the wrong way",
        "Draw an arrow along the lane in the allowed direction. Alerts when a vehicle drives against it.",
        shape="lane",
        severity="high",
    ),
    "speeding": kind(
        "traffic",
        "Vehicle too fast",
        "Draw an arrow along a straight piece of road and enter its real length. Speed is an estimate: fine for "
        "safety on your own site, not for penalties.",
        shape="lane",
        params=[
            num("metres", "Real length of the arrow", 20, 3, 500, "metres"),
            num("limit", "Faster than", 30, 5, 200, "km/h"),
        ],
    ),
    "jam": kind(
        "traffic",
        "Traffic jam",
        "Alerts when many vehicles stand or crawl in the area.",
        params=[
            num("vehicles", "At least", 6, 2, 100, "vehicles"),
            num("seconds", "For at least", 60, 5, 1800, "seconds"),
        ],
    ),
    # --- counting and service ---
    "line": kind(
        "insight",
        "Count across a line",
        "Counts everyone or every vehicle that crosses, for the Insights page, and can alert on a direction.",
        shape="line",
        severity="low",
        params=[
            choice("what", "Count", "people", {"people": "People", "vehicles": "Vehicles"}),
            choice(
                "alert_on",
                "Send an alert",
                "never",
                {
                    "never": "Never, only count",
                    "in": "When one goes in",
                    "out": "When one goes out",
                    "any": "On any crossing",
                },
            ),
        ],
    ),
    "unstaffed": kind(
        "insight",
        "Counter left empty",
        "Alerts when nobody is in the area, such as a till, gate or reception desk.",
        params=[num("seconds", "Empty for at least", 300, 10, 7200, "seconds")],
    ),
    "object": kind(
        "insight",
        "Object or animal seen",
        "Alerts on the things you pick.",
        params=[
            multi("classes", "Watch for", ["dog"], OBJECTS),
            num("seconds", "Stays for at least", 2, 0, 7200, "seconds"),
        ],
    ),
    # --- camera ---
    "tamper": kind(
        "camera",
        "Camera covered or moved",
        "Alerts when the picture goes dark, turns blurred, is blocked, or the camera is turned away.",
        shape="none",
        severity="high",
        params=[num("seconds", "Lasts for at least", 8, 3, 300, "seconds")],
    ),
    "offline": kind(
        "camera",
        "Camera stopped sending video",
        "Alerts when the picture stops arriving.",
        shape="none",
        params=[num("seconds", "Missing for at least", 60, 20, 3600, "seconds")],
    ),
    # --- custom ---
    "custom": kind(
        "custom",
        "Your own detection model",
        "Runs a detector you had trained, for example on gutka packets or X-ray scanner pictures. Put the YOLOX "
        "model (.onnx) and its list of names (.txt) into the connector's custom-models folder.",
        params=[
            text("model", "Model name", hint="File name without .onnx"),
            text("labels", "Alert on", hint="Names from the list, separated by commas. Empty means all."),
            num("score", "Certainty of at least", 50, 10, 99, "%"),
        ],
    ),
}

BRANDS = {
    "hikvision": "Hikvision",
    "dahua": "Dahua / CP Plus",
    "uniview": "Uniview",
    "custom": "Other (stream address)",
}

SEVERITIES = ["low", "medium", "high"]


def clean_params(kind: str, params: dict) -> dict:
    """Returns params with defaults filled in, or raises ValueError with a message for the person."""
    out = {}
    for p in KINDS[kind]["params"]:
        v = params.get(p["key"], p["default"])
        if p["type"] == "number":
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not p["min"] <= v <= p["max"]:
                raise ValueError(f"{p['label']} must be between {p['min']} and {p['max']}")
        elif p["type"] == "choice":
            if v not in p["options"]:
                raise ValueError(f"{p['label']}: pick one of the options")
        elif p["type"] == "text":
            if not isinstance(v, str) or len(v) > 300:
                raise ValueError(f"{p['label']} is too long")
            v = v.strip()
        elif not isinstance(v, list) or not v or any(x not in p["options"] for x in v):
            raise ValueError(f"{p['label']}: pick at least one")
        out[p["key"]] = v
    if kind == "custom" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", out["model"]):
        raise ValueError("Model name: use the file name without .onnx, with letters, digits, - and _")
    return out


def clean_zone(kind: str, zone: list) -> list:
    shape = KINDS[kind]["shape"]
    if shape == "none":
        return []
    for pt in zone:
        if len(pt) != 2 or not all(0 <= c <= 1 for c in pt):
            raise ValueError("Points must lie inside the picture")
    if shape in ("line", "lane"):
        if len(zone) != 2 or ((zone[0][0] - zone[1][0]) ** 2 + (zone[0][1] - zone[1][1]) ** 2) ** 0.5 < 0.03:
            raise ValueError("Draw a line with two points" if shape == "line" else "Draw an arrow along the lane")
    elif zone and not 3 <= len(zone) <= 24:
        raise ValueError("Draw an area with 3 to 24 corners")
    if kind in ("removed", "spaces", "parking", "concealment") and not zone:
        raise ValueError("Draw the area first")
    return zone
