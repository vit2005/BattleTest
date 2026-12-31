"""Teaser compositor. Every frame is a pure function of its index, so ranges render in parallel.
Usage: compose.py render START END OUT.mp4 | compose.py sheet OUT.jpg t1 t2 ...
"""
import subprocess, sys
import cv2
import numpy as np

W, H, FPS = 1280, 720, 25
DUR = 25.0
S = [0.0, 5.5, 11.0]          # scene starts
LIVE, HOLD = 4.2, 1.3         # live action, then freeze into an imprint
MERGE, FORM, HEAD, FLY = 16.5, 19.2, 20.4, 21.6
NAMES = ["hand", "protect", "summit"]
COLD = np.array([235, 205, 175], np.float32) / 255   # BGR grey-blue
GOLD = np.array([98, 191, 240], np.float32) / 255    # #F0BF62
FIREFLY = np.array([122, 226, 242], np.float32) / 255  # #F2E27A
ZOOM = {"hand": (1.0, 1.06), "protect": (1.13, 1.22), "summit": (1.0, 1.50)}
FOCUS = {"hand": (.55, .55), "protect": (0.0, .62), "summit": (.48, .34)}
# Where each imprint drifts after its scene: dx, dy (px), scale
DRIFT = {"hand": (-315, 45, .80), "protect": (270, 25, .84), "summit": (0, 0, 1.0)}
OPACITY = {"hand": .55, "protect": .60, "summit": .70}

yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
VIG = np.clip(1.12 - (((xx - W/2)/(W*.62))**2 + ((yy - H/2)/(H*.72))**2), .12, 1)[..., None]


def ease(x):
    x = np.clip(x, 0, 1)
    return x*x*(3 - 2*x)


def blur(im, s):
    return cv2.GaussianBlur(im, (0, 0), s)


def zoom_mat(name, z):
    fx, fy = FOCUS[name][0]*W, FOCUS[name][1]*H
    return np.float32([[z, 0, fx - z*fx], [0, z, fy - z*fy]])


def warp(im, m):
    return cv2.warpAffine(im, m, (W, H), flags=cv2.INTER_LINEAR)


def grade(bgr):
    """uint8 BGR to a dark, desaturated, slightly cold float image."""
    f = bgr.astype(np.float32)/255
    g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)[..., None]
    f = g + (f - g)*.32
    f = f**1.35
    f = .72*f/(.72*f + .55)*1.12          # roll off bright skies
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
    rgb = cv2.resize(cv2.imread(f"out/{name}_rgb.png"), (W, H), interpolation=cv2.INTER_AREA)
    a = cv2.resize(cv2.imread(f"out/{name}_a.png", 0), (W, H), interpolation=cv2.INTER_AREA)
    a = a.astype(np.float32)/255
    g = cv2.cvtColor(rgb, cv2.COLOR_BGR2GRAY).astype(np.float32)/255
    lo, hi = np.percentile(g[a > .6], [2, 97])
    g = np.clip((g - lo)/(hi - lo), 0, 1)**.8
    rim = np.clip(a - blur(a, 5), 0, 1)*2.0
    tex = a*(.20 + .55*g) + rim*a
    return tex, a


def read_all(path):
    v, out = cv2.VideoCapture(path), []
    while True:
        ok, im = v.read()
        if not ok:
            return out
        out.append(im)


