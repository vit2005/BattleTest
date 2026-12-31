"""Soundtrack: the game's own music and sounds plus a synthesised wind bed."""
import subprocess, wave, numpy as np
R = "D:/Projects/BattleTest/BattleTest2026/Assets/_Project/"
SR, DUR = 48000, 30.0
N = int(SR*DUR); T = np.arange(N)/SR
HIT = 21.9                      # the head lights up; the track's swell sits at 16.8 s
out = np.zeros((N, 2))

def load(p, pitch=1.0):
    af = f"asetrate={int(48000*pitch)},aresample=48000" if pitch != 1 else "anull"
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", R + p, "-ac", "2", "-ar", str(SR), "-af", "aresample=48000," + af,
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2).astype(float)

def put(x, at, db):
    i = int(at*SR); n = min(len(x), N - i)
    out[i:i+n] += x[:n]*10**(db/20)

env = lambda *p: np.interp(T, [a for a, _ in p], [b for _, b in p])
# wind: band-limited noise with slow gusts, slightly different per ear
rng = np.random.default_rng(5); f = np.fft.rfftfreq(N, 1/SR)
band = 1/(1 + (f/420)**2)*(f/(f + 90))
for ch in (0, 1):
    w = np.fft.irfft(np.fft.rfft(rng.normal(size=N))*band, N); w /= w.std()
    out[:, ch] += w*(.6 + .4*np.sin(T*.9 + ch)*np.sin(T*.37))*env((0, 0), (1.2, .020), (17.5, .020), (20.5, .006), (28, .006), (30, 0))
m = load("Music/after_battle.mp3")
bed = np.zeros((N, 2)); i = int((HIT - 16.8)*SR); bed[i:] = m[:N - i]
out += bed*env((0, 1.5), (12, 1.35), (18, 1.1), (21.5, 1.0), (28.2, 1.0), (29.85, 0), (30, 0))[:, None]
arrive = load("Resources/Audio/arrive.wav")
for t, db in ((4.55, 1), (10.55, 0), (16.55, 1)):
    put(arrive, t, db)
put(load("Resources/Audio/disperse.wav"), 18.3, -2)
put(load("Resources/Audio/revive.wav"), 20.25, -4)
put(load("Resources/Audio/guide.wav", 2**(1/12)), 22.85, 0)
put(load("Resources/Audio/guide.wav", 2**(1/12)), 26.75, -5)
print("raw peak", round(float(np.abs(out).max()), 2))
with wave.open("work/hd/mix_raw.wav", "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
    w.writeframes((np.clip(out/max(1, np.abs(out).max()/.98), -1, 1)*32767).astype("<i2").tobytes())
