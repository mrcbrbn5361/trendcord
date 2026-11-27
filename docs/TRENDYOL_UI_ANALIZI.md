# Trendyol Arayüz Analizi (Playwright MCP, 27.11.2026)

Kapsam: `https://www.trendyol.com` ana sayfa ve rastgele ürün detay sayfası. Satıcı paneli/private API erişimi yoktur; analiz black-box'tır.

## Gözlemlenenler

### Var olan iyi özellikler
- "Son 30 Günün En Düşük Fiyatı" rozeti ve fiyat geçmişi butonu.
- Diğer satıcılar listesi (satıcı puanı, kargo, teslimat süresi, fiyat).
- Satıcı puanı (örn. 8.6 / 9.2 / 8.8), yorum sayısı veDeğerlendirme Özeti.
- Kupon kodları (örn. ALTIN100), "350 TL ve Üzeri Kargo Bedava", "4 Al 3 Öde" kampanyaları.
- Ürün/video/soru-cevap alanları, fotoğraflı yorumlar.

### Eksik / yarım kalan tüketici tarafı
1. **Net sepet sıralaması yok:** Diğer satıcılar listeleniyor ama ürün+kargo+kupon net toplamına göre sıralanmıyor.
2. **Satıcı risk şeffaflığı yok:** Satıcı puanı var; iptal eğilimi, stok dalgalanması, kargo gecikmesi sinyali yok.
3. **Yorum gerçekliği yok:** Puan ve yorum sayısı var; kopya/şişirilmiş yorum veya kutuplaşma filtresi yok.
4. **Birim fiyat yok:** Gramaj/adet üzerinden TL/kg, TL/adet karşılaştırması görünmüyor.
5. **Zamanlama sinyali yok:** "Şimdi al / bekle" ve indirim penceresi tahmini yok.
6. **Hata fiyat doğrulaması yok:** Ani %50+ düşüşler için topluluk onayı mekanizması yok.
7. **Çoklu pazaryeri karşılaştırması yok:** Barkod/model eşleştirmeli net fiyat karşılaştırması yok.
8. **Kupon simülatörü yok:** Kargo barajına ulaşmak için kullanıcının kendi takip listesinden öneri sunulmuyor.
9. Küçük UX: onboarding overlay fiyat geçmişi butonunun tıklanmasını engelleyebiliyor.

## Trendcord'a entegre edilen karşılıklar

| Trendyol boşluğu | Trendcord çözümü | Katman |
|---|---|---|
| Net sepet sıralaması | `/net-sepet`, `net_cart()`, `/arbitraj` | scraper + services/pricing + bot + web |
| Satıcı riski | 15 satıcı teklifi + seller_score → `seller_signals`, `/satisci-risk` | scraper + services/sellers + bot |
| Yorum gerçekliği | rating/commentCount → `review_anomalies`, `/yorum-analiz` | scraper + services/reviews + bot |
| Birim fiyat | `parse_pack_size`, ürün detayında "Birim fiyat" kartı, `/birim-fiyat` | services/pricing + web + bot |
| Zamanlama | `timing_from_db`, `/al-zamanla`, DAS kartı | services/transparency + bot + web |
| Hata fiyat | `detect_glitch`, `glitch_view.py`, `/glitch`, dashboard bandı | main + bot + web |
| Çoklu mağaza | barkod → `cross_platform_matches`, `/coklu-magaza` | scraper + services/cross_platform + bot |
| Kupon simülasyonu | `simulate_cart`, `/kupon-sim`, `/arbitraj` | services/cart + bot + web |

Doğrulama: gerçek ürün sayfasından **15 satıcı teklifi**, satıcı puanları, rating (4.66) ve barkod okundu; ilgili skor katmanlarına yazıldı. Playwright MCP ile tüm Trendcord sayfalarında 0 konsol hatası.
