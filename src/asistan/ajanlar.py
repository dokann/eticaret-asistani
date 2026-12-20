"""Planlayıcı, uzman ajanlar ve cevap yazarı. LLM çağrılarının tamamı buradadır."""

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Literal

from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_ollama import ChatOllama
from pydantic import BaseModel, Field

from . import araclar, ayarlar
from .araclar import Baglam

AjanAdi = Literal["politika", "siparis", "islem"]


class Adim(BaseModel):
    ajan: AjanAdi
    gorev: str = Field(description="Tek başına anlaşılır görev; sipariş no ve ürün adı dahil")


class Plan(BaseModel):
    tur: Literal["talep", "belirsiz", "kapsam_disi", "sohbet"]
    adimlar: list[Adim] = Field(default_factory=list, max_length=3)
    mesaj: str = Field(default="", description="tur 'talep' değilse müşteriye yazılacak kısa mesaj")


class Degerlendirme(BaseModel):
    ek_adim_gerekli: bool
    adim: Adim | None = None


@dataclass
class AjanSonucu:
    ozet: str
    kanitlar: list[str] = field(default_factory=list)
    arac_cagrilari: list[dict] = field(default_factory=list)
    oneriler: list[dict] = field(default_factory=list)
    kaynaklar: list[dict] = field(default_factory=list)
    engel: bool = False


UZMANLAR = """Uzmanlar:
- politika: Mağaza kurallarını belgelerden arar (süreler, ücretler, koşullar, garanti, fatura). Genel kural soruları.
- siparis: Siparişleri, ürünleri ve stoğu sorgular; bir siparişin iade/değişim/iptale uygun olup olmadığına bakar. Hiçbir şey başlatmaz.
- islem: Müşteri açıkça istediğinde iade, değişim veya iptal talebi hazırlar. Uygunluğu kendisi kontrol eder."""

PLAN_PROMPT = f"""E-ticaret müşteri asistanının planlayıcısısın. Müşterinin son mesajını geçmişle birlikte yorumla, en az sayıda adımla uzmanlara dağıt.

{UZMANLAR}

tur değerleri:
- talep: Uzmanların yapabileceği net istek.
- belirsiz: İade, değişim veya iptal isteniyor ama sipariş numarası ne mesajda ne geçmişte var.
- kapsam_disi: Mağazayla ilgisiz istek.
- sohbet: Selamlaşma veya teşekkür.

Her farklı soru için ayrı adım yaz. Müşterinin söylemediği bir şeyi ekleme."""

