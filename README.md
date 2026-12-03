# SpikeRadar: paper trading spot berbasis volume spike

Sistem paper trading (uang simulasi) untuk Binance Spot. Sistem ini jalan sendiri 24 jam di GitHub Actions, tanpa VPS dan tanpa biaya, dan dashboard-nya bisa dibuka dari HP atau laptop lewat GitHub Pages.

## Aturan

| Aturan | Nilai |
|---|---|
| Sinyal | Volume candle 15m yang baru close ≥ 150% dari rata-rata 20 candle sebelumnya (naik 50%), dan candle-nya hijau |
| Modal awal | $5.000 |
| Ukuran per posisi | $100 |
| Take profit / Stop loss | +5% / −3% dari harga masuk |
| Maks trade per hari | 3 (dihitung per hari WITA; trade yang sudah tutup tetap dihitung) |
| Koin | 40 koin market cap teratas (CoinGecko) yang punya pair USDT aktif di Binance, tanpa stablecoin dan token wrapped. Daftarnya diperbarui tiap hari |
| Fee | 0,1% per sisi (fee spot standar Binance) |

Semua angka ini bisa diubah di `config.json` tanpa menyentuh kode.

### Detail cara kerja
- **Waktu scan**: setiap 15 menit, 1 menit setelah candle close (menit 01, 16, 31, 46).
- **Harga masuk**: harga terakhir saat scan berjalan, jadi bukan harga close candle sinyal. Ini lebih mirip kondisi nyata.
- **Kalau sinyalnya lebih dari jatah harian**, yang diambil adalah spike volume terbesar. Sinyal yang dilewati tetap dicatat di tab *Sinyal* beserta alasannya.
- **Satu koin hanya bisa punya satu posisi terbuka** dalam satu waktu.
- **Cek TP/SL memakai candle 1 menit** sejak pengecekan terakhir, jadi urutan harga akurat walaupun scan hanya tiap 15 menit. Kalau TP dan SL kena di menit yang sama, dianggap kena SL (perhitungan konservatif).
- **Candle hijau**: spike volume di candle merah biasanya berarti tekanan jual, jadi untuk sistem spot yang hanya bisa beli, candle seperti itu dilewati. Matikan dengan `"wajib_candle_hijau": false` kalau mau semua spike dihitung.

## Cara pasang (±10 menit, sekali saja)

1. **Buat akun GitHub** di github.com kalau belum punya.
2. **Buat repository baru**: klik **New repository**, beri nama misalnya `spikeradar`, pilih **Public**, lalu klik *Create*.
   *Repo harus Public supaya GitHub Actions dan Pages gratis tanpa batas. Isinya hanya data paper trading, tidak ada API key atau data pribadi.*
3. **Upload file**: di halaman repo, klik **Add file → Upload files**, lalu seret **seluruh isi** folder `spikeradar` hasil ekstrak zip (folder `bot`, `docs`, `.github`, dan file `config.json`, `README.md`). Klik **Commit changes**.
   > Folder `.github` diawali titik dan bisa tersembunyi. Di Windows, aktifkan *View → Hidden items* di File Explorer. Kalau folder itu tidak ikut ter-upload, buat manual: **Add file → Create new file**, isi nama `.github/workflows/scan.yml`, lalu tempel isi file `scan.yml`.
4. **Izinkan Actions menulis**: buka **Settings → Actions → General → Workflow permissions**, pilih **Read and write permissions**, lalu *Save*.
5. **Nyalakan dashboard**: buka **Settings → Pages**. Di bagian *Source* pilih **Deploy from a branch**, branch **main**, folder **/docs**, lalu *Save*.
6. **Jalankan scan pertama**: buka tab **Actions → SpikeRadar scan → Run workflow**. Setelah ±1 menit akan muncul centang hijau.
7. **Buka dashboard** di `https://<username-github-kamu>.github.io/spikeradar/`. Simpan alamat itu di HP (Add to Home screen).

Setelah itu sistem jalan sendiri setiap 15 menit, dan laptop atau HP boleh dimatikan.

## Mengubah atau mereset

- **Ubah aturan**: edit `config.json` langsung di GitHub (ikon pensil), lalu *Commit*. Perubahannya berlaku mulai scan berikutnya.
- **Reset ke modal awal**: buka **Actions → SpikeRadar scan → Run workflow**, centang *Reset paper trading*, lalu *Run*. Langkah ini menghapus semua riwayat.
- **Hentikan sementara**: buka **Actions → SpikeRadar scan → ⋯ → Disable workflow**.

## Hal yang perlu diketahui

- **Jadwal GitHub kadang telat** 5–20 menit saat server GitHub ramai. Kalau scan telat, candle yang terlewat tidak dihitung ulang, dan sistem langsung memeriksa candle terakhir yang sudah close. Pengecekan TP/SL tetap akurat karena memakai candle 1 menit.
- **GitHub menonaktifkan jadwal setelah 60 hari tanpa aktivitas** di repo. Commit otomatis dari bot biasanya sudah dihitung sebagai aktivitas. Kalau suatu saat berhenti, cukup klik *Enable workflow* lagi.
- **Harga live di dashboard** diambil dari `data-api.binance.vision`. Kalau jaringanmu memblokir Binance, dashboard otomatis memakai harga dari scan terakhir (maksimal 15 menit lalu).
- Ini **simulasi**. Hasil paper trading tidak menjamin hasil yang sama saat trading dengan uang sungguhan.

## Struktur file

```
bot/radar.py                 mesin scanner + paper trading (Python bawaan, tanpa pip)
config.json                  semua aturan trading
docs/index.html              dashboard
docs/state.json              dibuat otomatis: saldo, posisi, riwayat, sinyal
.github/workflows/scan.yml   jadwal 15 menit di GitHub Actions
tests_offline.py             uji logika (python tests_offline.py)
```

Mau mencoba di laptop dulu? Jalankan `python bot/radar.py`, lalu `cd docs` dan `python -m http.server 8000`, kemudian buka `http://localhost:8000`.
