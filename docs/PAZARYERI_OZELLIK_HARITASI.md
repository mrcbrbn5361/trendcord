# Pazaryeri Özellik Haritası: Trendyol + Akakçe → Trendcord

Kaynak: Playwright MCP black-box inceleme, 27.11.2026. Satıcı paneli/private API yok.

## 1. Trendyol (gözlemlenen)
- Var: fiyat geçmişi rozeti ("Son 30 Günün En Düşük Fiyatı"), kupon kodları, kargo barajı, satıcı puanı, yorum/soru-cevap, diğer satıcılar, "Bugün Fiyatı Düşenler", "İyi Fiyatlı Ürünler", "Flaş Ürünler".
- Eksik/yarım:
  - Diğer satıcı listesi **net ürün+kargo+kupon** sıralaması yapmıyor; kargo bilgisi var ama toplam yok.
  - Satıcı puanı var, **iptal/stok/kargo riski** yok.
  - Yorum puanı var, **gerçek/sahte yorum filtresi** yok.
  - **Birim fiyat** (TL/kg) yok.
  - **Al/bekle** zamanlama sinyali yok.
  - **Hata fiyat** topluluk onayı yok.
  - **Çoklu pazaryeri** karşılaştırması yok.
  - Kupon simülatörü kullanıcının kendi takip listesini kullanmıyor.
  - Onboarding overlay fiyat geçmişi butonunu tıklamayı engelleyebiliyor.

## 2. Akakçe (gözlemlenen)
- Var ve güçlü:
  - 81 satıcı, **"kargo dahil en ucuz"** vurgusu.
  - **Fiyat analizi grafiği** + 1 Yıl / 6 Ay / 1 Ay / 1 Hafta aralık seçici.
  - "Bu ürün son 1 ay içinde daha düşük fiyat gördü" sinyali.
  - **Alarm Kur**, fiat değişim bildirimi ("8 saat önce %9,3 düşüş için bildirim gönderildi").
  - Satıcı bazında **stok adedi**, **gönderi süresi**, **kart avantajları**, kargo dahil/taksit filtreleri.
  - **Karşılaştırma listesine ekle**, favori listesi, alarmlarım.
  - Özel sayfalar: Fark Atan Fiyatlar, 6 Ayın En Ucuzları, Yıllık Fiyat Değişimleri, Broşürler/Kataloglar, Adetli Al Az Öde, İkinci El Fırsatlar, Akakçe Keşif, Sepette İndirimle En Ucuz.
- Eksik/yarım:
  - Satıcı/e-ticaret entegrasyonu reklam ağırlıklı; **şeffaf DAS** yok.
  - **Gerçek puan anomalisi** filtresi yok.
  - **Glitch doğrulama** yok.
  - Satıcı risk skoru yok (puan var, risk yok).
  - Web arayüzü yoğun; karar destek skorları tek bir panelde birleşik değil.

## 3. Trendcord hedef konumu
Trendcord = **Akakçe'nin çoklu mağaza/kargo dahil fiyat karşılaştırması** + **Trendyol'un ürün akışı** + **şeffaflık/sinyaller** (DAS, glitch, gerçek puan, birim fiyat, zamanlama, risk) + **MCP/API** + **Discord topluluk katmanı**.

İsim Trendcord kalır; tasarım dili, renkler (turuncu #F27A1A / koyu #131313) ve mevcut site mantığı korunur.

## 4. Faz planı

### Faz 1 (başlıyor)
- Ürün detayında **fiyat grafiği aralık seçici** (1H/1A/6A/1Y), mevcut renk değişkenleriyle.
- Ürün detayında **satıcı teklif tablosu** (net toplam, satıcı puanı, stok, kargo) — Trendyol + Akakçe tarzı.
- Alarm kur bağlantısı ve karşılaştırma listesi iskeleti.

### Faz 2
- Akakçe özel sayfalarının Trendcord karşılıkları: `/fark-atan`, `/en-ucuz-6ay`, `/yillik`, `/brosur` (kaynak veri olmadan graceful boş durum).
- Kart avantajları ve gönderi süresi alanları.

### Faz 3
- Çoklu pazaryeri scraper uyumluluk katmanı (Akakçe ürün sayfası parse edilmesi), test fixture'ları.
- Kategori bazlı karşılaştırma ve "karşılaştırma listesi" kalıcılığı.

### Faz 4
- Kapsamlı scraper/uyumluluk testleri, Playwright regresyon, performans/rate-limit denetimi.

Her faz sonunda pytest + Playwright MCP ile test edilmeden sonraki faza geçilmez.