# Küçük model, kural listesinden çok örneklerden öğreniyor.
_PLAN_ORNEKLERI = [
    ("", "ORD-900 siparişimi iade etmek istiyorum",
     Plan(tur="talep", adimlar=[Adim(ajan="islem", gorev="ORD-900 siparişini iade et")])),
    ("", "ORD-901 kırık geldi, iade etmek istiyorum",
     Plan(tur="talep", adimlar=[
         Adim(ajan="islem", gorev="ORD-901 siparişini iade et, ürün kırık geldi")])),
    ("", "ORD-906 numaralı masa lambasını iade edin",
     Plan(tur="talep", adimlar=[Adim(ajan="islem", gorev="ORD-906 siparişini iade et")])),
    ("", "ORD-902'yi iade edeyim, olmazsa Masa Lambası ile değiştirelim",
     Plan(tur="talep", adimlar=[Adim(ajan="islem", gorev="ORD-902 siparişini iade et")])),
    ("", "ORD-903 siparişim nerede ve fatura nasıl geliyor?",
     Plan(tur="talep", adimlar=[
         Adim(ajan="siparis", gorev="ORD-903 siparişinin durumu nedir"),
         Adim(ajan="politika", gorev="Fatura müşteriye nasıl gönderilir")])),
    ("", "ORD-908'i iptal ediyorum, param kartıma ne zaman geçer?",
     Plan(tur="talep", adimlar=[
         Adim(ajan="islem", gorev="ORD-908 siparişini iptal et"),
         Adim(ajan="politika", gorev="Geri ödeme karta ne zaman yatar")])),
    ("", "ORD-904'ü iade edebilir miyim?",
     Plan(tur="talep", adimlar=[
         Adim(ajan="siparis", gorev="ORD-904 siparişi iadeye uygun mu")])),
    ("", "Hangi siparişlerim var?",
     Plan(tur="talep", adimlar=[Adim(ajan="siparis", gorev="Müşterinin siparişlerini listele")])),
    ("", "Masa lambası kaldı mı?",
     Plan(tur="talep", adimlar=[Adim(ajan="siparis", gorev="Masa lambası stokta var mı")])),
    ("", "Siparişimi iptal etmek istiyorum",
     Plan(tur="belirsiz", mesaj="Hangi siparişi iptal etmek istiyorsunuz? "
                                "Sipariş numaranızı yazar mısınız?")),
    ("Müşteri: ORD-905 kargoya verildi mi?\nAsistan: ORD-905 hazırlanıyor.", "O zaman iptal et",
     Plan(tur="talep", adimlar=[Adim(ajan="islem", gorev="ORD-905 siparişini iptal et")])),
    ("", "Yarın hava nasıl olacak?",
     Plan(tur="kapsam_disi", mesaj="Bu konuda yardımcı olamıyorum. Sipariş, iade, değişim, "
                                   "iptal ve mağaza politikaları hakkında sorabilirsiniz.")),
    ("", "Teşekkürler", Plan(tur="sohbet", mesaj="Rica ederim! Başka bir konuda yardımcı "
                                                 "olabilir miyim?")),
]

DEGERLENDIRME_PROMPT = f"""Müşterinin isteğindeki bir adım engele takıldı. Müşterinin kendi mesajında alternatif bir istek varsa (örneğin "olmazsa değişim") ve henüz denenmediyse tek bir ek adım ver. Müşteri alternatif istemediyse ek_adim_gerekli=false döndür. Aynı adımı tekrarlama. Görevi kısa yaz; sipariş numarasını ve varsa istenen yeni ürünü ekle.

{UZMANLAR}"""

POLITIKA_PROMPT = """Mağaza politikası uzmanısın. Her görevde önce politika_ara aracını kullan. Bulunan parçalar görevi yanıtlamıyorsa farklı kelimelerle bir kez daha ara. Arama bitince yalnızca TAMAM yaz; sonuçları özetleme."""

SIPARIS_PROMPT = """Sipariş uzmanısın. Görev için uygun aracı çağır. Sipariş numarası verilmemişse siparislerim aracını kullan. Gerekirse ikinci bir araç çağır. Bilgi toplanınca yalnızca TAMAM yaz; sonuçları özetleme."""

ISLEM_PROMPT = """İade, değişim ve iptal taleplerini hazırlayan uzmansın. Görevde istenen işlem için tek bir aracı bir kez çağır. Müşterinin söylemediği yeni ürünü seçme. Görev değişimse ve yeni ürün yazıyorsa yeni_urun alanına onu yaz."""

CEVAP_PROMPT = """Bir e-ticaret mağazasının müşteri asistanısın. Müşterinin son mesajına yalnızca aşağıdaki BULGULAR'ı kullanarak cevap ver.
- Her soruyu yanıtla. Bulgularda olmayan bilgi için bilgi bulunmadığını söyle; tahmin yürütme.
- Tutarları, süreleri ve numaraları aynen yaz, hesap yapma.
- Yalnızca soruyla ilgili bulguları kullan, ilgisiz bulgulardan hiç söz etme.
- Bir işlem yaptığını söyleme. İade, değişim veya iptal isteği varsa ona değinme; sonucu müşteriye ayrıca gösteriliyor.
- "Bulgular", "belge", "araç", "ajan" gibi iç terimleri kullanma.
Müşteriye hitap eden net Türkçe yaz, en fazla 3 cümle. Birden çok sipariş varsa her biri için tek satırlık madde yaz: numara, ürün, durum."""


