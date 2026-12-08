"""Auto edit: koreksi otomatis + slider manual + 'belajar gaya' dari foto hasil edit kamu."""
import numpy as np
import cv2

DEFAULT = {
    'exposure': 0.0,     # EV, -3..3
    'contrast': 0,       # -100..100
    'highlights': 0,     # -100..100 (negatif = selamatkan highlight)
    'shadows': 0,        # -100..100 (positif = angkat bayangan)
    'temperature': 0,    # -100 (biru) .. 100 (kuning)
    'tint': 0,           # -100 (hijau) .. 100 (magenta)
    'vibrance': 0,       # -100..100
    'saturation': 0,     # -100..100
    'clarity': 0,        # -100..100
    'style_strength': 0,  # 0..100, kekuatan gaya yang dipelajari
    'sharpen': 40,       # 0..150, penajaman (seperti Sharpening di Lightroom, default 40)
}


def _lum(rgb):
    return rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722


def auto_params(img_bgr, faces=None):
    """Tebak setelan yang bagus untuk satu foto.

    - Eksposur: kalau ada wajah, patokannya kecerahan WAJAH (bukan seluruh foto), supaya background
      gelap/merah tidak membuat wajah jadi terlalu terang. Koreksi dibuat setengah saja (tidak agresif).
    - Pengaman: eksposur tidak boleh membuat bagian terang (baju putih, wajah) jadi terpotong putih.
    """
    sc = 400 / img_bgr.shape[1]
    small = cv2.resize(img_bgr, (400, max(1, int(img_bgr.shape[0] * sc))), interpolation=cv2.INTER_AREA)
    rgb = small[..., ::-1].astype(np.float32) / 255
    L = _lum(rgb)
    p = dict(DEFAULT)

    def ev_to(cur, target, weight):
        return float(np.log2((target / max(cur, 0.01)) ** 2.2)) * weight

    face_L = None
    if faces:
        x, y, w, h = [int(v * sc) for v in max(faces, key=lambda f: f['box'][2])['box']]
        roi = L[y + h // 5:y + h * 4 // 5, x + w // 5:x + w * 4 // 5]
        if roi.size > 30:
            face_L = float(np.median(roi))

    if face_L is not None:
        # target sedang: kulit gelap tetap terlihat natural, tidak diputihkan
        lo_t, hi_t = 0.40, 0.66   # rentang kecerahan wajah yang dianggap sudah pas
        ev = ev_to(face_L, float(np.clip(face_L, lo_t, hi_t)), 0.85) if not (lo_t <= face_L <= hi_t) else 0.0
    else:
        med = float(np.median(L))
        ev = ev_to(med, 0.45, 0.5)

    # pengaman highlight: 99.5% piksel terang tidak boleh lewat 0.96 setelah dicerahkan
    p995 = float(np.percentile(L, 99.5))
    if ev > 0 and p995 > 0.05:
        ev = min(ev, max(0.0, float(np.log2((0.96 / p995) ** 2.2))))
    p['exposure'] = round(float(np.clip(ev, -1.2, 1.0)), 2)

    # white balance gray-world di area midtone (sebagian saja agar suasana tidak hilang)
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
    mid = (L > 0.15) & (L < 0.85)
    if faces:
        # background berwarna kuat (merah/biru) jangan dianggap warna yang salah: pakai area wajah+baju saja
        x, y, w, h = [int(v * sc) for v in max(faces, key=lambda f: f['box'][2])['box']]
        m2 = np.zeros_like(mid)
        m2[max(0, y):, max(0, x - w // 2):x + w + w // 2] = True
        mid &= m2
    if mid.sum() > 100:
        a = float(lab[..., 1][mid].mean() - 128)
        b = float(lab[..., 2][mid].mean() - 128)
        p['temperature'] = int(np.clip(-b * 0.8, -20, 20))
        p['tint'] = int(np.clip(-a * 0.8, -15, 15))

    # tonal
    hi = float((L > 0.96).mean())
    lo = float((L < 0.06).mean())
    p['highlights'] = int(-np.clip(hi * 400, 0, 60))
    p['shadows'] = int(np.clip(lo * 120, 0, 25))
    std = float(L.std())
    p['contrast'] = int(np.clip((0.22 - std) * 120, -15, 20))

    sat = float((rgb.max(-1) - rgb.min(-1)).mean())
    p['vibrance'] = int(np.clip((0.25 - sat) * 100, 0, 25))
    p['clarity'] = 8
    return p


def _to_lin(x):
    return np.power(np.clip(x, 0, 1), 2.2)


def _to_gamma(x):
    return np.power(np.clip(x, 0, 1), 1 / 2.2)


def apply(img_bgr, p, style=None):
    """Terapkan setelan ke gambar BGR uint8, hasil BGR uint8."""
    q = dict(DEFAULT)
    q.update(p or {})
    rgb = img_bgr[..., ::-1].astype(np.float32) / 255

    # white balance + eksposur di ruang linear
    lin = _to_lin(rgb)
    t, ti = q['temperature'] / 100, q['tint'] / 100
    lin *= np.array([1 + 0.25 * t, 1 - 0.2 * ti, 1 - 0.25 * t], np.float32)
    lin *= 2 ** float(q['exposure'])
    # roll-off lembut supaya highlight tidak terpotong kasar.
    # Dipakai pada kanal TERTERANG lalu semua kanal diskalakan sama -> warna (rona kulit) tetap,
    # dan kurvanya selalu naik (tidak ada bagian terang yang malah jadi gelap).
    k = 0.75
    m = lin.max(axis=2, keepdims=True)
    over = np.maximum(m - k, 0)
    m2 = np.where(m > k, k + (1 - k) * (1 - np.exp(-over / (1 - k))), m)
    lin = lin * (m2 / np.maximum(m, 1e-6))
    rgb = _to_gamma(lin)

    # highlights / shadows / kontras pada luminance
    L = _lum(rgb)
    L2 = L.copy()
    sh, hl = q['shadows'] / 100, q['highlights'] / 100
    if sh:
        L2 = L2 + sh * 0.6 * (1 - L2) ** 3 * L2 ** 0.5 * 1.6
    if hl:
        L2 = L2 + hl * 0.5 * L2 ** 3
    c = q['contrast'] / 100 * 0.45
    if c:
        L2 = L2 + c * 2 * (L2 - L2 ** 2) * (2 * L2 - 1)
    if q['clarity']:
        blur = cv2.GaussianBlur(L2, (0, 0), max(L2.shape) / 80)
        mid = 1 - np.abs(2 * L2 - 1)
        L2 = L2 + q['clarity'] / 100 * 0.7 * (L2 - blur) * mid
    ratio = np.clip(L2, 0, 1.2) / np.maximum(L, 1e-4)
    rgb = rgb * ratio[..., None]

    # vibrance & saturasi
    Y = _lum(rgb)[..., None]
    chroma = rgb - Y
    satnow = (rgb.max(-1) - rgb.min(-1))[..., None]
    v = q['vibrance'] / 100
    s = q['saturation'] / 100
    chroma = chroma * (1 + s) * (1 + v * np.clip(1 - satnow * 1.5, 0, 1))
    rgb = np.clip(Y + chroma, 0, 1)

    out = (rgb[..., ::-1] * 255).astype(np.uint8)
    if style and q['style_strength']:
        out = apply_style(out, style, q['style_strength'] / 100)
    return out


# ---------------- belajar gaya ----------------

def learn_style(images_bgr):
    """Pelajari 'look' dari beberapa foto yang sudah kamu edit (statistik warna LAB + kurva tonal)."""
    means, stds, curves = [], [], []
    for im in images_bgr:
        im = cv2.resize(im, (500, int(500 * im.shape[0] / im.shape[1])), interpolation=cv2.INTER_AREA)
        lab = cv2.cvtColor(im, cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)
        means.append(lab.mean(0))
        stds.append(lab.std(0))
        curves.append(np.percentile(lab[:, 0], np.linspace(0, 100, 33)))
    return {
        'mean': np.mean(means, 0).tolist(),
        'std': np.mean(stds, 0).tolist(),
        'curve': np.mean(curves, 0).tolist(),
        'n': len(images_bgr),
    }


def apply_style(img_bgr, style, strength=0.6):
    lab = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    flat = lab.reshape(-1, 3)
    m, s = flat.mean(0), flat.std(0) + 1e-3
    tm, ts = np.array(style['mean']), np.array(style['std'])
    out = lab.copy()
    # warna (a, b): transfer statistik Reinhard
    for ch in (1, 2):
        out[..., ch] = (lab[..., ch] - m[ch]) * (ts[ch] / s[ch]) + tm[ch]
    # luminance: samakan kurva tonal (histogram matching kasar)
    src_curve = np.percentile(flat[:, 0], np.linspace(0, 100, 33))
    src_curve = np.maximum.accumulate(src_curve + np.arange(33) * 1e-3)
    out[..., 0] = np.interp(lab[..., 0], src_curve, np.array(style['curve']))
    res = cv2.cvtColor(np.clip(out, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)
    return cv2.addWeighted(res, float(strength), img_bgr, 1 - float(strength), 0)


def sharpen(img_bgr, amount=40, scale=1.0):
    """Capture sharpening ala Lightroom: unsharp mask radius kecil pada luminance, dengan 'masking'
    supaya area halus (kulit, langit) tidak ikut berbintik; hanya tepi/detail yang ditajamkan.

    scale: perbandingan ukuran gambar ini terhadap resolusi penuh (preview kecil -> penajaman ringan,
    karena gambar yang diperkecil sudah tampak tajam)."""
    if not amount:
        return img_bgr
    amt = amount / 100 * 1.1
    if scale >= 0.6:
        sigma = 1.0 * scale
    else:
        sigma, amt = 0.6, amt * 0.35
    f = img_bgr.astype(np.float32)
    Y = f[..., 0] * 0.114 + f[..., 1] * 0.587 + f[..., 2] * 0.299
    blur = cv2.GaussianBlur(Y, (0, 0), sigma)
    detail = Y - blur
    gx = cv2.Sobel(blur, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(blur, cv2.CV_32F, 0, 1, ksize=3)
    mask = np.clip((cv2.magnitude(gx, gy) - 6) / 30, 0, 1)
    mask = cv2.GaussianBlur(mask, (0, 0), max(0.8, sigma))
    boost = amt * detail * (0.25 + 0.75 * mask)
    return np.clip(f + boost[..., None], 0, 255).astype(np.uint8)
