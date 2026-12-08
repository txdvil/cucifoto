"""Retouch wajah otomatis: haluskan kulit, hapus noda/jerawat kecil, cerahkan mata."""
import numpy as np
import cv2

from . import faces as facedet

DEFAULT = {'enabled': False, 'smooth': 50, 'blemish': True, 'eyes': 30}


def _skin_mask(img, face_boxes):
    h, w = img.shape[:2]
    ycc = cv2.cvtColor(img, cv2.COLOR_BGR2YCrCb)
    skin = cv2.inRange(ycc, (0, 133, 77), (255, 180, 135))
    area = np.zeros((h, w), np.uint8)
    for (x, y, fw, fh) in face_boxes:
        cx, cy = x + fw // 2, y + int(fh * 0.55)
        cv2.ellipse(area, (cx, cy), (int(fw * 0.62), int(fh * 0.85)), 0, 0, 360, 255, -1)
        # sertakan leher
        cv2.ellipse(area, (cx, y + int(fh * 1.25)), (int(fw * 0.4), int(fh * 0.4)), 0, 0, 360, 255, -1)
    m = cv2.bitwise_and(skin, area)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    return m


def _feature_mask(img, faces, fw):
    """Garis kuat (alis, bibir, gigi, lubang hidung, rambut) yang tidak boleh dihaluskan."""
    gray = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (0, 0), max(1.0, fw / 200))
    edges = cv2.Canny(gray, 30, 80)
    k = max(3, int(fw / 45))
    edges = cv2.dilate(edges, np.ones((k, k), np.uint8))
    for f in faces:
        x, y, w, h = f['box']
        # mulut
        cv2.ellipse(edges, (x + w // 2, y + int(h * 0.8)), (int(w * 0.22), int(h * 0.11)), 0, 0, 360, 255, -1)
    return edges


def _protect_features(mask, faces):
    """Jangan haluskan mata."""
    for f in faces:
        for (ex, ey, ew, eh) in f['eyes']:
            cv2.ellipse(mask, (ex + ew // 2, ey + eh // 2), (int(ew * 0.75), int(eh * 0.8)), 0, 0, 360, 0, -1)
    return mask


def _remove_blemishes(img, mask, face_w):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    k = max(5, int(face_w / 18) | 1)
    bg = cv2.medianBlur(gray, k)
    diff = cv2.subtract(bg, gray)            # titik lebih gelap dari sekitarnya
    red = cv2.subtract(img[..., 2], img[..., 1])
    red_bg = cv2.medianBlur(red, k)
    reddiff = cv2.subtract(red, red_bg)      # titik lebih merah (jerawat)
    spots = ((diff > 14) | (reddiff > 18)).astype(np.uint8) * 255
    spots = cv2.bitwise_and(spots, mask)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(spots)
    max_area = (face_w / 14) ** 2
    keep = np.zeros_like(spots)
    for i in range(1, n):
        a = stats[i, cv2.CC_STAT_AREA]
        if 3 <= a <= max_area:
            keep[lab == i] = 255
    if not keep.any():
        return img
    keep = cv2.dilate(keep, np.ones((3, 3), np.uint8), iterations=2)
    return cv2.inpaint(img, keep, max(3, k // 2), cv2.INPAINT_TELEA)


def apply(img_bgr, opts, faces=None):
    o = dict(DEFAULT)
    o.update(opts or {})
    if not o['enabled']:
        return img_bgr
    faces = faces if faces is not None else facedet.detect(img_bgr)
    if not faces:
        return img_bgr
    out = img_bgr.copy()
    boxes = [f['box'] for f in faces]
    fw = max(b[2] for b in boxes)

    mask = _protect_features(_skin_mask(out, boxes), faces)
    features = _feature_mask(out, faces, fw)
    mask = cv2.bitwise_and(mask, cv2.bitwise_not(features))

    if o['blemish']:
        er = max(3, int(fw / 40))
        safe = cv2.erode(mask, np.ones((er, er), np.uint8))
        out = _remove_blemishes(out, safe, fw)

    s = o['smooth'] / 100
    if s > 0:
        d = int(np.clip(fw / 30, 5, 15))
        smooth = cv2.bilateralFilter(out, d, 15 + 25 * s, d)
        # kembalikan tekstur pori supaya tidak seperti plastik
        texture = out.astype(np.float32) - cv2.GaussianBlur(out, (0, 0), max(1.0, fw / 300)).astype(np.float32)
        smooth = np.clip(smooth.astype(np.float32) + texture * 0.6, 0, 255)
        feather = cv2.GaussianBlur(mask, (0, 0), max(2, fw / 50)).astype(np.float32)[..., None] / 255
        a = feather * (0.85 * s)
        out = (out.astype(np.float32) * (1 - a) + smooth * a).astype(np.uint8)

    e = o['eyes'] / 100
    if e > 0:
        emask = np.zeros(out.shape[:2], np.uint8)
        for f in faces:
            for (ex, ey, ew, eh) in f['eyes']:
                cv2.ellipse(emask, (ex + ew // 2, ey + eh // 2), (int(ew * 0.35), int(eh * 0.22)), 0, 0, 360, 255, -1)
        if emask.any():
            emask = cv2.GaussianBlur(emask, (0, 0), max(1.5, fw / 60)).astype(np.float32)[..., None] / 255
            lab = cv2.cvtColor(out, cv2.COLOR_BGR2LAB).astype(np.float32)
            lab[..., 0] = np.clip(lab[..., 0] * (1 + 0.25 * e) + 6 * e, 0, 255)
            bright = cv2.cvtColor(lab.astype(np.uint8), cv2.COLOR_LAB2BGR).astype(np.float32)
            sharp = cv2.addWeighted(bright, 1 + 0.6 * e, cv2.GaussianBlur(bright, (0, 0), 1.5), -0.6 * e, 0)
            out = (out.astype(np.float32) * (1 - emask) + sharp * emask).clip(0, 255).astype(np.uint8)
    return out
