"""Mağaza işlemleri. Her fonksiyon müşteri kimliğini ister ve sahipliği denetler."""

import re
from datetime import date

from . import kurallar
from .metin import ISLEM_ADI, kucult, tl
from .veritabani import baglan


class IslemHatasi(Exception):
    """Kullanıcıya gösterilebilecek, beklenen bir hata."""


def musteriler() -> list[dict]:
    with baglan() as db:
        return [dict(r) for r in db.execute("SELECT * FROM musteriler ORDER BY id")]


def _no_duzelt(no: str) -> str:
    """'102', 'ord 102' ve '102 numaralı' yazımlarını 'ORD-102' yapar."""
    rakam = re.search(r"\d+", no)
    return f"ORD-{rakam[0]}" if rakam else no.strip()


def _siparis(db, musteri_id: str, no: str) -> dict:
    no = _no_duzelt(no)
    # Başkasının siparişi ile olmayan sipariş aynı hatayı verir; varlığı sızdırılmaz.
    satir = db.execute(
        """SELECT s.no, s.urun, u.kategori, s.tutar, s.durum, s.teslim_tarihi,
                  t.id AS talep_id, t.tur AS talep_tur, t.durum AS talep_durum
           FROM siparisler s JOIN urunler u ON u.ad = s.urun
           LEFT JOIN talepler t ON t.siparis_no = s.no
           WHERE s.no = ? AND s.musteri_id = ?""",
        (no, musteri_id)).fetchone()
    if satir is None:
        raise IslemHatasi(f"{no} numaralı sipariş bu hesapta bulunamadı.")
    s = dict(satir)
    talep_id, tur, durum = s.pop("talep_id"), s.pop("talep_tur"), s.pop("talep_durum")
    s["acik_talep"] = f"TLP-{talep_id} ({ISLEM_ADI[tur]}, {durum})" if talep_id else None
    s["teslimden_beri_gun"] = (
        (date.today() - date.fromisoformat(s["teslim_tarihi"])).days
        if s["teslim_tarihi"] else None)
    return s


def siparis_detay(musteri_id: str, no: str) -> dict:
    with baglan() as db:
        return _siparis(db, musteri_id, no)


def siparisler(musteri_id: str) -> list[dict]:
    with baglan() as db:
        nolar = [r["no"] for r in db.execute(
            "SELECT no FROM siparisler WHERE musteri_id = ? ORDER BY no", (musteri_id,))]
        return [_siparis(db, musteri_id, no) for no in nolar]


def urun_ara(kelime: str = "") -> list[dict]:
    """Ürün adı veya kategorisinde arar; tüm kelimeler geçmelidir."""
    aranan = kucult(kelime).split()
    with baglan() as db:
        hepsi = [dict(r) for r in db.execute("SELECT * FROM urunler ORDER BY ad")]
    return [u for u in hepsi
            if all(k in kucult(f"{u['ad']} {u['kategori']}") for k in aranan)]


def _urun(db, ad: str) -> dict:
    for r in db.execute("SELECT * FROM urunler"):
        if kucult(r["ad"]) == kucult(ad.strip()):
            return dict(r)
    raise IslemHatasi(f"'{ad}' adında bir ürün yok.")


def degisim_secenekleri(siparis: dict) -> list[dict]:
    return [{"ad": u["ad"], "fiyat": tl(u["fiyat"]), "stok": u["stok"]}
            for u in urun_ara()
            if u["kategori"] == siparis["kategori"] and u["stok"] > 0]


def _karar(db, siparis: dict, tur: str, neden: str, yeni_urun: str | None):
    if tur == "iade":
        return kurallar.iade_karari(siparis, neden)
    if tur == "degisim":
        return kurallar.degisim_karari(
            siparis, _urun(db, yeni_urun) if yeni_urun else None)
    if tur == "iptal":
        return kurallar.iptal_karari(siparis)
    raise IslemHatasi(f"Bilinmeyen işlem: {tur}")


def degerlendir(musteri_id: str, no: str, tur: str, neden: str = "cayma",
                yeni_urun: str | None = None) -> tuple[dict, kurallar.Karar]:
    """Hiçbir şeyi değiştirmeden işlemin uygun olup olmadığına bakar."""
    with baglan() as db:
        siparis = _siparis(db, musteri_id, no)
        return siparis, _karar(db, siparis, tur, neden, yeni_urun)


def uygula(musteri_id: str, oneri: dict) -> dict:
    """Onaylanan öneriyi işler.

    Öneri ile onay arasında durum değişmiş olabileceği için kurallar aynı
    transaction içinde yeniden çalışır. Müşteri gördüğünden farklı bir tutarı
    onaylamış sayılmaz.
    """
    with baglan() as db:
        db.execute("BEGIN IMMEDIATE")
        siparis = _siparis(db, musteri_id, oneri["siparis_no"])
        tur, yeni = oneri["tur"], oneri.get("yeni_urun")
        if tur == "degisim" and not yeni:
            raise IslemHatasi("Değişim için yeni ürün seçilmedi.")
        karar = _karar(db, siparis, tur, oneri.get("neden", "cayma"), yeni)
        if not karar.uygun:
            raise IslemHatasi(karar.aciklama)
        if karar.tutar != oneri["tutar"]:
            raise IslemHatasi("Tutar değişti, lütfen talebi yeniden oluşturun.")
        durum = "incelemede" if karar.inceleme else "onaylandı"
        talep_id = db.execute(
            "INSERT INTO talepler (siparis_no, tur, neden, yeni_urun, tutar, durum) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (siparis["no"], tur, oneri.get("neden"), yeni, karar.tutar, durum)).lastrowid
        if tur == "iptal":
            db.execute("UPDATE siparisler SET durum = 'iptal edildi' WHERE no = ?",
                       (siparis["no"],))
            db.execute("UPDATE urunler SET stok = stok + 1 WHERE ad = ?", (siparis["urun"],))
        elif tur == "degisim":
            db.execute("UPDATE urunler SET stok = stok - 1 WHERE ad = ?",
                       (_urun(db, yeni)["ad"],))
    return {"talep_no": f"TLP-{talep_id}", "tur": tur, "siparis_no": siparis["no"],
            "durum": durum, "aciklama": karar.aciklama}
