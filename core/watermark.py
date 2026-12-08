"""Watermark teks dan/atau logo (PNG transparan)."""
import os

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

DEFAULT = {
    'enabled': False,
    'text': '',
    'logo': '',            # path file PNG/JPG
    'position': 'br',      # tl, tc, tr, c, bl, bc, br, tile, full (logo seluas foto, apa adanya)
    'opacity': 60,         # 0..100
    'size': 18,            # lebar watermark, % dari lebar foto
    'color': '#ffffff',
    'pasfoto': False,      # ikut dipasang di pas foto?
}

_FONT_CANDIDATES = [
    'C:/Windows/Fonts/segoeuib.ttf', 'C:/Windows/Fonts/arialbd.ttf',
    '/System/Library/Fonts/Supplemental/Arial Bold.ttf', '/Library/Fonts/Arial Bold.ttf',
    '/System/Library/Fonts/Helvetica.ttc',
    '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
]
_logo_cache = {}


def _font(px):
    for f in _FONT_CANDIDATES:
        if os.path.exists(f):
            try:
                return ImageFont.truetype(f, px)
            except Exception:
                pass
    return ImageFont.load_default(size=px)


def _load_logo(path):
    st = os.path.getmtime(path)
    if _logo_cache.get(path, (None,))[0] != st:
        _logo_cache[path] = (st, Image.open(path).convert('RGBA'))
    return _logo_cache[path][1]


def _stamp(width_px, wm):
    """Bangun gambar watermark RGBA dengan lebar ±width_px."""
    parts = []
    if wm.get('logo') and os.path.exists(wm['logo']):
        try:
            parts.append(_load_logo(wm['logo']))
        except Exception as e:
            print('Logo watermark gagal dibuka:', e)
    text = (wm.get('text') or '').strip()
    if text:
        size = 200
        f = _font(size)
        bbox = ImageDraw.Draw(Image.new('RGBA', (1, 1))).textbbox((0, 0), text, font=f)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        pad = size // 8
        im = Image.new('RGBA', (tw + pad * 2, th + pad * 2), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        c = wm.get('color', '#ffffff').lstrip('#')
        rgb = tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
        shadow = (0, 0, 0, 110) if sum(rgb) > 380 else (255, 255, 255, 110)
        d.text((pad - bbox[0] + 4, pad - bbox[1] + 4), text, font=f, fill=shadow)
        d.text((pad - bbox[0], pad - bbox[1]), text, font=f, fill=rgb + (255,))
        parts.append(im)
    if not parts:
        return None
    # logo di atas teks
    w = max(p.width for p in parts)
    scaled = [p.resize((w, max(1, int(p.height * w / p.width))), Image.LANCZOS) for p in parts]
    gap = w // 20
    stamp = Image.new('RGBA', (w, sum(p.height for p in scaled) + gap * (len(scaled) - 1)), (0, 0, 0, 0))
    yy = 0
    for p in scaled:
        stamp.alpha_composite(p, (0, yy))
        yy += p.height + gap
    h = max(1, int(stamp.height * width_px / stamp.width))
    return stamp.resize((max(1, int(width_px)), h), Image.LANCZOS)


def _apply_full(img_bgr, wm):
    """Logo dipasang seluas foto apa adanya (untuk watermark yang sudah dibuat sesuai rasio foto)."""
    path = wm.get('logo')
    if not path or not os.path.exists(path):
        return img_bgr
    try:
        logo = _load_logo(path)
    except Exception as e:
        print('Logo watermark gagal dibuka:', e)
        return img_bgr
    H, W = img_bgr.shape[:2]
    lr, ir = logo.width / logo.height, W / H
    if abs(lr - ir) / ir <= 0.04:          # rasio sama: tarik pas seluas foto
        size, pos = (W, H), (0, 0)
    else:                                   # rasio beda: muat utuh di tengah, tidak terdistorsi
        s = min(W / logo.width, H / logo.height)
        size = (max(1, int(logo.width * s)), max(1, int(logo.height * s)))
        pos = ((W - size[0]) // 2, (H - size[1]) // 2)
    layer = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    layer.paste(logo.resize(size, Image.LANCZOS), pos)
    a = np.asarray(layer).astype(np.float32)
    a[..., 3] *= wm.get('opacity', 100) / 100
    base = Image.fromarray(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)).convert('RGBA')
    out = Image.alpha_composite(base, Image.fromarray(a.astype(np.uint8), 'RGBA')).convert('RGB')
    return cv2.cvtColor(np.asarray(out), cv2.COLOR_RGB2BGR)


def apply(img_bgr, wm):
    if not wm or not wm.get('enabled'):
        return img_bgr
    if wm.get('position') == 'full':
        return _apply_full(img_bgr, wm)
    H, W = img_bgr.shape[:2]
    stamp = _stamp(W * wm.get('size', 18) / 100, wm)
    if stamp is None:
        return img_bgr
    op = wm.get('opacity', 60) / 100
    base = Image.fromarray(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)).convert('RGBA')
    layer = Image.new('RGBA', base.size, (0, 0, 0, 0))
    sw, sh = stamp.size
    m = int(min(W, H) * 0.03)
    pos = wm.get('position', 'br')
    if pos == 'tile':
        rot = stamp.rotate(30, expand=True, resample=Image.BICUBIC)
        stepx, stepy = int(rot.width * 1.6), int(rot.height * 1.8)
        for row, yy in enumerate(range(-rot.height, H + rot.height, max(1, stepy))):
            off = (stepx // 2) * (row % 2)
            for xx in range(-rot.width + off, W + rot.width, max(1, stepx)):
                layer.paste(rot, (xx, yy), rot)
    else:
        xs = {'l': m, 'c': (W - sw) // 2, 'r': W - sw - m}
        ys = {'t': m, 'm': (H - sh) // 2, 'b': H - sh - m}
        key = {'c': 'mc'}.get(pos, pos)
        vy, hx = key[0], key[1]
        layer.paste(stamp, (xs[hx], ys[vy]), stamp)
    a = np.asarray(layer).astype(np.float32)
    a[..., 3] *= op
    layer = Image.fromarray(a.astype(np.uint8), 'RGBA')
    out = Image.alpha_composite(base, layer).convert('RGB')
    return cv2.cvtColor(np.asarray(out), cv2.COLOR_RGB2BGR)
