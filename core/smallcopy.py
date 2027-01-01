"""Salinan kecil: JPG ringan untuk WhatsApp/web/marketplace foto, dengan data EXIF tetap terjaga.

Foto yang belum diedit tidak perlu melewati pipeline edit: JPEG dibaca langsung pada skala kecil
dan RAW memakai JPEG yang tertanam di filenya, jadi jauh lebih cepat daripada ekspor biasa.
"""
import io
import os

import cv2
import numpy as np
from PIL import Image, ImageCms

from . import loader

try:
    import rawpy
except ImportError:
    rawpy = None

EXIF_IFD, GPS_IFD = 0x8769, 0x8825
# Hanya data yang berguna. MakerNote & thumbnail lama tidak ikut: besar, dan isinya tidak cocok lagi.
KEEP_MAIN = (0x010E, 0x010F, 0x0110, 0x0131, 0x0132, 0x013B, 0x8298)
KEEP_EXIF = (0x829A, 0x829D, 0x8822, 0x8827, 0x8830, 0x8831, 0x8832, 0x9003, 0x9004, 0x9010, 0x9011, 0x9012,
             0x9201, 0x9202, 0x9203, 0x9204, 0x9205, 0x9207, 0x9208, 0x9209, 0x920A, 0x9290, 0x9291, 0x9292,
             0xA402, 0xA403, 0xA404, 0xA405, 0xA406, 0xA430, 0xA431, 0xA432, 0xA433, 0xA434, 0xA435)
# orientasi EXIF -> putaran supaya tegak
_TURN = {2: Image.FLIP_LEFT_RIGHT, 3: Image.ROTATE_180, 4: Image.FLIP_TOP_BOTTOM, 5: Image.TRANSPOSE,
         6: Image.ROTATE_270, 7: Image.TRANSVERSE, 8: Image.ROTATE_90}
_SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB'))


def _raw_thumb(path):
    """(bytes JPEG tertanam, flip) dari file RAW, atau (None, 0)."""
    try:
        with rawpy.imread(path) as raw:
            th = raw.extract_thumb()
            if th.format == rawpy.ThumbFormat.JPEG:
                return bytes(th.data), raw.sizes.flip
    except Exception:
        pass
    return None, 0


def read_exif(path, thumb=None):
    """EXIF foto asli. RAW: dari file RAW-nya sendiri (NEF/ARW/CR2/DNG), lalu dari JPEG tertanam."""
    if not loader.is_raw(path):
        with Image.open(path) as im:
            return im.getexif()
    try:
        ex = Image.Exif()
        with open(path, 'rb') as f:
            ex.load_from_fp(f)
            if ex.get_ifd(EXIF_IFD):   # dibaca selagi file masih terbuka
                ex.get_ifd(GPS_IFD)
                return ex
    except Exception:
        pass
    if thumb is None:
        thumb = _raw_thumb(path)[0]
    if thumb:
        with Image.open(io.BytesIO(thumb)) as im:
            return im.getexif()
    return Image.Exif()


def clean_exif(src, size):
    """EXIF baru (bytes) berisi data pemotretan. Foto sudah diputar tegak, jadi orientasinya 1."""
    def build(with_gps):
        out = Image.Exif()
        for t in KEEP_MAIN:
            if src.get(t) not in (None, ''):
                out[t] = src[t]
        out[0x0112] = 1
        sub = src.get_ifd(EXIF_IFD)
        new = {t: sub[t] for t in KEEP_EXIF if sub.get(t) is not None}
        new[0xA001], new[0xA002], new[0xA003] = 1, size[0], size[1]   # sRGB, lebar, tinggi
        out.get_ifd(EXIF_IFD).update(new)
        gps = src.get_ifd(GPS_IFD) if with_gps else None
        if gps:
            out.get_ifd(GPS_IFD).update(gps)
        return out.tobytes()
    try:
        return build(True)
    except Exception:       # data GPS aneh dari kamera/HP tertentu: jangan sampai semua EXIF hilang
        return build(False)


