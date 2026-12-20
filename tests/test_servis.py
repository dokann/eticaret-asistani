import pytest

from asistan import servis


def oneri(no, tur, **k):
    _, karar = servis.degerlendir("M-1", no, tur, yeni_urun=k.get("yeni_urun"))
    return {"siparis_no": no, "tur": tur, "neden": "cayma", "tutar": karar.tutar, **k}


def stok(ad):
    return servis.urun_ara(ad)[0]["stok"]


def test_baskasinin_siparisi_olmayan_siparisle_ayni_hatayi_verir():
    with pytest.raises(servis.IslemHatasi) as baskasinin:
        servis.siparis_detay("M-1", "ORD-201")
    with pytest.raises(servis.IslemHatasi) as olmayan:
        servis.siparis_detay("M-1", "ORD-999")
    assert str(baskasinin.value).replace("201", "999") == str(olmayan.value)


def test_iade_bir_kez_islenir():
    o = oneri("ORD-101", "iade")
    assert servis.uygula("M-1", o)["durum"] == "onaylandı"
    with pytest.raises(servis.IslemHatasi, match="zaten bir talep"):
        servis.uygula("M-1", o)


def test_yuksek_tutar_incelemede_kalir():
    assert servis.uygula("M-1", oneri("ORD-104", "iade"))["durum"] == "incelemede"


def test_iptal_durumu_ve_stogu_gunceller():
    once = stok("Akıllı Saat")
    servis.uygula("M-1", oneri("ORD-105", "iptal"))
    assert servis.siparis_detay("M-1", "ORD-105")["durum"] == "iptal edildi"
    assert stok("Akıllı Saat") == once + 1


def test_degisim_stogu_dusurur():
    once = stok("Ergonomik Klavye")
    servis.uygula("M-1", oneri("ORD-102", "degisim", yeni_urun="ergonomik klavye"))
    assert stok("Ergonomik Klavye") == once - 1


def test_onaydan_sonra_degisen_tutar_reddedilir():
    with pytest.raises(servis.IslemHatasi, match="Tutar değişti"):
        servis.uygula("M-1", {**oneri("ORD-101", "iade"), "tutar": 1})
    assert servis.siparis_detay("M-1", "ORD-101")["acik_talep"] is None


def test_uygula_kurali_yeniden_denetler():
    with pytest.raises(servis.IslemHatasi, match="14 gün"):
        servis.uygula("M-1", {"siparis_no": "ORD-102", "tur": "iade",
                              "neden": "cayma", "tutar": 1771})


def test_urun_aramasi_turkce_harfleri_bilir():
    assert [u["ad"] for u in servis.urun_ara("DİŞ FIRÇASI")] == ["Elektrikli Diş Fırçası"]


@pytest.mark.parametrize("yazim", ["ORD-102", "ord-102", "102", "102 numaralı", "ORD 102"])
def test_siparis_numarasi_farkli_yazimlarla_bulunur(yazim):
    assert servis.siparis_detay("M-1", yazim)["no"] == "ORD-102"
