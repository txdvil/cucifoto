"""CuciFoto — culling, auto edit & retouch foto, jalan lokal di komputer.

Jalankan:  python app.py
"""
import json
import os
import socket
import sys
import threading
import time
import webbrowser
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import cv2
from flask import Flask, Response, jsonify, request, send_from_directory

import numpy as np
from PIL import Image

from core import autoedit, background, culling, loader, pasfoto, retouch, smallcopy, watermark
from core import faces as facedet
from core import straighten, uniform, xmpimport

VERSION = '1.32'
BASE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=os.path.join(BASE, 'static'))

STATE = {
    'folder': None,
    'items': [],          # list dict
    'style': None,        # gaya hasil belajar
    'watermark': dict(watermark.DEFAULT),
    'camera_look': True,  # RAW: tiru warna JPEG kamera
    'pas_native': True,   # pas foto: resolusi asli (rasio saja), bukan 600 DPI
    'uniform': None,      # meta template seragam {'fw','fh','ax','ay','cut','src','ver'}
    'cancel': False,
    'last_export': None,
    'skipped': [],        # [(nama file, alasan)] file yang tidak bisa dibaca
    'progress': {'task': None, 'done': 0, 'total': 0, 'message': ''},
}
LOCK = threading.RLock()
PREVIEW_CACHE = OrderedDict()   # id -> BGR 1600px
CACHE_MAX = 40
MASK_CACHE = OrderedDict()      # id -> alpha orang (float32)
TPL_CACHE = {}
WORKERS = max(1, (os.cpu_count() or 2) - 1)
THUMB_SEM = threading.Semaphore(2)


# ---------------- util ----------------

def work_dir():
    d = os.path.join(STATE['folder'], '.pilahfoto')
    os.makedirs(os.path.join(d, 'thumbs'), exist_ok=True)
    return d


def save_project():
    if not STATE['folder']:
        return
    data = {'items': STATE['items'], 'style': STATE['style'], 'watermark': STATE['watermark'],
            'camera_look': STATE['camera_look'], 'uniform': STATE['uniform'], 'pas_native': STATE['pas_native']}
    tmp = os.path.join(work_dir(), 'project.json.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f)
    os.replace(tmp, os.path.join(work_dir(), 'project.json'))


def get_item(iid):
    for it in STATE['items']:
        if it['id'] == iid:
            return it
    return None


def mark_edit(it):
    """Tandai foto sudah diedit + catat waktunya (untuk urutan 'Terakhir diedit')."""
    it['edited'] = True
    it['edited_at'] = time.time()


# ---------------- undo / redo ----------------
EDIT_FIELDS = ('status', 'rating', 'params', 'retouch', 'crop', 'bg', 'pasfoto', 'edited', 'angle', 'straighten', 'uniform', 'label')
UNDO, REDO = [], []
UNDO_MAX = 150
_last_push = {'key': None, 't': 0.0}


def _snap(it):
    return {k: json.loads(json.dumps(it.get(k))) for k in EDIT_FIELDS}


def push_undo(items, label, key=None):
    """Simpan kondisi SEBELUM perubahan. key: gabungkan perubahan beruntun (geser slider) jadi satu langkah."""
    now = time.time()
    if key and _last_push['key'] == key and now - _last_push['t'] < 2.0:
        _last_push['t'] = now
        return
    _last_push.update(key=key, t=now)
    UNDO.append({'label': label, 'items': {it['id']: _snap(it) for it in items}})
    del UNDO[:-UNDO_MAX]
    REDO.clear()


def _swap(src, dst):
    entry = src.pop()
    back = {}
    for iid, snap in entry['items'].items():
        it = get_item(int(iid))
        if it:
            back[iid] = _snap(it)
            it.update(json.loads(json.dumps(snap)))
            if it.get('edited'):
                it['edited_at'] = time.time()
    dst.append({'label': entry['label'], 'items': back})
    _last_push['key'] = None
    return entry


def faces_for(it, shape):
    """Wajah dalam bingkai yang sama dengan gambar kerja (untuk RAW: hasil LibRaw)."""
    if it.get('faces_dev') is not None:
        return culling.faces_at({'face_list': it['faces_dev']}, shape)
    return culling.faces_at(it['analysis'], shape)


def look_for(it, img):
    """Untuk RAW: terapkan 'warna seperti kamera' (sama persis di preview dan ekspor)."""
    if loader.is_raw(it['path']) and STATE['camera_look']:
        return loader.apply_look(img, it.get('cam'))
    return img


def base_preview(it):
    """Gambar kerja ±1600px. RAW diproses LibRaw (sama dengan ekspor), bukan JPEG tertanam."""
    iid = it['id']
    with LOCK:
        if iid in PREVIEW_CACHE:
            PREVIEW_CACHE.move_to_end(iid)
            return PREVIEW_CACHE[iid]
    if loader.is_raw(it['path']):
        dev = loader.develop(it['path'], half=True)
        if (it.get('cam') or {}).get('v', 0) < 3:  # belum ada / format lama / dulu gagal -> hitung ulang
            it['cam'] = loader.camera_look(it['path'], dev) or {'failed': True, 'v': 3}
        img = loader.resize_max(dev, 1600)
    else:
        img = loader.load_preview(it['path'], 1600)
    if it.get('faces_dev') is None:
        h, w = img.shape[:2]
        it['faces_dev'] = [{'box': [f['box'][0] / w, f['box'][1] / h, f['box'][2] / w, f['box'][3] / h],
                            'eyes': [[e[0] / w, e[1] / h, e[2] / w, e[3] / h] for e in f['eyes']]}
                           for f in facedet.detect(img)]
    with LOCK:
        PREVIEW_CACHE[iid] = img
        while len(PREVIEW_CACHE) > CACHE_MAX:
            PREVIEW_CACHE.popitem(last=False)
    return img


def file_sig(it):
    """Identitas file (nama+ukuran+waktu ubah) supaya cache tidak tertukar bila urutan foto berubah."""
    import hashlib
    try:
        st = os.stat(it['path'])
        raw = f"{it['path']}|{st.st_size}|{int(st.st_mtime)}"
    except OSError:
        raw = it['path']
    return hashlib.md5(raw.encode('utf-8', 'ignore')).hexdigest()[:12]


def get_mask(it):
    """Alpha orang, dihitung sekali di resolusi preview lalu disimpan."""
    iid = it['id']
    if iid in MASK_CACHE:
        MASK_CACHE.move_to_end(iid)
        return MASK_CACHE[iid]
    path = os.path.join(work_dir(), 'masks', f'{file_sig(it)}.png')
    if os.path.exists(path):
        m = cv2.imread(path, cv2.IMREAD_GRAYSCALE).astype(np.float32) / 255
    else:
        img = base_preview(it)
        m = background.person_mask(look_for(it, img), faces_for(it, img.shape))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        cv2.imwrite(path, (m * 255).astype(np.uint8))
    MASK_CACHE[iid] = m
    while len(MASK_CACHE) > CACHE_MAX:
        MASK_CACHE.popitem(last=False)
    return m


def main_face(it, img):
    """Wajah terbesar, dalam bingkai SETELAH foto diluruskan."""
    fs = faces_for(it, img.shape)
    if not fs:
        return None
    box = max(fs, key=lambda f: f['box'][2])['box']
    return straighten.rotate_box(box, it.get('angle') or 0, img.shape)


def measure_angle(it, mode):
    img = base_preview(it)
    fs = faces_for(it, img.shape)
    if mode == 'eyes':
        return straighten.eye_angle(look_for(it, img), fs)
    if mode == 'shoulders':
        return straighten.shoulder_angle(get_mask(it), fs)
    return None


def apply_straighten(it, mode):
    """Set sudut otomatis. Kembalikan True kalau berhasil. Pas foto ikut di-crop ulang."""
    if mode == 'none':
        it['angle'], it['straighten'] = 0, None
    else:
        ang = measure_angle(it, mode)
        if ang is None:
            return False
        it['angle'], it['straighten'] = round(ang, 2), mode
    if it.get('pasfoto'):
        img = base_preview(it)
        face = main_face(it, img)
        if face:
            it['crop'] = pasfoto.auto_crop(face, img.shape, it['pasfoto'])
    mark_edit(it)
    return True


def template_rgba():
    u = STATE['uniform']
    path = os.path.join(work_dir(), 'uniform_template.png')
    if not u or not os.path.exists(path):
        return None
    if TPL_CACHE.get('ver') != u.get('ver'):
        TPL_CACHE['img'] = cv2.imread(path, cv2.IMREAD_UNCHANGED)
        TPL_CACHE['ver'] = u.get('ver')
    return TPL_CACHE['img']


def mask_in_frame(it, shape):
    """Mask orang seukuran gambar kerja, ikut diputar sesuai luruskan."""
    m = cv2.resize(get_mask(it), (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)
    if it.get('angle'):
        m = straighten.rotate(m, it['angle'])
    return m


def apply_uniform(it, out):
    tpl = template_rgba()
    face = main_face(it, out)
    if tpl is None or face is None:
        return out
    u = STATE['uniform']
    return uniform.apply(out, mask_in_frame(it, out.shape), face, tpl, u, it['bg'], u.get('cut', 0.35))


def work_scale(it, img):
    """Perkiraan ukuran gambar kerja terhadap resolusi penuh foto aslinya."""
    full = it.get('full_w')
    if not full:
        try:
            if loader.is_raw(it['path']):
                with loader.rawpy.imread(it['path']) as raw:
                    s = raw.sizes
                    full = s.width if s.flip not in (5, 6) else s.height
            else:
                with Image.open(it['path']) as im:
                    full = im.size[0] if im.getexif().get(274, 1) not in (5, 6, 7, 8) else im.size[1]
            it['full_w'] = int(full)
        except Exception:
            return 0.3
    return img.shape[1] / full


def render(it, img, crop=True, final=False):
    """Urutan: retouch -> edit warna -> ganti background -> crop -> ukuran pas foto -> watermark."""
    out = look_for(it, img)
    out = retouch.apply(out, it.get('retouch'), faces_for(it, img.shape))
    out = autoedit.apply(out, it.get('params'), STATE['style'])
    if it.get('bg'):
        out = background.replace(out, get_mask(it), it['bg'])
    if it.get('angle'):
        out = straighten.rotate(out, it['angle'])
    if it.get('uniform') and it.get('bg') and STATE['uniform']:
        out = apply_uniform(it, out)
    if crop:
        out = pasfoto.apply_crop(out, it.get('crop'))
        if final and it.get('pasfoto'):
            out = pasfoto.finalize(out, it['pasfoto'], STATE['pas_native'])
        # penajaman di akhir (setelah putar/crop/ubah ukuran), seperti Lightroom
        sh = (it.get('params') or {}).get('sharpen', autoedit.DEFAULT['sharpen'])
        out = autoedit.sharpen(out, sh, 1.0 if final else work_scale(it, img))
        wm = STATE['watermark']
        if wm.get('enabled') and (not it.get('pasfoto') or wm.get('pasfoto')):
            out = watermark.apply(out, wm)
    return out


def jpeg(img, q=88):
    ok, buf = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, q])
    return Response(buf.tobytes(), mimetype='image/jpeg', headers={'Cache-Control': 'no-store'})


