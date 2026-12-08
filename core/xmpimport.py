"""Baca XMP dari Lightroom / Aftershoot / Camera Raw: rating, label, crop + sudut.

Format Lightroom:
- xmp:Rating 0..5, -1 = reject; xmp:Label = nama label warna.
- crs:CropLeft/Top/Right/Bottom (0..1) dihitung terhadap piksel SEBELUM orientasi (rotasi EXIF)
  diterapkan; kotak itu diputar di sekitar titik tengahnya sebesar crs:CropAngle.
"""
import math
import os
import re
import xml.etree.ElementTree as ET

import cv2
import numpy as np
from PIL import Image

NS = {
    'x': 'adobe:ns:meta/',
    'rdf': 'http://www.w3.org/1999/02/22-rdf-syntax-ns#',
    'xmp': 'http://ns.adobe.com/xap/1.0/',
    'crs': 'http://ns.adobe.com/camera-raw-settings/1.0/',
    'tiff': 'http://ns.adobe.com/tiff/1.0/',
}


def find_sidecar(path):
    """foto.xmp atau foto.NEF.xmp (huruf besar/kecil bebas)."""
    folder, name = os.path.split(path)
    stem = os.path.splitext(name)[0].lower()
    wanted = {stem + '.xmp', name.lower() + '.xmp'}
    try:
        for f in os.listdir(folder):
            if f.lower() in wanted:
                return os.path.join(folder, f)
    except OSError:
        pass
    return None


def _xmp_text(path):
    side = find_sidecar(path)
    if side:
        with open(side, 'rb') as f:
            return f.read().decode('utf-8', 'ignore'), side
    if os.path.splitext(path)[1].lower() in ('.jpg', '.jpeg', '.tif', '.tiff', '.dng'):
        with open(path, 'rb') as f:
            data = f.read(4 * 1024 * 1024)  # XMP tertanam ada di awal file
        m = re.search(rb'<x:xmpmeta.*?</x:xmpmeta>', data, re.S)
        if m:
            return m.group(0).decode('utf-8', 'ignore'), 'tertanam'
    return None, None


def _value(desc, ns, key):
    v = desc.get(f'{{{NS[ns]}}}{key}')
    if v is None:
        el = desc.find(f'{ns}:{key}', NS)
        if el is not None and el.text:
            v = el.text.strip()
    return v


def read(path):
    """Kembalikan dict {rating, label, crop:{l,t,r,b,angle}, orientation, source} atau None."""
    text, source = _xmp_text(path)
    if not text:
        return None
    m = re.search(r'<x:xmpmeta.*?</x:xmpmeta>', text, re.S)
    if not m:
        return None
    try:
        root = ET.fromstring(m.group(0))
    except ET.ParseError:
        return None
    rdf = root.find('rdf:RDF', NS)
    if rdf is None:
        return None
    out = {'source': source}
    # hanya rdf:Description tingkat atas (snapshot/history di dalamnya diabaikan)
    for desc in rdf.findall('rdf:Description', NS):
        r = _value(desc, 'xmp', 'Rating')
        if r is not None and 'rating' not in out:
            try:
                out['rating'] = int(round(float(r)))
            except ValueError:
                pass
        lb = _value(desc, 'xmp', 'Label')
        if lb and 'label' not in out:
            out['label'] = lb
        o = _value(desc, 'tiff', 'Orientation')
        if o and 'orientation' not in out:
            try:
                out['orientation'] = int(o)
            except ValueError:
                pass
        vals = {k: _value(desc, 'crs', k) for k in ('CropLeft', 'CropTop', 'CropRight', 'CropBottom', 'CropAngle', 'HasCrop')}
        if vals['CropLeft'] is not None and 'crop' not in out and (vals['HasCrop'] or 'true').lower() != 'false':
            try:
                c = {k: float(vals[n]) for k, n in (('l', 'CropLeft'), ('t', 'CropTop'), ('r', 'CropRight'), ('b', 'CropBottom'))}
                c['angle'] = float(vals['CropAngle'] or 0)
                full = c['l'] <= 0.001 and c['t'] <= 0.001 and c['r'] >= 0.999 and c['b'] >= 0.999
                if not (full and abs(c['angle']) < 0.01) and c['r'] > c['l'] and c['b'] > c['t']:
                    out['crop'] = c
            except ValueError:
                pass
    return out if len(out) > 1 else None


def file_orientation(path, is_raw, rawpy_mod=None):
    """Orientasi EXIF (1,3,6,8) file aslinya."""
    if is_raw and rawpy_mod is not None:
        try:
            with rawpy_mod.imread(path) as raw:
                return {3: 3, 5: 8, 6: 6}.get(raw.sizes.flip, 1)
        except Exception:
            return 1
    try:
        with Image.open(path) as im:
            return int(im.getexif().get(274, 1) or 1)
    except Exception:
        return 1


def _orient_point(x, y, W0, H0, o):
    """Titik piksel di gambar SEBELUM orientasi -> sesudah orientasi."""
    if o == 3:
        return W0 - x, H0 - y
    if o == 6:   # diputar 90° searah jarum jam
        return H0 - y, x
    if o == 8:   # diputar 90° berlawanan jarum jam
        return y, W0 - x
    if o == 2:
        return W0 - x, y
    if o == 4:
        return x, H0 - y
    if o == 5:
        return y, x
    if o == 7:
        return H0 - y, W0 - x
    return x, y


def to_pilah(crop, oriented_shape, orientation=1):
    """Ubah crop Lightroom ke format CuciFoto: (angle, [x, y, w, h] ternormalisasi).

    CuciFoto memutar seluruh foto `angle` derajat di sekitar titik tengah foto, lalu memotong
    kotak lurus. Hasilnya sama dengan kotak miring Lightroom.
    """
    H, W = oriented_shape[:2]
    if orientation in (5, 6, 7, 8):
        W0, H0 = H, W
    else:
        W0, H0 = W, H
    l, t, r, b = crop['l'] * W0, crop['t'] * H0, crop['r'] * W0, crop['b'] * H0
    cx, cy = (l + r) / 2, (t + b) / 2
    hw, hh = (r - l) / 2, (b - t) / 2
    a = math.radians(-crop['angle'])
    ca, sa = math.cos(a), math.sin(a)
    corners = []
    for dx, dy in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)):  # TL, TR, BR, BL
        px = cx + dx * ca - dy * sa
        py = cy + dx * sa + dy * ca
        corners.append(_orient_point(px, py, W0, H0, orientation))
    (x0, y0), (x1, y1), (x2, y2), _ = corners
    angle = math.degrees(math.atan2(y1 - y0, x1 - x0))
    w = math.hypot(x1 - x0, y1 - y0)
    h = math.hypot(x2 - x1, y2 - y1)
    # setelah orientasi 90°, sisi 'atas' kotak bisa jadi sisi samping: normalkan ke -45..45 derajat
    k = round(angle / 90)
    angle -= 90 * k
    if k % 2:
        w, h = h, w
    ccx = sum(p[0] for p in corners) / 4
    ccy = sum(p[1] for p in corners) / 4
    M = cv2.getRotationMatrix2D((W / 2, H / 2), angle, 1.0)
    nx, ny = M @ np.array([ccx, ccy, 1.0])
    x = float(np.clip((nx - w / 2) / W, 0, 1))
    y = float(np.clip((ny - h / 2) / H, 0, 1))
    return round(angle, 3), [x, y, float(min(w / W, 1 - x)), float(min(h / H, 1 - y))]
