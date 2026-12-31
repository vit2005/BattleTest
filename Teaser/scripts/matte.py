"""Person matting: u2net_human_seg on a crop, refined with a guided filter."""
import cv2, numpy as np, onnxruntime as ort

_S = None
def session(threads=4):
    global _S
    if _S is None:
        o = ort.SessionOptions(); o.intra_op_num_threads = threads
        _S = ort.InferenceSession("models/u2net_human_seg.onnx", o, providers=["CPUExecutionProvider"])
    return _S

def guided(I, p, r, eps):
    b = lambda x: cv2.boxFilter(x, -1, (2*r+1, 2*r+1))
    mI, mp = b(I), b(p)
    a = (b(I*p) - mI*mp) / (b(I*I) - mI*mI + eps)
    return b(a)*I + b(mp - a*mI)

def matte(bgr, box, r=6, eps=1e-3):
    """box = x0,y0,x1,y1 in pixels. Returns a float32 alpha of full frame size."""
    x0, y0, x1, y1 = box
    c = bgr[y0:y1, x0:x1]
    s = cv2.resize(c, (320, 320), interpolation=cv2.INTER_AREA)[:, :, ::-1].astype(np.float32)
    s = s / max(s.max(), 1e-6)
    s = (s - np.array([.485, .456, .406], np.float32)) / np.array([.229, .224, .225], np.float32)
    ses = session()
    m = ses.run(None, {ses.get_inputs()[0].name: s.transpose(2, 0, 1)[None]})[0][0, 0]
    m = (m - m.min()) / (m.max() - m.min() + 1e-6)
    m = cv2.resize(m, (x1-x0, y1-y0), interpolation=cv2.INTER_CUBIC).astype(np.float32)
    g = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
    m = np.clip(guided(g, m, r, eps), 0, 1)
    m = np.clip((m - .25) / .5, 0, 1)
    out = np.zeros(bgr.shape[:2], np.float32); out[y0:y1, x0:x1] = m
    return out

def frame(path, t):
    v = cv2.VideoCapture(path); f = v.get(cv2.CAP_PROP_FPS)
    v.set(cv2.CAP_PROP_POS_FRAMES, round(t*f)); ok, im = v.read(); assert ok
    return im
