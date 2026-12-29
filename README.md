# RixxAI

RixxAI adalah web chat bersama untuk model Ollama di ComputeHub Unismuh. Pengguna membuka tautan, memilih persona atau model, lalu mengobrol tanpa login. Tampilannya memakai gaya *liquid glass*: kontrol kaca mengambang di atas latar cahaya senja yang bergerak.

Kunci API ComputeHub hanya ada di server. Browser tidak pernah menerimanya.

## Fitur

- **Chat streaming.** Jawaban muncul kata demi kata, bisa dihentikan, dan bisa diminta ulang.
- **Pilihan model dan persona.** Ada 12 model chat dan lima persona: Asisten Umum, Asisten Kode, Penerjemah, Asisten Medis, dan SahabatAI.
- **Antrean dua slot.** ComputeHub menolak permintaan ketiga yang datang bersamaan untuk satu kunci. Server menahan permintaan berikutnya di antrean dan menampilkan nomor antrean ke pengguna.
- **Tanya jawab dokumen.** Pengguna mengunggah PDF, DOCX, TXT, atau MD. Server memecah teksnya dan membuat embedding dengan `bge-m3`. Jawaban menyertakan kutipan yang dipakai.
- **Riwayat percakapan.** Riwayat dan indeks dokumen tersimpan di IndexedDB browser tiap pengguna, bisa dicari, diganti nama, dan dihapus.
- **Penalaran terpisah.** Penalaran model seperti Qwen 3.6 dan MedGemma 1.5 tampil di panel yang bisa dilipat, terpisah dari jawaban.
- **Tema gelap dan terang**, tata letak ponsel, navigasi papan ketik, dan dukungan `prefers-reduced-motion`.

## Cara kerja

```text
Browser ──HTTPS──> RixxAI (FastAPI) ──Bearer kunci──> ComputeHub (Ollama)
   │                    │
   │                    ├─ pembatas permintaan per alamat IP
   │                    ├─ antrean FIFO, paling banyak 2 permintaan bersamaan
   │                    └─ baca dokumen di proses terpisah, potong teks, minta embedding
   │
   └─ IndexedDB: riwayat, potongan dokumen, vektor
```

Server tidak menyimpan data pengguna. Akibatnya server bisa berjalan di hosting gratis yang disknya terhapus saat layanan dinyalakan ulang, dan riwayat tiap pengguna tetap ada di perangkatnya sendiri.

| Bagian | Isi |
| --- | --- |
| `app/` | Backend FastAPI: rute, antrean, pembatas permintaan, klien ComputeHub, pembaca dokumen |
| `static/` | Frontend tanpa proses build: HTML, CSS, dan modul ES |
| `static/js/fx/` | Efek visual: latar WebGL, lensa pembias, kilau yang mengikuti kursor |
| `tests/` | Uji unit, uji API, dan uji browser |

## Menjalankan di komputer sendiri

Butuh Python 3.10 atau lebih baru.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # lalu isi COMPUTEHUB_API_KEY
.venv/bin/uvicorn app.main:create_app --factory --port 8000
```

Buka `http://localhost:8000`.

## Deploy

Aplikasi berjalan di <https://rixxai.vercel.app>. Tautan <https://khaidir16.github.io/rixxai/> meneruskan ke alamat itu.

### Vercel (dipakai sekarang)

Vercel menjalankan aplikasi FastAPI ini sebagai satu fungsi di paket Hobby yang gratis. `asgi.py` adalah titik masuknya, dan `[tool.vercel]` di `pyproject.toml` menunjuk ke sana.

```bash
python scripts/deploy_vercel.py
```

Skrip itu memakai API Vercel, jadi tidak butuh Vercel CLI atau Node. Skrip membaca token dari `~/.config/rixxai/vercel-token` dan kunci ComputeHub dari `.env`, membuat proyek bila belum ada, mengisi variabel lingkungan, mengunggah `app/`, `static/`, dan berkas pendukung, lalu menunggu sampai deployment siap. Berkas `.env` tidak ikut diunggah.

Skrip deploy menempatkan fungsi di Singapura (`sin1`), wilayah Vercel yang dekat dengan pengguna dan ComputeHub. Tanpa pengaturan itu, Vercel memakai Washington. Halaman, skrip, dan gaya disimpan di cache Vercel sampai deploy berikutnya.

Perbedaan dari server biasa:

