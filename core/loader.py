"""Membaca file foto (JPEG/PNG/TIFF dan RAW kamera) menjadi array BGR uint8."""
import io
import os
from datetime import datetime

import cv2
import numpy as np
from PIL import Image, ImageOps

RAW_EXT = {'.cr2', '.cr3', '.nef', '.nrw', '.arw', '.srf', '.sr2', '.dng', '.raf',
           '.orf', '.rw2', '.pef', '.srw', '.3fr', '.iiq', '.erf', '.kdc', '.mrw', '.x3f'}
IMG_EXT = {'.jpg', '.jpeg', '.jpe', '.jfif', '.png', '.tif', '.tiff', '.webp', '.bmp'}
HEIC_EXT = {'.heic', '.heif', '.hif'}
# file pendamping yang memang bukan foto -> tidak dilaporkan sebagai "dilewati"
SIDECAR_EXT = {'.xmp', '.pp3', '.dop', '.aae', '.thm', '.json', '.txt', '.db', '.ini', '.lrv', '.xml', '.on1', '.cos'}

try:  # foto iPhone/Android (HEIC) — opsional
    from pillow_heif import register_heif_opener
    register_heif_opener()
    IMG_EXT |= HEIC_EXT
    HAS_HEIC = True
except Exception:
    HAS_HEIC = False

try:
    import rawpy
except ImportError:  # RAW tidak didukung tanpa rawpy
    rawpy = None


def is_raw(path):
    return os.path.splitext(path)[1].lower() in RAW_EXT


def scan(folder):
    """Kembalikan (daftar foto, daftar (nama, alasan) file yang dilewati)."""
    out, skipped = [], []
    for name in sorted(os.listdir(folder)):
        full = os.path.join(folder, name)
        if os.path.isdir(full):
            continue
        if name.startswith('.') or name.lower().startswith('template seragam'):
            continue  # file sistem / file template buatan CuciFoto
        ext = os.path.splitext(name)[1].lower()
        if ext in IMG_EXT:
            out.append(full)
        elif ext in RAW_EXT:
            if rawpy is not None:
                out.append(full)
            else:
                skipped.append((name, 'file RAW, tapi pembaca RAW (rawpy) belum terpasang'))
        elif ext in HEIC_EXT:
            skipped.append((name, 'format HEIC (iPhone) — pasang pillow-heif untuk membacanya'))
        elif ext in SIDECAR_EXT:
            continue
        else:
            skipped.append((name, f'format {ext or "(tanpa ekstensi)"} tidak didukung'))
    return out, skipped


def list_images(folder):
    return scan(folder)[0]


def _pil_to_bgr(im):
    im = ImageOps.exif_transpose(im)
    if im.mode != 'RGB':
        im = im.convert('RGB')
    return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)


def _apply_flip(img, flip):
    # flip LibRaw: 3 = 180°, 5 = 90° CCW, 6 = 90° CW
    if flip == 3:
        return cv2.rotate(img, cv2.ROTATE_180)
    if flip == 5:
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    if flip == 6:
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    return img


def resize_max(img, max_side):
    h, w = img.shape[:2]
    s = max_side / max(h, w)
    if s >= 1:
        return img
    return cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)


def load_preview(path, max_side=1600):
    """Cepat: untuk RAW pakai JPEG yang tertanam di file."""
    if is_raw(path):
        with rawpy.imread(path) as raw:
            img = None
            try:
                th = raw.extract_thumb()
                if th.format == rawpy.ThumbFormat.JPEG:
                    img = _pil_to_bgr(Image.open(io.BytesIO(th.data)))
                    # JPEG tertanam kadang sudah diputar lewat EXIF; putar hanya bila masih landscape
                    if raw.sizes.flip in (5, 6) and img.shape[1] > img.shape[0]:
                        img = _apply_flip(img, raw.sizes.flip)
                    elif raw.sizes.flip == 3:
                        img = _apply_flip(img, 3)
                elif th.format == rawpy.ThumbFormat.BITMAP:
                    img = cv2.cvtColor(th.data, cv2.COLOR_RGB2BGR)
            except Exception:
                img = None
            if img is None or max(img.shape[:2]) < 800:
                rgb = raw.postprocess(use_camera_wb=True, half_size=True, output_bps=8)
                img = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        return resize_max(img, max_side)
    with Image.open(path) as im:
        im.draft('RGB', (max_side, max_side))  # decode JPEG lebih cepat
        return resize_max(_pil_to_bgr(im), max_side)


def load_full(path):
    if is_raw(path):
        return develop(path, half=False)
    with Image.open(path) as im:
        return _pil_to_bgr(im)


