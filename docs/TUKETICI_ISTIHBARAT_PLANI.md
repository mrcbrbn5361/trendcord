# Trendcord — Tüketici Şeffaflığı ve Karar Destek Katmanı

> **Durum:** Mimari, ürün ve etki planı. Mevcut Trendcord çekirdeği (ürün takibi, alarmlar, fiyat geçmişi, Python Discord botu, web paneli, proxy/cache/zamanlayıcılar, matematiksel oylama koruması) **korunur**; tüketici şeffaflığı ve karar destek katmanı modüler olarak eklenir.

## Yönetici Özeti ve Değer Önerisi

Pazaryeri alışverişlerinde kullanıcı güvenini zedeleyen en temel unsurlar; kampanya öncesi fiyat şişirmeleri, kargo ve kupon kombinasyonlarındaki belirsizlikler, şişirilmiş/kopya yorumlar ve ani stok/satıcı değişimleridir. Trendcord'un bu katmanı, alıcıya **açıklanabilir fiyat geçmişi, net sepet şeffaflığı ve zamanlama sinyalleri** sunarak karar yorgunluğunu azaltmayı ve sağlıklı alışveriş alışkanlıklarını desteklemeyi amaçlar.

Platform perspektifinden bakıldığında; şeffaf fiyatlama, sahte indirimlerin ayrıştırılması, yanıltıcı yorum sinyallerinin filtrelenmesi ve alıcı-satıcı beklentilerinin netleşmesi:
- Uzun vadeli kullanıcı güvenini ve platforma duyulan inancı güçlendirir,
- Beklenti uyumsuzluğundan kaynaklı iade, iptal ve destek yükünü azaltmaya katkı sağlar,
- Hedef sistemlere yük bindirmeden önbellekleme, hız sınırları ve anonim sinyallerle çalışır.

---

## 0. Tasarım İlkeleri ve Netleştirmeler

1. **Marka/Logo ihlali yok:** Pazaryeri adı düz metin olarak geçebilir; logo, marka sembolü veya "resmi" ibaresi kullanılmaz. Eşleştirme barkod, model veya ürün kimliği üzerindendir.
2. **Sunucuyu yorma:** Tüm yeni taramalar mevcut `search_snapshots` önbelleği, proxy rotasyonu ve düşük frekanslı zamanlayıcılar üzerinden çalışır. Ağ çağrıları `scraper.py` ve `search_provider.py` içinde kalır; servisler (`services/`) saf fonksiyonlar ve veritabanı erişimi üzerinden çalışır.
3. **Mevcut oylama koruması:** Glitch onay/red kararları mevcut matematiksel oylama/view altyapısına delege edilir; yeni bir oylama mekanizması kurulmaz, `glitch_votes` kayıt ve denetim izi tutar.
4. **Net sepet sıralaması:** Satıcı teklifleri `net_total` (`price + shipping_cost - coupon_discount`) üzerinden sıralanır; `sponsored` alanı yapay fiyat cezası yerine rozet ve analitik/filtreleme ayrımı için kullanılır.
5. **Açıklanabilirlik ve gizlilik:** Her skorun girdileri ve eşikleri web'de "Neden böyle?" panelinde gösterilir; topluluk ve satıcı sinyalleri anonim toplanır.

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
    source TEXT,              -- marketplace | brand_site | community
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
    prev_qty INTEGER,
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

```text
services/
  transparency.py   # İndirim Doğruluk Skoru, al/zamanla, glitch tespiti
  pricing.py        # net sepet arbitrajı, birim fiyat, shrinkflation
  sellers.py        # satıcı risk skoru, stok dalgalanması
  reviews.py        # sahte yorum/puan anomalisi, gerçek puan
  cart.py           # kargo barajı + kupon simülatörü
  cross_platform.py # barkod/model eşleştirme
  signals.py        # ortak skor yardımcıları (percentile, median, bayes)
```

---

## 2. Skorlama / Sinyal Algoritmalarının Net Mantığı

### 2.1 İndirim Doğruluk Skoru (DAS) — 0..100

```text
base = median(P30, P90, P180)
markup_pct = max(0, (pre14_max - base) / base * 100)

penalty_markup = min(40, markup_pct * 3)
penalty_vol   = min(20, volatility * 100)
penalty_short = 10 if duration < 2 else 0
penalty_fake  = 15 if campaign_price >= pre14_max * 0.95 else 0

DAS = clamp(100 - penalty_markup - penalty_vol - penalty_short - penalty_fake, 0, 100)
```

- `DAS >= 80`: gerçek indirim.
- `60..79`: dikkatli, fiyat makul.
- `< 60`: şişirilmiş indirim uyarısı (`inflated=1`).

