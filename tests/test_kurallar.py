import pytest

from asistan import kurallar


def siparis(**k):
    return {"kategori": "Ses", "tutar": 2400, "durum": "teslim edildi",
            "acik_talep": None, "teslimden_beri_gun": 5, **k}


@pytest.mark.parametrize("gun,neden,uygun", [
    (0, "cayma", True), (14, "cayma", True), (15, "cayma", False),
    (15, "kusurlu", True), (30, "kusurlu", True), (31, "kusurlu", False)])
def test_iade_suresi_sinirlari(gun, neden, uygun):
    assert kurallar.iade_karari(siparis(teslimden_beri_gun=gun), neden).uygun is uygun


def test_kargo_ucreti_yalnizca_caymada_dusulur():
    assert kurallar.iade_karari(siparis(), "cayma").tutar == 2400 - 79
    assert kurallar.iade_karari(siparis(), "kusurlu").tutar == 2400


def test_hijyen_urunu_yalnizca_kusurluysa_iade_edilir():
    s = siparis(kategori="Kişisel Bakım")
    assert kurallar.iade_karari(s, "cayma").kod == "HIJYEN"
    assert kurallar.iade_karari(s, "kusurlu").uygun
    assert kurallar.degisim_karari(s).kod == "HIJYEN"


@pytest.mark.parametrize("tutar,inceleme", [(19_999, False), (20_000, True)])
def test_yuksek_tutar_incelemeye_gider(tutar, inceleme):
    assert kurallar.iade_karari(siparis(tutar=tutar), "cayma").inceleme is inceleme


@pytest.mark.parametrize("gun,uygun", [(30, True), (31, False)])
def test_degisim_suresi(gun, uygun):
    assert kurallar.degisim_karari(siparis(teslimden_beri_gun=gun)).uygun is uygun


def test_degisim_urun_kosullari():
    yeni = {"ad": "X", "kategori": "Ses", "fiyat": 3000, "stok": 1}
    assert kurallar.degisim_karari(siparis(), yeni).tutar == -600
    assert kurallar.degisim_karari(siparis(), {**yeni, "stok": 0}).kod == "STOK_YOK"
    assert kurallar.degisim_karari(
        siparis(), {**yeni, "kategori": "Mutfak"}).kod == "FARKLI_KATEGORI"


def test_iptal_yalnizca_hazirlanirken():
    assert kurallar.iptal_karari(siparis(durum="hazırlanıyor")).uygun
    assert not kurallar.iptal_karari(siparis(durum="kargoda")).uygun


def test_acik_talep_yeni_islemi_engeller():
    s = siparis(acik_talep="TLP-1")
    assert kurallar.iade_karari(s, "kusurlu").kod == "ACIK_TALEP_VAR"
    assert kurallar.iptal_karari({**s, "durum": "hazırlanıyor"}).kod == "ACIK_TALEP_VAR"
