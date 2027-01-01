# CuciFoto v1.32

> "Cuci foto" — istilah lama dari zaman film: mencuci foto di kamar gelap. Aplikasi ini "mencuci" foto RAW mentah menjadi foto jadi.

Riwayat semua versi ada di **CATATAN UPDATE.txt**.

Aplikasi desktop untuk **culling**, **auto edit**, dan **retouch wajah**, terinspirasi Aftershoot.
Semua proses jalan di komputer sendiri (offline), tidak ada foto yang diunggah ke mana pun.

## Cara menjalankan

1. Install **Python 3.10–3.12** dari python.org
   (Windows: centang *"Add Python to PATH"* saat install).
2. Ekstrak folder ini.
3. Klik dua kali:
   - **Windows:** `Jalankan CuciFoto (Windows).bat`
   - **Mac:** `Jalankan CuciFoto (Mac).command` (kalau diblokir: klik kanan → Open)
4. Pertama kali akan mengunduh library (±150 MB, sekali saja). Setelah itu langsung terbuka.

CuciFoto berjalan **tanpa jendela cmd**. Jendela cmd hanya muncul sebentar saat dibuka, atau lebih lama saat instalasi pertama. Klik dua kali `Buat shortcut di Desktop (Windows).bat` untuk membuat ikon CuciFoto di Desktop yang langsung membuka aplikasi tanpa cmd sama sekali.

Kalau aplikasi tidak muncul atau ada error, jalankan `Mode debug (Windows).bat` supaya pesan error terlihat. Pesan juga dicatat di file `cucifoto.log`.

Kalau jendela tidak muncul, app otomatis terbuka di browser. Bisa juga dipaksa: `python app.py --browser`.

## Update otomatis (Windows)

Sekali saja:
1. Pasang **Git for Windows** dari https://git-scm.com/download/win (pilihan default).
2. Jalankan **`Hubungkan ke GitHub (sekali saja).bat`** di folder CuciFoto. Kalau diminta, login dengan akun GitHub yang punya akses ke repo `txdvil/cucifoto`.
3. Jalankan **`Buat shortcut di Desktop (Windows).bat`**. Shortcut **CuciFoto** dibuat di Desktop dan di **Start Menu**: cari "CuciFoto" lewat tombol Start, klik kanan, lalu pilih *Pin to taskbar* kalau mau disematkan.

Setelah itu, setiap CuciFoto dibuka (lewat shortcut atau file Jalankan), versi terbaru diambil otomatis dari GitHub. Library baru juga dipasang kalau diperlukan. Kalau sedang offline, CuciFoto tetap terbuka dengan versi yang ada.

## Untuk pengembang

- Repo: https://github.com/txdvil/cucifoto (branch `main`).
- Setiap rilis: naikkan `VERSION` di `app.py`, tambahkan catatan di `CATATAN UPDATE.txt`, lalu commit dengan pesan "vX.YY: ..." dan push ke `main`.

## Alur kerja

1. **Buka folder** berisi foto (JPEG, PNG, TIFF, WebP, HEIC, atau RAW: CR2, CR3, NEF, ARW, DNG, RAF, ORF, RW2, dll). Semua format dibaca sekaligus dalam satu proyek; setiap file jadi satu foto (RAW+JPG dari jepretan yang sama tampil dua kali). File yang tidak bisa dibaca dilaporkan — klik tulisan di samping progress bar untuk melihat daftar dan alasannya. Subfolder tidak ikut dibaca.
1b. **XMP Lightroom / Aftershoot:** saat folder dianalisis, file XMP di samping foto (mis. `DSC_0001.xmp` atau `DSC_0001.NEF.xmp`) atau XMP yang tertanam di JPEG otomatis dibaca:
   - Rating 1–5 menjadi Pick dengan bintang itu, rating −1 menjadi Reject, dan label warna ditampilkan di kartu foto.
   - Crop dan sudut luruskan dipakai apa adanya, termasuk untuk foto portrait (kamera diputar).
   - Tombol **📥 XMP** membaca ulang semua XMP kapan saja (misalnya setelah culling di Lightroom), dengan pilihan untuk foto ber-rating 0. Bisa di-undo.
   - Setelan warna Lightroom (exposure, kontras, dan sebagainya) tidak diimpor.
