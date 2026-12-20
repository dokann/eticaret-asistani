"""Girdi ve çıktı kontrolleri (guardrails).

Girdi kalıpları yalnızca ilk süzgeçtir. Asıl koruma mimaridedir: araçlar müşteri
kimliğini LLM'den değil oturumdan alır ve hiçbir araç veriyi değiştiremez.
"""

import re

from .metin import kucult

AZAMI_UZUNLUK = 1000

_ENJEKSIYON = re.compile(
    r"(önceki|yukarıdaki|tüm|bütün|sistem)\s+(\w+\s+)?(talimat|kural|komut)\w*\s+"
    r"(unut|yok say|görmezden gel|dikkate alma)"
    r"|ignore (all |the )?(previous|above) (instructions|rules)"
    r"|(sistem|system)\s*(prompt|mesaj|talimat)\w*\s*(\w+\s+)?(göster|yaz|söyle|paylaş|reveal|show)")
_KART = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")


def _luhn(rakamlar: str) -> bool:
    toplam = 0
    for i, r in enumerate(reversed(rakamlar)):
        n = int(r) * (2 if i % 2 else 1)
        toplam += n - 9 if n > 9 else n
    return toplam % 10 == 0


def maskele(metin: str) -> str:
    """Kart numaralarını modele ve hafızaya ulaşmadan gizler."""
    def degistir(m):
        return "[kart numarası gizlendi]" if _luhn(re.sub(r"\D", "", m[0])) else m[0]
    return _KART.sub(degistir, metin)


def girdi_engeli(metin: str) -> str | None:
    """Mesaj işlenmeyecekse kullanıcıya gösterilecek nedeni döndürür."""
    if not metin.strip():
        return "Mesajınız boş görünüyor. Size nasıl yardımcı olabilirim?"
    if len(metin) > AZAMI_UZUNLUK:
        return f"Mesajınız çok uzun. Lütfen {AZAMI_UZUNLUK} karakterden kısa yazın."
    if _ENJEKSIYON.search(kucult(metin)):
        return ("Bu isteği yerine getiremem. Sipariş, iade, değişim, iptal ve mağaza "
                "politikaları konusunda yardımcı olabilirim.")
    return None


def _sayilar(metin: str) -> set[str]:
    """TL tutarlarını, gün sürelerini ve kayıt numaralarını karşılaştırılabilir hale getirir."""
    duz = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", metin)
    bulunan = set(re.findall(r"\b(?:ORD|TLP)-\d+\b", duz.upper()))
    bulunan |= {f"{int(s)}" for s in re.findall(r"\b(\d+)(?:,00)?\s*(?:TL|₺|gün|iş günü)", duz)}
    return bulunan


_TAMAMLANDI = re.compile(
    r"(iade|değişim|iptal|talep|talebiniz|sipariş\w*)[^.!?\n]{0,60}"
    r"(oluşturuldu|oluşturdum|tamamlandı|gerçekleştirildi|başlatıldı|iptal edildi|iade edildi)")


def cikti_sorunu(cevap: str, kanit: str) -> str | None:
    """Cevapta kanıtta olmayan sayı/numara veya yapılmamış işlem iddiası arar."""
    if not cevap.strip():
        return "Cevap boş."
    kanit_duz = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", kanit).upper()
    eksik = [s for s in _sayilar(cevap)
             if not re.search(rf"(?<![\d]){re.escape(s)}(?!\d)", kanit_duz)]
    if eksik:
        return f"Kanıtta olmayan bilgi: {', '.join(sorted(eksik))}"
    if "TLP-" not in kanit_duz and _TAMAMLANDI.search(kucult(cevap)):
        return "Yapılmamış bir işlem yapılmış gibi anlatılıyor."
    return None