def public(it):
    keys = ('id', 'name', 'score', 'rating', 'status', 'reasons', 'group', 'group_size', 'group_best',
            'params', 'retouch', 'edited', 'crop', 'bg', 'pasfoto', 'angle', 'straighten', 'uniform', 'label',
            'edited_at')
    # 'cam' & 'faces_dev' tidak dikirim ke UI
    d = {k: it.get(k) for k in keys}
    a = it['analysis']
    d['faces'] = a['faces']
    d['ekey'] = edit_key(it) if it.get('edited') else ''
    cam = it.get('cam')
    d['cam_status'] = None if not loader.is_raw(it['path']) or cam is None else ('gagal' if cam.get('failed') else cam.get('err'))
    d['eyes_closed'] = a['eyes_closed']
    return d


# ---------------- analisis ----------------

XMP_DEFAULT = {'rating': True, 'crop': True, 'zero': 'keep'}


def apply_xmp(it, opts):
    """Terapkan rating/label/crop dari XMP. Kembalikan 1 kalau ada yang diterapkan."""
    x = it.get('xmp')
    if not x:
        return 0
    done = 0
    if opts.get('rating', True):
        if x.get('label'):
            it['label'] = x['label']
        r = x.get('rating')
        if r is not None:
            if r < 0:
                it['status'] = 'reject'
            elif r >= 1:
                it['rating'], it['status'] = r, 'pick'
            elif opts.get('zero') == 'reject':
                it['status'] = 'reject'
            done = 1
    if opts.get('crop', True) and x.get('crop'):
        shape = it.get('shape')
        if not shape:
            shape = list(loader.load_preview(it['path'], 1000).shape[:2])
            it['shape'] = shape
        o = x.get('orientation') or xmpimport.file_orientation(it['path'], loader.is_raw(it['path']), loader.rawpy)
        angle, crop = xmpimport.to_pilah(x['crop'], shape, o)
        it['angle'] = angle if abs(angle) >= 0.01 else 0
        it['straighten'] = 'manual' if it['angle'] else None
        it['crop'], it['pasfoto'] = crop, None
        mark_edit(it)
        done = 1
    return done


def save_skipped():
    try:
        with open(os.path.join(work_dir(), 'skipped.json'), 'w', encoding='utf-8') as f:
            json.dump(STATE['skipped'], f)
    except Exception:
        pass


def analyze_file(idx, p):
    """Analisis satu file. Kembalikan item baru, atau None (alasan dicatat di STATE['skipped'])."""
    try:
        img = loader.load_preview(p, 1600)
        th = loader.resize_max(img, 420)
        cv2.imwrite(os.path.join(work_dir(), 'thumbs', f'{idx}.jpg'), th, [cv2.IMWRITE_JPEG_QUALITY, 80])
        a = culling.analyze(img)
        res = {'id': idx, 'name': os.path.basename(p), 'path': p, 'time': loader.capture_time(p),
               'analysis': a, 'params': dict(autoedit.DEFAULT), 'retouch': dict(retouch.DEFAULT),
               'edited': False, 'shape': list(img.shape[:2])}
        try:
            res['xmp'] = xmpimport.read(p)
        except Exception as e:
            print('XMP gagal dibaca:', p, e)
        return res
    except Exception as e:  # file rusak, RAW kamera terlalu baru, file belum selesai disalin, dsb
        print('Gagal:', p, e)
        msg = ' '.join(str(e).split())[:160] or type(e).__name__
        mod = type(e).__module__ or ''
        if 'rawpy' in mod or 'LibRaw' in type(e).__name__:
            reason = 'file RAW rusak/terpotong (belum selesai disalin?) atau kameranya belum dikenali pembaca RAW — ' + msg
        elif isinstance(e, (OSError, ValueError)) and 'identify' in msg:
            reason = 'bukan file gambar yang valid / file rusak — ' + msg
        else:
            reason = 'error saat menganalisis (bukan masalah file) — ' + msg
        with LOCK:
            STATE['skipped'].append([os.path.basename(p), 'gagal dibuka — ' + reason, path_sig(p), VERSION])
        return None


def path_sig(p):
    try:
        st = os.stat(p)
        return f'{st.st_size}-{int(st.st_mtime)}'
    except OSError:
        return ''


FILE_TIMEOUT = 120  # detik; file yang lebih lama dari ini dilewati supaya proses tidak macet


