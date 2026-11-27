# Trendcord — Tüketici Şeffaflığı ve Karar Destek Katmanı

> Durum: mimari/ürün planı. Mevcut çekirdek (ürün takibi, alarmlar, fiyat geçmişi, Discord botu, web paneli, proxy/cache/zamanlayıcılar, matematiksel oylama) **korunur**; yeni katmanlar modüler eklenir.

## 0. Tasarım İlkeleri

1. **Marka/Logo ihlali yok:** Pazaryeri adı metin olarak geçebilir; logo, marka sembolü veya "resmi" ibaresi kullanılmaz. Eşleştirme barkod/model/ürün kimliği üzerindendir.
2. **Sunucuyu yorma:** Tüm yeni taramalar mevcut `search_snapshots` önbelleği, proxy rotasyonu ve düşük frekanslı zamanlayıcılar üzerinden çalışır. Yeni istekler `asyncio.to_thread` + rate-limit ile sınırlıdır.
3. **Mevcut oylama koruması:** Glitch onayları mevcut matematiksel oylama/view altyapısına delegasyon yapar; yeni bir oylama mekanizması kurulmaz.
4. **Skorlar açıklanabilir:** Her skorun girdileri ve eşikleri web'de "neden böyle?" panelinde gösterilir.
5. **Gizlilik:** Satıcı/iade şikayet sinyalleri topluluk kaynaklı ve anonim toplanır; kullanıcı kimliği dışa sızmaz.

---

## 1. Genişletilmiş Veritabanı Şeması

Mevcut tablolar (`products`, `price_history`, `alerts`, `user_preferences`, `guild_settings`, `managed_entities`, `search_snapshots`, `webhooks`, `public_api_keys`, `favorites`, `api_tokens`, `schema_migrations`) değişmez; aşağıdaki tablolar `migrations/00X_*.sql` ile eklenir.

### 1.1 Gözlem ve satıcı teklifleri

```sql
CREATE TABLE IF NOT EXISTS price_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL,
    seller_key TEXT,
    seller_name TEXT,
    price REAL,
    basket_price REAL,
    shipping_cost REAL DEFAULT 0,
    coupon_code TEXT,
    coupon_discount REAL DEFAULT 0,
    net_total REAL,
    sponsored INTEGER DEFAULT 0,
    stock_qty INTEGER,
    campaign_name TEXT,
    source TEXT,              -- trendyol | marketplace | brand_site | community
    captured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_obs_product ON price_observations(product_id, captured_at);
CREATE INDEX IF NOT EXISTS idx_obs_seller ON price_observations(seller_key);
```

```sql
CREATE TABLE IF NOT EXISTS seller_signals (
    seller_key TEXT PRIMARY KEY,
    seller_name TEXT,
    cancel_rate REAL DEFAULT 0,        -- 0..1
    stock_swing REAL DEFAULT 0,        -- 0..1
    complaint_score REAL DEFAULT 0,    -- 0..1
    late_ship_rate REAL DEFAULT 0,     -- 0..1
    risk_score INTEGER DEFAULT 0,      -- 0..100
    sample_size INTEGER DEFAULT 0,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

### 1.2 Şeffaflık skorları ve sinyaller

```sql
CREATE TABLE IF NOT EXISTS discount_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL,
    window_days INTEGER NOT NULL,       -- 30 | 90 | 180
    authenticity_score INTEGER NOT NULL,-- 0..100
    base_price REAL,                    -- referans (median)
    campaign_price REAL,
    markup_pct REAL,                    -- kampanya öncesi şişirme
    inflated INTEGER DEFAULT 0,
    signal TEXT,                        -- BUY | WAIT | NEUTRAL
    confidence REAL,
    detail TEXT,                        -- JSON: girdi/ceza kırılımı
    computed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_dscore_product ON discount_scores(product_id, computed_at);
