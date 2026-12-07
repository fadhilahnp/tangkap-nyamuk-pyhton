# 🦟 Tangkap Nyamuk - Game Pembelajaran Berbasis Gestur Tangan

Game edukasi interaktif berbasis visi komputer di mana pemain menangkap nyamuk pembawa pilihan jawaban menggunakan gestur tangan di depan webcam.

---

## 🚀 Mengapa Versi Tkinter Jauh Lebih Responsif?

Pada versi Web (Flask), terdapat beberapa faktor yang menyebabkan respon gestur terasa lambat/kurang responsif:
1. **Network & HTTP Polling Latency**: Browser melakukan `fetch('/api/gesture_data')` setiap frame melalui HTTP, menimbulkan latensi bolak-balik request-response.
2. **Buffering Video Stream**: Browser mem-buffer aliran video MJPEG (`/video_feed`), menyebabkan tampilan kamera di layar terlambat 200–500 ms dibandingkan gerakan tangan sebenarnya.
3. **Heavy Smoothing Lag**: Nilai filter smoothing tetap (`alpha = 0.35`) menahan posisi lama sehingga kursor terasa tertinggal.

### Peningkatan di Versi Tkinter:
* **Zero Latency (0 ms)**: Pemrosesan MediaPipe dan rendering frame berjalan langsung di memori lokal (tanpa HTTP / jaringan).
* **Buffer-Free Camera Capture**: `CameraThread` beroperasi dengan `CAP_PROP_BUFFERSIZE = 1` dan thread terpisah, memastikan frame yang diproses selalu merupakan frame terbaru dari sensor kamera.
* **Adaptive Exponential Moving Average (Adaptive EMA)**:
  * Gerakan cepat (saat menyambar nyamuk) menggunakan alpha tinggi (~0.90) untuk respon instan tanpa lag.
  * Gerakan lambat / melayang menggunakan alpha rendah (~0.50) untuk menjaga kestabilan tanpa jitter.
* **Deteksi Kepalan Tangan Presisi**: Memeriksa sudut sendi artikulasi PIP dan rasio telapak tangan secara real-time.

---

## 🎮 Cara Menjalankan

### Melalui Shell Script:
```bash
./run_tkinter.sh
```

### Melalui Python Virtual Environment:
```bash
./venv/bin/python app.py
```
atau (jika venv aktif):
```bash
python app.py
```

---

## 📦 Membuat Executable Mandiri (1 File dengan PyInstaller)

Aplikasi ini sudah dilengkapi konfigurasi [`app.spec`](app.spec) agar model (`hand_landmarker.task`), library native MediaPipe/OpenCV, dan soal awal (`questions.json`) ikut ter-bundle ke dalam **1 file executable mandiri**:

```bash
pip install pyinstaller
pyinstaller --clean --noconfirm app.spec
```

Hasil executable tunggal (`dist/app.exe` di Windows atau `dist/app` di Linux) dapat langsung dijalankan di mana saja tanpa memerlukan file tambahan di sebelahnya.

---

## 🕹️ Mode & Fitur Permainan

1. **🎮 Mulai Permainan (1 Pemain)**:
   * 4 nyamuk membawa pilihan jawaban (A, B, C, D) terbang bebas di layar.
   * Gerakkan tangan untuk mengarahkan retikel ke nyamuk yang benar.
   * Kepalkan tangan (✊) untuk menangkap nyamuk.
   * Skor bertambah dan soal otomatis berlanjut ke nomor berikutnya.

2. **⚔️ Mode Versus (1 vs 1)**:
   * **Cukup menggunakan 1 kamera**.
   * Layar dibagi dua: **Pemain 1** di sisi **kiri** (retikel Cyan), **Pemain 2** di sisi **kanan** (retikel Oranye).
   * 4 nyamuk di area kiri untuk P1, dan 4 nyamuk di area kanan untuk P2.
   * Siapa cepat dan tepat menangkap jawaban benar mendapat poin. Jawaban salah mengurangi 1 poin.

3. **📝 Kelola Soal**:
   * Tambah soal baru dengan form input.
   * Hapus soal terpilih atau hapus semua.
   * **Import dari JSON** dengan konfirmasi (Ganti Semua / Tambahkan).
   * **Export ke JSON**.
   * Unduh file template JSON.
   * Muat kembali contoh soal default (8 soal).

4. **⚙️ Pengaturan**:
   * Pilihan index perangkat webcam (0, 1, 2).
   * Pengaturan radius tangkap (Hit Radius: 80–160 px).