2. **Culling otomatis.** Setiap foto diberi skor 0–100 dan ditandai Pick atau Reject berdasarkan:
   - ketajaman (foto blur, atau wajah yang blur)
   - eksposur (terlalu gelap atau terang)
   - mata tertutup (wajah yang cukup besar)
   - duplikat atau burst: foto mirip yang dijepret berurutan dan wajahnya orang yang sama dikelompokkan, hanya yang terbaik di-Pick. Siswa berbeda dengan background dan pose yang sama tidak dianggap duplikat.
   Kamu tetap bisa mengubah hasilnya dengan **P** / **X** / **1–5**.
3. **Auto edit.** Klik *✨ Auto Pick* (atau A untuk satu foto). Cara kerjanya:
   - **Eksposur:** kalau ada wajah, patokannya kecerahan wajah, bukan seluruh foto. Wajah yang kecerahannya sudah wajar dibiarkan, dan warna kulit gelap tidak dipaksa jadi terang. Ada pengaman: bagian terang (baju putih, dahi) tidak boleh sampai terpotong putih.
   - **White balance:** dihitung dari area wajah dan baju, bukan background merah atau biru. Koreksinya sebagian saja.
   - **Highlight, bayangan, kontras, vibrance:** koreksi ringan.
   - **Ketajaman** (default 40, seperti Lightroom): penajaman detail saat ekspor, karena RAW mentah tidak ditajamkan.
   Semua hasilnya berupa angka slider yang bisa kamu ubah lagi, dan bisa di-undo.
4. **Belajar gaya.** Pilih folder berisi 10–50 foto yang sudah kamu edit sendiri. CuciFoto meniru warna dan kurva tonalnya, lalu menerapkannya ke foto Pick (slider *Gaya saya*).
5. **Retouch wajah.** Haluskan kulit (tekstur pori tetap dijaga), hapus noda atau jerawat kecil, dan cerahkan mata. Mata, alis, bibir, dan gigi otomatis dilindungi.
6. **Salin setelan** dari satu foto ke foto lain yang ditandai (Ctrl/⌘+klik) atau ke semua foto Pick.
7. **Crop**: klik *✂ Crop* (atau tekan **C**), pilih rasio (Bebas, Asli, 1:1, 4:5, 3:2, 16:9, 3:4, 2:3, 9:16), geser atau tarik sudut kotak, lalu klik *Terapkan* (atau tekan Enter).
8. **Pas Foto 3×4 / 2×3 / 4×6**: satu klik langsung crop otomatis berdasarkan posisi wajah. Kepala utuh dengan ruang di atasnya, bahu terlihat, dan posisi portrait. Hasil ekspor:
   - 3×4 → 709×945 px, 2×3 → 472×709 px, 4×6 → 945×1417 px, semuanya 600 DPI sehingga pas saat dicetak
   - 3×4 memenuhi ketentuan unggah SNPMB: rasio 3:4, minimal 300×400 px, JPG, jauh di bawah 10 MB
   - Posisinya bisa digeser lagi dengan tombol Crop
9. **Ganti background**: merah, biru, putih, abu-abu, atau warna bebas. Orang dipisahkan dari background dengan AI (rembg). Model AI diunduh sekali (±170 MB) saat pertama kali dipakai. Kalau rembg gagal terpasang, dipakai metode dasar yang hanya cocok untuk background polos.
10. **Watermark**: teks dan/atau logo PNG, bisa di 7 posisi, berulang di seluruh foto (anti-curi), atau **Penuh**. Mode Penuh memasang PNG seluas foto apa adanya, untuk watermark yang sudah didesain sesuai rasio foto (misalnya bingkai pas foto 3×4 dengan nama sekolah). Ukuran, transparansi, dan warna bisa diatur. Secara default tidak dipasang di pas foto.
10a. **👔 Seragam template (pas foto):** buka foto siswa yang seragam dan dasinya paling rapi, lalu klik *Jadikan pakaian foto ini template*. Di foto lain, centang *Pakai di foto ini* (atau pilih banyak foto → 👔 Seragam). Kepala dan leher tetap asli, pakaian di bawah garis potong diganti template, disesuaikan dengan ukuran dan posisi wajah. Slider *Garis potong* mengatur batasnya. Syarat: background sudah diganti warna.
    - **Papan nama ikut tersalin.** Buka `Template Seragam.png` di folder foto dengan Photoshop atau aplikasi lain, hapus papan namanya tanpa mengubah ukuran kanvas, simpan sebagai PNG transparan, lalu klik *🔄 Muat ulang file*.
