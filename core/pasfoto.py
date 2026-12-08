"""Crop & pas foto.

Ketentuan (mengacu unggah pasfoto SNPMB): rasio 3:4 portrait, kepala utuh tidak terpotong,
wajah jelas, badan tegak, JPG, minimal 300x400 px, maksimal 10 MB.
Hasil dibuat pada 600 DPI supaya juga pas saat dicetak.
"""
import cv2
import numpy as np

DPI = 600
SIZES = {  # lebar x tinggi (cm)
    '3x4': (3, 4),
    '2x3': (2, 3),
    '4x6': (4, 6),
}


def px_size(size):
    w_cm, h_cm = SIZES[size]
    return round(w_cm / 2.54 * DPI), round(h_cm / 2.54 * DPI)


def ratio(size):
    w, h = SIZES[size]
    return w / h


def auto_crop(face_box, shape, size):
    """Hitung kotak crop (ternormalisasi x,y,w,h) dari posisi wajah."""
    H, W = shape[:2]
    x, y, fw, fh = face_box
    r = ratio(size)
    # kotak Haar ≈ alis s/d dagu. Kepala penuh (termasuk rambut) ≈ 1.55x tinggi kotak.
    head_top = y - 0.45 * fh
    head_h = fh * 1.55
    frame_h = head_h / 0.50          # kepala ±50% tinggi foto, bahu dan dada terlihat
    top = head_top - 0.10 * frame_h  # ruang kosong di atas kepala ±10%
    frame_w = frame_h * r
    cx = x + fw / 2

    # kalau frame lebih besar dari foto, kecilkan (kepala jadi sedikit lebih besar)
    scale = min(1.0, W / frame_w, H / frame_h)
    frame_w *= scale
    frame_h *= scale
    left = cx - frame_w / 2
    top = head_top - 0.10 * frame_h if scale < 1 else top
    left = float(np.clip(left, 0, W - frame_w))
    top = float(np.clip(top, 0, H - frame_h))
    return [left / W, top / H, frame_w / W, frame_h / H]


def apply_crop(img, crop):
    if not crop:
        return img
    H, W = img.shape[:2]
    x0 = int(round(crop[0] * W))
    y0 = int(round(crop[1] * H))
    x1 = int(round((crop[0] + crop[2]) * W))
    y1 = int(round((crop[1] + crop[3]) * H))
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(W, max(x1, x0 + 1)), min(H, max(y1, y0 + 1))
    return img[y0:y1, x0:x1]


def finalize(img, size, native=True):
    """Ukuran akhir pas foto.

    native=True  : resolusi asli hasil crop, TIDAK diperkecil; hanya dirapikan supaya rasionya tepat.
    native=False : diubah ke ukuran cetak standar 600 DPI (mis. 3x4 = 709x945 px).
    """
    if not native:
        w, h = px_size(size)
        interp = cv2.INTER_AREA if img.shape[1] > w else cv2.INTER_CUBIC
        return cv2.resize(img, (w, h), interpolation=interp)
    H, W = img.shape[:2]
    # rasio PERSIS: lebar & tinggi kelipatan angka rasio (3:4 -> 3k x 4k), potong sisa 1-3 piksel di tepi
    a, b = SIZES[size]
    from math import gcd
    g = gcd(a, b)
    a, b = a // g, b // g
    k = min(W // a, H // b)
    nw, nh = a * k, b * k
    x0, y0 = (W - nw) // 2, (H - nh) // 2
    return img[y0:y0 + nh, x0:x0 + nw]


def dpi_for(img, size):
    """DPI supaya file tercetak tepat sesuai ukuran cm-nya (mis. 3 cm lebar)."""
    w_cm = SIZES[size][0]
    return max(72, round(img.shape[1] / (w_cm / 2.54)))


def relative_to_face(crop, face_box, shape):
    """Simpan posisi crop relatif terhadap wajah (dalam satuan tinggi wajah)."""
    H, W = shape[:2]
    x, y, fw, fh = face_box
    cx, cy, cw, ch = crop[0] * W, crop[1] * H, crop[2] * W, crop[3] * H
    return {'dx': (cx - (x + fw / 2)) / fh, 'dy': (cy - y) / fh, 'w': cw / fh, 'h': ch / fh}


def from_relative(rel, face_box, shape):
    """Terapkan posisi relatif ke wajah di foto lain -> ukuran kepala & posisi sama."""
    H, W = shape[:2]
    x, y, fw, fh = face_box
    cw, ch = rel['w'] * fh, rel['h'] * fh
    cx = x + fw / 2 + rel['dx'] * fh
    cy = y + rel['dy'] * fh
    # kalau melebihi foto: perkecil (rasio tetap) lalu geser masuk
    s = min(1.0, W / cw, H / ch)
    if s < 1:
        mx, my = x + fw / 2, y + fh / 2
        cx, cy = mx + (cx - mx) * s, my + (cy - my) * s
        cw, ch = cw * s, ch * s
    cx = float(np.clip(cx, 0, W - cw))
    cy = float(np.clip(cy, 0, H - ch))
    return [cx / W, cy / H, cw / W, ch / H]
