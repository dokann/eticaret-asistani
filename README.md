# E-ticaret Müşteri Operasyon Asistanı

Müşterinin yazdığı talebi anlayan, mağaza politikalarına ve sipariş kayıtlarına bakan, uygunsa iade, değişim veya iptal işlemini **müşterinin onayıyla** gerçekleştiren çok ajanlı bir uygulama. Tamamen lokal çalışır; API anahtarı gerekmez.

Agentic AI Bootcamp kapanış projesi.

![Onay ekranı](docs/gorseller/02-onay.png)

## Çözülen problem

Müşteri hizmetlerine gelen taleplerin önemli bir bölümü iade, değişim, iptal ve sipariş durumu hakkındadır. Bir temsilci tek bir talep için politikayı okur, siparişi açar, süreyi ve stoğu kontrol eder, sonra işlemi girer. Örnek:

> "ORD-102'yi iade etmek istiyorum, olmazsa Ergonomik Klavye ile değiştirelim"

Bu talebi karşılamak için sistemin:

1. Siparişin kime ait olduğunu ve ne zaman teslim edildiğini bulması,
2. 14 günlük iade süresinin geçtiğini görmesi,
3. Müşterinin söylediği alternatife dönüp 30 günlük değişim süresini, kategoriyi ve stoğu kontrol etmesi,
4. Fiyat farkını hesaplayıp onay istemesi,
5. Onaydan sonra kaydı oluşturup stoğu güncellemesi gerekir.

**Neden tek bir LLM çağrısı yetmez?** İkinci adımın ne olacağı birincinin sonucuna bağlıdır, gereken bilgi canlı veritabanındadır ve sonunda gerçek bir kayıt değişir. Tek çağrı bu verileri göremez ve işlem yapamaz.

## Mimari

```mermaid
flowchart TD
    A[Müşteri mesajı] --> B[Girdi kontrolü<br/>uzunluk, enjeksiyon, kart maskeleme]
    B --> C[Planlayıcı<br/>yapılandırılmış çıktı]
    C -->|belirsiz, kapsam dışı, sohbet| H
    C -->|adımlar| D{Uzman ajanlar}
    D --> P[Politika ajanı<br/>RAG]
    D --> S[Sipariş ajanı<br/>salt okunur araçlar]
    D --> I[İşlem ajanı<br/>öneri araçları]
    P & S & I --> E{Engel var mı?}
    E -->|evet| R[Yeniden planlama<br/>müşterinin alternatifi]
    R --> D
    E -->|öneri hazır| F[Müşteri onayı<br/>interrupt]
    F --> G[İşlemi uygula<br/>kuralları yeniden denetle]
    E -->|yalnızca bilgi| H[Cevap ve doğrulama]
    G --> H
```

| Bileşen | Görevi | Araçları |
|---|---|---|
| Planlayıcı | Mesajı geçmişle birlikte yorumlar, görevi adımlara böler | - |
| Politika ajanı | Politika belgelerinde arar, gerekirse sorguyu değiştirip yeniden arar | `politika_ara` |
| Sipariş ajanı | Sipariş, stok ve uygunluk sorgular | `siparislerim`, `siparis_detay`, `urun_ara`, `uygunluk_kontrol` |
| İşlem ajanı | İade, değişim, iptal **önerisi** hazırlar | `iade_oner`, `degisim_oner`, `iptal_oner` |

### Eğitimde işlenen konuların karşılığı

| Konu | Projede nerede |
|---|---|
| Planning ve replanning | `graf.py`: `planla`, `degerlendir` |
| Tool calling | `araclar.py`: 8 araç |
| Multi-agent orkestrasyon | `graf.py`: LangGraph; `ajanlar.py`: üç uzman |
| Agentic RAG | `rag.py` + politika ajanı (arama bir araçtır, ajan yeniden arayabilir) |
| Hafıza | Konuşma geçmişi LangGraph SQLite checkpointer ile saklanır |
| Human-in-the-loop | `graf.py`: `onay` düğümünde `interrupt` |
| Guardrails | `guvenlik.py`: girdi ve çıktı kontrolleri |
| Evaluation | `degerlendir.py`: gerçek modelle uçtan uca senaryolar |

### Temel tasarım kararları

- **Kararı LLM değil kod verir.** Süre, tutar ve uygunluk `kurallar.py` içindeki saf fonksiyonlarla hesaplanır. LLM yalnızca ne istendiğini anlar ve doğru aracı seçer.
- **Hiçbir araç veriyi değiştirmez.** Ajanlar yalnızca öneri üretebilir. Kaydı, müşteri onayladıktan sonra LLM içermeyen `uygula` düğümü yapar ve kuralları aynı transaction içinde yeniden denetler.
- **Müşteri kimliği modele verilmez.** Araçlar kimliği oturumdan alır; model ikna edilse bile başka müşterinin siparişine erişemez.
- **Modelin iddiaları doğrulanır.** "Ürün kusurlu" seçimi müşterinin kendi sözlerine dayanmıyorsa kabul edilmez, konuşmada geçmeyen sipariş numarasıyla işlem hazırlanmaz. Cevapta kaynakta olmayan bir tutar, gün veya numara varsa cevap yeniden yazdırılır; yine olmazsa araç sonucu olduğu gibi gösterilir.

İkinci ve dördüncü maddedeki kontroller geliştirme sırasında görülen gerçek hatalardan doğdu: küçük model, müşteri söylemediği halde ürünü "kusurlu" saymış ve `ORD-12345` gibi bir numara uydurmuştu.

### Hata durumları