10b. **Luruskan:** *👁 Mata* memutar foto supaya kedua mata sejajar. *🧍 Bahu* memutar supaya kedua bahu sejajar. Slider *Rotasi* untuk atur manual (±15°). Tombol Pas Foto otomatis meluruskan mata dulu.
11. **📋 Terapkan crop ke foto lain**: setelah satu foto pas, crop-nya bisa dipakai untuk semua foto Pick atau foto yang ditandai.
    - *Ikuti posisi wajah* (disarankan): ukuran kepala dan posisinya dibuat sama di setiap foto, walaupun orangnya bergeser atau tingginya beda.
    - *Posisi persis sama*: kotak crop di tempat yang sama persis.
    - Ukuran pas foto, background, edit warna, dan retouch bisa ikut disalin.
11c. **Ekspor satu foto:** tombol *💾 Ekspor foto ini* di atas preview, klik kanan foto di grid → *Ekspor foto ini*, atau **Ctrl+E**. Di jendela Ekspor ada pilihan: foto yang sedang dibuka, semua Pick, foto yang dipilih, atau semua foto. Setelah selesai, klik **📂 Buka folder** untuk langsung membuka hasilnya.
11d. **Cari nama file:** kotak 🔍 di toolbar (**Ctrl+F**). Bisa mencari beberapa sekaligus dengan dipisah koma atau spasi, misalnya `3542, 3548`. Enter membuka hasil pertama, Esc menghapus pencarian.
11b. **💾 Simpan foto ini**: ekspor cepat foto yang sedang dibuka saja.
12. **Ekspor** ke JPEG resolusi penuh. Opsional: tulis rating dan label ke file `.xmp` supaya hasil culling terbaca di Lightroom.

**RAW:** preview dan hasil ekspor diproses dengan cara yang sama, jadi warna dan bingkainya identik. Kalau data RAW sebuah file rusak atau tidak didukung, CuciFoto otomatis memakai JPEG yang tertanam di file itu (warna kamera, biasanya resolusi penuh), jadi foto tetap bisa diedit dan diekspor. Opsi *Warna seperti JPEG kamera* (di bagian Edit) meniru warna bawaan kamera. Matikan kalau ingin warna RAW netral.

Semua proses (analisis, edit massal, ekspor) bisa dihentikan dengan tombol **✕ Batal** di samping progress bar.

**Filter & urutan:** tab *Diedit* menampilkan hanya foto yang sudah diedit. Urutan *⇅ Edit terbaru* menaruh foto yang paling baru diedit di atas.

**Thumbnail:** pilih *🖼 Asli* atau *✎ Hasil edit* di toolbar. Mode hasil edit menampilkan crop, pas foto, background, dan warna di grid, jadi semua hasil bisa dicek sekilas sebelum ekspor.

**Menambah foto ke folder:** salin foto baru ke folder, lalu klik **🔄 Perbarui**. Tombol ini otomatis menyala, misalnya "Perbarui (3 perubahan)", kalau ada foto baru atau foto yang dihapus. Hanya foto baru yang dianalisis. Foto yang sudah dihapus dari folder dikeluarkan dari daftar. Edit, crop, pas foto, dan Pick/Reject foto lama tidak berubah. File yang sebelumnya gagal dibuka dicoba lagi.

**⟲ Reset** menganalisis ulang semuanya dari awal dan **menghapus semua edit** di folder itu. Pakai hanya kalau memang perlu.