def capture_time(path):
    """Waktu jepret dari EXIF (JPEG); kalau tidak ada pakai waktu file."""
    if not is_raw(path):
        try:
            with Image.open(path) as im:
                exif = im.getexif()
                val = exif.get_ifd(0x8769).get(36867) or exif.get(306)
                if val:
                    return datetime.strptime(str(val).strip(), '%Y:%m:%d %H:%M:%S').timestamp()
        except Exception:
            pass
    return os.path.getmtime(path)


# ---------------- RAW: preview & ekspor dari proses yang SAMA ----------------
# Preview cepat (JPEG tertanam) warnanya diolah kamera, sedangkan LibRaw menghasilkan warna lain.
# Supaya preview == hasil ekspor, keduanya diproses LibRaw, lalu diberi LUT agar warnanya
# meniru JPEG kamera ("warna seperti kamera").

RAW_FALLBACK = set()  # RAW yang data mentahnya rusak/tidak didukung -> dipakai JPEG tertanamnya


def _embedded_jpeg(path):
    """JPEG yang tertanam di file RAW (biasanya resolusi penuh di Nikon/Sony), atau None."""
    try:
        with rawpy.imread(path) as raw:
            th = raw.extract_thumb()
            if th.format != rawpy.ThumbFormat.JPEG:
                return None
            flip = raw.sizes.flip
        img = _pil_to_bgr(Image.open(io.BytesIO(th.data)))
        if flip in (5, 6) and img.shape[1] > img.shape[0]:
            img = _apply_flip(img, flip)
        elif flip == 3:
            img = _apply_flip(img, 3)
        return img
    except Exception:
        return None


