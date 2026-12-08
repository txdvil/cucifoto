"""Culling otomatis: ketajaman, eksposur, mata tertutup, dan duplikat/burst."""
import numpy as np
import cv2

from . import faces as facedet


def _lap_var(gray):
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def dhash(img_bgr, size=8):
    g = cv2.resize(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY), (size + 1, size), interpolation=cv2.INTER_AREA)
    bits = (g[:, 1:] > g[:, :-1]).flatten()
    return int(''.join('1' if b else '0' for b in bits), 2)


def face_signature(img_bgr, box):
    """Sidik wajah sederhana (16x16 abu-abu, dinormalisasi) untuk membedakan orang yang berbeda."""
    x, y, w, h = box
    H, W = img_bgr.shape[:2]
    x0, y0 = max(0, int(x + w * 0.15)), max(0, int(y + h * 0.15))
    x1, y1 = min(W, int(x + w * 0.85)), min(H, int(y + h * 0.95))
    roi = cv2.cvtColor(img_bgr[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    if roi.size < 100:
        return None
    v = cv2.resize(cv2.equalizeHist(roi), (16, 16), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
    v = (v - v.mean()) / (v.std() + 1e-6)
    return [round(float(t), 2) for t in v]


def face_corr(a, b):
    if not a or not b:
        return None
    return float(np.dot(np.asarray(a), np.asarray(b)) / len(a))


def hamming(a, b):
    return bin(a ^ b).count('1')


def analyze(img_bgr):
    """Analisis satu foto (pakai preview ±1600px). Hasil mentah, belum dinilai relatif ke folder."""
    h, w = img_bgr.shape[:2]
    s = 1000 / max(h, w)
    work = cv2.resize(img_bgr, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA) if s < 1 else img_bgr
    gray = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY)

    sharp_global = _lap_var(gray)
    # ketajaman bagian paling tajam (subjek), grid 4x4
    gh, gw = gray.shape[0] // 4, gray.shape[1] // 4
    tiles = [_lap_var(gray[r * gh:(r + 1) * gh, c * gw:(c + 1) * gw]) for r in range(4) for c in range(4)]
    sharp_peak = float(np.percentile(tiles, 90))

    try:
        all_faces = facedet.detect(img_bgr)
    except Exception as e:  # deteksi wajah gagal tidak boleh menggagalkan analisis foto
        print('Deteksi wajah gagal:', e)
        all_faces = []
    # wajah 'lemah' (deteksi ulang) tidak dipakai untuk menilai mata/ketajaman, hanya untuk crop
    fs = [f for f in all_faces if not f.get('weak')]
    face_sharp = []
    closed = 0
    for f in fs:
        x, y, fw, fh = f['box']
        roi = cv2.cvtColor(img_bgr[y:y + fh, x:x + fw], cv2.COLOR_BGR2GRAY)
        if roi.size:
            roi = cv2.resize(roi, (200, int(200 * fh / max(fw, 1))))
            face_sharp.append(_lap_var(roi))
        # hanya nilai mata untuk wajah yang cukup besar
        if fw >= 90 and len(f['eyes']) < 2:
            closed += 1
    big_faces = [f for f in fs if f['box'][2] >= 90]

    mean = float(gray.mean()) / 255
    hi = float((gray >= 250).mean())
    lo = float((gray <= 5).mean())

    return {
        'sharp': max(sharp_global, sharp_peak),
        'face_sharp': max(face_sharp) if face_sharp else None,
        'faces': len(fs),
        'big_faces': len(big_faces),
        'eyes_closed': closed,
        'brightness': mean,
        'clip_hi': hi,
        'clip_lo': lo,
        'hash': dhash(img_bgr),
        'face_sig': face_signature(img_bgr, max(fs, key=lambda f: f['box'][2])['box']) if fs else None,
        # posisi wajah dinormalisasi 0..1 supaya bisa dipakai di resolusi apa pun
        'face_list': [{
            'box': [f['box'][0] / w, f['box'][1] / h, f['box'][2] / w, f['box'][3] / h],
            'eyes': [[e[0] / w, e[1] / h, e[2] / w, e[3] / h] for e in f['eyes']],
        } for f in all_faces],
    }


def faces_at(analysis, shape):
    """Ubah face_list ternormalisasi ke koordinat piksel untuk gambar berukuran shape."""
    h, w = shape[:2]
    conv = lambda r: (int(r[0] * w), int(r[1] * h), int(r[2] * w), int(r[3] * h))
    return [{'box': conv(f['box']), 'eyes': [conv(e) for e in f['eyes']]} for f in analysis.get('face_list', [])]


def score_folder(items, dup_threshold=10, burst_seconds=8.0):
    """items: list dict berisi 'analysis' dan 'time'. Mengisi score, rating, status, reasons, group."""
    if not items:
        return
    med = float(np.median([it['analysis']['sharp'] for it in items])) or 1.0
    fvals = [it['analysis']['face_sharp'] for it in items if it['analysis']['face_sharp']]
    fmed = float(np.median(fvals)) if fvals else 0.0

    for it in items:
        a = it['analysis']
        reasons = []
        sv = a['sharp']
        rel = sv / med
        sharp_score = float(np.clip(np.log2(max(rel, 1e-3)) / 2 + 0.6, 0, 1))  # 0..1
        blurry = sv < 40 or rel < 0.35
        if a['face_sharp'] and fmed and len(fvals) >= 3 and a['face_sharp'] < 0.3 * fmed:
            blurry = True
            reasons.append('wajah blur')
        elif blurry:
            reasons.append('blur')

        exp_score = 1.0
        if a['clip_hi'] > 0.08 or a['brightness'] > 0.85:
            reasons.append('terlalu terang')
            exp_score = 0.3 if a['clip_hi'] > 0.2 else 0.6
        elif a['clip_lo'] > 0.25 or a['brightness'] < 0.12:
            reasons.append('terlalu gelap')
            exp_score = 0.3 if a['brightness'] < 0.07 else 0.6

        eye_score = 1.0
        if a['eyes_closed'] and a['big_faces']:
            reasons.append('mata tertutup?')
            eye_score = 1 - a['eyes_closed'] / a['big_faces']

        face_bonus = 0.1 if a['faces'] else 0.0
        score = 100 * (0.55 * sharp_score + 0.2 * exp_score + 0.2 * eye_score + face_bonus * 0.5)
        it['score'] = round(float(np.clip(score, 0, 100)), 1)
        it['reasons'] = reasons
        it['hard_reject'] = blurry or exp_score <= 0.3 or eye_score == 0

    # --- grupkan duplikat / burst ---
    # Hanya foto BERURUTAN yang dibandingkan (tidak berantai ke seluruh sesi), dan wajah harus
    # orang yang sama. Penting untuk sesi foto sekolah: background & pose semua siswa mirip.
    order = sorted(range(len(items)), key=lambda i: (items[i]['time'], items[i]['name']))
    times = [items[i]['time'] for i in order]
    time_ok = len(set(round(t) for t in times)) > max(2, len(times) // 3)  # waktu jepret bisa dipercaya?
    group_id = [-1] * len(items)
    gid = -1
    prev = None
    for i in order:
        dup = False
        if prev is not None:
            a, b = items[prev]['analysis'], items[i]['analysis']
            d = hamming(a['hash'], b['hash'])
            fc = face_corr(a.get('face_sig'), b.get('face_sig'))
            same_face = fc is None or fc >= 0.80
            if time_ok and abs(items[i]['time'] - items[prev]['time']) <= burst_seconds:
                dup = d <= dup_threshold + 4 and same_face
            else:
                dup = d <= 5 and (fc is None or fc >= 0.90)
        if not dup:
            gid += 1
        group_id[i] = gid
        prev = i

    groups = {}
    for i, g in enumerate(group_id):
        groups.setdefault(g, []).append(i)
    for g, members in groups.items():
        best = max(members, key=lambda k: items[k]['score'])
        for k in members:
            it = items[k]
            it['group'] = g
            it['group_size'] = len(members)
            it['group_best'] = (k == best)
            if len(members) > 1 and k != best:
                it['reasons'].append('duplikat')

    for it in items:
        dup_loser = it['group_size'] > 1 and not it['group_best']
        it['status'] = 'reject' if (it['hard_reject'] or dup_loser) else 'pick'
        sc = it['score']
        it['rating'] = 5 if sc >= 85 else 4 if sc >= 70 else 3 if sc >= 55 else 2 if sc >= 40 else 1
        if it['status'] == 'reject':
            it['rating'] = min(it['rating'], 2)