### 2.2 Şimdi Al / Bekle (Timing Score)

```text
p = percentile_rank(current_price, last180)
next_window_days = median(discount_intervals) - days_since_last_discount

if p <= 20: signal = BUY
elif p >= 80 and next_window_days <= 7: signal = WAIT
else: signal = NEUTRAL

confidence = min(1, sample_count / 12)
```

### 2.3 Hata Fiyat (Glitch) Radarı

- `drop_pct = (old - new) / old >= 0.50`
- `new <= 0.55 * median(last_7d)`
- `net_total >= new * 0.9`
- Son 10 dk içinde aynı ürün için açık event yok; onay ve zaman aşımı akışı mevcut oylama altyapısıyla hizalanır.

### 2.4 Net Sepet Arbitrajı, Satıcı Riski, Gerçek Puan ve Shrinkflation

- **Net Sepet:** `net_total = price + shipping_cost - coupon_discount`; sıralama `net_total` bazındadır, `sponsored` ayrı etiketlenir.
- **Satıcı Riski (0..100):** `risk = clamp((35*cancel_rate + 25*stock_swing + 20*complaint_score + 20*late_ship_rate) * 100, 0, 100)`; `sample_size < 10` ise `0.6` ile yumuşatılır.
- **Gerçek Puan:** Kopya yorumlar ayıklanır; `polarization = |top_box - bottom_box| / total`, `bayes_rating = (C*m + sum(filtered_ratings)) / (C + n)`, `real_rating = bayes_rating - 0.5 * polarization`.
- **Shrinkflation:** `unit_price = price / pack_size`; `shrink_pct > 5` ve birim maliyet artışı (`> %5`) birlikte görüldüğünde sinyal üretilir.
- **Mikro Stok ve Çoklu Mağaza:** `available_qty <= 2` ve önceki stokta düşüş/sıfırlanma varsa mikro stok sinyali; `match_key` (barkod/model) üzerinden mağaza/kaynak karşılaştırması yapılır.

---

## 3. Örnek Analiz Senaryosu ve Ölçülebilir Metrikler

### Örnek Ürün Analizi (Özet Görünüm)
- **Durum:** Son 14 günde liste fiyatı %22 artırılmış, ardından "Net %30 İndirim" etiketiyle sunulmuş bir ürün.
- **Çıktı:** `DAS: 34/100 (Şişirilmiş İndirim)`, `Sinyal: WAIT`, en düşük net sepet teklifi kargo/kupon dahil karşılaştırılmış ve yorum kutuplaşma notu "Neden böyle?" panelinde listelenmiş.

### Başarı ve Etki Metrikleri
| Katman / Alan | Temel Metrik | Hedef / Değerlendirme Odağı |
|---|---|---|
| Fiyat Şeffaflığı | Şişirilmiş indirim tespit oranı (`inflated=1`) | Kampanya öncesi yapay zamların doğru ayrıştırılması |
| Karar Desteği | `BUY / WAIT / NEUTRAL` sinyal tutarlılığı | Sonraki 30 gündeki fiyat hareketiyle uyum |
| Sepet & Maliyet | Net sepet tasarrufu (`TL` / `%`) | Kargo/kupon ve çoklu mağaza kıyasından sağlanan fark |
| Kalite & Moderasyon | Anomali/glitch doğrulama oranı | Hatalı alarm oranının düşük tutulması |
| Sistem Sağlığı | Cache hit oranı ve ortalama yanıt süresi | Düşük kaynak tüketimi ve kararlı çalışma |

---

## 4. Entegrasyon Planı ve Uyum Notları

- **Discord (`ExtraCommands`):** `/indirim-dogrula`, `/al-zamanla`, `/glitch-radar`, `/glitch-onay`, `/net-sepet`, `/kupon-sim`, `/satisci-risk`, `/yorum-analiz`, `/birim-fiyat`, `/stok-pususu`, `/coklu-magaza`.
- **Web & API/MCP:** Dashboard rozet/filtre/glitch bandı, ürün detayı, kullanıcı profili/şeffaflık özeti, istatistik/endeks sayfaları; `/api/v1/transparency/{product_id}`, `/api/v1/offers/{product_id}`, `/api/v1/reviews/{product_id}` ve MCP araçları.
- **Sprint Sırası:** (A) Migration + saf `services/` + pytest, (B) `scraper.py` gözlem kaydı, (C) Discord komutları, (D) Web + API, (E) MCP + dokümantasyon, (F) UI/performans testleri.
- **Sorumluluk Reddi:** Skorlar ve sinyaller yalnızca bilgilendirme ve karar destek amaçlıdır; kesin yatırım veya satın alma tavsiyesi niteliği taşımaz.