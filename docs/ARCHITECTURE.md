# Architecture

```mermaid
flowchart LR
  subgraph Site
    NVR[Recorder or cameras] -- RTSP --> A[Connector]
  end
  A -- "HTTPS: alerts, counts, marks, stills" --> S[Server]
  A <-- "WebSocket: settings, live pictures" --> S
  S --- DB[(PostgreSQL)]
  S --- M[(Pictures on disk)]
  W[Website] <-- "HTTPS and WebSocket" --> S
  P[Phone app] <-- "HTTPS and WebSocket" --> S
  S -- "email, signed webhook, phone push" --> O[People, sirens, doors]
```

## How a picture becomes an alert

1. `agent/capture.py` keeps one RTSP connection per camera and only the newest picture.
2. `agent/worker.py` analyses up to six pictures a second. The object detector runs on up to five of them when
   something moves, and once a second otherwise.
3. `agent/tracker.py` follows each person and vehicle from picture to picture.
4. Each rule (`rules.py`, `rules_motion.py`, `rules_ai.py`) gets the picture and the tracks. Rules that need to
   understand a scene ask `scene_ai.py` several times and speak only when the answers agree.
5. An alert goes into `outbox.py`, a mailbox on disk, and from there to the server. If the internet is down it waits.
   Every upload has its own id, so sending it twice changes nothing.

## Decisions worth knowing

- **The connector only dials out.** No open ports, no router changes.
- **Live video is relayed as JPEG pictures over WebSocket,** about 8 a second, and only while someone looks. That is
  simple and works through every proxy. It uses more bandwidth than WebRTC; one viewer needs roughly 4 to 6 Mbit/s of
  upload at the site per camera.
- **One server process.** Live connections are held in memory (`services/hub.py`). One process is enough for hundreds
  of cameras, because analysis happens at the sites. To run several, move the hub to Redis publish/subscribe and the
  jobs in `services/jobs.py` to one separate process.
- **Every table row belongs to an organization** and every lookup checks it. `tests/test_devices.py` and
  `tests/test_monitoring.py` try to break in from another organization.
- **Doors and sirens wait for a person.** A webhook can be set to run only after someone confirms the alert.

## Security

- Passwords: Argon2. Sessions: random tokens, stored only as hashes, in a cookie scripts can't read, or in the phone's
  key store.
- Camera passwords and face data are encrypted with `PEHRIO_SECRET_KEY` and are never sent to the website.
- Webhooks can't reach private addresses, and each is signed: `X-Pehrio-Signature` is
  `sha256=HMAC(secret, timestamp + "." + body)` with the time from `X-Pehrio-Timestamp`.
- Model files are checked against known SHA-256 sums before use.

## Adding a kind of rule

Describe it in `server/app/catalog.py`, write a class in the connector and add it to that file's `KINDS`. The website
builds the form by itself.
