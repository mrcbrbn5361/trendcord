# Akakçe Rakibi Olmak İçin Strateji (Trendcord)

## 1. Akakçe'nin sistemi
- 2000'den beri fiyat karşılaştırma platformu; 1000+ online mağaza ve binlerce marketplace satıcısını tarar.
- Geniş kategori ağacı, mağaza bazlı en ucuz fiyat, kargo dahil net fiyat, fiyat geçmişi (1H/1A/6A/1Y), alarm, favori, karşılaştırma listesi.
- Aktüel/broşürler, sepet indirimleri, adetli al az öde (birim fiyat), ikinci el fırsatlar.
- Satıcı puanı ve stok/gönderi süresi gösterir.
- **Herkese açık bir API'si yoktur**; veri HTML/JS parse ile alınır.

## 2. Trendcord'un avantajları
- Tek pazaryeri yerine şeffaflık katmanı: İndirim Doğruluk Skoru, Al/Bekle, Glitch radarı, satıcı riski, yorum anomalisi, birim fiyat.
- MCP/API ile yapay zeka ajanlarına bağlanabilir.
- Discord topluluk katmanı: otomatik sunucu kurulumu, bildirimler, oylama.

## 3. Entegrasyon stratejisi
- **Marketplace adapter framework:** `services/marketplace.py` ile her pazaryeri için `search`, `fetch_product`, `normalize` arayüzü.
- Mevcut adaptörler: Trendyol, Akakçe (best-effort).
- Yeni adaptörler: Hepsiburada, Amazon, N11, Pazarama, marka siteleri.
- Tüm teklifler `price_observations` tablosuna yazılır; `cross_platform_matches` barkod/model ile eşleştirilir.
- Trendcord skorları (DAS, net sepet, satıcı riski, birim fiyat) tüm kaynaklara uygulanır.

## 4. Yasal ve teknik sınırlar
- Akakçe'nin verisi kendi taramasıdır; doğrudan kopyalamak lisans/hukuk riski taşır.
- Resmi API/affiliate feed önceliklidir; scraping sadece kamuya açık sayfalar ve rate-limit ile yapılmalıdır.
- Kullanıcı verisi anonimleştirilir; satıcı skorları topluluk sinyallerinden üretilir.

## 5. Uygulama sırası
1. Adaptör framework + Trendyol (tamamlandı).
2. Akakçe adapter + test (tamamlandı).
3. Hepsiburada adapter + test.
4. Amazon/N11/Pazarama adaptörleri.
5. Kategori ağacı ve arama.
6. Çoklu pazaryeri karşılaştırma ve analitik sayfaları.
7. Mobil uygulama / tarayıcı eklentisi.