def _analyze_many(pairs):
    """Analisis banyak file paralel. File yang macet (rusak / drive lambat) dilewati setelah
    FILE_TIMEOUT detik dan jatahnya dipakai file berikutnya, jadi proses tidak pernah tertahan.
    Nama file yang sedang diproses ditampilkan di progress bar."""
    from collections import deque
    prog = STATE['progress']
    pending = deque(pairs)
    running = {}   # thread -> (path, waktu mulai, wadah hasil)
    out = []
    try:
        while pending or running:
            if STATE['cancel']:
                break
            while pending and len(running) < WORKERS:
                idx, p = pending.popleft()
                box = {}
                th = threading.Thread(target=lambda b=box, i=idx, pp=p: b.__setitem__('r', analyze_file(i, pp)),
                                      daemon=True)
                th.start()
                running[th] = (p, time.time(), box)
            time.sleep(0.05)
            for th, (p, t0, box) in list(running.items()):
                if not th.is_alive():
                    if box.get('r'):
                        out.append(box['r'])
                elif time.time() - t0 > FILE_TIMEOUT:
                    print('Terlalu lama, dilewati:', p)
                    with LOCK:
                        STATE['skipped'].append([os.path.basename(p),
                                                 f'terlalu lama dibuka (lebih dari {FILE_TIMEOUT // 60} menit) '
                                                 '— file mungkin rusak, sangat besar, atau drive-nya lambat', path_sig(p),
                                                 VERSION])
                else:
                    continue
                del running[th]  # thread macet dibiarkan berjalan di latar (daemon), jatahnya dipakai file lain
                with LOCK:
                    prog['done'] += 1
            prog['current'] = ', '.join(os.path.basename(v[0]) for v in running.values())[:80]
    finally:
        prog['current'] = ''
    return out


def _finish_msg(prefix, n_xmp):
    msg = prefix
    if n_xmp:
        msg += f' · {n_xmp} foto memakai rating/crop dari XMP'
    if STATE['skipped']:
        msg += f' · {len(STATE["skipped"])} file dilewati (klik untuk detail)'
    return msg


def analyze_worker(folder):
    paths, skipped = loader.scan(folder)
    STATE['skipped'] = [list(s) for s in skipped]
    STATE['cancel'] = False
    STATE['progress'].update(task='analisis', done=0, total=len(paths), message='Menganalisis foto...')
    items = _analyze_many(list(enumerate(paths)))
    culling.score_folder(items)
    n_xmp = 0
    for it in items:  # XMP dari Lightroom/Aftershoot menimpa hasil penilaian otomatis
        if it.get('xmp'):
            n_xmp += apply_xmp(it, XMP_DEFAULT)
    with LOCK:
        STATE['items'] = items
        save_project()
        save_skipped()
        done = f'Dibatalkan — {len(items)} foto sempat dianalisis' if STATE['cancel'] else f'Selesai: {len(items)} foto'
        STATE['progress'].update(task=None, message=_finish_msg(done, n_xmp))


def folder_changes():
    """(path baru yang belum ada di proyek, item yang filenya sudah tidak ada)."""
    paths, _ = loader.scan(STATE['folder'])
    known = {os.path.normcase(it['path']) for it in STATE['items']}
    # file yang dulu gagal/macet tidak dihitung "baru" lagi, kecuali filenya berubah (mis. selesai disalin)
    # (versi aplikasi berbeda = dicoba lagi, siapa tahu sudah diperbaiki)
    failed = {s[0]: s[2] for s in STATE['skipped']
              if (s[1].startswith('gagal') or s[1].startswith('terlalu lama')) and len(s) >= 4 and s[3] == VERSION}
    new = [p for p in paths if os.path.normcase(p) not in known
           and not (os.path.basename(p) in failed and failed[os.path.basename(p)] == path_sig(p))]
    gone = [it for it in STATE['items'] if not os.path.exists(it['path'])]
    return new, gone


def refresh_worker(retry=False):
    """Perbarui folder: analisis foto BARU saja; edit & status foto lama tidak disentuh."""
    import copy
    prog = STATE['progress']
    STATE['cancel'] = False
    if retry:  # tombol "Coba buka lagi": lupakan catatan gagal
        STATE['skipped'] = [s for s in STATE['skipped'] if not (s[1].startswith('gagal') or s[1].startswith('terlalu lama'))]
    new_paths, gone = folder_changes()
    # catatan file gagal dipertahankan (untuk file yang masih ada & tidak berubah); format tak didukung dihitung ulang
    _, unsupported = loader.scan(STATE['folder'])
    keep = []
    for s in STATE['skipped']:
        if s[1].startswith('gagal') or s[1].startswith('terlalu lama'):
            p = os.path.join(STATE['folder'], s[0])
            if os.path.exists(p) and len(s) >= 4 and s[3] == VERSION and s[2] == path_sig(p):
                keep.append(s)
    STATE['skipped'] = [list(s) for s in unsupported] + keep
    todo = new_paths
    prog.update(task='perbarui', done=0, total=len(todo), message='Memeriksa foto baru...')
    # nomor baru selalu di atas nomor tertinggi (termasuk foto yang dihapus) supaya Undo tidak salah sasaran
    next_id = max([it['id'] for it in STATE['items']] + [-1]) + 1
    with LOCK:
        gone_ids = {it['id'] for it in gone}
        STATE['items'] = [it for it in STATE['items'] if it['id'] not in gone_ids]
        for iid in gone_ids:
            PREVIEW_CACHE.pop(iid, None)
            MASK_CACHE.pop(iid, None)
    new_items = _analyze_many([(next_id + k, p) for k, p in enumerate(todo)])
    n_xmp = 0
    if new_items:
        with LOCK:
            # nilai ulang seluruh folder di salinan (skor relatif & grup duplikat), lalu terapkan:
            # foto baru dapat status/rating/skor; foto lama hanya info grup duplikatnya yang diperbarui
            allc = copy.deepcopy(STATE['items']) + new_items
            culling.score_folder(allc)
            byid = {it['id']: it for it in allc}
            new_ids = {it['id'] for it in new_items}
            for it in STATE['items']:
                c = byid[it['id']]
                for k in ('group', 'group_size', 'group_best'):
                    it[k] = c[k]
            for it in new_items:
                if it.get('xmp'):
                    n_xmp += apply_xmp(it, XMP_DEFAULT)
            STATE['items'] = sorted(STATE['items'] + new_items, key=lambda it: it['name'].lower())
    with LOCK:
        save_project()
        save_skipped()
        parts = []
        if new_items:
            parts.append(f'{len(new_items)} foto baru ditambahkan')
        if gone:
            parts.append(f'{len(gone)} foto yang sudah dihapus dari folder dikeluarkan')
        done = ('Diperbarui: ' + ', '.join(parts)) if parts else 'Tidak ada foto baru'
        if STATE['cancel']:
            done = 'Pembaruan dibatalkan'
        prog.update(task=None, message=_finish_msg(done, n_xmp))


@app.post('/api/refresh')
def api_refresh():
    if not STATE['folder']:
        return jsonify(error='Belum ada folder yang dibuka'), 400
    if STATE['progress']['task']:
        return jsonify(error='Masih ada proses berjalan'), 409
    retry = bool((request.json or {}).get('retry'))
    threading.Thread(target=refresh_worker, args=(retry,), daemon=True).start()
    return jsonify(ok=True)


_changes_cache = {'key': None, 'n': 0}


def new_file_count():
    """Jumlah foto baru/terhapus di folder (dicek ringan saat polling)."""
    try:
        st = os.stat(STATE['folder'])
        key = (STATE['folder'], st.st_mtime, len(STATE['items']))
        if _changes_cache['key'] != key:
            new, gone = folder_changes()
            _changes_cache.update(key=key, n=len(new) + len(gone))
        return _changes_cache['n']
    except Exception:
        return 0


@app.post('/api/open')
def api_open():
    folder = (request.json or {}).get('folder', '').strip().strip('"')
    if not os.path.isdir(folder):
        return jsonify(error='Folder tidak ditemukan'), 400
    if STATE['progress']['task']:
        return jsonify(error='Masih ada proses berjalan'), 409
    with LOCK:
        STATE['folder'] = folder
        STATE['items'] = []
        STATE['style'] = None
        STATE['watermark'] = dict(watermark.DEFAULT)
        STATE['uniform'] = None
        STATE['skipped'] = []
        TPL_CACHE.clear()
        PREVIEW_CACHE.clear()
        MASK_CACHE.clear()
        UNDO.clear()
        REDO.clear()
    proj = os.path.join(folder, '.pilahfoto', 'project.json')
    reanalyze = (request.json or {}).get('reanalyze')
    if os.path.exists(proj) and not reanalyze:
        with open(proj, encoding='utf-8') as f:
            data = json.load(f)
        STATE['items'] = data.get('items', [])
        STATE['style'] = data.get('style')
        STATE['watermark'] = {**watermark.DEFAULT, **(data.get('watermark') or {})}
        STATE['camera_look'] = data.get('camera_look', True)
        STATE['uniform'] = data.get('uniform')
        try:
            with open(os.path.join(folder, '.pilahfoto', 'skipped.json'), encoding='utf-8') as f:
                STATE['skipped'] = json.load(f)
        except Exception:
            STATE['skipped'] = [list(s) for s in loader.scan(folder)[1]]
        STATE['pas_native'] = data.get('pas_native', True)
        STATE['progress'].update(message=f'Proyek dibuka: {len(STATE["items"])} foto')
    else:
        threading.Thread(target=analyze_worker, args=(folder,), daemon=True).start()
    return jsonify(ok=True)


