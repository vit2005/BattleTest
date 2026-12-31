"""Teaser compositor. Every frame is a pure function of its index, so ranges render in parallel.
Usage: compose.py render START END OUT.mp4 | compose.py sheet OUT.jpg t1 t2 ...
"""
import subprocess, sys
from functools import lru_cache
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1920, 1080, 25
F = H/720                     # layout constants are in 720p pixels
DUR = 30.0
S = [0.0, 6.0, 12.0]          # scene starts
LIVE, HOLD = 4.6, 1.4         # live action, then freeze into an imprint
MERGE, FORM, HEAD, FLY = 18.0, 20.4, 21.7, 22.8
SLIDE, SWEEP, LINE = 23.5, 24.9, 26.5   # figure steps aside, title is revealed, tagline
TITLE, TAGLINE = "ВІДЛУННЯ", "Вчинки не зникають безслідно"
FONTS = "D:/Projects/BattleTest/BattleTest2026/Assets/_Project/Fonts/"
PARCHMENT = np.array([223, 238, 244], np.float32)/255  # #F4EEDF
GRADE = {"hand": (1.75, .82), "protect": (1.42, .74), "summit": (1.55, .74)}   # gamma, gain
NAMES = ["hand", "protect", "summit"]
COLD = np.array([235, 205, 175], np.float32) / 255   # BGR grey-blue
GOLD = np.array([98, 191, 240], np.float32) / 255    # #F0BF62
FIREFLY = np.array([122, 226, 242], np.float32) / 255  # #F2E27A
ZOOM = {"hand": (1.0, 1.06), "protect": (1.13, 1.22), "summit": (1.0, 1.50)}
FOCUS = {"hand": (.55, .55), "protect": (0.0, .97), "summit": (.48, .34)}
# Where each imprint drifts after its scene: dx, dy (px), scale
DRIFT = {"hand": (-315, 45, .80), "protect": (270, 25, .84), "summit": (0, 0, 1.0)}
OPACITY = {"hand": .55, "protect": .60, "summit": .70}

yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
VIG = np.clip(1.12 - (((xx - W/2)/(W*.62))**2 + ((yy - H/2)/(H*.72))**2), .12, 1)[..., None]


def ease(x):
    x = np.clip(x, 0, 1)
    return x*x*(3 - 2*x)


def blur(im, s):
    return cv2.GaussianBlur(im, (0, 0), s*F)


def zoom_mat(name, z):
    fx, fy = FOCUS[name][0]*W, FOCUS[name][1]*H
    return np.float32([[z, 0, fx - z*fx], [0, z, fy - z*fy]])


def warp(im, m):
    return cv2.warpAffine(im, m, (W, H), flags=cv2.INTER_LINEAR)


def grade(bgr, name):
    """uint8 BGR to a dark, desaturated, slightly cold float image."""
    f = bgr.astype(np.float32)/255
    g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)[..., None]
    f = g + (f - g)*.32
    gamma, gain = GRADE[name]
    f = f**gamma
    f = gain*f/(gain*f + .55)*1.18          # roll off bright skies
    return f*np.array([1.06, 1.0, .95], np.float32)*VIG


def make_noise(seed):
    r = np.random.default_rng(seed)
    out = np.zeros((H, W*2), np.float32)
    for n, amp in ((4, 1), (9, .5), (20, .25)):
        g = r.random((n, n*3)).astype(np.float32)
        g = np.hstack([g, g[:, :2]])
        out += amp*cv2.resize(g, (W*2, H), interpolation=cv2.INTER_CUBIC)
    return np.clip((out - out.min())/np.ptp(out)*1.8 - .7, 0, 1)


def load_ghost(name):
    """Imprint texture: translucent monochrome body with a brighter rim."""
    rgb = cv2.resize(cv2.imread(f"out/hd_{name}_rgb.png"), (W, H), interpolation=cv2.INTER_AREA)
    a = cv2.resize(cv2.imread(f"out/hd_{name}_a.png", 0), (W, H), interpolation=cv2.INTER_AREA)
    a = a.astype(np.float32)/255
    g = cv2.cvtColor(rgb, cv2.COLOR_BGR2GRAY).astype(np.float32)/255
    lo, hi = np.percentile(g[a > .6], [2, 97])
    g = np.clip((g - lo)/(hi - lo), 0, 1)**.8
    rim = np.clip(a - blur(a, 5), 0, 1)*2.0
    tex = a*(.20 + .55*g) + rim*a
    return tex, a