Pekerjaan tersimpan otomatis di subfolder `.pilahfoto` di dalam folder foto, jadi folder bisa dibuka lagi kapan saja tanpa analisis ulang.

## Kecepatan

- Jendela aplikasi dan pemrosesan foto berjalan di proses terpisah, jadi jendela tetap responsif walaupun sedang menganalisis atau memproses RAW.
- Membuka preview foto RAW pertama kali butuh ±1 detik. Foto sebelum dan sesudahnya disiapkan otomatis di latar belakang, jadi pindah foto dengan ← → terasa cepat.
- Saat dibuka, CuciFoto menampilkan splash screen sampai mesin pemroses dan model AI pemisah background siap (biasanya beberapa detik), jadi tampilan utama langsung bisa diklik.
- Model AI pemisah background dimuat di latar belakang saat aplikasi dibuka. Pada pemakaian pertama di komputer baru, model diunduh dulu (±170 MB, sekali saja).

## Tampilan

**🔍 Zoom (kaca pembesar):** klik tombol Zoom di atas preview (atau tekan Z), lalu arahkan mouse ke foto. Lensa menampilkan hasil ekspor yang sebenarnya dalam resolusi penuh. Scroll untuk 50–400%. Zoom pertama tiap foto RAW butuh beberapa detik.

Tiga kolom: **grid foto | preview | panel edit**. Panel edit punya scroll sendiri, jadi preview selalu terlihat saat menggeser slider. Tekan **G** (atau tombol ◧ Grid) untuk menyembunyikan grid supaya preview lebih besar.

## Shortcut

| Tombol | Fungsi |
|---|---|
| ← → | foto sebelumnya / berikutnya |
| P / X | Pick / Reject |
| 1–5 | rating bintang |
| A | auto edit foto ini |
| C | crop (Enter = terapkan, Esc = batal) |
| B (tahan) | lihat sebelum diedit |
| Spasi | layar penuh |
| Ctrl+Z / Ctrl+Shift+Z (atau Ctrl+Y) | undo / redo |
| Ctrl+A | pilih semua foto di tampilan |
| Shift+klik / Ctrl+klik | pilih rentang / pilih satu-satu |
| Esc | batal pilih |
| Z | kaca pembesar (scroll = ubah zoom) |
| G | sembunyikan/tampilkan grid |
| Ctrl+E | ekspor foto yang sedang dibuka |
| Ctrl+F | cari nama file |
| Klik kanan foto | menu: ekspor, pick, reject, pilih |
| Klik dua kali di slider | reset slider ke 0 |

## Struktur kode

```
app.py            server lokal + jendela desktop (Flask + pywebview)
static/index.html antarmuka
core/loader.py    baca JPEG/RAW (rawpy/LibRaw), pakai JPEG tertanam supaya cepat
core/faces.py     deteksi wajah & mata (OpenCV)
core/culling.py   skor ketajaman, eksposur, mata, pengelompokan duplikat
core/autoedit.py  auto edit, slider, belajar gaya
core/retouch.py   haluskan kulit, hapus noda, cerahkan mata
core/background.py pisahkan orang & ganti warna background
core/pasfoto.py   crop otomatis pas foto 3x4, 2x3, 4x6
core/watermark.py watermark teks/logo
core/smallcopy.py salinan kecil (JPG ringan) dengan EXIF tetap terjaga
core/straighten.py luruskan foto (mata/bahu)
```

## Batasan versi ini

- Deteksi wajah dan mata memakai model klasik OpenCV. Cepat dan tanpa internet, tapi kadang meleset untuk wajah miring, berkacamata hitam, atau wajah kecil. Hasil "mata tertutup?" sebaiknya dicek ulang.
- "Belajar gaya" meniru warna dan tonal secara keseluruhan. Belum seperti Aftershoot yang mempelajari setelan per foto dari katalog Lightroom.
- Ekspor RAW memakai proses standar LibRaw, belum seakurat Lightroom/Camera Raw.

Bisa ditingkatkan nanti: model AI untuk wajah dan mata (MediaPipe), ekspor setelan ke XMP Lightroom (bukan hanya rating), dan installer `.exe` / `.app`.
