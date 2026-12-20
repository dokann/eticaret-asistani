"""Ajanların kullanabildiği araçlar.

Hiçbir araç veriyi değiştirmez. `*_oner` araçları yalnızca kuralları işletip bir
öneri üretir; öneriyi müşteri onayladıktan sonra graf uygular.
"""

import json
import re
from dataclasses import dataclass
from functools import wraps
from typing import Literal

from langchain.tools import ToolRuntime
from langchain_core.tools import tool

from . import servis
from .metin import kucult, tl
from .rag import politika_arama


@dataclass(frozen=True)
class Baglam:
    """Oturumdan gelir, modele gösterilmez. Model başka müşteri adına işlem yapamaz."""
    musteri_id: str
    musteri_sozleri: str = ""
    konusma: str = ""  # Geçmiş dahil; sipariş numarası burada geçmelidir


_KUSUR = re.compile(r"boz(uk|ul)|kır(ık|ıl)|arıza|çalışm|kusur|hasar|defo|çatla|yanlış|eksik")


def _neden(secilen: str, baglam: Baglam) -> str:
    """Model 'kusurlu' dese bile müşteri bunu söylemediyse cayma sayılır.
    Kusurlu iade süreyi uzatır ve kargo ücretini siler; karar modele bırakılamaz."""
    if secilen == "kusurlu" and _KUSUR.search(kucult(baglam.musteri_sozleri)):
        return "kusurlu"
    return "cayma"


def _arac(fn, dogrudan: bool = False):
    """Çıktıyı JSON'a çevirir, hataları ajanın okuyabileceği sonuca dönüştürür.
    `dogrudan` ise ajan bu araçtan sonra durur."""
    @wraps(fn)
    def sar(*args, **kwargs):
        try:
            sonuc, ek = fn(*args, **kwargs)
        except servis.IslemHatasi as e:
            sonuc, ek = {"ok": False, "hata": str(e)}, {"engel": True}
        except Exception as e:  # Araç hatası sohbeti düşürmemeli
            sonuc = {"ok": False, "hata": "Servise şu anda ulaşılamıyor."}
            ek = {"engel": False, "ariza": repr(e)}
        return json.dumps(sonuc, ensure_ascii=False), ek
    return tool(sar, response_format="content_and_artifact", return_direct=dogrudan)


def _islem_araci(fn):
    """İşlem ajanı tek araç çağırıp durur; kendi başına başka bir işlem deneyemez."""
    return _arac(fn, dogrudan=True)


def _gorunum(s: dict) -> dict:
    return {k: v for k, v in {**s, "tutar": tl(s["tutar"])}.items() if v is not None}


@_arac
def politika_ara(sorgu: str):
    """Mağaza politikalarında arar: iade, değişim, kargo, iptal, geri ödeme, garanti, fatura."""
    bulunan = politika_arama().ara(sorgu)
    return ({"ok": True, "parcalar": [{k: p[k] for k in ("kaynak", "metin")} for p in bulunan]},
            {"kaynaklar": bulunan})


@_arac
def siparislerim(runtime: ToolRuntime[Baglam]):
    """Müşterinin tüm siparişlerini listeler."""
    liste = servis.siparisler(runtime.context.musteri_id)
    alanlar = ("no", "urun", "tutar", "durum", "acik_talep")
    return {"ok": True, "siparisler": [
        {k: v for k, v in _gorunum(s).items() if k in alanlar} for s in liste]}, {}


@_arac
def siparis_detay(siparis_no: str, runtime: ToolRuntime[Baglam]):
    """ORD-101 biçimindeki numarayla tek siparişin durumunu ve varsa talebini getirir."""
    return {"ok": True, **_gorunum(servis.siparis_detay(runtime.context.musteri_id, siparis_no))}, {}


@_arac
def urun_ara(kelime: str):
    """Ürün adı veya kategorisiyle fiyat ve stok arar. Örnek: 'klavye'."""
    bulunan = servis.urun_ara(kelime)
    return {"ok": True, "urunler": [{**u, "fiyat": tl(u["fiyat"])} for u in bulunan]}, {}


