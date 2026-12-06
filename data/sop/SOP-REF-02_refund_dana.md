---
sop_id: SOP-REF-02
judul: Kebijakan Refund dan Pengembalian Dana
kategori: refund
versi: 2.0
tanggal_berlaku: 2026-01-20
aktif: true
---

# SOP-REF-02: Kebijakan Refund dan Pengembalian Dana

## Pasal 1 — Syarat dan Nominal Refund
- Refund penuh (100% harga barang + ongkir awal) diberikan jika barang rusak saat diterima, salah kirim, atau pesanan dibatalkan sebelum dikirim.
- Refund sebagian (harga barang saja tanpa ongkir awal) berlaku jika retur atas inisiatif pelanggan (salah ukuran/berubah pikiran) dan barang diterima kembali dalam kondisi utuh.
- Pesanan yang sudah berstatus `selesai` dan melewati tenggat retur tidak memenuhi syarat refund otomatis.

## Pasal 2 — Metode dan Estimasi Pencairan Refund
- Pengembalian ke dompet digital (**OVO**, **GoPay**, **DANA**, **ShopeePay**): estimasi **1–2 hari kerja** setelah barang retur diverifikasi gudang (atau setelah pembatalan disetujui).
- Pengembalian ke rekening bank (BCA, Mandiri, BRI, BNI): estimasi **2–3 hari kerja**.
- Pengembalian ke Kartu Kredit: estimasi **7–14 hari kerja** sesuai siklus billing bank penerbit.
- Pesanan COD (Cash on Delivery) yang disetujui refund akan ditransfer ke rekening bank atau e-wallet (OVO/GoPay/DANA) atas nama pemilik akun yang sama.

## Pasal 3 — Otorisasi dan Pencegahan Fraud
- CS AI **tidak memiliki wewenang** menyetujui pencairan dana secara langsung tanpa verifikasi syarat retur dan validasi data pesanan.
- Nominal refund di atas **Rp 1.000.000** atau akun dengan riwayat komplain berulang wajib ditinjau agen manusia (eskalasi).
- Klaim refund ganda untuk `order_id` yang sudah memiliki status refund `approved` atau `completed` wajib ditolak otomatis.
