"""Picture analysis that needs no trained model: flames, tampering and missing items."""

from collections import deque

import cv2
import numpy as np


def shrink(frame: np.ndarray, width: int) -> np.ndarray:
    h, w = frame.shape[:2]
    if w <= width:
        return frame
    return cv2.resize(frame, (width, max(1, round(h * width / w))), interpolation=cv2.INTER_AREA)


def zone_mask(zone, shape) -> np.ndarray:
    mask = np.zeros(shape[:2], np.uint8)
    if zone:
        pts = np.array([[x * (shape[1] - 1), y * (shape[0] - 1)] for x, y in zone], np.float32)
        cv2.fillPoly(mask, [np.round(pts).astype(np.int32)], 255)
    else:
        mask[:] = 255
    return mask


class FireSpotter:
    """Looks for a patch that has flame colours, flickers, stays rooted in one place and has a hot core.

    An orange vest belongs to a person, a traffic cone does not flicker, a lamp has no coloured edge.
    """

    LEVELS = {"low": 1.5, "normal": 1.0, "high": 0.7}  # how much evidence is asked for
    WINDOW = 3.0  # seconds
    FLICKER = 0.075

    def __init__(self, zone, sensitivity: str = "normal"):
        self.zone, self.ask = zone, self.LEVELS[sensitivity]
        self.frames: deque = deque()
        self.mask = None

    @staticmethod
    def flame_colours(img: np.ndarray) -> np.ndarray:
        b, g, r = cv2.split(img)
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        warm = (r > 150) & (r >= g) & (g > b) & (cv2.subtract(r, b) > 60)
        hue = hsv[..., 0]
        return (warm & ((hue <= 32) | (hue >= 176)) & (hsv[..., 1] > 70)) | (
            (r > 235) & (g > 200) & (g >= b) & (cv2.subtract(r, b) > 35)
        )

    def update(self, frame: np.ndarray, now: float, people=()) -> tuple[float, float, float, float] | None:
        """people: boxes of persons in view. Colour that sits on a person is their clothing."""
        img = cv2.GaussianBlur(shrink(frame, 320), (3, 3), 0)
        if self.mask is None or self.mask.shape != img.shape[:2]:
            self.mask = zone_mask(self.zone, img.shape) > 0
            self.frames.clear()
        hot = self.flame_colours(img) & self.mask
        self.frames.append((now, hot, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)))
        while self.frames and now - self.frames[0][0] > self.WINDOW:
            self.frames.popleft()
        if len(self.frames) < 6 or now - self.frames[0][0] < self.WINDOW * 0.6:
            return None
        stack = np.stack([f[1] for f in self.frames])
        often = stack.mean(0)
        area = hot.size
        for x1, y1, x2, y2 in people:
            mx, my = (x2 - x1) * 0.25, (y2 - y1) * 0.05
            h, w = often.shape
            often[
                max(0, int((y1 - my) * h)) : int((y2 + my) * h) + 1, max(0, int((x1 - mx) * w)) : int((x2 + mx) * w) + 1
            ] = 0
        grey = np.stack([f[2] for f in self.frames]).astype(np.float32)
        # Leave out whatever shines steadily, or a small flame would melt into an orange thing behind it.
        alive = cv2.dilate((grey.std(0) > 6).astype(np.uint8), np.ones((7, 7), np.uint8))
        often = often * alive
        n, labels, stats, _ = cv2.connectedComponentsWithStats((often > 0.3).astype(np.uint8), connectivity=8)
        # A pixel at the edge of the colour range flips with mere noise. Only a real change of light counts.
        lively = np.abs(np.diff(grey, axis=0)) > 14
        for i in range(1, n):
            if stats[i, cv2.CC_STAT_AREA] < max(12, area * 0.0004 * self.ask):
                continue
            x, y, w, h = stats[i, :4]
            part = stack[:, y : y + h, x : x + w] & (labels[y : y + h, x : x + w] == i)
            sizes = part.sum((1, 2)).astype(np.float32)
            if (sizes > 0).mean() < 0.9:  # flames do not vanish between frames; warning lamps do
                continue
            flips = np.logical_xor(part[1:], part[:-1]) & lively[:, y : y + h, x : x + w]
            # Flicker lives on the edge of a flame, so it is measured against the edge, not the area:
            # otherwise the biggest fires would look the calmest.
            toggles = flips.sum((1, 2)) / (4 * np.sqrt(np.maximum(sizes[1:], 1)))
            flicker = float(np.median(toggles))
            wobble = float(sizes.std() / sizes.mean())
            shimmer = float(np.median(grey[:, y : y + h, x : x + w].std(0)[often[y : y + h, x : x + w] > 0.3]))
            ys, xs = zip(*[np.argwhere(p).mean(0) for p in part if p.any()], strict=True)
            drift = max(abs(xs[-1] - xs[0]) / w, abs(ys[-1] - ys[0]) / h)
            seen = img[y : y + h, x : x + w][part[-1]]
            # Flames burn out the middle of the picture to yellow-white. Paint and cloth stay below that.
            core = float(((seen[:, 2] > 238) & (seen[:, 1] > 190)).mean()) if len(seen) else 0.0
            if (
                flicker > self.FLICKER * self.ask
                and wobble > 0.008
                and shimmer > 7 * self.ask
                and drift < 0.35
                and core > 0.06 * self.ask
            ):
                sh, sw = img.shape[:2]
                return x / sw, y / sh, (x + w) / sw, (y + h) / sh
        return None


