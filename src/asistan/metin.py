"""Türkçe metin ve para biçimlendirme yardımcıları."""

ISLEM_ADI = {"iade": "iade", "degisim": "değişim", "iptal": "iptal"}


def kucult(metin: str) -> str:
    """Türkçe I/İ harflerini doğru küçültür (str.lower bunu yapmaz)."""
    return metin.replace("İ", "i").replace("I", "ı").lower()


def tl(kurus_yok: int) -> str:
    """1850 -> '1.850 TL'"""
    return f"{kurus_yok:,}".replace(",", ".") + " TL"
