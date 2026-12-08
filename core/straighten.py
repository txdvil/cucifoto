"""Luruskan foto: putar supaya garis mata (atau garis bahu) sejajar horizontal."""
import math

import cv2
import numpy as np

MAX_AUTO = 12.0  # derajat; kemiringan lebih dari ini kemungkinan deteksi salah


def _pupil(gray, box):
    """Cari titik tergelap (pupil) di dalam kotak mata supaya posisinya lebih presisi."""
    x, y, w, h = box
    x0, y0 = int(x + w * 0.15), int(y + h * 0.25)
    roi = gray[y0:int(y + h * 0.85), x0:int(x + w * 0.85)]
    if roi.size < 16:
        return x + w / 2, y + h / 2
    roi = cv2.GaussianBlur(roi, (0, 0), max(1.0, w / 12))
    thr = np.percentile(roi, 12)
    ys, xs = np.nonzero(roi <= thr)
    return x0 + xs.mean(), y0 + ys.mean()


def eye_angle(img_bgr, faces):
    """Sudut (derajat) garis mata wajah terbesar. Positif = mata kanan (di foto) lebih rendah."""
    cands = [f for f in faces if len(f.get('eyes', [])) >= 2]
    if not cands:
        return None
    f = max(cands, key=lambda f: f['box'][2])
    e1, e2 = sorted(f['eyes'][:2], key=lambda e: e[0])
    fx, fy, fw, fh = f['box']
    # kedua mata harus di bagian atas wajah dan cukup berjauhan
    if abs((e2[0] + e2[2] / 2) - (e1[0] + e1[2] / 2)) < fw * 0.25:
        return None
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    (x1, y1), (x2, y2) = _pupil(gray, e1), _pupil(gray, e2)
    a = math.degrees(math.atan2(y2 - y1, x2 - x1))
    return a if abs(a) <= MAX_AUTO else None


def shoulder_angle(mask, faces):
    """Sudut garis bahu dari siluet orang (mask 0..1)."""
    if mask is None or not faces:
        return None
    f = max(faces, key=lambda f: f['box'][2])
    H, W = mask.shape[:2]
    fx, fy, fw, fh = f['box']
    cx = fx + fw / 2
    y_start = int(min(H - 1, fy + fh * 1.15))  # mulai di bawah dagu
    pts = []
    for side in (-1, 1):
        ys = []
        for k in np.linspace(1.2, 1.8, 7):
            x = int(cx + side * k * fw / 1.0 * 0.85)
            if not (0 <= x < W):
                continue
            col = mask[y_start:, x] > 0.5
            idx = np.argmax(col) if col.any() else -1
            if idx > 0:
                ys.append((x, y_start + idx))
        if len(ys) < 3:
            return None
        xs_, ys_ = zip(*ys)
        pts.append((float(np.median(xs_)), float(np.median(ys_))))
    (x1, y1), (x2, y2) = pts
    a = math.degrees(math.atan2(y2 - y1, x2 - x1))
    return a if abs(a) <= MAX_AUTO else None


def rotate(img, angle):
    if not angle:
        return img
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), float(angle), 1.0)
    # Lanczos menjaga detail lebih baik daripada cubic (foto tidak jadi lembut setelah diluruskan)
    interp = cv2.INTER_LANCZOS4 if img.ndim == 3 else cv2.INTER_LINEAR
    return cv2.warpAffine(img, M, (w, h), flags=interp, borderMode=cv2.BORDER_REPLICATE)


def rotate_box(box, angle, shape):
    """Posisi kotak (wajah) setelah foto diputar `angle` derajat di sekitar titik tengah."""
    if not angle:
        return box
    h, w = shape[:2]
    x, y, bw, bh = box
    M = cv2.getRotationMatrix2D((w / 2, h / 2), float(angle), 1.0)
    cx, cy = M @ np.array([x + bw / 2, y + bh / 2, 1.0])
    return (cx - bw / 2, cy - bh / 2, bw, bh)
