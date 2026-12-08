"""Seragam template untuk pas foto.

Pakaian dari satu foto yang rapi (misalnya dasi lurus) dijadikan template, lalu dipasang di foto lain:
- disejajarkan dengan dagu dan diskalakan sesuai lebar wajah tiap orang,
- kepala dan leher tetap asli; di bawah "garis potong" pakaian lama dihapus (diganti warna background)
  lalu diganti template, dengan peralihan halus supaya sambungan di leher tidak terlihat.
"""
import cv2
import numpy as np

CHIN = 1.05      # dagu ≈ 1.05 x tinggi kotak wajah dari atas kotak
TOP = -0.10      # template disimpan mulai sedikit di atas dagu (untuk peralihan)


def make_template(img_bgr, mask, face_box, max_side=2400):
    """Ambil pakaian (orang di bawah dagu) dari foto sumber. Kembalikan (rgba, meta)."""
    H, W = img_bgr.shape[:2]
    if mask.shape[:2] != (H, W):
        mask = cv2.resize(mask, (W, H), interpolation=cv2.INTER_LINEAR)
    x, y, fw, fh = face_box
    chin = y + fh * CHIN
    top = int(max(0, chin + TOP * fh))
    a = mask[top:]
    cols = np.nonzero(a.max(0) > 0.3)[0]
    if len(cols) < 10 or top >= H - 10:
        return None, None
    x0, x1 = int(cols[0]), int(cols[-1]) + 1
    rgba = np.dstack([img_bgr[top:, x0:x1], (a[:, x0:x1] * 255).astype(np.uint8)])
    s = min(1.0, max_side / max(rgba.shape[:2]))
    if s < 1:
        rgba = cv2.resize(rgba, (int(rgba.shape[1] * s), int(rgba.shape[0] * s)), interpolation=cv2.INTER_AREA)
    meta = {'fw': fw * s, 'fh': fh * s, 'ax': (x + fw / 2 - x0) * s, 'ay': (chin - top) * s}
    return rgba, meta


def apply(out_bgr, person_mask, face_box, tpl_rgba, meta, bg_hex, cut=0.35, feather=0.10):
    """Pasang seragam template. face_box & person_mask harus dalam bingkai out_bgr."""
    H, W = out_bgr.shape[:2]
    x, y, fw, fh = face_box
    s = fw / meta['fw']
    tw, th = max(1, int(tpl_rgba.shape[1] * s)), max(1, int(tpl_rgba.shape[0] * s))
    interp = cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC
    tpl = cv2.resize(tpl_rgba, (tw, th), interpolation=interp)
    chin = y + fh * CHIN
    ox = int(round(x + fw / 2 - meta['ax'] * s))
    oy = int(round(chin - meta['ay'] * s))

    # letakkan template di kanvas seukuran foto
    canvas = np.zeros((H, W, 4), np.float32)
    sx0, sy0 = max(0, -ox), max(0, -oy)
    dx0, dy0 = max(0, ox), max(0, oy)
    w_ = min(tw - sx0, W - dx0)
    h_ = min(th - sy0, H - dy0)
    if w_ <= 0 or h_ <= 0:
        return out_bgr
    canvas[dy0:dy0 + h_, dx0:dx0 + w_] = tpl[sy0:sy0 + h_, sx0:sx0 + w_]

    yc = chin + cut * fh
    f = max(2.0, feather * fh)
    rows = np.arange(H, dtype=np.float32)
    ramp = np.clip((rows - (yc - f)) / (2 * f), 0, 1)[:, None]

    res = out_bgr.astype(np.float32)
    bg = np.array([int(bg_hex[5:7], 16), int(bg_hex[3:5], 16), int(bg_hex[1:3], 16)], np.float32)
    if person_mask.shape[:2] != (H, W):
        person_mask = cv2.resize(person_mask, (W, H), interpolation=cv2.INTER_LINEAR)
    ta = canvas[..., 3] / 255
    # 1) tempel seragam: peralihan halus dari pakaian asli ke template di sekitar garis potong
    a = (ta * ramp)[..., None]
    res = res * (1 - a) + canvas[..., :3] * a
    # 2) pakaian lama yang tidak tertutup template (mis. bahu lebih lebar) -> jadi warna background
    ramp2 = np.clip((rows - yc) / f, 0, 1)[:, None]
    erase = (person_mask * ramp2 * (1 - ta))[..., None]
    res = res * (1 - erase) + bg * erase
    return np.clip(res, 0, 255).astype(np.uint8)