class TamperSpotter:
    """Notices a dark, covered, blurred or turned camera by comparing with what it normally sees."""

    LEARN = 20.0  # seconds of normal picture before "blurred" and "moved" can be judged

    def __init__(self):
        self.usual = None  # slow average of edge strength
        self.sharp = self.contrast = 0.0
        self.learned = 0.0
        self.last = None
        self.since: tuple[str, float] | None = None

    @staticmethod
    def _edges(g: np.ndarray) -> np.ndarray:
        gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)
        m = cv2.magnitude(gx, gy)
        return cv2.GaussianBlur(np.minimum(m, 120), (5, 5), 0)

    def _look(self, g: np.ndarray, sharp: float, edges: np.ndarray) -> str:
        if g.mean() < 16 and np.percentile(g, 98) < 45:
            return "The picture is dark"
        # A bare wall or road is plain by nature, so "plain" is judged against the usual picture once known.
        if g.std() < (3.5 if self.learned < self.LEARN else min(9.0, 0.4 * self.contrast)):
            return "Something is covering the camera"
        if self.learned >= self.LEARN:
            if sharp < 0.12 * self.sharp:
                return "The picture is blurred"
            if float(np.corrcoef(edges.ravel(), self.usual.ravel())[0, 1]) < 0.15:
                return "The camera points somewhere else, or the view is blocked"
        return ""

    def update(self, frame: np.ndarray, now: float) -> tuple[str, float]:
        """Returns what is wrong ("" when fine) and for how many seconds it has been."""
        g = cv2.cvtColor(shrink(frame, 240), cv2.COLOR_BGR2GRAY)
        sharp, edges = float(cv2.Laplacian(g, cv2.CV_32F).var()), self._edges(g)
        if self.usual is None or self.usual.shape != edges.shape:
            self.usual, self.sharp, self.contrast, self.learned = edges.copy(), sharp, float(g.std()), 0.0
        dt = min(now - self.last, 2.0) if self.last is not None else 0.0
        self.last = now
        wrong = self._look(g, sharp, edges)
        if not wrong:
            self.since = None
            rate = min(1.0, dt / (5 if self.learned < self.LEARN else 120))
            cv2.accumulateWeighted(edges, self.usual, rate)
            self.sharp += (sharp - self.sharp) * rate
            self.contrast += (float(g.std()) - self.contrast) * rate
            self.learned += dt
            return "", 0.0
        if self.since is None:
            self.since = (wrong, now)
        elif now - self.since[1] > 900:  # a quarter of an hour: this is the new normal view
            self.usual, self.sharp, self.contrast = edges.copy(), sharp, float(g.std())
            self.learned, self.since = 0.0, None
            return "", 0.0
        self.since = (wrong, self.since[1])
        return wrong, now - self.since[1]