| Durum | Davranış |
|---|---|
| Sipariş numarası yok | Numarayı sorar |
| Kural izin vermiyor | Nedenini söyler, müşteri alternatif belirttiyse onu dener |
| Başkasının veya olmayan sipariş | İkisinde de aynı "bulunamadı" mesajı |
| Araç veya ajan hatası | O adım başarısız sayılır, sohbet sürer |
| Ollama kapalı | İşlem yapılmadığını belirten açık bir mesaj |
| Onay beklerken veri değişti | Kural yeniden çalışır, işlem reddedilir |

## Teknolojiler

| Teknoloji | Neden |
|---|---|
| LangGraph | Koşullu akış, kalıcı durum ve onay için `interrupt` desteği |
| LangChain `create_agent` | Uzman ajanların araç döngüsü |
| Ollama, `qwen3:4b-instruct` | Lokal ve ücretsiz, tool calling destekli. Düşünme modu kapatılamayan `qwen3:4b` etiketi basit bir cevapta 52 saniye sürdüğü için instruct sürümü seçildi |
| `qwen3-embedding:0.6b` | Çok dilli; Ollama üzerinden çalıştığı için PyTorch kurulumu gerekmez |
| FAISS | Küçük belge kümesi için sunucusuz vektör arama |
| SQLite | Mağaza verisi ve konuşma hafızası, ek kurulum gerektirmez |
| Streamlit | Sohbet arayüzü ve onay formu |

## Kurulum

Gerekenler: Python 3.12 veya üstü (Python 3.14 ile denendi), [Ollama](https://ollama.com/download), yaklaşık 4 GB boş disk. 16 GB bellekli bir Mac (M4) üzerinde denendi.

```bash
ollama pull qwen3:4b-instruct
ollama pull qwen3-embedding:0.6b
```

Proje klasöründe:

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # İsteğe bağlı; varsayılanlar yeterli
```

## Çalıştırma

Ollama açıkken:

```bash
streamlit run app.py
```

Uygulama http://localhost:8501 adresinde açılır. Demo veritabanı ve vektör indeksi ilk kullanımda kendiliğinden oluşur. Teslim tarihleri oluşturulduğu güne göre hesaplanır; birkaç gün sonra tekrar denerken kenar çubuğundaki **Veriyi sıfırla** düğmesini kullanın.

Terminalden kullanmak için:

```bash
python cli.py --musteri M-1
```

### Denenebilecek talepler

| Talep | Beklenen |
|---|---|
| ORD-101 siparişimi iade etmek istiyorum | 2.321 TL için onay ister |
| ORD-102'yi iade etmek istiyorum, olmazsa Ergonomik Klavye ile değiştirelim | İade süresi dolmuş, değişim önerir |
| ORD-103 diş fırçası bozuk geldi, iade etmek istiyorum | Kusurlu ürün, kargo ücreti kesilmez |
| ORD-104 numaralı laptopu iade etmek istiyorum | Onaydan sonra incelemeye gider |
| ORD-105 siparişim nerede ve elektronik ürünlerde garanti ne kadar? | İki ajan birlikte yanıtlar |
| ORD-202 siparişimi iade etmek istiyorum | Başka müşterinin siparişi, bulunamadı |

## Test ve değerlendirme

```bash
python -m pytest          # 75 birim testi, Ollama gerekmez, 1 saniyeden kısa
python degerlendir.py     # 24 senaryo, gerçek modelle, yaklaşık 2-3 dakika
```

Değerlendirme her senaryoda doğru ajanın seçilip seçilmediğini, önerilen işlemi, cevabın içeriğini ve **veritabanının son halini** kontrol eder. Son sonuçlar: [docs/degerlendirme.md](docs/degerlendirme.md)

## Ekran görüntüleri

**Alternatifli talep: iade reddedildi, değişim tamamlandı.** Ajan adımları açık.

![Ajan adımları](docs/gorseller/03-sonuc.png)

**İki ajanın birlikte yanıtladığı soru**

![Çoklu ajan](docs/gorseller/04-coklu-ajan.png)

**Başlangıç ekranı**

![Başlangıç](docs/gorseller/01-baslangic.png)

## Proje yapısı

```text
├── app.py                 Streamlit arayüzü
├── cli.py                 Terminal arayüzü
├── degerlendir.py         Uçtan uca değerlendirme
├── data/politikalar/      RAG kaynağı olan politika belgeleri
├── src/asistan/
│   ├── graf.py            LangGraph akışı
│   ├── ajanlar.py         Planlayıcı, uzman ajanlar, promptlar
│   ├── araclar.py         Ajan araçları
│   ├── kurallar.py        İş kuralları (saf fonksiyonlar)
│   ├── servis.py          Mağaza işlemleri ve yetki kontrolü
│   ├── rag.py             Embedding ve FAISS araması
│   ├── guvenlik.py        Guardrails
│   ├── oturum.py          Arayüzlerin kullandığı ortak katman
│   └── veritabani.py      Şema ve demo verisi
└── tests/
```

## Sınırlar

- Mağaza, müşteriler ve siparişler kurgusaldır; giriş ekranı yerine demo müşteri seçimi vardır.
- Konuşma geçmişi diske yazılır ancak arayüzde eski konuşmaları listeleyen bir ekran yoktur.
- Kuralların kod karşılığı elle yazılmıştır. Politika belgesi değişirse `kurallar.py` de güncellenmelidir.
- 4B parametreli model alışılmadık ifadelerde yanlış yönlendirme yapabilir; onay adımı ve kod içi kontroller bunun yanlış bir işleme dönüşme riskini azaltır.