@_arac
def uygunluk_kontrol(siparis_no: str, islem: Literal["iade", "degisim", "iptal"],
                     runtime: ToolRuntime[Baglam],
                     neden: Literal["cayma", "kusurlu"] = "cayma"):
    """Siparişin iade, değişim veya iptale uygun olup olmadığına bakar. İşlem başlatmaz.
    neden: normalde 'cayma'. Yalnızca görevde ürünün bozuk, kırık veya yanlış geldiği yazıyorsa 'kusurlu'."""
    _, karar = servis.degerlendir(runtime.context.musteri_id, siparis_no, islem,
                                  _neden(neden, runtime.context))
    return ({"ok": True, "siparis_no": siparis_no, "islem": islem,
             "uygun": karar.uygun, "aciklama": karar.aciklama},
            {"engel": not karar.uygun})


def _soylenen_urun(baglam: Baglam, siparis_no: str) -> str | None:
    """Model ürün adını iletmediyse müşterinin mesajlarında tam adı geçen ürünü bulur."""
    sozler = kucult(baglam.musteri_sozleri)
    mevcut = servis.siparis_detay(baglam.musteri_id, siparis_no)["urun"]
    adlar = [u["ad"] for u in servis.urun_ara()
             if kucult(u["ad"]) in sozler and u["ad"] != mevcut]
    return adlar[0] if len(adlar) == 1 else None


def _oner(baglam: Baglam, siparis_no: str, tur: str, neden: str = "cayma",
          yeni_urun: str | None = None):
    if not set(re.findall(r"\d+", siparis_no)) & set(re.findall(r"\d+", baglam.konusma)):
        # Küçük model eksik numarayı uydurabiliyor; uydurma numarayla işlem hazırlanmaz.
        raise servis.IslemHatasi("Bu işlem için sipariş numaranızı yazar mısınız?")
    siparis, karar = servis.degerlendir(baglam.musteri_id, siparis_no, tur, neden, yeni_urun)
    if not karar.uygun:
        return ({"ok": False, "siparis_no": siparis["no"], "islem": tur,
                 "hata": karar.aciklama}, {"engel": True})
    if tur == "degisim" and not yeni_urun:
        return ({"ok": True, "siparis_no": siparis["no"], "durum": "ÜRÜN SEÇİMİ GEREKLİ",
                 "aciklama": karar.aciklama + " Müşteri yeni ürünü seçmeli.",
                 "secenekler": servis.degisim_secenekleri(siparis)}, {})
    oneri = {"tur": tur, "siparis_no": siparis["no"], "urun": siparis["urun"],
             "neden": neden, "yeni_urun": yeni_urun, "tutar": karar.tutar,
             "aciklama": karar.aciklama}
    return ({"ok": True, "siparis_no": siparis["no"], "islem": tur,
             "durum": "MÜŞTERİ ONAYI BEKLİYOR", "aciklama": karar.aciklama},
            {"oneri": oneri})


@_islem_araci
def iade_oner(siparis_no: str, neden: Literal["cayma", "kusurlu"],
              runtime: ToolRuntime[Baglam]):
    """İade talebi hazırlar ve müşterinin onayına sunar.
    neden: normalde 'cayma'. Yalnızca görevde ürünün bozuk, kırık veya yanlış geldiği yazıyorsa 'kusurlu'."""
    return _oner(runtime.context, siparis_no, "iade",
                 _neden(neden, runtime.context))


@_islem_araci
def degisim_oner(siparis_no: str, runtime: ToolRuntime[Baglam], yeni_urun: str = ""):
    """Değişim talebi hazırlar ve müşterinin onayına sunar.
    yeni_urun: müşterinin istediği ürünün adı. Müşteri ürün söylemediyse boş bırak;
    seçenekler listelenir."""
    return _oner(runtime.context, siparis_no, "degisim",
                 yeni_urun=yeni_urun.strip() or _soylenen_urun(runtime.context, siparis_no))


@_islem_araci
def iptal_oner(siparis_no: str, runtime: ToolRuntime[Baglam]):
    """Kargoya verilmemiş siparişin iptalini hazırlar ve müşterinin onayına sunar."""
    return _oner(runtime.context, siparis_no, "iptal")


POLITIKA_ARACLARI = [politika_ara]
SIPARIS_ARACLARI = [siparislerim, siparis_detay, urun_ara, uygunluk_kontrol]
ISLEM_ARACLARI = [iade_oner, degisim_oner, iptal_oner]