_DEGERLENDIRME_ORNEKLERI = [
    ("ORD-902'yi iade edeyim, olmazsa Masa Lambası ile değiştirelim",
     "ORD-902 için iade yapılamıyor: süre doldu",
     Degerlendirme(ek_adim_gerekli=True, adim=Adim(
         ajan="islem", gorev="ORD-902 siparişini Masa Lambası ile değiştir"))),
    ("ORD-907 siparişimi iade etmek istiyorum", "ORD-907 için iade yapılamıyor: süre doldu",
     Degerlendirme(ek_adim_gerekli=False)),
]


@lru_cache(maxsize=4)
def _model(azami_token: int) -> ChatOllama:
    return ChatOllama(model=ayarlar.CHAT_MODEL, base_url=ayarlar.OLLAMA_URL,
                      temperature=0, num_predict=azami_token, num_ctx=8192,
                      keep_alive="15m", client_kwargs={"timeout": 120})


@lru_cache(maxsize=3)
def _uzman(ad: AjanAdi):
    prompt, arac_listesi = {
        "politika": (POLITIKA_PROMPT, araclar.POLITIKA_ARACLARI),
        "siparis": (SIPARIS_PROMPT, araclar.SIPARIS_ARACLARI),
        "islem": (ISLEM_PROMPT, araclar.ISLEM_ARACLARI),
    }[ad]
    return create_agent(
        model=_model(500), tools=arac_listesi, system_prompt=prompt,
        context_schema=Baglam, name=f"{ad}_ajani",
        middleware=[ModelCallLimitMiddleware(run_limit=4, exit_behavior="end")])


def _plan_girdisi(gecmis: str, mesaj: str) -> str:
    return f"GEÇMİŞ:\n{gecmis or '(yok)'}\n\nSON MESAJ:\n{mesaj}"


def planla(gecmis: str, mesaj: str) -> Plan:
    ornekler = []
    for g, m, p in _PLAN_ORNEKLERI:
        ornekler += [("user", _plan_girdisi(g, m)), ("assistant", p.model_dump_json())]
    plan = _model(500).with_structured_output(Plan, method="json_schema").invoke(
        [SystemMessage(PLAN_PROMPT),
         *[(HumanMessage if r == "user" else AIMessage)(t) for r, t in ornekler],
         HumanMessage(_plan_girdisi(gecmis, mesaj))])
    return _plani_duzelt(plan, gecmis, mesaj)


_NUMARA_SOR = Plan(tur="belirsiz", mesaj="Hangi sipariş için yardımcı olmamı istersiniz? "
                                         "Sipariş numaranızı yazar mısınız?")
_SIPARIS_NO = re.compile(r"\bORD-(\d+)", re.IGNORECASE)


def numara_tamamla(adim: Adim, gecmis: str, mesaj: str) -> Adim:
    """İşlem görevinde sipariş numarası eksikse konuşmadaki tek numarayı ekler."""
    if adim.ajan != "islem" or re.search(r"\d", adim.gorev):
        return adim
    nolar = set(_SIPARIS_NO.findall(mesaj)) or set(_SIPARIS_NO.findall(gecmis))
    if len(nolar) != 1:
        return adim
    return adim.model_copy(update={"gorev": f"ORD-{nolar.pop()}: {adim.gorev}"})


