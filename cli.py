"""Terminal arayüzü: python cli.py [--musteri M-1] [--sifirla]"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from asistan import veritabani  # noqa: E402
from asistan.metin import tl  # noqa: E402
from asistan.oturum import Oturum  # noqa: E402


def izle(akis) -> None:
    for dugum, g in akis:
        if dugum == "planla" and g.get("plan"):
            for a in g["plan"]:
                print(f"  [plan] {a['ajan']}: {a['gorev']}")
        elif dugum == "uzman":
            for c in g["sonuclar"][-1]["arac_cagrilari"]:
                print(f"  [araç] {c['arac']} {c['girdi']}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--musteri", default="M-1", choices=["M-1", "M-2"])
    p.add_argument("--sifirla", action="store_true", help="demo verisini baştan kur")
    secim = p.parse_args()
    (veritabani.sifirla if secim.sifirla else veritabani.hazirla)()
    oturum = Oturum(secim.musteri)
    print("Çıkmak için 'çık' yazın.")
    while True:
        try:
            mesaj = input("\nSiz: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if mesaj.lower() in {"çık", "cik", "exit"}:
            break
        izle(oturum.gonder(mesaj))
        if oneriler := oturum.bekleyen:
            yanitlar = []
            print(f"\n{oturum.onay_aciklamasi}" if oturum.onay_aciklamasi else "")
            for o in oneriler:
                print(f"\nONAY: {o['siparis_no']} {o['urun']} - {o['tur']} "
                      f"({tl(abs(o['tutar']))})\n  {o['aciklama']}")
                yanitlar.append(input("Onaylıyor musunuz? (e/h): ").strip().lower() == "e")
            izle(oturum.onayla(yanitlar))
        print(f"\nAsistan: {oturum.cevap}")


if __name__ == "__main__":
    main()
