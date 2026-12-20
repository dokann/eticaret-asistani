"""LangGraph orkestrasyonu.

girdi -> planla -> uzman (adım adım) -> degerlendir -> onay -> uygula -> cevap
"""

import json
import logging
import sqlite3
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import interrupt

from . import ajanlar, ayarlar, guvenlik, servis
from .araclar import Baglam
from .metin import ISLEM_ADI

log = logging.getLogger(__name__)
AZAMI_ADIM = 4
GECMIS_MESAJ = 6
ARIZA_MESAJI = ("Şu anda dil modeline ulaşamıyorum, bu yüzden isteğinizi işleyemedim. "
                "Hiçbir işlem yapılmadı. Lütfen biraz sonra tekrar deneyin.")


class Durum(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    musteri_id: str
    # Aşağıdakiler her mesajda sıfırlanır
    plan: list[dict]
    sira: int
    sonuclar: list[dict]
    yeniden_planlandi: bool
    onaylar: list[bool]
    islemler: list[dict]
    hazir_cevap: str
    dogrulama: str


def _son_mesaj(d: Durum) -> str:
    return next(str(m.content) for m in reversed(d["messages"]) if m.type == "human")


def _gecmis(d: Durum) -> str:
    """Son mesaj hariç, yakın geçmişi kısaltarak döndürür."""
    onceki = d["messages"][:-1][-GECMIS_MESAJ:]
    return "\n".join(f"{'Müşteri' if m.type == 'human' else 'Asistan'}: {str(m.content)[:500]}"
                     for m in onceki)


def _baglam(d: Durum) -> Baglam:
    sozler = [str(m.content) for m in d["messages"] if m.type == "human"]
    return Baglam(d["musteri_id"], "\n".join(sozler[-3:]),
                  f"{_gecmis(d)}\n{_son_mesaj(d)}")


def _oneriler(d: Durum) -> list[dict]:
    """Aynı sipariş için birden fazla öneri varsa ilkini alır."""
    secilen = {}
    for s in d["sonuclar"]:
        for o in s["oneriler"]:
            secilen.setdefault(o["siparis_no"], o)
    return list(secilen.values())


def girdi(d: Durum) -> dict:
    return {"plan": [], "sira": 0, "sonuclar": [], "yeniden_planlandi": False,
            "onaylar": [], "islemler": [], "dogrulama": "",
            "hazir_cevap": guvenlik.girdi_engeli(_son_mesaj(d)) or ""}


def planla(d: Durum) -> dict:
    try:
        plan = ajanlar.planla(_gecmis(d), _son_mesaj(d))
    except Exception:
        log.exception("Planlama başarısız")
        return {"hazir_cevap": ARIZA_MESAJI}
    if plan.tur == "talep" and plan.adimlar:
        return {"plan": [a.model_dump() for a in plan.adimlar]}
    return {"hazir_cevap": plan.mesaj.strip() or
            "Tam anlayamadım. Hangi sipariş için ne yapmak istediğinizi yazar mısınız?"}


def uzman(d: Durum) -> dict:
    adim = d["plan"][d["sira"]]
    try:
        s = vars(ajanlar.uzman_calistir(adim["ajan"], adim["gorev"], _baglam(d)))
    except Exception:
        log.exception("Uzman başarısız: %s", adim)
        s = vars(ajanlar.AjanSonucu("Bu adım teknik bir sorun nedeniyle tamamlanamadı."))
    return {"sonuclar": d["sonuclar"] + [{**adim, **s}], "sira": d["sira"] + 1}


def degerlendir(d: Durum) -> dict:
    """Engele takılan adımdan sonra müşterinin söylediği alternatifi plana ekler."""
    try:
        sonuc = ajanlar.yeniden_degerlendir(
            _son_mesaj(d), _islem_cevabi(d) or ajanlar.bulgu_metni(d["sonuclar"]))
    except Exception:
        log.exception("Değerlendirme başarısız")
        return {"yeniden_planlandi": True}
    ek = None
    if sonuc.ek_adim_gerekli and sonuc.adim:
        ek = ajanlar.numara_tamamla(sonuc.adim, _gecmis(d), _son_mesaj(d)).model_dump()
    if ek and ek not in d["plan"]:
        return {"yeniden_planlandi": True, "plan": d["plan"] + [ek]}
    return {"yeniden_planlandi": True}


def onay(d: Durum) -> dict:
    """Grafı durdurur; kullanıcı her öneri için evet/hayır dönünce sürer."""
    oneriler = _oneriler(d)
    yanit = interrupt({"oneriler": oneriler, "aciklama": _islem_cevabi(d)})
    if not isinstance(yanit, list) or len(yanit) != len(oneriler):
        yanit = [False] * len(oneriler)
    return {"onaylar": [y is True for y in yanit]}


def uygula(d: Durum) -> dict:
    islemler = []
    for oneri, onayli in zip(_oneriler(d), d["onaylar"]):
        kayit = {"tur": oneri["tur"], "siparis_no": oneri["siparis_no"]}
        if not onayli:
            islemler.append({**kayit, "sonuc": "reddedildi"})
            continue
        try:
            islemler.append({"sonuc": "yapıldı", **servis.uygula(d["musteri_id"], oneri)})
        except servis.IslemHatasi as e:
            islemler.append({**kayit, "sonuc": "başarısız", "aciklama": str(e)})
        except Exception:
            log.exception("İşlem uygulanamadı")
            islemler.append({**kayit, "sonuc": "başarısız",
                             "aciklama": "Teknik bir sorun oluştu, işlem kaydedilmedi."})
    return {"islemler": islemler}


def _islem_metni(i: dict) -> str:
    bas = f"{i['siparis_no']} için {ISLEM_ADI[i['tur']]} talebi"
    if i["sonuc"] == "yapıldı":
        durum = ("müşteri temsilcisinin incelemesine gönderildi"
                 if i["durum"] == "incelemede" else "onaylandı")
        return f"✅ {bas} {durum}. Talep numarası: {i['talep_no']}. {i['aciklama']}"
    if i["sonuc"] == "reddedildi":
        return f"{bas} onaylamadığınız için işleme alınmadı."
    return f"⚠️ {bas} tamamlanamadı: {i['aciklama']}"


def _islem_cevabi(d: Durum) -> str:
    """İşlem adımlarının sonucunu LLM'e bırakmadan kayıttan yazar."""
    satirlar = []
    for s in d["sonuclar"]:
        if s["ajan"] != "islem" or s["oneriler"]:
            continue
        if not s["kanitlar"]:
            satirlar.append("İşlem talebinizi hazırlayamadım. Sipariş numarasıyla "
                            "birlikte yeniden yazar mısınız?")
        for v in map(json.loads, s["kanitlar"]):
            if v.get("secenekler"):
                satirlar.append("\n".join(
                    [f"{v['siparis_no']} değiştirilebilir. Hangi ürünü istersiniz?"]
                    + [f"- {x['ad']}: {x['fiyat']}" for x in v["secenekler"]]))
            elif not v["ok"]:
                bas = (f"{v['siparis_no']} için {ISLEM_ADI[v['islem']]} yapılamıyor: "
                       if "islem" in v else "")
                satirlar.append(bas + v["hata"])
    satirlar += [_islem_metni(i) for i in d["islemler"]]
    return "\n\n".join(dict.fromkeys(satirlar))


def _duz_cevap(sonuclar: list[dict]) -> str:
    """LLM cevabı doğrulamayı geçemezse araçlardan gelen bilgiyi olduğu gibi listeler."""
    satirlar = []
    for v in (json.loads(k) for s in sonuclar for k in s["kanitlar"]):
        if v.get("parcalar"):
            satirlar.append(v["parcalar"][0]["metin"])
        elif "siparisler" in v:
            satirlar += [f"{x['no']}: {x['urun']}, {x['durum']}" for x in v["siparisler"]]
        elif "urunler" in v:
            satirlar += [f"{x['ad']}: {x['fiyat']}, stok {x['stok']}" for x in v["urunler"]]
        elif "urun" in v:
            satirlar.append(f"{v['no']}: {v['urun']}, {v['tutar']}, {v['durum']}")
        else:
            satirlar.append(v.get("hata") or v.get("aciklama", ""))
    satirlar = [f"- {x}" for x in dict.fromkeys(satirlar) if x]
    return "\n".join(["Bulduğum bilgiler:", *satirlar]) if satirlar else (
        "Bu isteği şu anda tamamlayamadım. Lütfen farklı bir şekilde yazar mısınız?")


def cevap(d: Durum) -> dict:
    if d["hazir_cevap"]:
        return {"messages": [AIMessage(d["hazir_cevap"])], "dogrulama": "hazır cevap"}
    islem_cevabi = _islem_cevabi(d)
    bilgi = [s for s in d["sonuclar"] if s["ajan"] != "islem"]
    if not bilgi:
        return {"messages": [AIMessage(islem_cevabi)], "dogrulama": "kayıttan üretildi"}

    soru, gecmis = _son_mesaj(d), _gecmis(d)
    bulgular = ajanlar.bulgu_metni(bilgi)
    metin, sorun = "", ""
    for _ in range(2):
        try:
            metin = ajanlar.cevapla(gecmis, soru, bulgular, sorun)
        except Exception:
            log.exception("Cevap yazılamadı")
            sorun = "Dil modeli cevap vermedi."
            break
        sorun = guvenlik.cikti_sorunu(metin, f"{bulgular}\n{soru}") or ""
        if not sorun:
            break
    if sorun:
        metin = _duz_cevap(bilgi)
    return {"messages": [AIMessage("\n\n".join(x for x in (islem_cevabi, metin) if x))],
            "dogrulama": f"yedek cevap kullanıldı: {sorun}" if sorun else "geçti"}


def _plandan_sonra(d: Durum) -> str:
    return "cevap" if d["hazir_cevap"] else "uzman"


def _uzmandan_sonra(d: Durum) -> str:
    if d["sira"] < len(d["plan"]):
        return "uzman"
    if (d["sonuclar"][-1]["engel"] and not d["yeniden_planlandi"]
            and len(d["plan"]) < AZAMI_ADIM):
        return "degerlendir"
    return "onay" if _oneriler(d) else "cevap"


def _degerlendirmeden_sonra(d: Durum) -> str:
    if d["sira"] < len(d["plan"]):
        return "uzman"
    return "onay" if _oneriler(d) else "cevap"


def graf_kur(checkpointer=None):
    if checkpointer is None:
        checkpointer = SqliteSaver(
            sqlite3.connect(ayarlar.HAFIZA_DB, check_same_thread=False))
    g = StateGraph(Durum)
    for dugum in (girdi, planla, uzman, degerlendir, onay, uygula, cevap):
        g.add_node(dugum.__name__, dugum)
    g.add_edge(START, "girdi")
    g.add_conditional_edges("girdi", lambda d: "cevap" if d["hazir_cevap"] else "planla",
                            ["cevap", "planla"])
    g.add_conditional_edges("planla", _plandan_sonra, ["cevap", "uzman"])
    g.add_conditional_edges("uzman", _uzmandan_sonra,
                            ["uzman", "degerlendir", "onay", "cevap"])
    g.add_conditional_edges("degerlendir", _degerlendirmeden_sonra,
                            ["uzman", "onay", "cevap"])
    g.add_edge("onay", "uygula")
    g.add_edge("uygula", "cevap")
    g.add_edge("cevap", END)
    return g.compile(checkpointer=checkpointer)


def yeni_mesaj(metin: str, musteri_id: str) -> dict:
    return {"messages": [HumanMessage(guvenlik.maskele(metin))], "musteri_id": musteri_id}
