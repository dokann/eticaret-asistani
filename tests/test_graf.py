"""Orkestrasyon testleri. LLM yerine sahte fonksiyonlar kullanılır, Ollama gerekmez."""

import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from asistan import ajanlar, graf, servis
from asistan.ajanlar import Adim, AjanSonucu, Degerlendirme, Plan
from asistan.oturum import Oturum


def _islem_sonucu(no, tur, yeni=None):
    """Gerçek öneri mantığını çalıştırıp uzman ajanın döndüreceği sonucu üretir."""
    from asistan.araclar import Baglam, _oner
    sonuc, ek = _oner(Baglam("M-1", konusma=no), no, tur, yeni_urun=yeni)
    return AjanSonucu("", [json.dumps(sonuc, ensure_ascii=False)],
                      oneriler=[ek["oneri"]] if "oneri" in ek else [],
                      engel=ek.get("engel", False))


@pytest.fixture
def kur(monkeypatch):
    def _kur(plan, sonuclar, cevap="Tamam.", ek_adim=None):
        kuyruk = iter(sonuclar)

        def uzman(*_):
            s = next(kuyruk)
            if isinstance(s, Exception):
                raise s
            return s
        monkeypatch.setattr(ajanlar, "planla", lambda *_: plan)
        monkeypatch.setattr(ajanlar, "uzman_calistir", uzman)
        monkeypatch.setattr(ajanlar, "cevapla", lambda *_: cevap)
        monkeypatch.setattr(ajanlar, "yeniden_degerlendir", lambda *_: Degerlendirme(
            ek_adim_gerekli=ek_adim is not None, adim=ek_adim))
        return Oturum("M-1", graf.graf_kur(InMemorySaver()))
    return _kur


def plan(*adimlar):
    return Plan(tur="talep", adimlar=[Adim(ajan=a, gorev=g) for a, g in adimlar])


def talep(no):
    return servis.siparis_detay("M-1", no)["acik_talep"]


def test_onaysiz_islem_yapilmaz(kur):
    o = kur(plan(("islem", "iade")), [_islem_sonucu("ORD-101", "iade")])
    list(o.gonder("ORD-101 iade"))
    assert o.bekleyen[0]["tutar"] == 2321
    assert talep("ORD-101") is None
    list(o.onayla([False]))
    assert talep("ORD-101") is None
    assert "işleme alınmadı" in o.cevap


def test_onaylanan_islem_uygulanir(kur):
    o = kur(plan(("islem", "iade")), [_islem_sonucu("ORD-101", "iade")])
    list(o.gonder("ORD-101 iade"))
    list(o.onayla([True]))
    assert "TLP-1" in talep("ORD-101")
    assert "TLP-1" in o.cevap and not o.bekleyen


@pytest.mark.parametrize("yanit", ["evet", ["evet"], [1], [], None, [True, True]])
def test_gecersiz_onay_hayir_sayilir(kur, yanit):
    o = kur(plan(("islem", "iade")), [_islem_sonucu("ORD-101", "iade")])
    list(o.gonder("ORD-101 iade"))
    if yanit is None:
        yanit = {"x": 1}
    list(o.onayla(yanit))
    assert talep("ORD-101") is None


def test_engel_alternatif_adimi_tetikler(kur):
    o = kur(plan(("islem", "ORD-102 iade")),
            [_islem_sonucu("ORD-102", "iade"),
             _islem_sonucu("ORD-102", "degisim", "Ergonomik Klavye")],
            ek_adim=Adim(ajan="islem", gorev="ORD-102 değişim"))
    list(o.gonder("iade, olmazsa ergonomik klavye ile değişim"))
    assert [s["engel"] for s in o.durum["sonuclar"]] == [True, False]
    assert o.bekleyen[0]["tur"] == "degisim"
    assert "14 gün" in o.onay_aciklamasi


def test_uzman_hatasi_sohbeti_dusurmez(kur):
    o = kur(plan(("siparis", "x")), [RuntimeError("bağlantı yok")])
    list(o.gonder("ORD-101 nerede?"))
    assert o.cevap == "Tamam."


def test_model_kapaliyken_anlasilir_mesaj(kur, monkeypatch):
    o = kur(None, [])
    monkeypatch.setattr(ajanlar, "planla", lambda *_: 1 / 0)
    list(o.gonder("merhaba"))
    assert o.cevap == graf.ARIZA_MESAJI


def test_uydurma_tutar_kullaniciya_ulasmaz(kur):
    o = kur(plan(("siparis", "x")), [AjanSonucu("", ['{"ok": true, "aciklama": "Süre 14 gün."}'])],
            cevap="Size 9.999 TL iade edilecek.")
    list(o.gonder("ORD-102 iade olur mu?"))
    assert "9.999" not in o.cevap and "14 gün" in o.cevap
    assert o.durum["dogrulama"].startswith("yedek")


def test_onceki_mesajin_durumu_yeni_mesaja_tasinmaz(kur):
    o = kur(plan(("islem", "iade")), [_islem_sonucu("ORD-101", "iade"),
                                      AjanSonucu("ok")])
    list(o.gonder("ORD-101 iade"))
    list(o.onayla([True]))
    list(o.gonder("teşekkürler"))
    assert o.durum["islemler"] == [] and len(o.durum["sonuclar"]) == 1


def test_reddedilen_islemin_nedeni_kayittan_yazilir(kur):
    o = kur(plan(("islem", "iade")), [_islem_sonucu("ORD-106", "iade")])
    list(o.gonder("ORD-106 iade"))
    assert "iade yapılamıyor" in o.cevap and "14 gün" in o.cevap


def test_urun_secilmeden_degisim_secenekleri_sorulur(kur):
    o = kur(plan(("islem", "değişim")), [_islem_sonucu("ORD-102", "degisim")])
    list(o.gonder("ORD-102 değişsin"))
    assert "Ergonomik Klavye" in o.cevap and not o.bekleyen


@pytest.mark.parametrize("soz,beklenen", [
    ("ORD-101 iade etmek istiyorum", "cayma"), ("Kulaklık BOZUK geldi", "kusurlu"),
    ("ekranı kırılmış", "kusurlu"), ("çalışmıyor", "kusurlu")])
def test_kusur_musterinin_sozune_dayanir(soz, beklenen):
    from asistan.araclar import Baglam, _neden
    assert _neden("kusurlu", Baglam("M-1", soz)) == beklenen


def test_konusmada_gecmeyen_numarayla_islem_hazirlanmaz():
    from asistan.araclar import Baglam, _oner
    with pytest.raises(servis.IslemHatasi, match="sipariş numaranızı"):
        _oner(Baglam("M-1", konusma="kulaklığı iade et"), "ORD-101", "iade")


@pytest.mark.parametrize("soz,beklenen", [
    ("olmazsa ergonomik klavye ile değiştirelim", "Ergonomik Klavye"),
    ("mekanik klavyeyi değiştirin", None),
    ("ergonomik klavye ya da kablosuz mouse olur", None)])
def test_musterinin_soyledigi_urun_bulunur(soz, beklenen):
    from asistan.araclar import Baglam, _soylenen_urun
    assert _soylenen_urun(Baglam("M-1", soz), "ORD-102") == beklenen
