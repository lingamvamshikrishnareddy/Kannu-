# How well does it work?

Measured on 24 December 2026 with the default model on two CPU cores. The recordings were few, so treat the numbers as
a first sign, not a promise. **Test every rule on your own cameras before you rely on it**, for example by acting it out:
`python agent/tools/try_video.py recording.mp4 fall fight --save`.

## Measured on real recordings

About 9 minutes of ordinary footage (street, shop, corridor, workshop, car park) were used to count false alarms.

| Rule | Finds it | False alarms on ordinary footage |
| --- | --- | --- |
| People, vehicles, tracking | Works on all clips; about 35 to 45 ms per picture | |
| Hard hat and vest | 15 alerts in clips where nobody wore any | None in 76 s with workers wearing both |
| Gun | One close-up clip: found after 1.7 s | None. Not tested on small or distant guns |
| Fight | On 300 surveillance clips, by clips it had not seen: normal 48%, high 71%; low finds fewer, between 13% and 37% | On the same set's non-fights: normal 9%, high 27%, low 3% to 7%. On ordinary footage: one, at a doorway |
| Flames | Drawn flames only, in four sizes | None at normal sensitivity after tuning on these clips |
| Smoke | Drawn smoke only: thick smoke sometimes, thin plumes mostly missed | None |
| Person down | Real people with the picture turned sideways: found in 1 of 3 clips | None |
| Smoking | Not tested on real smokers | None |
| Running | Drawn movement only | None |
| Face attendance | One public-domain portrait streamed as a camera: marked within seconds | Not tested on real groups or strangers |

## Tested with drawn scenes only

Restricted area, staying too long, crowd, sudden crowd, item taken, bag left behind, empty counter, line counting, too
close to a vehicle, parking, free spaces, wrong way, speed, jam, no movement, camera covered or moved. These follow
simple geometry on top of the detector. Restricted area, crowd, staying too long and line counting also ran live on real
footage in the full system test.

## Known limits

- **Faces can be fooled by a photo.** There is no liveness check. Don't open doors with it.
- **Fights** are often missed, and sport or play can look like one.
- **Knife and bat** come from a general detector and are small in most pictures: expect misses.
- **Goggles** need a close camera: the person has to be at least 220 pixels tall.
- **Forklifts** are usually seen as trucks, sometimes not at all.
- **Speed** is an estimate from two points on the road. Not for penalties.
- **Shoplifting** as such is not detected. A test that looked for people "hiding goods" flagged ordinary shoppers, so it
  was removed. Use "Item taken from its place".
- **Gutka and drugs** can't be recognized by a normal camera. Use entry checks, or your own trained model.
- Night, rain, dirt on the lens and very wide views lower every number above.
