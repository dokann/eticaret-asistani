from asistan.ajanlar import Adim, Plan, _plani_duzelt


def duzelt(mesaj, *adimlar, gecmis=""):
    plan = Plan(tur="talep", adimlar=[Adim(ajan=a, gorev=g) for a, g in adimlar])
    return _plani_duzelt(plan, gecmis, mesaj)


def test_uydurulan_siparis_numarasi_islenmez():
    assert duzelt("iade et", ("islem", "ORD-900 iade et")).tur == "belirsiz"


def test_numara_gecmisten_veya_kisa_yazimdan_gelebilir():
    adim = ("islem", "ORD-101 siparişini iade et")
    assert duzelt("onu iade et", adim, gecmis="Müşteri: ORD-101 nerede?").adimlar
    assert duzelt("101 numaralı siparişi iade et", adim).adimlar


def test_islem_varken_uygunluk_adimi_cikarilir():
    plan = duzelt("ORD-101 iade et", ("siparis", "ORD-101 iadeye uygun mu"),
                  ("islem", "ORD-101 iade et"))
    assert [a.ajan for a in plan.adimlar] == ["islem"]


def test_eksik_numara_konusmadan_tamamlanir_yoksa_sorulur():
    assert "ORD-101" in duzelt("ORD-101 iade", ("islem", "siparişi iade et")).adimlar[0].gorev
    assert duzelt("kulaklık bozuk", ("islem", "kulaklığı iade et")).tur == "belirsiz"
    iki = "Müşteri: ORD-101 ve ORD-102 nerede?"
    assert duzelt("iade et", ("islem", "iade et"), gecmis=iki).tur == "belirsiz"


def test_ayni_siparis_icin_ikinci_islem_bastan_planlanmaz():
    mesaj = "ORD-102 iade, olmazsa değişim; ORD-105 iptal"
    plan = duzelt(mesaj, ("islem", "ORD-102 iade et"), ("islem", "ORD-102 değiştir"),
                  ("islem", "ORD-105 iptal et"))
    assert [a.gorev for a in plan.adimlar] == ["ORD-102 iade et", "ORD-105 iptal et"]
