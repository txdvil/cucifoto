"""Pisahkan orang dari background lalu ganti warnanya.

Pakai rembg (model AI, unduh ±170 MB sekali saat pertama dipakai) bila terpasang;
kalau tidak ada, pakai GrabCut OpenCV (cukup baik untuk background polos).
"""
import importlib.util
import threading

import cv2
import numpy as np

# rembg diimpor saat pertama dipakai saja (impornya lambat, bikin app lama terbuka)
HAS_REMBG = importlib.util.find_spec('rembg') is not None
rembg = None
_session = None
_lock = threading.Lock()
WARM = threading.Event()  # diset setelah model AI siap (atau gagal / tidak ada)


def engine():
    return 'AI (rembg)' if HAS_REMBG else 'dasar (GrabCut)'


def _rembg_mask(img_bgr):
    global _session, rembg
    with _lock:
        if rembg is None:
            import rembg as _r
            rembg = _r
        if _session is None:
            _session = rembg.new_session('u2net_human_seg')
        rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
        m = rembg.remove(rgb, session=_session, only_mask=True, post_process_mask=False)
    return np.asarray(m).astype(np.float32) / 255


def _grabcut_mask(img_bgr, faces):
    h, w = img_bgr.shape[:2]
    s = min(1.0, 700 / max(h, w))
    small = cv2.resize(img_bgr, (int(w * s), int(h * s))) if s < 1 else img_bgr.copy()
    sh, sw = small.shape[:2]
    mask = np.full((sh, sw), cv2.GC_PR_BGD, np.uint8)
    if faces:
        x, y, fw, fh = [int(v * s) for v in max(faces, key=lambda f: f['box'][2])['box']]
        # perkiraan area badan: dari atas kepala sampai bawah frame, lebar ±3x wajah
        x0, x1 = max(0, x - int(fw * 1.3)), min(sw, x + fw + int(fw * 1.3))
        y0 = max(0, y - int(fh * 0.6))
        mask[y0:, x0:x1] = cv2.GC_PR_FGD
        mask[y:y + fh, x + fw // 6:x + fw - fw // 6] = cv2.GC_FGD  # wajah pasti orang
        mask[min(sh - 1, y + int(fh * 1.6)):, x + fw // 4:x + fw - fw // 4] = cv2.GC_FGD  # badan
    else:
        mask[sh // 8:, sw // 6:sw - sw // 6] = cv2.GC_PR_FGD
    # tepi frame (kecuali bawah) pasti background
    b = max(2, sw // 60)
    mask[:b, :] = cv2.GC_BGD
    mask[:, :b] = cv2.GC_BGD
    mask[:, -b:] = cv2.GC_BGD
    bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    cv2.grabCut(small, mask, None, bgd, fgd, 5, cv2.GC_INIT_WITH_MASK)
    m = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 1.0, 0.0).astype(np.float32)
    m = cv2.GaussianBlur(m, (0, 0), 1.2)
    return cv2.resize(m, (w, h), interpolation=cv2.INTER_LINEAR)


def warmup():
    try:
        if HAS_REMBG:
            _rembg_mask(np.full((64, 64, 3), 128, np.uint8))
    finally:
        WARM.set()


def person_mask(img_bgr, faces=None):
    """Alpha 0..1 (float32) seukuran gambar: 1 = orang."""
    if HAS_REMBG:
        try:
            return _rembg_mask(img_bgr)
        except Exception as e:
            print('rembg gagal, pakai GrabCut:', e)
    return _grabcut_mask(img_bgr, faces or [])


def hex_to_bgr(hx):
    hx = hx.lstrip('#')
    r, g, b = int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)
    return np.array([b, g, r], np.float32)


def replace(img_bgr, alpha, color_hex):
    if alpha.shape[:2] != img_bgr.shape[:2]:
        alpha = cv2.resize(alpha, (img_bgr.shape[1], img_bgr.shape[0]), interpolation=cv2.INTER_LINEAR)
    a = alpha[..., None]
    bg = hex_to_bgr(color_hex)
    fg = img_bgr.astype(np.float32)
    # kurangi "pinggiran" warna background lama di rambut: tarik piksel tepi ke warna baru sedikit
    edge = (a > 0.05) & (a < 0.95)
    fg = np.where(edge, fg * 0.85 + bg * 0.15, fg)
    out = fg * a + bg * (1 - a)
    return np.clip(out, 0, 255).astype(np.uint8)
