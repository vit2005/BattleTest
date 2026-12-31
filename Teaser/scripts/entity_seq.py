import cv2, sys, numpy as np, matte
k, n = int(sys.argv[1]), int(sys.argv[2]); matte.session(2)
v = cv2.VideoCapture("clips/entity_8680224.mp4")
for i in range(62):
    ok, im = v.read()
    if i % n == k:
        a = matte.matte(im, (1060, 110, 1660, 1060))
        cv2.imwrite(f"work/ent/{i:03d}.png", np.dstack([im, (a*255).astype(np.uint8)])[100:1070, 1050:1670])