- **Unggahan dibatasi 4 MB**, karena Vercel menolak kiriman di atas 4,5 MB.
- **Satu permintaan paling lama 300 detik**, jadi batas waktu jawaban diatur 280 detik.
- **Antrean dua slot berlaku per salinan fungsi.** Vercel bisa menjalankan lebih dari satu salinan saat ramai. Permintaan yang melebihi dua slot ComputeHub dicoba ulang sampai sekitar 90 detik, dan pengguna melihat status "Server AI sedang penuh, menunggu giliran".
- **`TRUSTED_PROXY_HOPS` bernilai 1.** Nilai itu sudah diperiksa lewat `/api/health`.

### Devbox dengan tunnel srv.us (cadangan)

```bash
bash scripts/serve-devbox.sh
```

Skrip itu menyalakan server di `127.0.0.1:8790` dan membuka tunnel [srv.us](https://srv.us), lalu menyalakan ulang keduanya bila ada yang berhenti. srv.us gratis dan tanpa akun, dan alamat publiknya tetap karena diturunkan dari kunci SSH di `~/.config/rixxai/tunnel_ed25519`. Alamat itu muncul di `.run/tunnel.log`.

Cara ini mati bila mesinnya mati. srv.us juga tidak meneruskan alamat IP pengunjung, sehingga semua pengunjung berbagi satu batas pemakaian, dan lalu lintasnya melewati server srv.us.

### Render

`render.yaml` siap dipakai, tetapi Render menolak membuat layanan dari akun tanpa kartu pembayaran, baik lewat dasbor maupun API, termasuk untuk paket gratis. Setelah kartu terpasang:

1. Buka <https://render.com/deploy?repo=https://github.com/khaidir16/rixxai> lalu tekan **Apply**.
2. Buka layanan `rixxai`, pilih **Environment**, lalu tambahkan `COMPUTEHUB_API_KEY`.

### Hugging Face Spaces

Workflow `.github/workflows/deploy-space.yml` menerbitkan aplikasi ke Docker Space. Hugging Face mewajibkan langganan PRO untuk Docker Space, jadi workflow itu hanya dijalankan manual. Isi secret `HF_TOKEN` dan `COMPUTEHUB_API_KEY` di repo sebelum menjalankannya.

Hosting lain yang menerima Docker bisa memakai `Dockerfile` di repo ini dengan variabel lingkungan yang sama.

### Alamat pengguna di balik proxy

Pembatas permintaan menghitung per alamat IP pengguna. Di balik reverse proxy, alamat itu dibaca dari header `X-Forwarded-For`, dan `TRUSTED_PROXY_HOPS` menyatakan jumlah proxy yang dipercaya.

Vercel memakai nilai 1. `render.yaml` mengisi nilai 2, karena Render menaruh Cloudflare dan proxy miliknya di depan aplikasi. Susunan seperti itu bisa berubah, jadi periksa sekali setelah deploy ke hosting baru:

1. Buka `https://alamat-anda/api/health` dari ponsel atau laptop.
2. Bandingkan kolom `client` dengan alamat IP publik perangkat itu, misalnya dari <https://ifconfig.me>.
3. Jika berbeda, ubah `TRUSTED_PROXY_HOPS` di dasbor hosting ke 1 atau 3, lalu periksa lagi sampai keduanya sama.

Nilai yang terlalu kecil membuat semua pengguna berbagi satu batas, sehingga satu orang bisa menghabiskan jatah semua orang. Nilai yang terlalu besar membuat batas bisa dihindari dengan memalsukan header.

Jika proxy berjalan di mesin yang sama dengan aplikasi, misalnya tunnel atau nginx yang tersambung lewat `127.0.0.1`, biarkan nilainya 0. Uvicorn sudah membaca header itu sendiri untuk sambungan dari alamat lokal.

## Konfigurasi

| Variabel | Bawaan | Arti |
| --- | --- | --- |
| `COMPUTEHUB_API_KEY` | wajib diisi | Kunci dari ComputeHub |
| `COMPUTEHUB_BASE_URL` | `https://computehub.lab.if.unismuh.ac.id` | Alamat gateway |
| `TRUSTED_PROXY_HOPS` | `0` | Jumlah reverse proxy di depan aplikasi |
| `MAX_CONCURRENCY` | `2` | Permintaan bersamaan ke gateway |
| `MAX_QUEUE` | `24` | Panjang antrean sebelum permintaan baru ditolak |
| `CHAT_RATE_PER_MINUTE` | `20` | Batas pesan per menit untuk satu alamat IP |
| `EMBED_RATE_PER_MINUTE` | `40` | Batas pencarian dokumen per menit untuk satu alamat IP |
| `DOCUMENT_RATE_PER_10_MINUTES` | `6` | Batas unggahan per sepuluh menit untuk satu alamat IP |
| `FRAME_ANCESTORS` | kosong | Situs yang boleh menampilkan aplikasi di dalam bingkai |
| `MAX_UPLOAD_MB` | `10` | Ukuran dokumen terbesar yang diterima |
| `STREAM_DEADLINE_SECONDS` | `360` | Lama terpanjang satu jawaban |
| `MAX_TICKETS_PER_CLIENT` | `3` | Jawaban yang boleh terbuka sekaligus untuk satu alamat IP |
| `APP_NAME` | `RixxAI` | Nama aplikasi |

Daftar model dan persona ada di `app/catalog.py`. Model yang tidak lagi tersedia di gateway otomatis hilang dari pilihan.

## Pengujian

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest             # uji unit dan API
.venv/bin/python -m pytest -m e2e      # uji browser, butuh Chromium dari Playwright
```

Kedua perintah dijalankan terpisah karena Playwright memakai event loop sendiri. Uji memakai gateway tiruan, jadi tidak menghabiskan kuota kunci. Uji browser juga menyimpan tangkapan layar ke `tests/artifacts/`.

## Perlindungan untuk layanan terbuka

- **Kunci API** hanya dibaca server dari variabel lingkungan dan tidak ikut ke proses pembaca dokumen.
- **Jatah per pengunjung.** Satu alamat IP dibatasi 20 pesan per menit dan paling banyak tiga jawaban terbuka sekaligus, sehingga satu orang tidak bisa mengisi kedua slot dan seluruh antrean.
- **Jawaban dibatasi** 4.096 token dan enam menit. Koneksi yang berhenti membaca selama 30 detik diputus dan slotnya dikembalikan.
- **Dokumen dibaca di proses anak** dengan batas 20 detik CPU dan 256 MB memori. Hanya satu dokumen yang dibaca pada satu waktu.
- **Jawaban model disaring** sebelum ditampilkan. HTML mentah tampil sebagai teks, gambar dibuang, dan tautan hanya boleh `http`, `https`, atau `mailto`.
- **Kutipan dokumen** dikirim ke model di giliran pengguna, bukan di instruksi sistem, sehingga isi dokumen tidak bisa menimpa aturan persona.
- **Header keamanan** mencakup Content Security Policy tanpa skrip atau gaya sebaris, dan kiriman dari situs lain ke API ditolak.

## Catatan pemakaian bersama

- Semua pemakaian tercatat atas nama pemilik kunci di ComputeHub. Tanyakan ke pengelola lab apakah kunci boleh dipakai untuk layanan bersama.
- Aplikasi ini terbuka tanpa login. Pembatas permintaan dan antrean melindungi kuota, tetapi siapa pun yang punya tautan bisa memakainya.
- Persona Asisten Medis hanya untuk belajar dan bukan pengganti dokter.
- Model `phi4-reasoning:plus` tidak dimasukkan ke katalog karena di gateway ini model itu mengeluarkan penalaran panjang tanpa sampai ke jawaban.

## Keterbatasan yang diketahui

- Lensa pembias di tepi kaca hanya aktif di browser berbasis Chromium pada perangkat dengan mouse. Browser lain menampilkan kaca buram biasa.
- Pada perangkat yang menggambar terlalu lambat, latar berhenti bergerak dan lensa dimatikan otomatis.
- Uji browser hanya berjalan di Chromium. Safari dan Firefox belum diuji.
- PDF hasil pindai tidak terbaca karena aplikasi tidak menjalankan OCR.
- Dokumen yang menghasilkan lebih dari 240 potongan dipakai sebagian, dan aplikasi memberi tahu pengguna saat itu terjadi.
- Riwayat tidak berpindah antarperangkat karena tersimpan di browser.

## Pustaka pihak ketiga

| Pustaka | Lisensi |
| --- | --- |
| [marked](https://github.com/markedjs/marked) | MIT |
| [DOMPurify](https://github.com/cure53/DOMPurify) | Apache-2.0 atau MPL-2.0 |
| [highlight.js](https://github.com/highlightjs/highlight.js) | BSD-3-Clause |
| [Plus Jakarta Sans](https://github.com/tokotype/PlusJakartaSans) | SIL Open Font License 1.1 |
| [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono) | SIL Open Font License 1.1 |