def to_srgb(im, icc):
    """Ubah warna ke sRGB (mis. dari Adobe RGB/Display P3) supaya tidak kusam di web & HP."""
    if icc:
        try:
            prof = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            if 'srgb' not in ImageCms.getProfileDescription(prof).lower():
                return ImageCms.profileToProfile(im, prof, _SRGB, outputMode='RGB')
        except Exception:
            pass
    return im.convert('RGB') if im.mode != 'RGB' else im


def shrink(im, max_side):
    """Perkecil ke sisi panjang max_side (tidak pernah memperbesar)."""
    w, h = im.size
    s = max_side / max(w, h)
    if s >= 1:
        return im
    size = (max(1, round(w * s)), max(1, round(h * s)))
    return Image.fromarray(cv2.resize(np.asarray(im), size, interpolation=cv2.INTER_AREA))


def _open_small(f, max_side):
    with Image.open(f) as im:
        icc = im.info.get('icc_profile')
        # baca pada skala kecil, tapi sisakan detail untuk diperkecil dengan halus
        s = min(1, max_side * 1.15 / max(im.size))
        im.draft('RGB', (int(im.width * s), int(im.height * s)))
        im.load()
        orient = im.getexif().get(0x0112, 1)
        if im.mode not in ('RGB', 'CMYK', 'L'):
            im = im.convert('RGB')
        if im.mode == 'RGB':
            small = shrink(im, max_side)
            small = to_srgb(small, icc)
        else:
            small = shrink(to_srgb(im, icc), max_side)
        small = small.transpose(_TURN[orient]) if orient in _TURN else small
        return small


def quick(path, max_side):
    """Gambar kecil (PIL RGB) dari foto yang belum diedit. Kembalikan (gambar, thumb) — gambar None
    kalau RAW tidak punya JPEG tertanam yang cukup besar."""
    if not loader.is_raw(path):
        return _open_small(path, max_side), None
    thumb, flip = _raw_thumb(path)
    if not thumb:
        return None, None
    with Image.open(io.BytesIO(thumb)) as im:
        if max(im.size) < max_side:
            return None, thumb
    im = _open_small(io.BytesIO(thumb), max_side)
    if flip in (5, 6) and im.width > im.height:
        im = im.transpose(Image.ROTATE_90 if flip == 5 else Image.ROTATE_270)
    elif flip == 3 and not _has_orientation(thumb):
        im = im.transpose(Image.ROTATE_180)
    return im, thumb


def _has_orientation(data):
    with Image.open(io.BytesIO(data)) as im:
        return im.getexif().get(0x0112, 1) not in (None, 1)


def names(items):
    """Nama file hasil per id. IMG_1.NEF dan IMG_1.JPG di folder yang sama tidak saling menimpa."""
    uses = {}
    for it in items:
        k = os.path.splitext(it['name'])[0].lower()
        uses[k] = uses.get(k, 0) + 1
    out = {}
    for it in items:
        stem, ext = os.path.splitext(it['name'])
        if uses[stem.lower()] > 1:
            stem += '_' + ext[1:].upper()
        out[it['id']] = stem + '.jpg'
    return out


def save(im, dest, quality, exif=None):
    """Tulis lewat file sementara supaya tidak pernah ada JPG setengah jadi. Kembalikan ukuran byte."""
    buf = io.BytesIO()
    kw = {'exif': exif} if exif else {}
    im.info.pop('exif', None)
    im.save(buf, 'JPEG', quality=quality, subsampling=0 if quality >= 90 else 2, optimize=False,
            icc_profile=_SRGB.tobytes(), **kw)
    tmp = dest + '.tmp'
    try:
        with open(tmp, 'wb') as f:
            f.write(buf.getbuffer())
        os.replace(tmp, dest)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    return buf.tell()
