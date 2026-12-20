"""Grafı çalıştıran ince katman; arayüz, CLI ve değerlendirme bunu paylaşır."""

from collections.abc import Iterator
from functools import lru_cache
from uuid import uuid4

from langgraph.types import Command

from . import graf


@lru_cache(maxsize=1)
def _varsayilan_graf():
    return graf.graf_kur()


class Oturum:
    """Tek müşterinin tek konuşması. Geçmiş thread_id ile SQLite'ta saklanır."""

    def __init__(self, musteri_id: str, uygulama=None):
        self.musteri_id = musteri_id
        self.uygulama = uygulama or _varsayilan_graf()
        self.ayar = {"configurable": {"thread_id": uuid4().hex}, "recursion_limit": 25}

    def gonder(self, metin: str) -> Iterator[tuple[str, dict]]:
        """Mesajı işler; biten her düğüm için (düğüm adı, güncelleme) verir."""
        yield from self._akis(graf.yeni_mesaj(metin, self.musteri_id))

    def onayla(self, yanitlar: list[bool]) -> Iterator[tuple[str, dict]]:
        yield from self._akis(Command(resume=yanitlar))

    def _akis(self, girdi):
        for olay in self.uygulama.stream(girdi, self.ayar, stream_mode="updates"):
            for dugum, guncelleme in olay.items():
                if dugum != "__interrupt__":
                    yield dugum, guncelleme or {}

    @property
    def durum(self) -> dict:
        return self.uygulama.get_state(self.ayar).values

    @property
    def bekleyen(self) -> list[dict]:
        """Müşterinin onayını bekleyen öneriler."""
        return self._kesinti().get("oneriler", [])

    @property
    def onay_aciklamasi(self) -> str:
        """Onaydan önce bilinmesi gerekenler, örneğin iadenin neden yapılamadığı."""
        return self._kesinti().get("aciklama", "")

    def _kesinti(self) -> dict:
        kesintiler = self.uygulama.get_state(self.ayar).interrupts
        return kesintiler[0].value if kesintiler else {}

    @property
    def cevap(self) -> str:
        return str(self.durum["messages"][-1].content)
