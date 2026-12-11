# Dukungan Cawapres di Live Chat KompasTV

Dashboard lokal untuk mengikuti perubahan porsi dukungan terhadap Andi Amran Sulaiman dan Sugiono di live chat Sidang Paripurna MPR pada 11 Desember 2026. Dashboard menampilkan perbandingan saat ini, tren kumulatif per menit dalam WIB, dan jumlah pesan yang sudah diproses. [Siaran KompasTV](https://www.youtube.com/watch?v=ipuGdetYylg)

Pada sidang tersebut, MPR memilih Andi Amran Sulaiman sebagai Wakil Presiden. Dashboard mendokumentasikan reaksi di live chat selama siaran. [Laporan Associated Press](https://apnews.com/article/943d5190d8b067e78798542813d91e45)

## Coba demo

Jalankan dengan Python 3.11 atau lebih baru. Dari folder proyek di PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

Pada macOS atau Linux, gunakan `.venv/bin/python` untuk instalasi dan menjalankan Streamlit. Buka **Demo sintetis** untuk mencoba grafik tanpa API key. Data demo memakai pesan dan waktu pengiriman buatan yang diproses melalui model yang sama.

## Perekaman langsung

1. Aktifkan **YouTube Data API v3** pada proyek Google Cloud dan buat API key yang dibatasi untuk layanan itu. [Panduan Google](https://developers.google.com/youtube/data/guides/authentication)
2. Di dashboard, pilih **Live chat**, masukkan key di panel **Perekaman live chat**, lalu klik **Mulai rekam**. Dashboard memperbarui tampilan setiap lima detik.
3. Jalankan Streamlit selama perekaman. Perekam menyimpan pesan dan posisi baca di SQLite agar bisa melanjutkan dari token terakhir selagi token masih berlaku.

Jika variabel lingkungan `YOUTUBE_API_KEY` tersedia, dashboard dapat memulai perekaman otomatis. Untuk merekam dari terminal saja, jalankan `python live_chat.py` dengan variabel yang sama. Gunakan satu perekam pada satu waktu. Endpoint live hanya tersedia ketika chat siaran aktif dan memberi sebagian riwayat terbaru saat pertama terhubung. [Dokumentasi Live Chat](https://developers.google.com/youtube/data/reference/rest/v3/liveChatMessages/list)

## Alur data

```mermaid
flowchart LR
    A[YouTube Live Chat] --> B[Perekam Python]
    B --> C[(SQLite)]
    C --> D[Naive Bayes per calon]
    D --> C
    C --> E[Streamlit]
```

Model dilatih dari contoh singkat buatan tangan dan berjalan di CPU. Untuk tiap calon, **porsi dukungan** adalah jumlah penilaian positifnya dibagi total penilaian positif kedua calon. Satu pesan yang positif terhadap keduanya memberi masing-masing satu penilaian positif.

Grafik mengakumulasikan penilaian berdasarkan menit pengiriman pesan. Titik pertama muncul saat total positif lebih dari nol. Pesan tanpa waktu pengiriman hanya muncul di ringkasan. Opsi **Cuplikan chat** tersedia jika file lokal `snapshot-kompastv.txt` ada.

Hasil menggambarkan chat yang tercatat. Akurasi model pada chat pemilihan ini belum diukur, terutama untuk sarkasme, slang, dan rujukan tanpa nama atau nomor calon.

## Pengujian dan data lokal

```powershell
python -m unittest -v
```

Tes mencakup deduplikasi, kelanjutan token, klasifikasi per calon, dan tren kumulatif. File database, cuplikan chat, virtual environment, dan konfigurasi rahasia diabaikan Git. Jalankan dashboard dengan kontrol perekaman di localhost.
