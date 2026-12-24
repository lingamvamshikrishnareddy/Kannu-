# Pehrio

Turns the CCTV a business already has into alerts, attendance and counts. The video is analysed on a computer at the
site; the cloud part gets alerts, stills and, while someone is watching, live pictures.

| Folder | What | Built with |
| --- | --- | --- |
| [`server`](server) | API, accounts, database, live relay, notifications | Python, FastAPI, PostgreSQL |
| [`web`](web) | Website | React, TypeScript, Vite |
| [`mobile`](mobile) | Phone app for Android and iPhone | React Native, Expo |
| [`agent`](agent) | Connector that runs at the site and watches the cameras | Python, OpenCV, ONNX Runtime |
| [`shared`](shared) | Types used by website and phone app | TypeScript |

## What it can watch for

- **Security:** restricted areas and perimeter, staying too long, gun, knife or bat, fights, running, crowds, sudden
  crowds, bags left behind
- **Theft:** item taken from its place, with a picture of who was there last
- **Falls and health:** person down, no movement for too long
- **Work safety:** missing hard hat, vest or goggles, person too close to a vehicle, smoking
- **Fire:** visible flames, visible smoke
- **Traffic:** wrong parking, free spaces, wrong way, speed, jams
- **Counting and service:** people and vehicles across a line, empty counter, chosen objects
- **Cameras:** covered, moved, offline
- **Your own model:** for example gutka packets or X-ray pictures
- **Attendance** by face, with recorded consent, and **entry checks** with a fair random draw

Not all of these are equally reliable. Read [docs/ACCURACY.md](docs/ACCURACY.md) before you depend on one. Pehrio is an
aid for people. It does not replace certified fire alarms, medical monitors, machine guards or security staff.

## Run it on a server

You need a Linux server with Docker, and a domain name that points to it.

```sh
git clone https://github.com/lingamvamshikrishnareddy/Kannu-.git pehrio && cd pehrio
cp .env.example .env      # then fill it in
docker compose up -d --build
```

Open `https://your-domain`, create your account, and follow Setup. Then set `PEHRIO_ALLOW_SIGNUP=false`.

## Run it on your own computer

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e "server[dev]" -e "agent[dev]"
cd server && alembic upgrade head && uvicorn app.main:app --reload     # http://localhost:8000
cd web && npm install && npm run dev                                   # http://localhost:5173
```

It uses SQLite and makes its own key. Pair a connector with
`pehrio-connector pair --server http://localhost:8000 --key ...` and start it with `pehrio-connector run`.

The phone app is described in [docs/MOBILE.md](docs/MOBILE.md).

## Tests

```sh
cd server && pytest       # set PEHRIO_DATABASE_URL to test on PostgreSQL
cd agent && PEHRIO_MODELS=~/pehrio-models pytest
cd web && npm run build
cd mobile && npm run typecheck
```

More: [architecture](docs/ARCHITECTURE.md), [privacy and law](docs/PRIVACY.md), [licences](THIRD_PARTY_NOTICES.md).