def develop(path, half=True):
    try:
        with rawpy.imread(path) as raw:
            rgb = raw.postprocess(use_camera_wb=True, half_size=half, output_bps=8)
        RAW_FALLBACK.discard(path)
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    except rawpy.LibRawError as e:
        # Data RAW rusak (mis. file tidak tersalin utuh dari kartu) atau format tidak didukung:
        # pakai JPEG tertanam supaya foto tetap bisa diedit & diekspor.
        img = _embedded_jpeg(path)
        if img is None or max(img.shape[:2]) < 1000:
            raise
        if path not in RAW_FALLBACK:
            print(f'RAW tidak bisa dibaca ({e}), pakai JPEG tertanam: {os.path.basename(path)} {img.shape[1]}x{img.shape[0]}')
            RAW_FALLBACK.add(path)
        if half:
            img = cv2.resize(img, (img.shape[1] // 2, img.shape[0] // 2), interpolation=cv2.INTER_AREA)
        return img


def _match_channel(src, ref):
    s_hist = np.bincount(src.ravel(), minlength=256).astype(np.float64)
    r_hist = np.bincount(ref.ravel(), minlength=256).astype(np.float64)
    s_cdf = np.cumsum(s_hist) / s_hist.sum()
    r_cdf = np.cumsum(r_hist) / r_hist.sum()
    lut = np.interp(s_cdf, r_cdf, np.arange(256))
    # haluskan supaya tidak ada banding
    lut = np.convolve(np.pad(lut, 4, mode='edge'), np.ones(9) / 9, mode='valid')
    return np.clip(np.maximum.accumulate(lut), 0, 255).astype(np.uint8)


def _features(rgb):
    """Fitur polinomial warna (input float 0..1, bentuk Nx3)."""
    r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    one = np.ones_like(r)
    return np.stack([r, g, b, r * r, g * g, b * b, r * g, r * b, g * b,
                     r ** 3, g ** 3, b ** 3, one], axis=1)


def _align(src, ref):
    """Sejajarkan hasil LibRaw ke JPEG kamera (bingkainya bisa sedikit beda)."""
    g1 = cv2.cvtColor(ref, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
    g2 = cv2.cvtColor(src, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
    # samakan kecerahan kasar dulu supaya ECC stabil
    g2 = g2 * (g1.mean() / max(g2.mean(), 1e-3))
    warp = np.eye(2, 3, dtype=np.float32)
    for motion in (cv2.MOTION_AFFINE, cv2.MOTION_TRANSLATION):
        try:
            w0 = np.eye(2, 3, dtype=np.float32)
            _, warp = cv2.findTransformECC(g1, g2, w0, motion,
                                           (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-5), None, 5)
            break
        except cv2.error:
            warp = None
    if warp is None:
        return src  # gagal disejajarkan: pakai apa adanya (bingkai biasanya hampir sama)
    return cv2.warpAffine(src, warp, (ref.shape[1], ref.shape[0]),
                          flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REFLECT)


def camera_look(path, developed):
    """Pelajari transformasi warna LibRaw -> JPEG kamera.

    Cara: sejajarkan kedua gambar, lalu cocokkan warna piksel demi piksel dengan polinomial
    (menangkap kurva tonal, saturasi, dan rona sekaligus). Background berwarna dominan tidak lagi
    merusak warna kulit seperti metode histogram per kanal.
    """
    try:
        ref = load_preview(path, 900)
    except Exception:
        return None
    if min(ref.shape[:2]) < 300:
        return None
    src = cv2.resize(developed, (ref.shape[1], ref.shape[0]), interpolation=cv2.INTER_AREA)
    if abs(developed.shape[1] / developed.shape[0] - ref.shape[1] / ref.shape[0]) > 0.03:
        return None
    best = None
    for al in (_align(src, ref), src):   # coba hasil sejajar, lalu tanpa geser; ambil yang paling cocok
        fit = _fit_look(al, ref)
        if fit and (best is None or fit['err'] < best['err']):
            best = fit
        if best and best['err'] < 3:
            break
    return best


def _fit_look(al, ref):
    h, w = ref.shape[:2]
    gray = cv2.cvtColor(ref, cv2.COLOR_BGR2GRAY)
    grad = cv2.magnitude(cv2.Sobel(gray, cv2.CV_32F, 1, 0), cv2.Sobel(gray, cv2.CV_32F, 0, 1))
    ok = (grad < np.percentile(grad, 60))
    ok &= (al.max(2) < 252) & (al.max(2) > 2)   # highlight JPEG ikut dipelajari
    bx, by = int(w * 0.04), int(h * 0.04)
    ok[:by] = ok[-by:] = False
    ok[:, :bx] = ok[:, -bx:] = False
    ys, xs = np.nonzero(ok)
    if len(ys) < 2000:
        return None
    rng = np.random.default_rng(0)
    pick = rng.choice(len(ys), min(60000, len(ys)), replace=False)
    S = al[ys[pick], xs[pick]][:, ::-1].astype(np.float32) / 255   # RGB
    T = ref[ys[pick], xs[pick]][:, ::-1].astype(np.float32) / 255
    # titik jangkar hitam & putih supaya ujung kurva tidak liar
    anchors = np.linspace(0, 1, 11, dtype=np.float32)[:, None].repeat(3, 1)
    S = np.vstack([S, anchors[[0, -1]].repeat(300, 0)])
    T = np.vstack([T, anchors[[0, -1]].repeat(300, 0)])
    X = _features(S)
    wts = np.ones(len(X), np.float32)
    coef = None
    for _ in range(4):  # least squares dengan bobot (abaikan piksel yang tidak cocok/bergeser)
        Xw = X * wts[:, None]
        coef, *_ = np.linalg.lstsq(Xw, T * wts[:, None], rcond=None)
        res = np.abs(X @ coef - T).mean(1)
        wts = 1 / np.maximum(1, res / 0.03)
    err = float(np.median(np.abs(X @ coef - T)) * 255)
    if err > 20:
        return None
    # kurva per kanal yang selalu naik (monoton) sebagai pengaman untuk warna ekstrem
    curves = []
    for c in range(3):
        bins = np.clip((S[:, c] * 255).astype(int), 0, 255)
        sums = np.bincount(bins, weights=T[:, c], minlength=256)
        cnt = np.bincount(bins, minlength=256)
        xs_ = np.nonzero(cnt > 3)[0]
        ys_ = sums[xs_] / cnt[xs_]
        curve = np.interp(np.arange(256), np.r_[0, xs_, 255], np.r_[0, ys_, 1.0])
        curves.append(np.maximum.accumulate(np.clip(curve, 0, 1)).round(4).tolist())
    return {'poly': coef.astype(np.float32).tolist(), 'curves': curves, 'err': round(err, 2), 'v': 3}


def apply_look(img, look):
    if not look:
        return img
    if 'poly' not in look:  # format lama (versi sebelumnya) diabaikan, dihitung ulang
        return img
    coef = np.asarray(look['poly'], np.float32)
    cur = [np.asarray(c, np.float32) for c in look['curves']] if look.get('curves') else None
    h, w = img.shape[:2]
    out = np.empty_like(img)
    step = max(1, 2_000_000 // max(w, 1))  # proses per potongan supaya hemat RAM
    for y0 in range(0, h, step):
        blk = img[y0:y0 + step][..., ::-1].reshape(-1, 3).astype(np.float32) / 255
        res = np.clip(_features(blk) @ coef, 0, 1)
        if cur is not None:
            idx = np.clip((blk * 255).astype(int), 0, 255)
            safe = np.stack([cur[c][idx[:, c]] for c in range(3)], 1)
            d = np.abs(res - safe).max(1, keepdims=True)
            a = np.clip((d - 0.10) / 0.12, 0, 1)   # makin menyimpang, makin pakai kurva aman
            res = res * (1 - a) + safe * a
        out[y0:y0 + step] = (res * 255 + 0.5).astype(np.uint8).reshape(-1, w, 3)[..., ::-1]
    return out
