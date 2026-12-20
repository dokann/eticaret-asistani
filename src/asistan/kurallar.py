"""İş kuralları: data/politikalar altındaki belgelerin kod karşılığı.

Yan etkisi yoktur ve LLM içermez. İade, değişim ve iptal kararlarını
dil modeli değil bu fonksiyonlar verir.
"""

from dataclasses import dataclass

from .metin import tl

CAYMA_GUN = 14
KUSURLU_GUN = 30
DEGISIM_GUN = 30
IADE_KARGO = 79
INCELEME_SINIRI = 20_000
HIJYEN_KATEGORISI = "Kişisel Bakım"


@dataclass(frozen=True)
class Karar:
    uygun: bool
    kod: str
    aciklama: str
    tutar: int = 0  # Müşteriye dönecek tutar; eksi ise müşterinin ödeyeceği fark
    inceleme: bool = False


def _teslim_engeli(siparis: dict) -> Karar | None:
    if siparis["acik_talep"]:
        return Karar(False, "ACIK_TALEP_VAR",
                     f"Bu sipariş için zaten bir talep var: {siparis['acik_talep']}.")
    if siparis["durum"] != "teslim edildi":
        return Karar(False, "TESLIM_EDILMEDI",
                     f"Sipariş henüz teslim edilmedi (durum: {siparis['durum']}).")
    return None


def iade_karari(siparis: dict, neden: str) -> Karar:
    if engel := _teslim_engeli(siparis):
        return engel
    gun = siparis["teslimden_beri_gun"]
    kusurlu = neden == "kusurlu"
    if not kusurlu and siparis["kategori"] == HIJYEN_KATEGORISI:
        return Karar(False, "HIJYEN",
                     "Kişisel bakım ürünleri kusurlu değilse iade edilemez.")
    sinir = KUSURLU_GUN if kusurlu else CAYMA_GUN
    if gun > sinir:
        return Karar(False, "SURE_DOLDU",
                     f"İade süresi {sinir} gün, teslimin üzerinden {gun} gün geçti.")
    tutar = siparis["tutar"] - (0 if kusurlu else IADE_KARGO)
    inceleme = siparis["tutar"] >= INCELEME_SINIRI
    ek = (" Tutar 20.000 TL ve üzerinde olduğu için müşteri temsilcisi 2 iş günü içinde inceler."
          if inceleme else "")
    kesinti = "" if kusurlu else f" ({tl(IADE_KARGO)} kargo ücreti düşüldü)"
    return Karar(True, "UYGUN", f"Geri ödeme: {tl(tutar)}{kesinti}.{ek}",
                 tutar, inceleme)


def degisim_karari(siparis: dict, yeni: dict | None = None) -> Karar:
    """`yeni` verilmezse yalnızca siparişin değişime açık olup olmadığına bakar."""
    if engel := _teslim_engeli(siparis):
        return engel
    if siparis["kategori"] == HIJYEN_KATEGORISI:
        return Karar(False, "HIJYEN", "Kişisel bakım ürünlerinde değişim yapılmaz.")
    gun = siparis["teslimden_beri_gun"]
    if gun > DEGISIM_GUN:
        return Karar(False, "SURE_DOLDU",
                     f"Değişim süresi {DEGISIM_GUN} gün, teslimin üzerinden {gun} gün geçti.")
    if yeni is None:
        return Karar(True, "UYGUN",
                     f"Değiştirilebilir. Teslimin üzerinden {gun} gün geçti, süre {DEGISIM_GUN} gün.")
    if yeni["kategori"] != siparis["kategori"]:
        return Karar(False, "FARKLI_KATEGORI",
                     "Değişim yalnızca aynı kategorideki bir ürünle yapılır.")
    if yeni["stok"] < 1:
        return Karar(False, "STOK_YOK", f"{yeni['ad']} stokta yok.")
    fark = siparis["tutar"] - yeni["fiyat"]
    if fark < 0:
        not_ = f"Ödemeniz gereken fark: {tl(-fark)}."
    elif fark > 0:
        not_ = f"Size iade edilecek fark: {tl(fark)}."
    else:
        not_ = "Fiyat farkı yok."
    return Karar(True, "UYGUN", f"Yeni ürün: {yeni['ad']}. {not_}", fark)


def iptal_karari(siparis: dict) -> Karar:
    if siparis["acik_talep"]:
        return _teslim_engeli(siparis)
    if siparis["durum"] != "hazırlanıyor":
        return Karar(False, "IPTAL_EDILEMEZ",
                     f"Yalnızca hazırlanan siparişler iptal edilir (durum: {siparis['durum']}).")
    return Karar(True, "UYGUN",
                 f"Geri ödeme: {tl(siparis['tutar'])}.",
                 siparis["tutar"])