class Clip:
    """Sequential reader with a one-frame cache; seeks only when a range starts mid-clip."""
    def __init__(self, path):
        self.v = cv2.VideoCapture(path)
        self.n, self.pos, self.im = int(self.v.get(cv2.CAP_PROP_FRAME_COUNT)), -1, None

    def __getitem__(self, i):
        i = min(i, self.n - 1)
        if i < self.pos:
            self.v.set(cv2.CAP_PROP_POS_FRAMES, 0); self.pos = -1
        while self.pos < i:
            ok, im = self.v.read(); self.pos += 1
            if ok:
                self.im = im
        return self.im


class World:
    def __init__(self):
        self.clip = {n: Clip(f"work/hd/{n}.mp4") for n in NAMES}
        self.ghost = {n: load_ghost(n) for n in NAMES}
        self.fog = make_noise(3)
        self.load_entity = lru_cache(4)(self.load_entity)
        self.load_entity(0)          # fixes the shared transform
        self.make_titles()
        self.setup_entity()
        self.setup_particles()

    # --- the entity ---------------------------------------------------------
    def load_entity(self, i):
        im = cv2.imread(f"work/ent/{i:03d}.png", cv2.IMREAD_UNCHANGED)
        a = im[..., 3].astype(np.float32)/255
        ys, xs = np.where(a > .5)
        # keep one transform for all frames, taken from frame 0
        if not hasattr(self, "em"):
            z = .82*H/(ys.max() - ys.min())
            self.em = np.float32([[z, 0, W/2 - z*(xs.max() + xs.min())/2],
                                  [0, z, .93*H - z*ys.max()]])
        g = im[..., 2].astype(np.float32)/255*.6 + im[..., 1].astype(np.float32)/255*.4
        return warp(g, self.em), warp(a, self.em)

    def setup_entity(self):
        g0, a = self.load_entity(0)
        self.body0 = a
        ys, xs = np.where(a > .5)
        self.ebox = xs.min(), ys.min(), xs.max(), ys.max()
        g = g0
        self.elo, self.ehi = np.percentile(g[a > .8], [3, 97])
        # the three deeds stay faintly visible inside the figure
        x0, y0, x1, y1 = self.ebox
        h = y1 - y0
        self.inner = np.zeros((H, W), np.float32)
        for n, cy, hh in (("hand", .27, .42), ("protect", .50, .46), ("summit", .74, .52)):
            tex, ga = self.ghost[n]
            gy, gx = np.where(ga > .5)
            z = hh*h/(gy.max() - gy.min())
            m = np.float32([[z, 0, (x0+x1)/2 - z*(gx.min()+gx.max())/2],
                            [0, z, y0 + cy*h - z*(gy.min()+gy.max())/2]])
            self.inner = np.maximum(self.inner, warp(tex, m))

    def head(self, a):
        x0, y0, x1, y1 = self.ebox
        band = a[y0:y0 + int(.115*(y1 - y0))]
        ys, xs = np.where(band > .5)
        return xs.mean(), y0 + ys.mean(), .064*(y1 - y0)

    # --- imprints -----------------------------------------------------------
    def ghost_mat(self, name, t):
        k = NAMES.index(name)
        drift = ease((t - S[k] - LIVE - .45)/2.3)
        dx, dy, s = DRIFT[name]
        m = np.vstack([zoom_mat(name, ZOOM[name][1]), [0, 0, 1]])
        z = 1 + (s - 1)*drift
        d = np.array([[z, 0, W/2*(1 - z) + dx*F*drift], [0, z, H*.6*(1 - z) + dy*F*drift], [0, 0, 1]])
        return (d @ m)[:2].astype(np.float32)

    def setup_particles(self):
        r = np.random.default_rng(11)
        x0, y0, x1, y1 = self.ebox
        rel = (yy - y0)/(y1 - y0)
        side = np.abs(xx - (x0 + x1)/2)/((x1 - x0)/2)
        body = self.body0 > .5
        # each deed owns its part of the body; ragged borders, uniform density
        q = r.normal(0, .05, (H, W))
        legs = body & ((rel + q > .64) | (rel < .13))
        arms = body & ~legs & (((side + q*2 > .55) & (rel + q < .52)) | (rel + q*.5 < .21))
        zone = {"hand": arms, "protect": body & ~legs & ~arms, "summit": legs}
        P = []
        for n in NAMES:
            m = self.ghost_mat(n, MERGE + 1)
            tex, a = warp(self.ghost[n][0], m), warp(self.ghost[n][1], m)
            N = int(76000*F*F*zone[n].sum()/body.sum())
            src = np.argwhere(a > .5); w = tex[a > .5] + .08
            src = src[r.choice(len(src), N, p=w/w.sum())] + r.random((N, 2))
            dst = np.argwhere(zone[n]); dst = dst[r.integers(len(dst), size=N)] + r.random((N, 2))
            def order(p):               # row-major in coarse bands keeps neighbours together
                q = np.argsort(p[:, 0]); b = np.empty(N, int); b[q] = np.arange(N)//600
                return np.lexsort((p[:, 1], b))
            src, dst = src[order(src)], dst[order(dst)]
            lum = tex[src[:, 0].astype(int).clip(0, H-1), src[:, 1].astype(int).clip(0, W-1)]
            delay = .9*r.random(N) + .5*(1 - (dst[:, 0] - y0)/(y1 - y0))
            P.append(np.column_stack([src, dst, lum, delay, r.normal(0, 1, N), r.normal(0, 1, N)]))
        self.P = np.vstack(P).astype(np.float32)

    def particles(self, t):
        p = self.P
        k = ease((t - MERGE - .2 - p[:, 5])/1.7)
        arc = np.sin(np.pi*k)
        y = p[:, 0]*(1-k) + p[:, 2]*k + arc*(p[:, 6]*16 - 24)*F
        x = p[:, 1]*(1-k) + p[:, 3]*k + arc*(p[:, 7]*22 + 26*np.sin(p[:, 0]*.02/F + t*1.5))*F
        fade = 1 - ease((t - FORM - .2)/1.3)
        b = (.25 + p[:, 4])*fade*ease((t - MERGE)/.5)
        yi, xi = y.astype(int), x.astype(int)
        ok = (yi >= 0) & (yi < H) & (xi >= 0) & (xi < W)
        idx = yi[ok]*W + xi[ok]
        out = np.zeros((H, W, 3), np.float32)
        for c in range(3):
            col = COLD[c]*(1-k) + GOLD[c]*k
            out[..., c] = np.bincount(idx, (b*col)[ok], W*H).reshape(H, W)
        return out*.42 + blur(out, 1.2)*.9 + blur(out, 7)*.55

    # --- layers -------------------------------------------------------------
    def add_ghost(self, img, name, t, op):
        m = self.ghost_mat(name, t)
        tex, a = warp(self.ghost[name][0], m)[..., None], warp(self.ghost[name][1], m)[..., None]
        img = img*(1 - .45*op*a)
        glow = blur(tex, 9)[..., None]
        return img + op*COLD*(tex + .35*glow)

    def add_fog(self, img, t, amount, tint=COLD):
        o = int(t*22*F) % W
        return img + amount*self.fog[:, o:o+W, None]*tint

    def scene(self, k, t):
        n, u = NAMES[k], t - S[k]
        fr = self.clip[n]
        im = fr[min(int(u*FPS), int(LIVE*FPS))]
        z = ZOOM[n][0] + (ZOOM[n][1] - ZOOM[n][0])*ease(u/LIVE)
        bg = grade(warp(im, zoom_mat(n, z)), n)
        keep = ease(u/.9)*(1 - ease((u - LIVE)/HOLD))
        return bg*keep

    def entity(self, img, t):
        v = ease((t - FORM)/1.5)
        if v <= 0:
            return img
        q = float(np.clip((t - FORM - 1.5)*FPS*.33, 0, 61))      # slow: blend neighbours
        i, w = int(q), q - int(q)
        g, a = self.load_entity(i)
        if w > 0 and i < 61:
            g1, a1 = self.load_entity(i + 1)
            g, a = g*(1-w) + g1*w, a*(1-w) + a1*w
        hx, hy, hr = self.head(a)
        off = -300*F*ease((t - SLIDE)/1.9)
        inner = self.inner
        if off:
            m = np.float32([[1, 0, off], [0, 1, 0]])
            g, a, inner = warp(g, m), warp(a, m), warp(inner, m)
            hx += off
        on = ease((t - HEAD)/1.1)
        g = np.clip((g - self.elo)/(self.ehi - self.elo), 0, 1)
        d = np.sqrt((xx - hx)**2 + (yy - hy)**2)
        lit = np.exp(-d/(H*.30))*on           # light falling from the head
        rim = np.clip(a - blur(a, 7), 0, 1)*2.2*a
        cloth = (.05 + .13*g)[..., None]*np.array([1.15, 1, .9], np.float32)
        body = cloth + ((.25 + .75*g)*lit*.55)[..., None]*GOLD
        body += (inner*(.22 + .10*np.sin(t*1.7)))[..., None]*(COLD*.45 + GOLD*.55)
        body += (rim*(.35 + .5*lit))[..., None]*GOLD
        neck = ease((d - hr*1.30)/(hr*.55))      # the head dissolves completely
        al = (a*(1 - on*(1 - neck))*v)[..., None]
        halo = np.exp(-(((xx - W/2 - off)/(W*.24))**2 + ((yy - H*.48)/(H*.46))**2))[..., None]
        img = img + halo*GOLD*.13*v
        img = img*(1 - al) + body*al
        pulse = 1 + .05*np.sin((t - HEAD)*2.6)
        core = np.clip(1.15 - d/(hr*1.15*pulse), 0, 1)**.7
        glow = np.exp(-(d/(hr*1.9))**2)*.55 + np.exp(-d/(H*.13))*.35
        white = np.clip(1 - d/(hr*.95), 0, 1)[..., None]
        orb = core[..., None]*(GOLD*(1 - .65*white) + .65*white) + glow[..., None]*GOLD
        img = img + on*orb
        return self.firefly(self.titles(img, t), t)

    def head_path(self, t):
        x0, y0, x1, y1 = self.ebox
        return (x0 + x1)/2 - 300*F*ease((t - SLIDE)/1.9), y0 + .06*(y1 - y0)

    # --- titles and the firefly that writes them ----------------------------
    def make_titles(self):
        def text(s, font, width, tracking):
            f0 = ImageFont.truetype(FONTS + font, 200)
            total = lambda f, k: sum(f.getlength(c) for c in s) + tracking*k*(len(s) - 1)
            size = int(200*width/total(f0, 200))
            f = ImageFont.truetype(FONTS + font, size)
            return f, size, total(f, size)
        self.tx = 860*F                                    # centre of the text block
        layers = []
        for s, font, width, tr, y in ((TITLE, "Arsenal/Arsenal-Bold.ttf", 640*F, .16, 350*F),
                                      (TAGLINE, "Fixel/FixelText-Regular.ttf", 580*F, .03, 452*F)):
            f, size, w = text(s, font, width, tr)
            im = Image.new("L", (W, H)); d = ImageDraw.Draw(im); x = self.tx - w/2
            for c in s:
                d.text((x, y), c, font=f, fill=255, anchor="ls")
                x += f.getlength(c) + tr*size
            layers.append(np.asarray(im, np.float32)/255)
        self.title, self.tag = layers
        self.title_glow = blur(self.title, 10)
        self.x0, self.x1 = self.tx - 345*F, self.tx + 350*F

    def fly_pos(self, t):
        hx, hy = self.head_path(t)
        u = t - FLY
        k = ease(u/1.5)
        ax = hx + (150*k + 30*np.sin(u*2.1)*k)*F
        ay = hy + (30*k - 60*np.sin(np.pi*k) + 14*np.sin(u*3.3)*k)*F
        s = ease((t - SWEEP)/1.9)
        bx = self.x0 + (self.x1 - self.x0)*s
        by = (238 + 16*np.sin(u*3.1) - 26*np.sin(np.pi*s) + 26*s)*F
        m = ease((t - SWEEP + .8)/1.0)
        return ax*(1-m) + bx*m, ay*(1-m) + by*m

    def titles(self, img, t):
        if t < SWEEP:
            return img
        fx, _ = self.fly_pos(t)
        front = fx + 420*F*ease((t - SWEEP - 1.5)/.8)        # last letters finish after it stops
        rev = np.clip((front - xx)/(70*F), 0, 1)
        hot = np.exp(-((xx - front)/(75*F))**2)              # letters flare as it passes
        img = img + (self.title*rev)[..., None]*PARCHMENT*1.25
        img = img + (self.title_glow*rev*(.16 + .9*hot))[..., None]*GOLD
        return img + (self.tag*ease((t - LINE)/1.0))[..., None]*PARCHMENT*1.05

    def firefly(self, img, t):
        if t <= FLY:
            return img
        on = ease((t - FLY)/.5)
        n, r = 60, 9.5*F                                     # continuous fading tail
        for i in range(n, 0, -1):
            u = t - i*.0095
            if u <= FLY:
                continue
            x, y = self.fly_pos(u)
            q = r*(1 - .8*i/n); e = int(3*q) + 2
            x0, x1 = max(int(x) - e, 0), min(int(x) + e, W)
            y0, y1 = max(int(y) - e, 0), min(int(y) + e, H)
            if x1 > x0 and y1 > y0:
                g = np.exp(-((xx[y0:y1, x0:x1] - x)**2 + (yy[y0:y1, x0:x1] - y)**2)/q**2)
                img[y0:y1, x0:x1] += (on*.075*(1 - i/(n+1))**1.5*g)[..., None]*FIREFLY
        x, y = self.fly_pos(t)
        dx, dy = xx - x, yy - y
        d = np.sqrt(dx*dx + dy*dy)
        beat = .65 + .35*np.sin(t*38)
        wings = 0
        for sgn in (-1, 1):                                  # two flickering wings
            c, q = np.cos(sgn*.55), np.sin(sgn*.55)
            wx, wy = dx*c + (dy + 4*F)*q, -dx*q + (dy + 4*F)*c
            wings = wings + np.exp(-(((wx - sgn*20*F)/(15*F))**2 + (wy/(5.2*F))**2)*1.6)
        core = np.clip(1.35 - d/(10.5*F), 0, 1)
        glow = .62*np.exp(-d/(28*F)) + .24*np.exp(-d/(95*F))
        img = img + (on*(core + glow))[..., None]*FIREFLY + (on*core**3*.5)[..., None]
        return img + (on*.38*beat*wings)[..., None]*FIREFLY

    def frame(self, i):
        t = i/FPS
        img = np.zeros((H, W, 3), np.float32)
        for k in range(3):
            if S[k] <= t < S[k] + LIVE + HOLD:
                img = self.scene(k, t)
        img = self.add_fog(img, t, .032 if t < MERGE else .06)
        gone = 1 - ease((t - MERGE - .3)/1.5)
        for k, n in enumerate(NAMES):
            born = ease((t - S[k] - LIVE + .15)/.9)
            if born > 0 and gone > 0:
                flash = 1 + .7*np.exp(-((t - S[k] - LIVE - .45)/.35)**2)
                img = self.add_ghost(img, n, t, OPACITY[n]*born*gone*flash*(1 - .28*(k < 2 and S[2] < t < S[2] + LIVE)*ease((t - S[2])/.8)*ease((S[2] + LIVE - t)/.6)))
        if t > MERGE:
            img = self.entity(img, t)
            if t < FORM + 1.6:
                img = img + self.particles(t)
        img = img*(1 - ease((t - DUR + .9)/.8))
        g = np.random.default_rng(i).normal(0, .011, (H, W, 1)).astype(np.float32)
        img = 1 - np.exp(-1.25*np.clip(img, 0, None))      # soft shoulder
        return (np.clip(img*1.12 + g, 0, 1)*255).astype(np.uint8)


if __name__ == "__main__":
    cv2.setNumThreads(2)
    w = World()
    if sys.argv[1] == "sheet":
        fr = [cv2.resize(w.frame(int(float(x)*FPS)), (640, 360), interpolation=cv2.INTER_AREA) for x in sys.argv[3:]]
        for f, x in zip(fr, sys.argv[3:]):
            cv2.putText(f, x, (8, 24), 0, .7, (0, 255, 255), 2)
        while len(fr) % 3:
            fr.append(np.zeros_like(fr[0]))
        cv2.imwrite(sys.argv[2], np.vstack([np.hstack(fr[i:i+3]) for i in range(0, len(fr), 3)]))
    else:
        a, b = int(sys.argv[2]), int(sys.argv[3])
        p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}",
                              "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-crf", "14", "-preset", "fast",
                              "-threads", "2", "-pix_fmt", "yuv420p", sys.argv[4]], stdin=subprocess.PIPE)
        for i in range(a, b):
            p.stdin.write(w.frame(i).tobytes())
        p.stdin.close()
        sys.exit(p.wait())