class ItemGuard:
    """Remembers how a marked spot looks and notices when its structure changes and stays changed.

    Structure is compared, not brightness, so lights going on or clouds passing do not count.
    While a person covers the spot nothing is judged.
    """

    SETTLE = 3.0
    CHANGED = 0.10  # share of the marked area

    def __init__(self, zone):
        xs, ys = [p[0] for p in zone], [p[1] for p in zone]
        self.box = (min(xs), min(ys), max(xs), max(ys))
        w, h = max(self.box[2] - self.box[0], 1e-3), max(self.box[3] - self.box[1], 1e-3)
        self.local = [((x - self.box[0]) / w, (y - self.box[1]) / h) for x, y in zone]
        self.ref = None
        self.last = None
        self.calm_since: float | None = None
        self.changed_since: float | None = None
        self.now = 0.0

    def _crop(self, frame: np.ndarray) -> np.ndarray:
        h, w = frame.shape[:2]
        x1, y1 = int(self.box[0] * w), int(self.box[1] * h)
        x2, y2 = max(x1 + 8, int(self.box[2] * w)), max(y1 + 8, int(self.box[3] * h))
        g = frame[y1:y2, x1:x2]
        k = 128 / max(g.shape[:2])
        g = cv2.resize(
            g, (max(16, round(g.shape[1] * k)), max(16, round(g.shape[0] * k))), interpolation=cv2.INTER_AREA
        )
        return cv2.GaussianBlur(g, (5, 5), 0).astype(np.float32)

    def share_changed(self, a: np.ndarray, b: np.ndarray) -> float:
        def blur(x):
            return cv2.GaussianBlur(x, (13, 13), 0)

        ma, mb = blur(a), blur(b)
        va, vb, cov = blur(a * a) - ma * ma, blur(b * b) - mb * mb, blur(a * b) - ma * mb
        c = 60.0  # keeps noise on plain surfaces from looking like structure
        # Each colour is compared by itself: a red box on a grey shelf can be invisible in black and white.
        same = ((2 * cov + c) / (va + vb + c)).min(2)
        mask = zone_mask(self.local, a.shape) > 0
        return float((same[mask] < 0.45).mean()) if mask.any() else 0.0

    def update(self, frame: np.ndarray, people: list, now: float) -> float:
        """Returns for how many seconds the spot has been changed."""
        self.now = now
        # A little extra room: an arm reaches further than the body's box.
        px, py = (self.box[2] - self.box[0]) * 0.15, (self.box[3] - self.box[1]) * 0.15
        covered = any(
            b[0] < self.box[2] + px and b[2] > self.box[0] - px and b[1] < self.box[3] + py and b[3] > self.box[1] - py
            for b in people
        )
        cur = self._crop(frame)
        moving = self.last is None or self.last.shape != cur.shape or self.share_changed(cur, self.last) > 0.04
        self.last = cur
        if covered or moving:
            self.calm_since = None
            return 0.0 if self.changed_since is None else now - self.changed_since
        self.calm_since = self.calm_since if self.calm_since is not None else now
        if self.ref is None or self.ref.shape != cur.shape:
            if now - self.calm_since >= self.SETTLE:
                self.ref = cur.copy()
            return 0.0
        share = self.share_changed(cur, self.ref)
        if share < self.CHANGED:
            self.changed_since = None
            if share < 0.03:
                cv2.accumulateWeighted(cur, self.ref, 0.01)
            return 0.0
        if self.changed_since is None:
            self.changed_since = now
        return now - self.changed_since

    def accept(self):
        """The change was reported: from here on the new look is the right one."""
        self.ref, self.changed_since, self.calm_since = None, None, None


class MotionGate:
    """Cheap check whether anything moved, so that quiet cameras cost little."""

    def __init__(self):
        self.last = None

    def update(self, frame: np.ndarray) -> bool:
        g = cv2.GaussianBlur(cv2.cvtColor(shrink(frame, 160), cv2.COLOR_BGR2GRAY), (5, 5), 0)
        moved = self.last is None or self.last.shape != g.shape or bool((cv2.absdiff(g, self.last) > 14).mean() > 0.002)
        self.last = g
        return moved
