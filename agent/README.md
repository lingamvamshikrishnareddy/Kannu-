# Pehrio connector

Runs on a computer at the site, on the same network as the recorder. It reads the camera streams, does all the
picture analysis itself, and sends only alerts, counts, attendance marks and stills to the server. It streams live
video only while someone has a camera open. It only dials out, so the router needs no changes.

## Install

- **Windows 10/11:** double-click `install.cmd`.
- **Linux with systemd:** `sudo ./install.sh`

Both ask for your Pehrio address and a pairing key (in the web app: Setup, then Add connector).

## Your own detection model

Put `NAME.onnx` (exported from YOLOX) and `NAME.txt` (one name per line, in training order) into the `custom-models`
folder inside `C:\ProgramData\Pehrio` or `/var/lib/pehrio`. Then add a rule "Your own detection model" to a camera.

## Trying rules on a recording

`python tools/try_video.py shop.mp4 fall fight sensitivity=high --save`

## Commands

| Command | Does |
| --- | --- |
| `pehrio-connector pair --server URL --key KEY` | Connects this computer to an account |
| `pehrio-connector run` | Starts watching |
| `pehrio-connector models` | Downloads the AI models |

`PEHRIO_MODEL=yolox_s` uses a larger, more accurate detector that takes about 3.5 times as long.
