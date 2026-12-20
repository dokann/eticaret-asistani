"""Streamlit arayüzü: streamlit run app.py"""

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).parent / "src"))

from asistan import servis, veritabani  # noqa: E402
from asistan.metin import tl  # noqa: E402
from asistan.oturum import Oturum  # noqa: E402

AJAN = {"politika": "Politika ajanı", "siparis": "Sipariş ajanı", "islem": "İşlem ajanı"}
ISLEM = {"iade": "İade", "degisim": "Değişim", "iptal": "İptal"}
DUGUM = {"girdi": "Mesaj kontrol edildi", "degerlendir": "Alternatif değerlendirildi",
         "uygula": "Onay yanıtı işlendi", "cevap": "Cevap hazır"}
ORNEKLER = [
    "ORD-102'yi iade etmek istiyorum, olmazsa Ergonomik Klavye ile değiştirelim",
    "ORD-105 siparişim nerede ve elektronik ürünlerde garanti ne kadar?",
    "ORD-101 siparişimi iade etmek istiyorum",
]

st.set_page_config(page_title="Müşteri Operasyon Asistanı", page_icon="📦", layout="wide")
veritabani.hazirla()


def yeni_konusma() -> None:
    st.session_state.oturum = Oturum(st.session_state.musteri)
    st.session_state.gecmis = []


def demo_sifirla() -> None:
    veritabani.sifirla()
    yeni_konusma()


def iz_satirlari(dugum: str, g: dict) -> list[str]:
    if dugum == "planla" and g.get("plan"):
        return [f"**Plan:** {AJAN[a['ajan']]} → {a['gorev']}" for a in g["plan"]]
    if dugum == "degerlendir" and g.get("plan"):
        a = g["plan"][-1]
        return [f"**Yeni adım eklendi:** {AJAN[a['ajan']]} → {a['gorev']}"]
    if dugum == "uzman":
        s = g["sonuclar"][-1]
        satirlar = [
            f"**{AJAN[s['ajan']]}** `{c['arac']}` "
            + ", ".join(f"{k}={v}" for k, v in c["girdi"].items())
            for c in s["arac_cagrilari"]]
        if s["engel"]:
            satirlar.append("Kural engeline takıldı")
        return satirlar or [f"**{AJAN[s['ajan']]}** tamamladı"]
    return [DUGUM[dugum]] if dugum in DUGUM else []


def isle(akis, iz: list[str]) -> None:
    """Grafı çalıştırırken adımları canlı gösterir, sonucu geçmişe ekler."""
    oturum = st.session_state.oturum
    with st.chat_message("assistant"):
        with st.status("Talebiniz işleniyor...", expanded=True) as kutu:
            for dugum, guncelleme in akis:
                for satir in iz_satirlari(dugum, guncelleme):
                    iz.append(satir)
                    st.markdown(satir)
            kutu.update(label="Tamamlandı", state="complete", expanded=False)
    if oturum.bekleyen:
        st.session_state.bekleyen_iz = iz
        return
    d = oturum.durum
    kaynaklar = list(dict.fromkeys(
        k["kaynak"] for s in d["sonuclar"] for k in s["kaynaklar"]))
    st.session_state.gecmis.append(
        {"rol": "assistant", "metin": oturum.cevap, "iz": iz,
         "kaynaklar": kaynaklar, "dogrulama": d["dogrulama"]})


def mesaj_goster(m: dict) -> None:
    with st.chat_message(m["rol"]):
        st.markdown(m["metin"])
        if m.get("iz"):
            with st.expander("Ajan adımları"):
                for satir in m["iz"]:
                    st.markdown(f"- {satir}")
                if m["kaynaklar"]:
                    st.markdown("- **Aranan politika bölümleri:** " + "; ".join(m["kaynaklar"]))
                st.markdown(f"- **Cevap doğrulaması:** {m['dogrulama']}")


with st.sidebar:
    st.title("📦 Operasyon Asistanı")
    adlar = {m["id"]: m["ad"] for m in servis.musteriler()}
    st.selectbox("Giriş yapan müşteri (demo)", list(adlar), format_func=adlar.get,
                 key="musteri", on_change=yeni_konusma)
    if "oturum" not in st.session_state:
        yeni_konusma()
    sol, sag = st.columns(2)
    sol.button("Yeni konuşma", on_click=yeni_konusma, width="stretch")
    sag.button("Veriyi sıfırla", on_click=demo_sifirla, width="stretch")
    siparis_alani = st.container()

oturum = st.session_state.oturum
st.header("Size nasıl yardımcı olabilirim?")
for m in st.session_state.gecmis:
    mesaj_goster(m)

bekleyen = oturum.bekleyen
mesaj = st.chat_input("Önce yukarıdaki talebi yanıtlayın" if bekleyen
                      else "Siparişiniz veya mağaza politikaları hakkında yazın",
                      disabled=bool(bekleyen))

if not st.session_state.gecmis:
    st.caption("Örnek talepler")
    for ornek in ORNEKLER:
        if st.button(ornek):
            mesaj = ornek

if bekleyen:
    with st.form("onay"):
        st.subheader("Onayınız gerekiyor")
        if oturum.onay_aciklamasi:
            st.info(oturum.onay_aciklamasi)
        kararlar = []
        for i, o in enumerate(bekleyen):
            st.markdown(f"**{ISLEM[o['tur']]}: {o['siparis_no']} · {o['urun']}**"
                        + (f" → {o['yeni_urun']}" if o["yeni_urun"] else ""))
            st.write(o["aciklama"])
            if len(bekleyen) > 1:
                kararlar.append(st.checkbox("Bu işlemi onaylıyorum", key=f"onay_{i}"))
        sol, sag = st.columns(2)
        evet = sol.form_submit_button("Onayla", type="primary", width="stretch")
        hayir = sag.form_submit_button("Vazgeç", width="stretch")
    if evet or hayir:
        yanit = [evet and k for k in (kararlar or [True])]
        isle(oturum.onayla(yanit), st.session_state.pop("bekleyen_iz", []))
        st.rerun()
elif mesaj:
    st.session_state.gecmis.append({"rol": "user", "metin": mesaj})
    mesaj_goster(st.session_state.gecmis[-1])
    isle(oturum.gonder(mesaj), [])
    st.rerun()

with siparis_alani:
    st.subheader("Siparişler")
    for s in servis.siparisler(st.session_state.musteri):
        gun = s["teslimden_beri_gun"]
        st.markdown(f"**{s['no']}** · {s['urun']}  \n{tl(s['tutar'])} · {s['durum']}"
                    + (f" ({gun} gün önce)" if gun is not None else ""))
        if s["acik_talep"]:
            st.caption(f"Talep: {s['acik_talep']}")