@app.get('/api/ping')
def api_ping():
    return 'ok'


@app.get('/api/ready')
def api_ready():
    """Untuk splash screen: model AI pemisah background sudah siap atau belum."""
    return jsonify(ready=background.WARM.is_set())


PREFETCH = ThreadPoolExecutor(1)
_prefetch_q = set()


@app.post('/api/prefetch')
def api_prefetch():
    """Siapkan foto sebelum/sesudah di latar belakang, supaya pindah foto terasa instan."""
    for iid in (request.json or {}).get('ids', [])[:4]:
        it = get_item(iid)
        if not it or iid in PREVIEW_CACHE or iid in _prefetch_q:
            continue
        _prefetch_q.add(iid)

        def job(it=it):
            try:
                if STATE['progress']['task'] not in ('ekspor', 'salinan'):
                    base_preview(it)
                    if it.get('bg'):
                        get_mask(it)
            except Exception as e:
                print('prefetch gagal', it['name'], e)
            finally:
                _prefetch_q.discard(it['id'])
        PREFETCH.submit(job)
    return jsonify(ok=True)


@app.get('/api/state')
def api_state():
    LAST_POLL[0] = time.time()
    with LOCK:
        return jsonify(version=VERSION, folder=STATE['folder'], progress=STATE['progress'],
                       style=bool(STATE['style']), style_n=(STATE['style'] or {}).get('n', 0),
                       watermark=STATE['watermark'], bg_engine=background.engine(),
                       camera_look=STATE['camera_look'], undo=len(UNDO), redo=len(REDO),
                       uniform=STATE['uniform'], skipped=STATE['skipped'], last_export=STATE['last_export'],
                       changes=(new_file_count() if STATE['folder'] and STATE['items'] and not STATE['progress']['task'] else 0),
                       has_raw=any(loader.is_raw(i['path']) for i in STATE['items']),
                       pas_sizes={k: pasfoto.px_size(k) for k in pasfoto.SIZES}, pas_native=STATE['pas_native'],
                       items=[public(it) for it in STATE['items']])


def edit_key(it):
    import hashlib
    keys = {k: it.get(k) for k in ('params', 'retouch', 'crop', 'bg', 'pasfoto', 'angle')}
    keys['style'] = bool(STATE['style'])
    keys['cam'] = STATE['camera_look']
    keys['look_v'] = 2
    keys['algo'] = 3  # naikkan kalau rumus edit berubah -> thumbnail hasil edit dibuat ulang
    keys['uniform'] = it.get('uniform')
    if it.get('uniform') and STATE['uniform']:
        keys['tpl'] = [STATE['uniform'].get('ver'), STATE['uniform'].get('cut')]
    return hashlib.md5(json.dumps(keys, sort_keys=True).encode()).hexdigest()[:10]


@app.get('/api/thumb/<int:iid>')
def api_thumb(iid):
    """Thumbnail asli, atau ?edited=1 untuk thumbnail hasil edit (crop, background, warna)."""
    tdir = os.path.join(work_dir(), 'thumbs')
    it = get_item(iid)
    if request.args.get('edited') == '1' and it and it.get('edited'):
        name = f'{file_sig(it)}_e{edit_key(it)}.jpg'
        if not os.path.exists(os.path.join(tdir, name)):
            with THUMB_SEM:  # batasi proses paralel supaya RAM aman
                img = loader.resize_max(base_preview(it), 900)
                out = loader.resize_max(render(it, img), 420)
                cv2.imwrite(os.path.join(tdir, name), out, [cv2.IMWRITE_JPEG_QUALITY, 82])
        return send_from_directory(tdir, name, max_age=3600)
    return send_from_directory(tdir, f'{iid}.jpg', max_age=3600)


@app.get('/api/preview/<int:iid>')
def api_preview(iid):
    it = get_item(iid)
    if not it:
        return 'not found', 404
    img = base_preview(it)
    if request.args.get('before') == '1':
        return jpeg(look_for(it, img))
    return jpeg(render(it, img, crop=request.args.get('nocrop') != '1'))


# ---------------- kaca pembesar (zoom 100%) ----------------
FULL_CACHE = OrderedDict()   # kunci -> hasil akhir resolusi penuh (persis seperti ekspor)
FULL_LOCKS = {}


def full_render(it):
    """Render resolusi penuh dengan pipeline ekspor, disimpan sementara (maks 2 foto)."""
    key = (it['id'], edit_key(it), json.dumps(STATE['watermark'], sort_keys=True), STATE['pas_native'])
    with LOCK:
        if key in FULL_CACHE:
            FULL_CACHE.move_to_end(key)
            return FULL_CACHE[key]
        lk = FULL_LOCKS.setdefault(it['id'], threading.Lock())
    with lk:  # permintaan bersamaan untuk foto yang sama menunggu satu proses saja
        with LOCK:
            if key in FULL_CACHE:
                return FULL_CACHE[key]
        if loader.is_raw(it['path']):
            base_preview(it)
            img = loader.develop(it['path'], half=False)
        else:
            img = loader.load_full(it['path'])
        out = render(it, img, final=True)
        with LOCK:
            for k in [k for k in FULL_CACHE if k[0] == it['id']]:
                del FULL_CACHE[k]   # versi edit lama foto ini tidak perlu disimpan
            FULL_CACHE[key] = out
            while len(FULL_CACHE) > 2:
                FULL_CACHE.popitem(last=False)
        return out


