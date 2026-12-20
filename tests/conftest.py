import pytest

from asistan import ayarlar, veritabani


@pytest.fixture(autouse=True)
def magaza(tmp_path, monkeypatch):
    """Her test kendi geçici veritabanıyla çalışır."""
    monkeypatch.setattr(ayarlar, "MAGAZA_DB", tmp_path / "test.db")
    veritabani.sifirla()
