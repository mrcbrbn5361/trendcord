# Trendcord

**Çoklu mağaza fiyat karşılaştırma ve fiyat istihbarat platformu.**

Trendcord, Akakçe benzeri bir fiyat karşılaştırma deneyimini Discord botu ile birleştirir. 8 büyük Türk e-ticaret sitesinin halka açık verisini canlı olarak tarar, aynı ürünü farklı mağazalarda tek kartta toplar, fiyat geçmişini tutar ve fiyat düştüğünde Discord üzerinden bildirim gönderir.

🔗 **Canlı:** [https://trendcord.miracdeveloper.com.tr](https://trendcord.miracdeveloper.com.tr)

---

## Özellikler

| Özellik | Açıklama |
|---|---|
| **8 canlı mağaza API'si** | Trendyol, Hepsiburada, N11, ÇiçekSepeti, PTTAVM, Vatan, MediaMarkt, Teknosa — her biri tersine mühendislik ile çıkarılmış public endpoint'ler üzerinden |
| **Akakçe tarzı karşılaştırma** | Aynı ürün farklı mağazalarda tek kartta; en düşük fiyat ana kart, diğerleri `offers` olarak |
| **Akıllı arama** | 200 ürüne kadar canlı havuz, sayfalama (24/sayfa), Akakçe tarzı detaylı filtre paneli (çoklu mağaza, fiyat aralığı, marka, puan, kupon/kampanya, ücretsiz kargo, ikinci el hariç), sıralama ve Türkçe alaka skorlaması |
| **Kupon & kampanyalar** | 109 kampanya/kupon verisi; ürün kartlarında kampanya ve kupon rozetleri, `/api/campaigns` endpoint'i |
| **Kategori sistemi** | 19 kanonik ana kategori, 12 alt kategori grubu; aynı anlamlı adlar tek çatıda birleştirilir |
| **Fiyat takibi & alarm** | Ürün ekle, hedef fiyat belirle, fiyat düşünce Discord bildirimi |
| **Şeffaflık skorları** | DAS, net sepet, birim fiyat, satıcı riski, glitch (hata fiyatı) tespiti |
| **Panel & bot** | Discord slash komutları, web dashboard, OAuth girişi, MCP sunucusu, REST API |
| **Erişilebilirlik** | EngelsizForum WCAG 2.1 AAA widget entegrasyonu |

---

## Teknoloji yığını

- **Backend:** Python 3.11+, FastAPI, Uvicorn, discord.py
- **Veri:** SQLite (WAL, `busy_timeout`, tüm erişim tek `RLock` altında serileştirilmiş)
- **Ön yüz:** Jinja2, Tailwind CSS + tek parça `trendcord.css` tasarım sistemi, vanilla JS
- **Veri toplama:** Public HTTP API'ler + Playwright + reverse-api-engineer / REA kanıt akışı
- **Altyapı:** Cloudflare Tunnel, systemd (`trendcord` servisi), VirtualBox VM
- **Test:** pytest (35 passed, 1 skipped)

---

## Hızlı başlangıç

```bash
# 1) Bağımlılıklar
pip install -r requirements.txt

# 2) Yapılandırma
cp .env.example .env
# .env içinde DISCORD_TOKEN, SECRET_KEY, CLIENT_ID, CLIENT_SECRET, OWNER_ID doldur

# 3) Veritabanı
python init_db.py

# 4) Bot + web sunucusu
python main.py            # Discord bot + FastAPI (127.0.0.1:8000)
```

Sağlık kontrolü:

```bash
curl http://127.0.0.1:8000/health   # {"healthy": true}
```

### Geliştirme notları

- Web sunucusu varsayılan olarak `127.0.0.1:8000` üzerinde çalışır; üretim trafiği Cloudflare Tunnel üzerinden gelir.
- `npm run build` Tailwind çıktısını yeniden derler. Ana tema `web/static/css/trendcord.css` içindedir (sürüm parametresi `layout.html` içinde artırılır).
- Testler: `$env:PYTHONPATH='.'; python -m pytest tests/ -q`
- Duman testi için `RUN_SMOKE=1` ortam değişkeni gerekir.

---

## Yapı

```
trendcord/
├── main.py                  # Discord bot + uygulama yaşam döngüsü
├── web/
│   ├── app.py               # FastAPI rotaları, CSP, template context
│   ├── templates/           # Jinja2 sayfaları (arama, kategoriler, ürün detayı, panel…)
│   └── static/css/trendcord.css   # Tasarım sistemi
├── services/
│   ├── marketplace.py       # Adaptör kaydı, arama, dedupe/merge
│   ├── api_clients_bridge.py# 8 sitenin API kartlarını tek forma çevirir
│   ├── *_api.py             # Site özel istemciler (reverse-api-engineer çıktısı)
│   ├── campaigns.py         # Kupon/kampanya verisi ve kart zenginleştirme
│   ├── relevance.py         # Türkçe alaka skorlaması
│   ├── category_feed.py     # Kanonik kategori ağacı, navbar verisi
│   ├── fetcher.py           # Domain throttle + 120 sn cache
│   └── site_profiles.py     # Kategori tespiti ve site eşlemesi
├── database.py              # SQLite katmanı (RLock, WAL)
├── mcp_server.py            # MCP arayüzü
├── cogs/                    # Discord komutları
├── tests/                   # pytest suite
└── docs/API_V1.md           # /api/v1 REST API referansı
```

---

## Canlı mağaza adaptörleri

| Site | Kaynak | Durum |
|---|---|---|
| Trendyol | `apigw.trendyol.com` public search API | Aktif |
| Hepsiburada | Public arama veri katmanı | Aktif |
| N11 | Arama sayfası gömülü veri | Aktif |
| ÇiçekSepeti | Public arama endpoint'i | Aktif |
| PTTAVM | Public arama API'si | Aktif |
| Vatan | Arama sayfası | Aktif |
| MediaMarkt | Public arama veri katmanı | Aktif |
| Teknosa | Public arama API'si | Aktif |

Diğer 116 adaptör kayıtlıdır ancak aramaya dahil edilmez; site yormamak için istek başına tek domain çağrısı ve 120 saniyelik cache uygulanır.

---

## API

- **Web arama:** `GET /arama?q=...&page=N&store=...&sort=...`
- **Canlı ürün JSON:** `GET /api/marketplace/search?q=...`
- **Kupon/kampanya:** `GET /api/campaigns?site=&limit=`
- **Mağaza listesi:** `GET /api/marketplace/stores`
- **Discord/mobil entegrasyon:** `/api/v1/...` — ayrıntılı referans: [`docs/API_V1.md`](docs/API_V1.md)
- **MCP v3:** [`mcp_server.py`](mcp_server.py) ve `/mcp` sayfası — 30 araç; 8 mağaza araması (sayfalama/filtre/alaka), kupon-kampanya, kategori ağacı, fırsat özeti ve snapshot kimliği araçları; Bearer token ile scope’lanmış Streamable HTTP (JSON-RPC 2.0)

Token üretimi (yerel):

```bash
python issue_token.py <discord_user_id> 30
```

Token yalnızca istemcide tutulur; veritabanında SHA-256 hash'i saklanır.

---

## Güvenlik

- `.env` ve `.sqlite*` dosyaları `.gitignore` içindedir; repoda gizli anahtar yoktur.
- Content-Security-Policy yalnızca güvenilen kaynaklara izin verir (8 mağaza görsel CDN'i dahil).
- Tüm veritabanı erişimi tek `RLock` altında serileştirilir; WAL modu kullanılır.
- Discord OAuth oturumları `Secure` cookie ile korunur (üretimde HTTPS zorunlu).

---

## Durum ve yol haritası

Güncel geliştirme planı: [`ROADMAP.md`](ROADMAP.md).

Bu proje aktif olarak geliştirilmektedir. Katkı, hata bildirimi ve öneriler için issue açabilirsiniz.

## Lisans

Bu proje `LICENSE` dosyasında belirtilen lisans altında dağıtılır.