```

```sql
CREATE TABLE IF NOT EXISTS glitch_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL,
    old_price REAL, new_price REAL, drop_pct REAL,
    median_7d REAL, detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    votes_for INTEGER DEFAULT 0, votes_against INTEGER DEFAULT 0,
    status TEXT DEFAULT 'PENDING',      -- PENDING | CONFIRMED | REJECTED
    resolved_at TEXT
);
CREATE TABLE IF NOT EXISTS glitch_votes (
    event_id INTEGER NOT NULL, user_id TEXT NOT NULL, vote INTEGER NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (event_id, user_id)
);
```

### 1.3 Kalite, gizli maliyet, stok ve çoklu mağaza

```sql
CREATE TABLE IF NOT EXISTS review_anomalies (
    product_id TEXT PRIMARY KEY,
    listed_rating REAL, real_rating REAL,
    duplicate_count INTEGER DEFAULT 0,
    polarization REAL DEFAULT 0,
    anomaly_score INTEGER DEFAULT 0,
    computed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS unit_price_signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL,
    pack_size REAL, unit TEXT,          -- kg | adet | lt | mt
    unit_price REAL,
    prev_pack_size REAL, prev_unit_price REAL,
    shrink_pct REAL,
    detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS stock_pulses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL,
    available_qty INTEGER,
    fit_signal TEXT,                    -- dar | geniş | normal
    condition_signal TEXT,              -- yeni | teşhir | yenilenmiş | outlet
    source TEXT, detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS cross_platform_matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL,
    match_key TEXT,                     -- barkod/model
    marketplace TEXT, url TEXT,
    net_price REAL, seller_name TEXT,
    captured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_match_key ON cross_platform_matches(match_key);
```

### 1.4 Kupon/simülasyon ve kullanıcı tercihleri

```sql
CREATE TABLE IF NOT EXISTS coupon_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    marketplace TEXT, rule_json TEXT, min_cart REAL,
    discount REAL, expires_at TEXT, captured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS cart_preferences (
    user_id TEXT PRIMARY KEY,
    free_shipping_target REAL DEFAULT 0,
    preferred_product_ids TEXT DEFAULT '[]',  -- kullanıcının takip listesi
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

### 1.5 Servis katmanı (modüller)

```
services/
  transparency.py   # İndirim Doğruluk Skoru, al/zamanla, glitch tespiti
  pricing.py        # net sepet arbitrajı, birim fiyat, shrinkflation
  sellers.py        # satıcı risk skoru, stok dalgalanması
  reviews.py        # sahte yorum/puan anomalisi, gerçek puan
  cart.py           # kargo barajı + kupon simülatörü
  cross_platform.py # barkod/model eşleştirme
  signals.py        # ortak skor yardımcıları (percentile, median, bayes)
```

Tüm servisler `Database` facade'ını kullanır; ağ çağrısı yapmaz (ağ only `scraper.py` + `search_provider.py`). Böylece testler saf fonksiyonlarla yazılabilir.

---

## 2. Skorlama / Sinyal Algoritmalarının Net Mantığı

### 2.1 İndirim Doğruluk Skoru (DAS) — 0..100

Girdiler:
- `P30`, `P90`, `P180`: son 30/90/180 günlük fiyat medianları.
- `pre14_max`: kampanya başlangıcından önceki 14 günün en yüksek fiyatı.
- `campaign_price`: mevcut kampanyalı fiyat.
- `volatility`: son 30 günün standart sapması / median.
- `duration`: kampanya süresi (gün).

```
base = median(P30, P90, P180)
markup_pct = max(0, (pre14_max - base) / base * 100)

penalty_markup = min(40, markup_pct * 3)
penalty_vol   = min(20, volatility * 100)
penalty_short = 10 if duration < 2 else 0
penalty_fake  = 15 if campaign_price >= pre14_max * 0.95 else 0

DAS = clamp(100 - penalty_markup - penalty_vol - penalty_short - penalty_fake, 0, 100)
```

Yorum:
- `DAS >= 80`: gerçek indirim.
- `60..79`: dikkatli, fiyat makul.
- `< 60`: şişirilmiş indirim uyarısı (`inflated=1`).

### 2.2 Şimdi Al / Bekle (Timing Score)

Girdiler: son 180 günlük fiyat dizisi, indirim başlangıçları arasındaki günler.

```
p = percentile_rank(current_price, last180)
next_window_days = median(discount_intervals) - days_since_last_discount

if p <= 20: signal = BUY       # dip fiyata yakın
elif p >= 80 and next_window_days <= 7: signal = WAIT
else: signal = NEUTRAL

confidence = min(1, sample_count / 12)
```

Web'de "Bu fiyat son 180 günün ilk %20'sinde — **AL**" şeklinde gösterilir.

### 2.3 Hata Fiyat (Glitch) Radarı

Tetik koşulları (hepsi):
1. `drop_pct = (old - new)/old >= 0.50`
2. `new <= 0.55 * median(last_7d)`
3. `new` fiyat kupon/kargo ile açıklanamıyor (`net_total >= new * 0.9`)
4. Son 10 dk içinde aynı ürün için açık event yok.

Topluluk onayı (mevcut oylama korumasıyla uyumlu):
- `votes_for >= 3` ve `votes_for / (votes_for+votes_against) >= 0.7` → `CONFIRMED`
- `votes_against >= 3` → `REJECTED`
- 15 dk sonunda karar yoksa `REJECTED` (koruma).

### 2.4 Net Sepet Arbitrajı

```
net_total = price + shipping_cost - coupon_discount
rank = sorted(offers, key=net_total)
sponsor_penalty: sponsorlu teklifler ayrı "Sponsorlu" etiketiyle listelenir,
ama sıralamada net_total'a göre kalır; reklam etkisi ayrı bir kolonda gösterilir.
```

### 2.5 Satıcı Risk Skoru — 0..100 (yüksek = riskli)

```
risk = 35*cancel_rate + 25*stock_swing + 20*complaint_score + 20*late_ship_rate
risk = clamp(risk * 100, 0, 100)
if sample_size < 10: risk = risk * 0.6   # düşük örneklemde yumuşat
```

### 2.6 Gerçek Kullanıcı Puanı

```
filtered = yorumlar; duplicate benzerlik > 0.92 olanları çıkar
polarization = |top_box - bottom_box| / total
bayes_rating = (C*m + sum(filtered_ratings)) / (C + n),  C=20, m=kategori ort.
real_rating = bayes_rating - 0.5 * polarization
anomaly_score = clamp(duplicate_ratio*100 + polarization*100, 0, 100)
```

### 2.7 Shrinkflation / Birim Fiyat

```
unit_price = price / pack_size
shrink_pct = (prev_pack_size - pack_size) / prev_pack_size * 100
flag if shrink_pct > 5 AND unit_price > prev_unit_price * 1.05
```

### 2.8 Mikro Stok Pususu

`available_qty <= 2` ve son 24 saatte `stock_pulse` varsa sinyal üretilir. Beden/kalıp ve teşhir/yenilenmiş sinyalleri yorumlardan regex + anahtar kelime ile çıkarılır.

### 2.9 Çoklu Mağaza Eşleştirme

`match_key` = barkod (varsa) veya normalize model adı. Aynı `match_key` için `marketplace`, `brand_site`, `community` kayıtlarının `net_price` değerleri karşılaştırılır. En düşük net fiyat "en iyi" olarak işaretlenir.

---

## 3. Entegrasyon Planı

### 3.1 Discord bot komutları ve embed payload'ları

| Komut | Açıklama | Embed alanları |
|---|---|---|
| `/indirim-dogrula <urun_id>` | DAS göster | Skor, base price, markup %, 30/90/180 median, neden kırılımı |
| `/al-zamanla <urun_id>` | AL/BEKLE sinyali | Sinyal, yüzdelik, tahmini indirim penceresi, güven |
| `/glitch-radar` | Açık glitch eventleri | Ürün, eski/yeni fiyat, % düşüş, oy durumu, Onayla/Red butonları |
| `/glitch-onay <event_id> <evet|hayir>` | Mevcut oylamaya delegasyon | Oy sayıları, karar durumu |
| `/net-sepet <urun_id>` | Satıcı sıralaması | Satıcı, ürün fiyatı, kargo, kupon, **net toplam**, sponsorlu etiketi |
| `/kupon-sim <urun_id> <adet>` | Kargo barajı simülasyonu | Mevcut tutar, eksik tutar, takip listesinden önerilen ürünler |
| `/satisci-risk <seller_key>` | Risk skoru | Skor, iptal/stok/şikayet/kargo kırılımı, örneklem |
| `/yorum-analiz <urun_id>` | Gerçek puan | Listelenen puan, gerçek puan, anomaliler, kutuplaşma |
| `/birim-fiyat <urun_id>` | Birim maliyet | TL/kg, TL/adet, shrinkflation uyarısı |
| `/stok-pususu` | Mikro stoklar | Ürün, adet, kalıp/teşhir sinyali |
| `/coklu-magaza <urun_id>` | Platform karşılaştırma | Pazaryeri, net fiyat, seller, eşleştirme anahtarı |

Tüm komutlar mevcut `ExtraCommands` cog'una eklenir; `commands.cooldown` ve `app_commands.autocomplete(product_id=...)` kullanılır. Glitch onay butonları mevcut `discord.ui.View` + matematiksel oylama yardımcısını çağırır.

### 3.2 Web dashboard / profil / istatistik bileşenleri

**Dashboard (`/dashboard`)**
- Ürün kartlarında `DAS` rozeti (yeşil/sarı/kırmızı) ve `AL/BEKLE` etiketi.
- "Şüpheli indirim" filtresi (`?filter=inflated`).
- Glitch uyarı bandı (onaylı eventler).

**Ürün detay (`/product/{id}`)**
- Fiyat grafiğinin altında "İndirim Doğruluk" kartı + 30/90/180 median.
- Satıcı teklif tablosu (net toplam, sponsorlu ayrımı).
- Yorum analizi ve birim fiyat kartları.

**Profil (`/users/{id}`)**
- Kullanıcının takip ettiği ürünlerde ortalama DAS, yakaladığı glitch sayısı, doğrulanan alarm oranı.
- "Şeffaflık skoru" banner'ı (kullanıcının veri katkısı: kaç fiyat gözlemi/sinyal).

**İstatistik (`/stats`, `/analiz`, `/endeks`)**
- Şişirilmiş indirim oranı, ortalama DAS, glitch yakalama sayısı.
- Marka bazlı net fiyat endeksi.
- Satıcı risk dağılımı (anonim).

**API/MCP**
- `GET /api/v1/transparency/{product_id}` → DAS + timing.
- `GET /api/v1/offers/{product_id}` → net sepet sıralaması.
- `GET /api/v1/reviews/{product_id}` → gerçek puan.
- MCP: `trendcord_discount_score`, `trendcord_net_cart`, `trendcord_glitch_radar`, `trendcord_seller_risk`, `trendcord_unit_price`.

### 3.3 Uygulama sırası (sprint'ler)

1. **Sprint A — Şema + saf algoritmalar:** migrations, `services/` modülleri, birim testler.
2. **Sprint B — Veri toplama:** `price_observations` ve satıcı tekliflerini `scraper.py` içinde düşük frekanslı toplama; mevcut cache/proxy kullanımı.
3. **Sprint C — Bot:** skor komutları, embed'ler, autocomplete, glitch oylama entegrasyonu.
4. **Sprint D — Web:** dashboard/ürün/profil/istatistik bileşenleri, API endpoint'leri.
5. **Sprint E — MCP + dokümantasyon:** yeni tool'lar, `/api-docs`, `llms.txt`, örnek payload'lar.
6. **Sprint F — Doğrulama:** Playwright UI testleri, pytest, rate-limit/performans kontrolü.

---

## 4. Uyum ve Risk Notları

- **Mevcut oylama:** Yeni oy tablosu `glitch_votes`, mevcut matematiksel doğrulama yardımcısını çağırır; bot korumalı akış değiştirilmez.
- **Proxy/cache:** Yeni taramalar `search_snapshots` TTL (5 dk) ve 6 saatlik trend loop'una bağlıdır; sunucu ek yük almaz.
- **Hukuki:** Logo/marka kullanılmaz; "resmi" ibaresi yok; skorlar görüş/tahmin olarak etiketlenir.
- **Doğruluk:** DAS ve timing sinyalleri karar destektir, yatırım/alım tavsiyesi değildir; web'de disclaimer zorunludur.
