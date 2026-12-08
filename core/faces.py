"""Deteksi wajah & mata dengan Haar cascade bawaan OpenCV (tanpa download model)."""
import queue

import cv2

# PENTING: CascadeClassifier OpenCV TIDAK aman dipakai bersamaan oleh beberapa thread
# (bisa error acak "cascadedetect.hpp ... Assertion" bahkan crash). Setiap deteksi meminjam
# satu set pendeteksi dari "kolam" (dipakai bergantian, tidak pernah bersamaan) lalu
# mengembalikannya.
_POOL = queue.LifoQueue()
_PATHS = {
    'face': 'haarcascade_frontalface_default.xml',
    'face_alt': 'haarcascade_frontalface_alt2.xml',
    'eye': 'haarcascade_eye_tree_eyeglasses.xml',
}


def _borrow():
    try:
        return _POOL.get_nowait()
    except queue.Empty:
        return {k: cv2.CascadeClassifier(cv2.data.haarcascades + v) for k, v in _PATHS.items()}


DETECT_SIDE = 900


EYE_WIN = 20  # ukuran jendela minimum model mata OpenCV


def _safe_detect(casc, img, **kw):
    """detectMultiScale yang tidak pernah membuat analisis gagal (OpenCV menolak ukuran yang tidak cocok)."""
    mn = kw.get('minSize', (0, 0))[0]
    mx = kw.get('maxSize', (0, 0))[0]
    if img.size == 0 or min(img.shape[:2]) < EYE_WIN + 2 or (mx and (mx <= EYE_WIN or mx <= mn)):
        return []
    try:
        return casc.detectMultiScale(img, **kw)
    except cv2.error as e:
        print('Deteksi dilewati:', str(e).splitlines()[-1][:120])
        return []


def detect(img_bgr):
    cs = _borrow()
    try:
        return _detect(img_bgr, cs)
    finally:
        _POOL.put(cs)


def _detect(img_bgr, cs):
    """Kembalikan list dict {box:(x,y,w,h), eyes:[(x,y,w,h)...]} dalam koordinat gambar asli."""
    h, w = img_bgr.shape[:2]
    s = min(1.0, DETECT_SIDE / max(h, w))
    small = cv2.resize(img_bgr, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA) if s < 1 else img_bgr
    gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
    min_face = max(40, int(min(gray.shape) * 0.06))
    found = _safe_detect(cs['face'], gray, scaleFactor=1.1, minNeighbors=6, minSize=(min_face, min_face))
    weak = False
    if len(found) == 0:
        # coba lagi: model lain + tepi foto diperluas (wajah yang mepet tepi sering terlewat)
        pad = int(max(gray.shape) * 0.12)
        padded = cv2.copyMakeBorder(gray, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
        for casc, nb in ((cs['face_alt'], 4), (cs['face'], 4)):
            f2 = _safe_detect(casc, padded, scaleFactor=1.08, minNeighbors=nb, minSize=(min_face, min_face))
            if len(f2):
                big = max(f2, key=lambda r: r[2] * r[3])  # ambil satu wajah terbesar saja
                x0, y0 = big[0] - pad, big[1] - pad
                x1, y1 = x0 + big[2], y0 + big[3]
                # potong kotak ke dalam foto (bagian yang jatuh di area tepi tambahan dibuang)
                x0, y0 = max(0, x0), max(0, y0)
                x1, y1 = min(gray.shape[1], x1), min(gray.shape[0], y1)
                if x1 - x0 >= min_face // 2 and y1 - y0 >= min_face // 2:
                    found = [(x0, y0, x1 - x0, y1 - y0)]
                    weak = True  # hasil percobaan kedua: kurang pasti
                    break
    faces = []
    for (x, y, fw, fh) in found:
        roi = gray[y:y + int(fh * 0.6), x:x + fw]
        mn, mx = max(8, fw // 10), fw // 2
        e = _safe_detect(cs['eye'], roi, scaleFactor=1.1, minNeighbors=4, minSize=(mn, mn), maxSize=(mx, mx))
        eyes = sorted([tuple(v) for v in e], key=lambda r: -r[2] * r[3])[:2]
        inv = 1 / s
        faces.append({
            'box': tuple(int(v * inv) for v in (x, y, fw, fh)),
            'eyes': [tuple(int(v * inv) for v in (x + ex, y + ey, ew, eh)) for (ex, ey, ew, eh) in eyes],
            'weak': weak,
        })
    return faces
