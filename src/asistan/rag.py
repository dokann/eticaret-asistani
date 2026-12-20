"""Politika belgeleri için vektör arama (Ollama embedding + FAISS)."""

import hashlib
import json
from functools import lru_cache

import faiss
import numpy as np
from langchain_ollama import OllamaEmbeddings

from . import ayarlar

# Qwen3-Embedding, sorgu tarafında görev tanımı bekler; belgeler düz verilir.
_SORGU = ("Instruct: Given a customer question, retrieve the store policy "
          "passage that answers it\nQuery: {}")


def parcalar() -> list[dict]:
    """Belgeleri '##' başlıklarından böler; her parça tek bir kuralı anlatır."""
    sonuc = []
    for yol in sorted(ayarlar.POLITIKA_DIR.glob("*.md")):
        baslik, *bolumler = yol.read_text(encoding="utf-8").split("\n## ")
        belge = baslik.strip().removeprefix("# ")
        for bolum in bolumler:
            ad, _, govde = bolum.partition("\n")
            sonuc.append({"kaynak": f"{belge} > {ad.strip()}", "metin": govde.strip()})
    return sonuc


class PolitikaArama:
    def __init__(self):
        self.embedding = OllamaEmbeddings(
            model=ayarlar.EMBEDDING_MODEL, base_url=ayarlar.OLLAMA_URL)
        self.parcalar = parcalar()
        self.indeks = self._indeks()

    def _indeks(self):
        """İndeksi diskten okur; belgeler veya model değiştiyse yeniden kurar."""
        icerik = json.dumps([ayarlar.EMBEDDING_MODEL, self.parcalar], ensure_ascii=False)
        ozet = hashlib.sha256(icerik.encode()).hexdigest()[:16]
        yol = ayarlar.INDEKS_DIR / f"{ozet}.faiss"
        if yol.exists():
            return faiss.read_index(str(yol))
        vektorler = self._normal(self.embedding.embed_documents(
            [f"{p['kaynak']}\n{p['metin']}" for p in self.parcalar]))
        indeks = faiss.IndexFlatIP(vektorler.shape[1])
        indeks.add(vektorler)
        yol.parent.mkdir(parents=True, exist_ok=True)
        faiss.write_index(indeks, str(yol))
        return indeks

    @staticmethod
    def _normal(vektorler) -> np.ndarray:
        v = np.asarray(vektorler, dtype="float32")
        faiss.normalize_L2(v)
        return v

    def ara(self, sorgu: str, adet: int = 3) -> list[dict]:
        vektor = self._normal([self.embedding.embed_query(_SORGU.format(sorgu))])
        skorlar, idler = self.indeks.search(vektor, adet)
        return [{**self.parcalar[i], "skor": round(float(s), 3)}
                for s, i in zip(skorlar[0], idler[0]) if i >= 0]


@lru_cache(maxsize=1)
def politika_arama() -> PolitikaArama:
    return PolitikaArama()