class World:
    def __init__(self):
        self.clip = {n: read_all(f"work/{n}.mp4") for n in NAMES}
        self.ghost = {n: load_ghost(n) for n in NAMES}
        self.fog = make_noise(3)
        self.ent = [self.load_entity(i) for i in range(62)]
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
        a = self.ent[0][1]
        ys, xs = np.where(a > .5)
        self.ebox = xs.min(), ys.min(), xs.max(), ys.max()
        g = self.ent[0][0]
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
        d = np.array([[z, 0, W/2*(1 - z) + dx*drift], [0, z, H*.6*(1 - z) + dy*drift], [0, 0, 1]])
        return (d @ m)[:2].astype(np.float32)

    def setup_particles(self):
        r = np.random.default_rng(11)
        x0, y0, x1, y1 = self.ebox
        rel = (yy - y0)/(y1 - y0)
        side = np.abs(xx - (x0 + x1)/2)/((x1 - x0)/2)
        body = self.ent[0][1] > .5
        # each deed owns its part of the body; ragged borders, uniform density
        q = r.normal(0, .05, (H, W))
        legs = body & ((rel + q > .64) | (rel < .13))
        arms = body & ~legs & (((side + q*2 > .55) & (rel + q < .52)) | (rel + q*.5 < .21))
        zone = {"hand": arms, "protect": body & ~legs & ~arms, "summit": legs}
        P = []
        for n in NAMES:
            m = self.ghost_mat(n, MERGE + 1)
            tex, a = warp(self.ghost[n][0], m), warp(self.ghost[n][1], m)
            N = int(76000*zone[n].sum()/body.sum())
            src = np.argwhere(a > .5); w = tex[a > .5] + .08
            src = src[r.choice(len(src), N, p=w/w.sum())] + r.random((N, 2))
            dst = np.argwhere(zone[n]); dst = dst[r.integers(len(dst), size=N)] + r.random((N, 2))
            def order(p):               # row-major in coarse bands keeps neighbours together
                q = np.argsort(p[:, 0]); b = np.empty(N, int); b[q] = np.arange(N)//400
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
        y = p[:, 0]*(1-k) + p[:, 2]*k + arc*(p[:, 6]*16 - 24)
        x = p[:, 1]*(1-k) + p[:, 3]*k + arc*(p[:, 7]*22 + 26*np.sin(p[:, 0]*.02 + t*1.5))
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
        o = int(t*22) % W
        return img + amount*self.fog[:, o:o+W, None]*tint

    def scene(self, k, t):
        n, u = NAMES[k], t - S[k]
        fr = self.clip[n]
        im = fr[min(int(u*FPS), len(fr) - 1, int(LIVE*FPS))]
        z = ZOOM[n][0] + (ZOOM[n][1] - ZOOM[n][0])*ease(u/LIVE)
        bg = grade(warp(im, zoom_mat(n, z)))
        keep = ease(u/.9)*(1 - ease((u - LIVE)/HOLD))
        return bg*keep

    def entity(self, img, t):
        v = ease((t - FORM)/1.5)
        if v <= 0:
            return img
        g, a = self.ent[int(np.clip((t - FORM - 1.5)*FPS*.55, 0, 61))]
        hx, hy, hr = self.head(a)
        on = ease((t - HEAD)/1.1)
        g = np.clip((g - self.elo)/(self.ehi - self.elo), 0, 1)
        d = np.sqrt((xx - hx)**2 + (yy - hy)**2)
        lit = np.exp(-d/(H*.30))*on           # light falling from the head
        rim = np.clip(a - blur(a, 7), 0, 1)*2.2*a
        cloth = (.05 + .13*g)[..., None]*np.array([1.15, 1, .9], np.float32)
        body = cloth + ((.25 + .75*g)*lit*.55)[..., None]*GOLD
        body += (self.inner*(.22 + .10*np.sin(t*1.7)))[..., None]*(COLD*.45 + GOLD*.55)
        body += (rim*(.35 + .5*lit))[..., None]*GOLD
        neck = np.clip((d - hr*.75)/(hr*.5), 0, 1)
        al = (a*(1 - on*(1 - neck))*v)[..., None]
        halo = np.exp(-(((xx - W/2)/(W*.24))**2 + ((yy - H*.48)/(H*.46))**2))[..., None]
        img = img + halo*GOLD*.13*v
        img = img*(1 - al) + body*al
        pulse = 1 + .05*np.sin((t - HEAD)*2.6)
        core = np.clip(1.15 - d/(hr*1.05*pulse), 0, 1)**.6
        glow = np.exp(-(d/(hr*1.9))**2)*.55 + np.exp(-d/(H*.13))*.35
        white = np.clip(1 - d/(hr*.95), 0, 1)[..., None]
        orb = core[..., None]*(GOLD*(1 - .65*white) + .65*white) + glow[..., None]*GOLD
        img = img + on*orb
        return self.firefly(img, t, hx, hy)

    def firefly(self, img, t, hx, hy):
        u = t - FLY
        if u <= 0:
            return img
        for i in range(14):               # short fading tail
            s = max(u - i*.045, 0)
            q = ease(s/3.2)
            x = hx + 235*q + 34*np.sin(s*2.3)*q
            y = hy + 60*q - 70*np.sin(np.pi*q) + 14*np.sin(s*3.7)
            r = 5.0*(1 - i/16)
            d = np.sqrt((xx - x)**2 + (yy - y)**2)
            w = (1 - i/14)**2*ease(u/.5)
            if i == 0:
                img = img + w*(np.clip(1.3 - d/r, 0, 1) + .55*np.exp(-d/16) + .16*np.exp(-d/60))[..., None]*FIREFLY
            else:
                img = img + w*.30*np.exp(-(d/r)**2)[..., None]*FIREFLY
        return img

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
                              "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-crf", "16", "-preset", "fast",
                              "-threads", "2", "-pix_fmt", "yuv420p", sys.argv[4]], stdin=subprocess.PIPE)
        for i in range(a, b):
            p.stdin.write(w.frame(i).tobytes())
        p.stdin.close()
        sys.exit(p.wait())
