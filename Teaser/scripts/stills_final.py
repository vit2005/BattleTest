import cv2, numpy as np
from matte import matte, frame
J = {"hand": ("clips/hand_5362180.mp4", 5.52, (560, 120, 1600, 1000)),
     "protect": ("clips/protect_4321977.mp4", 8.92, (470, 120, 1200, 1078)),
     "summit": ("clips/summit_34725585.mp4", 9.12, (680, 130, 1080, 700)),
     "entity": ("clips/entity_8680224.mp4", 0.8, (1060, 110, 1660, 1060))}
tiles = []
for n, (p, t, b) in J.items():
    im = frame(p, t); a = matte(im, b)
    cv2.imwrite(f"out/hd_{n}_rgb.png", im); cv2.imwrite(f"out/hd_{n}_a.png", (a*255).astype(np.uint8))
    v = im*a[..., None] + np.array([60, 0, 60])*(1-a[..., None])
    tiles.append(cv2.resize(v.astype(np.uint8), (960, 540)))
cv2.imwrite("out/hd_mattes.jpg", np.vstack([np.hstack(tiles[:2]), np.hstack(tiles[2:])]))
