"""SQLite şeması ve demo verisi."""

import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

from . import ayarlar

SEMA = """
CREATE TABLE musteriler (id TEXT PRIMARY KEY, ad TEXT NOT NULL);
CREATE TABLE urunler (
    ad TEXT PRIMARY KEY, kategori TEXT NOT NULL,
    fiyat INTEGER NOT NULL, stok INTEGER NOT NULL CHECK (stok >= 0));
CREATE TABLE siparisler (
    no TEXT PRIMARY KEY, musteri_id TEXT NOT NULL REFERENCES musteriler(id),
    urun TEXT NOT NULL REFERENCES urunler(ad), tutar INTEGER NOT NULL,
    durum TEXT NOT NULL, teslim_tarihi TEXT);
CREATE TABLE talepler (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    siparis_no TEXT NOT NULL UNIQUE REFERENCES siparisler(no),
    tur TEXT NOT NULL, neden TEXT, yeni_urun TEXT, tutar INTEGER NOT NULL,
    durum TEXT NOT NULL, olusturma TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
"""

MUSTERILER = [("M-1", "Deniz Yılmaz"), ("M-2", "Ekin Kaya")]
URUNLER = [
    ("Kablosuz Kulaklık", "Ses", 2400, 8),
    ("Bluetooth Hoparlör", "Ses", 1500, 5),
    ("Mekanik Klavye", "Bilgisayar Aksesuarı", 1850, 3),
    ("Ergonomik Klavye", "Bilgisayar Aksesuarı", 2200, 4),
    ("Kablosuz Mouse", "Bilgisayar Aksesuarı", 850, 0),
    ("Elektrikli Diş Fırçası", "Kişisel Bakım", 1200, 12),
    ("Laptop", "Bilgisayar", 48000, 2),
    ("Akıllı Saat", "Giyilebilir", 5600, 6),
    ("Kahve Makinesi", "Mutfak", 3200, 7),
]
# (no, müşteri, ürün, tutar, durum, kaç gün önce teslim edildi)
SIPARISLER = [
    ("ORD-101", "M-1", "Kablosuz Kulaklık", 2400, "teslim edildi", 5),
    ("ORD-102", "M-1", "Mekanik Klavye", 1850, "teslim edildi", 20),
    ("ORD-103", "M-1", "Elektrikli Diş Fırçası", 1200, "teslim edildi", 3),
    ("ORD-104", "M-1", "Laptop", 48000, "teslim edildi", 6),
    ("ORD-105", "M-1", "Akıllı Saat", 5600, "hazırlanıyor", None),
    ("ORD-106", "M-1", "Kahve Makinesi", 3200, "teslim edildi", 45),
    ("ORD-201", "M-2", "Kablosuz Mouse", 850, "kargoda", None),
    ("ORD-202", "M-2", "Bluetooth Hoparlör", 1500, "teslim edildi", 10),
]


@contextmanager
def baglan(yol: Path | None = None):
    """Hata olursa geri alınan, çıkışta kapanan bağlantı."""
    db = sqlite3.connect(yol or ayarlar.MAGAZA_DB, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def sifirla() -> None:
    """Demo verisini baştan kurar. Teslim tarihleri bugüne göre hesaplanır."""
    with baglan() as db:
        for tablo in ("talepler", "siparisler", "urunler", "musteriler"):
            db.execute(f"DROP TABLE IF EXISTS {tablo}")
        db.executescript(SEMA)
        db.executemany("INSERT INTO musteriler VALUES (?, ?)", MUSTERILER)
        db.executemany("INSERT INTO urunler VALUES (?, ?, ?, ?)", URUNLER)
        bugun = date.today()
        db.executemany(
            "INSERT INTO siparisler VALUES (?, ?, ?, ?, ?, ?)",
            [(*s[:5], None if s[5] is None else (bugun - timedelta(days=s[5])).isoformat())
             for s in SIPARISLER],
        )


def hazirla() -> None:
    """Veritabanı yoksa oluşturur, varsa dokunmaz."""
    with baglan() as db:
        var = db.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'talepler'").fetchone()
    if not var:
        sifirla()