@app.get('/api/zoom/<int:iid>')
def api_zoom(iid):
    """Potongan hasil akhir di sekitar titik (cx, cy) [0..1]. z=1 berarti 100% (1 piksel asli = 1 piksel layar)."""
    it = get_item(iid)
    if not it:
        return 'not found', 404
    full = full_render(it)
    H, W = full.shape[:2]
    cx, cy = float(request.args.get('cx', 0.5)), float(request.args.get('cy', 0.5))
    z = float(np.clip(float(request.args.get('z', 1)), 0.25, 8))
    size = int(np.clip(int(request.args.get('s', 240)), 64, 800))
    src = max(4, int(round(size / z)))
    x0 = int(np.clip(cx * W - src / 2, 0, max(0, W - src)))
    y0 = int(np.clip(cy * H - src / 2, 0, max(0, H - src)))
    patch = full[y0:y0 + src, x0:x0 + src]
    interp = cv2.INTER_NEAREST if z >= 2 else (cv2.INTER_CUBIC if z > 1 else cv2.INTER_AREA)
    patch = cv2.resize(patch, (int(patch.shape[1] * size / src), int(patch.shape[0] * size / src)), interpolation=interp)
    ok, buf = cv2.imencode('.jpg', patch, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return Response(buf.tobytes(), mimetype='image/jpeg',
                    headers={'Cache-Control': 'no-store', 'X-Full-Size': f'{W}x{H}'})


@app.post('/api/zoom/prepare/<int:iid>')
def api_zoom_prepare(iid):
    it = get_item(iid)
    if it:
        threading.Thread(target=lambda: full_render(it), daemon=True).start()
    return jsonify(ok=True)


@app.post('/api/item/<int:iid>')
def api_item(iid):
    data = request.json or {}
    with LOCK:
        it = get_item(iid)
        if not it:
            return jsonify(error='not found'), 404
        fields = sorted(k for k in data if k in EDIT_FIELDS)
        coalesce = f'{iid}:' + ','.join(fields) if set(fields) <= {'params', 'retouch'} else None
        push_undo([it], 'edit ' + it['name'], coalesce)
        for k in ('status', 'rating', 'crop', 'bg', 'pasfoto', 'angle', 'uniform'):
            if k in data:
                it[k] = data[k]
                if k in ('crop', 'bg', 'pasfoto', 'angle', 'uniform'):
                    mark_edit(it)
        if 'angle' in data:
            it['straighten'] = 'manual' if data['angle'] else None
        if 'params' in data:
            it['params'].update(data['params'])
            mark_edit(it)
        if 'retouch' in data:
            it['retouch'].update(data['retouch'])
            mark_edit(it)
        save_project()
        return jsonify({**public(it), '_undo': len(UNDO), '_redo': len(REDO)})


@app.post('/api/bulk')
def api_bulk():
    """Terapkan ke banyak foto: auto edit, salin setelan, retouch."""
    data = request.json or {}
    ids = data.get('ids') or [it['id'] for it in STATE['items']]
    action = data.get('action')
    if STATE['progress']['task']:
        return jsonify(error='Masih ada proses berjalan'), 409

    src = get_item(data.get('source_id')) if action == 'pascopy' else None
    rel = None
    if action == 'pascopy':
        if not src or not src.get('crop'):
            return jsonify(error='Foto sumber belum di-crop.'), 400
        simg = base_preview(src)
        sf = faces_for(src, simg.shape)
        if data.get('mode', 'face') == 'face':
            if not sf:
                return jsonify(error='Wajah di foto sumber tidak terdeteksi. Pakai mode "Posisi persis sama".'), 400
            rel = pasfoto.relative_to_face(src['crop'], main_face(src, simg), simg.shape)

    with LOCK:
        push_undo([it for it in (get_item(i) for i in ids) if it], {
            'auto': 'auto edit', 'copy': 'salin edit', 'style': 'gaya', 'retouch': 'retouch',
            'reset': 'reset', 'pascopy': 'salin crop', 'set': 'ubah status', 'straighten': 'luruskan', 'uniform': 'seragam'}.get(action, action) + f' ({len(ids)} foto)')

    if action == 'set':  # cepat, tidak perlu thread: ubah status/rating banyak foto
        with LOCK:
            for i in ids:
                it = get_item(i)
                if it:
                    for k in ('status', 'rating'):
                        if k in data:
                            it[k] = data[k]
            save_project()
        return jsonify(ok=True, items=[public(get_item(i)) for i in ids if get_item(i)])

    def run():
        prog = STATE['progress']
        STATE['cancel'] = False
        prog.update(task=action, done=0, total=len(ids), message='Memproses...')
        skipped = []
        for iid in ids:
            if STATE['cancel']:
                break
            it = get_item(iid)
            if not it:
                continue
            if action == 'pascopy':
                if it is not src:
                    if src.get('straighten') in ('eyes', 'shoulders'):
                        if not apply_straighten(it, src['straighten']):
                            it['angle'], it['straighten'] = 0, None
                    elif src.get('straighten') == 'manual':
                        it['angle'], it['straighten'] = src.get('angle', 0), 'manual'
                    else:
                        it['angle'], it['straighten'] = 0, None
                    if rel:
                        img = base_preview(it)
                        face = main_face(it, img)
                        if face:
                            it['crop'] = pasfoto.from_relative(rel, face, img.shape)
                        else:
                            skipped.append(it['name'])
                            prog['done'] += 1
                            continue
                    else:
                        it['crop'] = list(src['crop'])
                    it['pasfoto'] = src.get('pasfoto')
                    if data.get('copy_all', True):
                        it['bg'] = src.get('bg')
                        it['uniform'] = src.get('uniform')
                        it['params'] = dict(src['params'])
                        it['retouch'] = dict(src['retouch'])
                    mark_edit(it)
            elif action == 'uniform':
                if it.get('bg') or data.get('bg'):
                    it['bg'] = it.get('bg') or data.get('bg')
                    it['uniform'] = bool(data.get('on', True))
                    mark_edit(it)
                else:
                    skipped.append(it['name'])
            elif action == 'straighten':
                if not apply_straighten(it, data.get('mode', 'eyes')):
                    skipped.append(it['name'])
            elif action == 'auto':
                img = base_preview(it)
                p = autoedit.auto_params(look_for(it, img), faces_for(it, img.shape))
                p['style_strength'] = it['params'].get('style_strength', 0)
                p['sharpen'] = it['params'].get('sharpen', autoedit.DEFAULT['sharpen'])
                it['params'] = p
                mark_edit(it)
            elif action == 'copy':
                it['params'] = dict(data['params'])
                if 'retouch' in data:
                    it['retouch'] = dict(data['retouch'])
                mark_edit(it)
            elif action == 'style':
                it['params']['style_strength'] = int(data.get('strength', 60))
                mark_edit(it)
            elif action == 'retouch':
                if it['analysis']['faces']:
                    it['retouch'] = dict(data.get('retouch') or {**retouch.DEFAULT, 'enabled': True})
                    mark_edit(it)
            elif action == 'reset':
                it['angle'], it['straighten'] = 0, None
                it['params'] = dict(autoedit.DEFAULT)
                it['retouch'] = dict(retouch.DEFAULT)
                it['edited'] = False
            prog['done'] += 1
        with LOCK:
            save_project()
        msg = 'Dibatalkan' if STATE['cancel'] else 'Selesai'
        if skipped:
            why = {'straighten': 'mata/bahu tidak terdeteksi', 'uniform': 'background belum diganti'}.get(action, 'wajah tidak terdeteksi')
            msg += f' — {len(skipped)} foto dilewati karena {why}: ' + ', '.join(skipped[:5])
        prog.update(task=None, message=msg)

    threading.Thread(target=run, daemon=True).start()
    return jsonify(ok=True)


@app.post('/api/style/learn')
def api_style_learn():
    folder = (request.json or {}).get('folder', '').strip().strip('"')
    if not os.path.isdir(folder):
        return jsonify(error='Folder contoh tidak ditemukan'), 400
    paths = loader.list_images(folder)[:60]
    if not paths:
        return jsonify(error='Tidak ada foto di folder contoh'), 400
    imgs = [loader.load_preview(p, 800) for p in paths]
    with LOCK:
        STATE['style'] = autoedit.learn_style(imgs)
        save_project()
    return jsonify(ok=True, n=len(imgs))


@app.post('/api/pasfoto/<int:iid>')
def api_pasfoto(iid):
    """Buat pas foto otomatis: crop sesuai ukuran + (opsional) ganti background."""
    data = request.json or {}
    size = data.get('size', '3x4')
    with LOCK:
        it = get_item(iid)
        if not it or size not in pasfoto.SIZES:
            return jsonify(error='Permintaan tidak valid'), 400
        img = base_preview(it)
        if not faces_for(it, img.shape):
            return jsonify(error='Tidak ada wajah terdeteksi di foto ini, jadi pas foto tidak bisa dibuat otomatis. '
                                 'Pakai Crop manual dengan rasio pas foto.'), 400
        push_undo([it], f'pas foto {size}')
        if data.get('straighten', True) and it.get('straighten') in (None, 'eyes'):
            apply_straighten(it, 'eyes')  # luruskan mata otomatis (kalau mata terdeteksi)
        it['crop'] = pasfoto.auto_crop(main_face(it, img), img.shape, size)
        it['pasfoto'] = size
        if 'bg' in data:
            it['bg'] = data['bg']
        mark_edit(it)
        save_project()
        return jsonify({**public(it), '_undo': len(UNDO), '_redo': len(REDO)})


@app.post('/api/straighten/<int:iid>')
def api_straighten(iid):
    mode = (request.json or {}).get('mode', 'eyes')
    with LOCK:
        it = get_item(iid)
        if not it:
            return jsonify(error='not found'), 404
        push_undo([it], 'luruskan ' + it['name'])
        if not apply_straighten(it, mode):
            UNDO.pop()
            what = 'kedua mata' if mode == 'eyes' else 'garis bahu'
            return jsonify(error=f'Tidak bisa mendeteksi {what} di foto ini (atau miringnya lebih dari 12°). '
                                 'Pakai slider Rotasi untuk meluruskan manual.'), 400
        save_project()
        return jsonify({**public(it), '_undo': len(UNDO), '_redo': len(REDO)})


@app.post('/api/uniform/template')
def api_uniform_template():
    """Jadikan pakaian foto ini template seragam (diambil dari resolusi penuh supaya tetap tajam)."""
    iid = (request.json or {}).get('id')
    it = get_item(iid)
    if not it:
        return jsonify(error='Foto tidak ditemukan'), 404
    if loader.is_raw(it['path']):
        base_preview(it)
        img = loader.develop(it['path'], half=False)
    else:
        img = loader.load_full(it['path'])
    img = look_for(it, img)
    img = autoedit.apply(img, it.get('params'), STATE['style'])
    if it.get('angle'):
        img = straighten.rotate(img, it['angle'])
    face = main_face(it, img)
    if face is None:
        return jsonify(error='Wajah tidak terdeteksi di foto ini.'), 400
    rgba, meta = uniform.make_template(img, mask_in_frame(it, img.shape), face)
    if rgba is None:
        return jsonify(error='Pakaian tidak terdeteksi di bawah wajah.'), 400
    cv2.imwrite(os.path.join(work_dir(), 'uniform_template.png'), rgba)
    # salinan yang mudah ditemukan, untuk diedit (mis. hapus papan nama) lalu dimuat ulang
    try:
        cv2.imwrite(os.path.join(STATE['folder'], 'Template Seragam.png'), rgba)
    except Exception as e:
        print('Gagal menyimpan salinan template:', e)
    with LOCK:
        old_cut = (STATE['uniform'] or {}).get('cut', 0.35)
        STATE['uniform'] = {**meta, 'cut': old_cut, 'src': it['name'], 'ver': int(time.time())}
        save_project()
    return jsonify(STATE['uniform'])


@app.post('/api/uniform/reload')
def api_uniform_reload():
    """Muat ulang 'Template Seragam.png' dari folder foto setelah diedit di aplikasi lain."""
    if not STATE['uniform']:
        return jsonify(error='Belum ada template seragam'), 400
    src = os.path.join(STATE['folder'], 'Template Seragam.png')
    if not os.path.exists(src):
        return jsonify(error='File "Template Seragam.png" tidak ditemukan di folder foto.'), 400
    im = cv2.imread(src, cv2.IMREAD_UNCHANGED)
    cur = cv2.imread(os.path.join(work_dir(), 'uniform_template.png'), cv2.IMREAD_UNCHANGED)
    if im is None or im.ndim != 3 or im.shape[2] != 4:
        return jsonify(error='File harus PNG dengan transparansi (jangan diratakan / flatten).'), 400
    if cur is not None and im.shape[:2] != cur.shape[:2]:
        return jsonify(error=f'Ukuran file berubah ({im.shape[1]}×{im.shape[0]}, seharusnya '
                             f'{cur.shape[1]}×{cur.shape[0]}). Jangan crop atau ubah ukuran kanvas saat mengedit.'), 400
    cv2.imwrite(os.path.join(work_dir(), 'uniform_template.png'), im)
    with LOCK:
        STATE['uniform']['ver'] = int(time.time())
        save_project()
    return jsonify(STATE['uniform'])


@app.post('/api/uniform/settings')
def api_uniform_settings():
    data = request.json or {}
    with LOCK:
        if not STATE['uniform']:
            return jsonify(error='Belum ada template seragam'), 400
        if 'cut' in data:
            STATE['uniform']['cut'] = float(np.clip(float(data['cut']), -0.05, 1.0))
        save_project()
        return jsonify(STATE['uniform'])


@app.get('/api/uniform/preview')
def api_uniform_preview():
    path = os.path.join(work_dir(), 'uniform_template.png')
    if not os.path.exists(path):
        return 'none', 404
    im = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    a = im[..., 3:].astype(np.float32) / 255
    show = (im[..., :3] * a + 40 * (1 - a)).astype(np.uint8)
    return jpeg(loader.resize_max(show, 400))


@app.get('/api/xmp/scan')
def api_xmp_scan():
    n = r = c = 0
    for it in STATE['items']:
        x = xmpimport.read(it['path'])
        if x:
            n += 1
            r += 'rating' in x
            c += 'crop' in x
    return jsonify(files=n, rating=r, crop=c)


@app.post('/api/xmp/import')
def api_xmp_import():
    """Baca ulang semua XMP (mis. setelah culling/crop di Lightroom atau Aftershoot)."""
    opts = {**XMP_DEFAULT, **(request.json or {})}
    if STATE['progress']['task']:
        return jsonify(error='Masih ada proses berjalan'), 409
    items = list(STATE['items'])
    with LOCK:
        push_undo(items, f'impor XMP ({len(items)} foto)')

    def run():
        prog = STATE['progress']
        STATE['cancel'] = False
        prog.update(task='xmp', done=0, total=len(items), message='Membaca XMP...')
        n = 0
        for it in items:
            if STATE['cancel']:
                break
            try:
                it['xmp'] = xmpimport.read(it['path'])
                n += apply_xmp(it, opts)
            except Exception as e:
                print('XMP gagal:', it['name'], e)
            prog['done'] += 1
        with LOCK:
            save_project()
        prog.update(task=None, message=f'Impor XMP selesai: {n} foto diperbarui')

    threading.Thread(target=run, daemon=True).start()
    return jsonify(ok=True)


@app.post('/api/undo')
def api_undo():
    redo = (request.json or {}).get('redo')
    with LOCK:
        if STATE['progress']['task']:
            return jsonify(error='Tunggu proses selesai dulu'), 409
        src, dst = (REDO, UNDO) if redo else (UNDO, REDO)
        if not src:
            return jsonify(ok=False, message='Tidak ada yang bisa di-' + ('redo' if redo else 'undo'))
        entry = _swap(src, dst)
        save_project()
        ids = [int(i) for i in entry['items']]
        return jsonify(ok=True, label=entry['label'], ids=ids,
                       items=[public(get_item(i)) for i in ids if get_item(i)],
                       undo=len(UNDO), redo=len(REDO))


@app.post('/api/cancel')
def api_cancel():
    STATE['cancel'] = True
    STATE['progress']['message'] = 'Membatalkan… (menyelesaikan foto yang sedang diproses)'
    return jsonify(ok=True)


@app.post('/api/settings')
def api_settings():
    data = request.json or {}
    with LOCK:
        if 'pas_native' in data:
            STATE['pas_native'] = bool(data['pas_native'])
        if 'camera_look' in data:
            STATE['camera_look'] = bool(data['camera_look'])
            MASK_CACHE.clear()
        save_project()
    return jsonify(ok=True)


@app.post('/api/watermark')
def api_watermark():
    with LOCK:
        STATE['watermark'].update(request.json or {})
        save_project()
        return jsonify(STATE['watermark'])


# ---------------- ekspor ----------------

XMP_TEMPLATE = '''<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/"
    xmp:Rating="{rating}" xmp:Label="{label}"/>
 </rdf:RDF>
</x:xmpmeta>
'''


@app.post('/api/export')
def api_export():
    data = request.json or {}
    if not STATE['folder'] or not STATE['items']:
        return jsonify(error='Belum ada foto yang dibuka'), 400
    dest = data.get('dest', '').strip().strip('"') or os.path.join(STATE['folder'], 'Hasil CuciFoto')
    only_picks = data.get('only_picks', True)
    write_xmp = data.get('xmp', False)
    quality = int(data.get('quality', 92))
    max_side = int(data.get('max_side', 0))
    if STATE['progress']['task']:
        return jsonify(error='Masih ada proses berjalan'), 409
    os.makedirs(dest, exist_ok=True)
    ids = data.get('ids')
    if ids:
        items = [it for it in STATE['items'] if it['id'] in ids]
    else:
        items = [it for it in STATE['items'] if (it['status'] == 'pick' or not only_picks)]

    def run():
        prog = STATE['progress']
        STATE['cancel'] = False
        prog.update(task='ekspor', done=0, total=len(items), message='Mengekspor...')

        if write_xmp:  # rating untuk SEMUA foto, termasuk reject
            for it in STATE['items']:
                label = 'Green' if it['status'] == 'pick' else 'Red'
                rating = it['rating'] if it['status'] == 'pick' else -1
                try:
                    with open(os.path.splitext(it['path'])[0] + '.xmp', 'w', encoding='utf-8') as f:
                        f.write(XMP_TEMPLATE.format(rating=rating, label=label))
                except OSError as e:
                    print('Gagal tulis XMP', it['name'], e)

        written = [0]
        last_file = [None]

        def one(it):
            if STATE['cancel']:
                return
            try:
                if loader.is_raw(it['path']):
                    base_preview(it)  # pastikan 'cam' & wajah sudah dihitung
                    img = loader.develop(it['path'], half=False)
                else:
                    img = loader.load_full(it['path'])
                if max_side and not it.get('pasfoto'):
                    img = loader.resize_max(img, max_side)
                out = render(it, img, final=True)
                stem = os.path.splitext(it['name'])[0]
                name = f"{stem}_pasfoto_{it['pasfoto']}.jpg" if it.get('pasfoto') else stem + '.jpg'
                pil = Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB))
                if it.get('pasfoto'):
                    d = pasfoto.dpi_for(out, it['pasfoto'])
                    dpi = (d, d)
                else:
                    dpi = (300, 300)
                pil.save(os.path.join(dest, name), 'JPEG', quality=quality, dpi=dpi, subsampling=0 if quality >= 90 else 2)
                written[0] += 1
                last_file[0] = os.path.join(dest, name)
            except Exception as e:
                print('Gagal ekspor', it['name'], e)
            with LOCK:
                prog['done'] += 1

        with ThreadPoolExecutor(max(1, min(2, WORKERS // 2))) as ex:  # file full-res makan RAM
            list(ex.map(one, items))
        if STATE['cancel']:
            prog.update(task=None, message=f'Ekspor dibatalkan — {written[0]} foto sudah tersimpan di {dest}')
        else:
            prog.update(task=None, message=f'Ekspor selesai: {written[0]} foto ke {dest}')
        STATE['last_export'] = {'dest': dest, 'file': last_file[0] if written[0] == 1 else None}

    threading.Thread(target=run, daemon=True).start()
    return jsonify(ok=True, dest=dest)


# ---------------- salinan kecil ----------------

def _mb(n):
    return f'{n / 1e9:.1f} GB' if n >= 1e9 else f'{n / 1e6:.0f} MB' if n >= 1e7 else f'{n / 1e6:.1f} MB'


def small_image(it, max_side):
    """Gambar kecil (PIL) satu foto: cepat kalau belum diedit, lewat pipeline ekspor kalau sudah."""
    thumb = None
    if not it.get('edited'):
        im, thumb = smallcopy.quick(it['path'], max_side)
        if im is not None:
            if STATE['watermark'].get('enabled'):
                bgr = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)
                im = Image.fromarray(cv2.cvtColor(watermark.apply(bgr, STATE['watermark']), cv2.COLOR_BGR2RGB))
            return im, thumb
    icc = None
    if loader.is_raw(it['path']):
        base_preview(it)
        img = loader.develop(it['path'], half=False)
    else:
        img = loader.load_full(it['path'])
        with Image.open(it['path']) as src:
            icc = src.info.get('icc_profile') if src.mode == 'RGB' else None
    out = Image.fromarray(cv2.cvtColor(render(it, img, final=True), cv2.COLOR_BGR2RGB))
    return smallcopy.to_srgb(smallcopy.shrink(out, max_side), icc), thumb


@app.post('/api/small')
def api_small():
    """Buat JPG kecil dari banyak foto sekaligus. Foto asli hanya dibaca."""
    data = request.json or {}
    if not STATE['folder'] or not STATE['items']:
        return jsonify(error='Belum ada foto yang dibuka'), 400
    if STATE['progress']['task']:
        return jsonify(error='Masih ada proses berjalan'), 409
    max_side = min(8000, max(320, int(data.get('max_side', 2048))))
    quality = min(95, max(50, int(data.get('quality', 85))))
    keep_exif, overwrite = data.get('exif', True), data.get('overwrite', False)
    dest = data.get('dest', '').strip().strip('"') or os.path.join(STATE['folder'], f'Salinan kecil {max_side}px')
    try:
        os.makedirs(dest, exist_ok=True)
        if os.path.samefile(dest, STATE['folder']):
            return jsonify(error='Pilih folder lain: folder ini berisi foto asli, bisa tertimpa.'), 400
    except OSError as e:
        return jsonify(error=f'Folder tujuan tidak bisa dipakai: {e}'), 400
    want = set(data.get('ids') or [])
    items = [it for it in STATE['items'] if it['id'] in want]
    if not items:
        return jsonify(error='Tidak ada foto yang dipilih'), 400
    names = smallcopy.names(STATE['items'])
    STATE['cancel'] = False
    STATE['progress'].update(task='salinan', done=0, total=len(items), message='Membuat salinan kecil...', current='')

    def run():
        prog = STATE['progress']
        t0 = time.time()
        res = {'ok': 0, 'skip': 0, 'fail': [], 'src': 0, 'out': 0, 'last': None}
        heavy = threading.Semaphore(max(1, min(2, WORKERS // 2)))  # foto yang diedit diproses resolusi penuh

        def one(it):
            if STATE['cancel']:
                return
            out = os.path.join(dest, names[it['id']])
            try:
                if os.path.exists(out) and not overwrite:
                    with LOCK:
                        res['skip'] += 1
                    return
                if it.get('edited'):
                    with heavy:
                        if STATE['cancel']:
                            return
                        im, thumb = small_image(it, max_side)
                else:
                    im, thumb = small_image(it, max_side)
                exif = None
                if keep_exif:
                    try:
                        exif = smallcopy.clean_exif(smallcopy.read_exif(it['path'], thumb), im.size)
                    except Exception as e:
                        print('EXIF tidak terbawa', it['name'], e)
                n = smallcopy.save(im, out, quality, exif)
                with LOCK:
                    res['ok'] += 1
                    res['out'] += n
                    res['src'] += os.path.getsize(it['path'])
                    res['last'] = out
            except Exception as e:
                print('Gagal membuat salinan kecil', it['name'], e)
                with LOCK:
                    res['fail'].append(it['name'])
            finally:
                with LOCK:
                    prog['done'] += 1

        try:
            with ThreadPoolExecutor(min(8, WORKERS + 1)) as ex:
                list(ex.map(one, items))
            dt = time.time() - t0
            msg = f"{res['ok']} salinan kecil dalam {dt:.0f} dtk" if dt < 90 else f"{res['ok']} salinan kecil dalam {dt / 60:.1f} mnt"
            if res['ok']:
                msg += f" ({_mb(res['src'])} → {_mb(res['out'])})"
            if res['skip']:
                msg += f" · {res['skip']} sudah ada, dilewati"
            if res['fail']:
                msg += f" · {len(res['fail'])} gagal: {', '.join(res['fail'][:3])}"
            if STATE['cancel']:
                msg = 'Dibatalkan — ' + msg
            STATE['last_export'] = {'dest': dest, 'file': res['last'] if res['ok'] == 1 else None}
        except Exception as e:
            print('Salinan kecil gagal', e)
            msg = f'Salinan kecil gagal: {e}'
        prog.update(task=None, message=msg)

    threading.Thread(target=run, daemon=True).start()
    return jsonify(ok=True, dest=dest)


@app.get('/')
def index():
    return send_from_directory(app.static_folder, 'index.html')


# ---------------- jendela desktop ----------------

class Api:
    """Dipanggil dari JavaScript lewat window.pywebview.api (hanya di mode jendela)."""
    window = None

    def pick_folder(self):
        import webview
        kind = getattr(getattr(webview, 'FileDialog', None), 'FOLDER', None) or webview.FOLDER_DIALOG
        res = Api.window.create_file_dialog(kind)
        return res[0] if res else ''

    def open_folder(self, path, select_file=None):
        """Buka folder hasil di Explorer/Finder (file hasil langsung tersorot kalau hanya satu)."""
        import subprocess
        try:
            if sys.platform.startswith('win'):
                if select_file and os.path.exists(select_file):
                    subprocess.Popen(['explorer', '/select,', os.path.normpath(select_file)])
                else:
                    os.startfile(path)
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', '-R', select_file] if select_file else ['open', path])
            else:
                subprocess.Popen(['xdg-open', path])
            return True
        except Exception as e:
            print('Gagal membuka folder:', e)
            return False

    def pick_file(self):
        import webview
        kind = getattr(getattr(webview, 'FileDialog', None), 'OPEN', None) or webview.OPEN_DIALOG
        res = Api.window.create_file_dialog(kind, file_types=('Gambar (*.png;*.jpg;*.jpeg)',))
        return res[0] if res else ''


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


LAST_POLL = [0.0]


def _log_to_file():
    """Tanpa jendela cmd (pythonw) tidak ada tempat menampilkan pesan, jadi semua dicatat ke cucifoto.log."""
    if sys.stdout is None or sys.stderr is None or os.path.basename(sys.executable).lower().startswith('pythonw'):
        f = open(os.path.join(BASE, 'cucifoto.log'), 'a', encoding='utf-8', buffering=1)
        f.write(f'\n===== {time.strftime("%Y-%m-%d %H:%M:%S")} =====\n')
        sys.stdout = sys.stderr = f
        try:  # crash yang mematikan proses tanpa pesan juga dicatat
            import faulthandler
            faulthandler.enable(f)
        except Exception:
            pass
        return True
    return False


ICON_ICO = os.path.join(BASE, 'static', 'icon.ico')
ICON_PNG = os.path.join(BASE, 'static', 'icon.png')


def _windows_app_id():
    """Supaya di taskbar Windows muncul sebagai CuciFoto (ikon sendiri), bukan sebagai Python."""
    if sys.platform.startswith('win'):
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('CuciFoto.App')
        except Exception as e:
            print('AppUserModelID gagal:', e)


def _set_window_icon():
    """Pasang ikon CuciFoto di jendela & taskbar Windows."""
    if not sys.platform.startswith('win') or not os.path.exists(ICON_ICO):
        return
    try:
        import ctypes
        u32 = ctypes.windll.user32
        hwnd = u32.FindWindowW(None, f'CuciFoto v{VERSION}')
        if not hwnd:
            return
        LR_LOADFROMFILE, IMAGE_ICON, WM_SETICON = 0x10, 1, 0x80
        big = u32.LoadImageW(None, ICON_ICO, IMAGE_ICON, 256, 256, LR_LOADFROMFILE)
        small = u32.LoadImageW(None, ICON_ICO, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
        if big:
            u32.SendMessageW(hwnd, WM_SETICON, 1, big)
        if small:
            u32.SendMessageW(hwnd, WM_SETICON, 0, small)
    except Exception as e:
        print('Ikon jendela gagal dipasang:', e)


def _warmup():
    """Siapkan model AI pemisah background di latar belakang supaya pemakaian pertama tidak lama."""
    try:
        background.warmup()
    except Exception as e:
        print('Warm-up model gagal:', e)


def run_server(port):
    """Server pemrosesan foto. Di mode jendela dijalankan di PROSES terpisah, supaya jendela
    aplikasi tidak pernah 'Not Responding' walaupun pemrosesan sedang berat."""
    _log_to_file()
    threading.Thread(target=_warmup, daemon=True).start()
    app.run('127.0.0.1', port, threaded=True, use_reloader=False)


def _splash_html():
    import base64
    try:
        with open(ICON_PNG, 'rb') as f:
            icon = 'data:image/png;base64,' + base64.b64encode(f.read()).decode()
    except Exception:
        icon = ''
    return f'''<!doctype html><html><head><meta charset="utf-8"><style>
html,body{{margin:0;height:100%;background:#17181c;color:#e8e8ea;font-family:"Segoe UI",system-ui,sans-serif;
  display:flex;align-items:center;justify-content:center;overflow:hidden;user-select:none}}
.box{{text-align:center}}
img{{width:132px;height:132px;border-radius:28px;box-shadow:0 10px 40px rgba(0,0,0,.45);animation:b 2.4s ease-in-out infinite}}
h1{{font-size:30px;font-weight:600;margin:22px 0 4px;letter-spacing:.5px}}
.v{{color:#8a8c94;font-size:13px}}
.bar{{width:240px;height:4px;background:#2a2c33;border-radius:4px;margin:28px auto 12px;overflow:hidden}}
.bar i{{display:block;width:40%;height:100%;background:#f5c518;border-radius:4px;animation:s 1.2s ease-in-out infinite}}
#msg{{color:#a9abb3;font-size:13px;min-height:18px}}
@keyframes s{{0%{{transform:translateX(-100%)}}100%{{transform:translateX(250%)}}}}
@keyframes b{{0%,100%{{transform:translateY(0)}}50%{{transform:translateY(-6px)}}}}
</style></head><body><div class="box">
<img src="{icon}" alt=""><h1>CuciFoto</h1><div class="v">v{VERSION}</div>
<div class="bar"><i></i></div><div id="msg">Membuka CuciFoto...</div>
</div></body></html>'''


def _boot_window(window, port, url):
    """Jalan di belakang splash: tunggu server & model AI siap, lalu buka tampilan utama."""
    import json as _json
    import urllib.request

    def msg(t):
        try:
            window.evaluate_js(f'document.getElementById("msg").textContent = {_json.dumps(t)}')
        except Exception:
            pass

    msg('Menyalakan mesin pemroses foto...')
    _wait_server(port, timeout=60)
    msg('Menyiapkan AI pemisah background...')
    t0 = time.time()
    while time.time() - t0 < 45:  # paling lama 45 detik (mis. model sedang diunduh pertama kali)
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/ready', timeout=2) as r:
                if _json.loads(r.read()).get('ready'):
                    break
        except Exception:
            pass
        if time.time() - t0 > 15:
            msg('Menyiapkan AI pemisah background... (pertama kali bisa lebih lama)')
        time.sleep(0.3)
    msg('Siap!')
    print(f'Splash selesai dalam {time.time() - t0:.1f} detik (tunggu AI)')
    window.load_url(url)


def _wait_server(port, timeout=30):
    import urllib.request
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            urllib.request.urlopen(f'http://127.0.0.1:{port}/api/ping', timeout=1)
            return True
        except Exception:
            time.sleep(0.2)
    return False


def main():
    hidden = _log_to_file()
    port = int(os.environ.get('PILAH_PORT') or free_port())
    url = f'http://127.0.0.1:{port}/'
    use_window = '--browser' not in sys.argv
    webview = None
    if use_window:
        try:
            import webview
        except Exception as e:
            print('Mode jendela tidak tersedia, membuka di browser:', e)
            use_window = False

    if use_window or os.environ.get('PILAH_PROC'):
        import multiprocessing as mp
        proc = mp.Process(target=run_server, args=(port,), daemon=True)
        proc.start()
    else:
        proc = None
        threading.Thread(target=run_server, args=(port,), daemon=True).start()

    if use_window:
        try:
            _windows_app_id()
            # jendela langsung muncul dengan splash; tampilan utama dimuat setelah semuanya siap
            Api.window = webview.create_window(f'CuciFoto v{VERSION}', html=_splash_html(), js_api=Api(),
                                               width=1440, height=900, min_size=(1000, 650),
                                               background_color='#17181c')
            try:
                Api.window.events.shown += _set_window_icon
            except Exception:
                pass
            args = (Api.window, port, url)
            if sys.platform.startswith('win'):
                # Di Windows, parameter icon pywebview membuat jendela crash (System.Drawing.Icon
                # menolak file ikon). Ikon jendela & taskbar dipasang sendiri lewat _set_window_icon.
                webview.start(_boot_window, args)
            else:
                try:
                    webview.start(_boot_window, args, icon=ICON_PNG)
                except TypeError:  # pywebview lama tanpa parameter icon
                    webview.start(_boot_window, args)
        finally:
            if proc:
                proc.terminate()  # jendela ditutup -> server ikut berhenti
        return

    _wait_server(port)
    print(f'CuciFoto v{VERSION} berjalan di', url, '(tekan Ctrl+C untuk berhenti)')
    webbrowser.open(url)
    try:
        while True:
            time.sleep(2)
            if proc and not proc.is_alive():
                break
            # mode browser tanpa cmd: berhenti sendiri kalau tab browser sudah ditutup ±1 menit
            if hidden and not proc and LAST_POLL[0] and time.time() - LAST_POLL[0] > 60 and not STATE['progress']['task']:
                print('Tab browser ditutup, aplikasi berhenti.')
                break
    except KeyboardInterrupt:
        pass
    finally:
        if proc:
            proc.terminate()


if __name__ == '__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    main()