def _plani_duzelt(plan: Plan, gecmis: str, mesaj: str) -> Plan:
    """Planı müşterinin sözleriyle karşılaştırır.

    Konuşmada geçmeyen sipariş numaralı adımı atar, işlem adımı varken gereksiz
    uygunluk kontrolünü çıkarır (işlem araçları uygunluğa zaten bakar). Bir sipariş
    için yalnızca ilk işlemi tutar; alternatif, ilki engellenirse `degerlendir`
    düğümünde eklenir.
    """
    # Müşteri "101 numaralı sipariş" de yazabilir; yalnızca rakamlar karşılaştırılır.
    bilinen = set(re.findall(r"\d+", f"{gecmis}\n{mesaj}"))
    islem_var = any(a.ajan == "islem" for a in plan.adimlar)
    adimlar, islenen = [], set()
    for a in plan.adimlar:
        a = numara_tamamla(a, gecmis, mesaj)
        if a.ajan == "islem" and not re.search(r"\d", a.gorev):
            return _NUMARA_SOR
        nolar = set(_SIPARIS_NO.findall(a.gorev))
        if not nolar <= bilinen or a in adimlar:
            continue
        if islem_var and a.ajan == "siparis" and "uygun" in a.gorev.lower():
            continue
        if a.ajan == "islem":
            if nolar and nolar <= islenen:
                continue
            islenen |= nolar
        adimlar.append(a)
    if plan.tur == "talep" and plan.adimlar and not adimlar:
        return _NUMARA_SOR
    return plan.model_copy(update={"adimlar": adimlar})


def yeniden_degerlendir(mesaj: str, engeller: str) -> Degerlendirme:
    def girdi(m: str, e: str) -> HumanMessage:
        return HumanMessage(f"MÜŞTERİ MESAJI:\n{m}\n\nENGEL:\n{e}")

    ornekler = []
    for m, e, sonuc in _DEGERLENDIRME_ORNEKLERI:
        ornekler += [girdi(m, e), AIMessage(sonuc.model_dump_json())]
    return _model(300).with_structured_output(Degerlendirme, method="json_schema").invoke(
        [SystemMessage(DEGERLENDIRME_PROMPT), *ornekler, girdi(mesaj, engeller)])


def uzman_calistir(ad: AjanAdi, gorev: str, baglam: Baglam) -> AjanSonucu:
    cikti = _uzman(ad).invoke({"messages": [("user", gorev)]},
                              context=baglam, config={"recursion_limit": 15})
    mesajlar = cikti["messages"]
    sonuc = AjanSonucu(ozet=str(mesajlar[-1].content))
    for m in mesajlar:
        for c in getattr(m, "tool_calls", None) or []:
            sonuc.arac_cagrilari.append({"arac": c["name"], "girdi": c["args"]})
        if isinstance(m, ToolMessage):
            _topla(sonuc, str(m.content), m.artifact or {})
    if ad == "politika" and not sonuc.kaynaklar:
        # Küçük model aramayı atladıysa hafızadan cevap vermesine izin verme.
        icerik, ek = araclar.politika_ara.func(gorev)
        sonuc.ozet = ""
        sonuc.arac_cagrilari.append({"arac": "politika_ara", "girdi": {"sorgu": gorev}})
        _topla(sonuc, icerik, ek)
    return sonuc


def _topla(sonuc: AjanSonucu, icerik: str, ek: dict) -> None:
    sonuc.kanitlar.append(icerik)
    sonuc.kaynaklar += ek.get("kaynaklar", [])
    sonuc.engel = sonuc.engel or ek.get("engel", False)
    oneri = ek.get("oneri")
    if oneri and oneri not in sonuc.oneriler:
        sonuc.oneriler.append(oneri)


def cevapla(gecmis: str, mesaj: str, bulgular: str, uyari: str = "") -> str:
    icerik = (f"KONUŞMA GEÇMİŞİ:\n{gecmis or '(yok)'}\n\nBULGULAR:\n{bulgular}\n\n"
              f"MÜŞTERİNİN SON MESAJI:\n{mesaj}")
    if uyari:
        icerik += f"\n\nÖnceki taslağın reddedildi: {uyari} Bu hatayı yapmadan yeniden yaz."
    return str(_model(600).invoke([("system", CEVAP_PROMPT), ("user", icerik)]).content).strip()


def bulgu_metni(sonuclar: list[dict]) -> str:
    """Adım sonuçlarını modele verilecek metne çevirir."""
    return "\n\n".join(
        f"[{i}] {s['ajan']} - {s['gorev']}\n" + ("\n".join(s["kanitlar"]) or s["ozet"])
        for i, s in enumerate(sonuclar, 1)) or "(yok)"
