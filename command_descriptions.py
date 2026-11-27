"""Discord komutları için kullanıcı dostu, tam açıklamalar."""

COMMAND_DESCRIPTIONS = {
    "alarm": "Belirttiğiniz ürünün fiyatı hedef fiyatınıza ulaştığında Discord kanalına veya özel mesajınıza bildirim gönderir. Fiyat düşüşü (alt) veya yükselişi (üzeri) için alarm kurabilirsiniz.",
    "alarm-sil": "Aktif fiyat alarmlarınızdan birini ID numarası ile kaldırır. Alarm ID'sini /alarmlar komutu ile görebilirsiniz.",
    "alarmlar": "Kurduğunuz tüm aktif fiyat alarmlarını, hedef fiyatlarını ve yönlerini tek mesajda listeler.",
    "bakim_kontrol": "Bot sahibi için bakım modunun durumunu kontrol eder ve gerekirse servisleri yeniden başlatır.",
    "bakım": "Bot sahibi bakım modunu açar veya kapatır. Bakım modunda kullanıcı komutları geçici olarak devre dışı kalır.",
    "bildirim-ayarla": "Fiyat bildirimlerinin nereye gönderileceğini (kanal veya özel mesaj) ve hangi değişimlerde tetikleneceğini ayarlar.",
    "bildirim-kanal": "Bu sunucuda fiyat bildirimlerinin gönderileceği Discord kanalını seçer veya değiştirir.",
    "bildirim-test": "Bildirim ayarlarınızın doğru çalışıp çalışmadığını sınamak için örnek bir fiyat bildirimi gönderir.",
    "bildirimayar": "Kişisel bildirim tercihlerinizi (özel mesaj / kanal bildirimi) görüntüler ve düzenler.",
    "botbilgi": "Botun güncel durumunu, bağlı olduğu sunucu sayısını ve yanıt gecikmesini gösterir.",
    "coglist": "Bot sahibi için yüklü olan tüm özellik modüllerini (cog) listeler.",
    "destek": "Trendcord destek sunucusunun davet bağlantısını paylaşır; yardım ve öneriler için kullanılır.",
    "duyuru": "Bot sahibi sunucuya duyuru mesajı gönderir; tüm takipçilere ulaşan resmî bildirimdir.",
    "duyuru-gonder": "Bot sahibi seçilen kanala biçimlendirilmiş bir duyuru gönderir ve gerekirse pinler.",
    "ekle": "Ürün linkini takip listesine ekler. Bot linki tarar, güncel fiyatı kaydeder ve değişimleri izler listesine ekler. Bot linki tarar, güncel fiyatı kaydeder ve fiyat değişimlerini izlemeye başlar.",
    "enindirimli": "Takip edilen ürünler arasında indirim oranı en yüksek olanları sıralar; en avantajlı fırsatları gösterir.",
    "enpahali": "Takip edilen ürünleri fiyata göre yüksekten düşüğe sıralar; en pahalı ürünleri listeler.",
    "enyeni": "En son eklenen ürünleri eklenme zamanına göre sıralayarak gösterir.",
    "favori": "Bir ürünü favorilerinize ekler veya çıkarır. Favoriler web sitesindeki Favorilerim sayfasında da görünür.",
    "favoriler": "Favorilerinize eklediğiniz ürünleri fiyatlarıyla birlikte listeler.",
    "fiyat": "Belirttiğiniz ürünün güncel fiyatını, sepet fiyatını ve varsa indirim/kampanya bilgisini anında gösterir.",
    "fiyat-tazele": "Bot sahibi bayat fiyat verilerini hemen yeniler; tüm ürünler tek komutla tazelenir.",
    "fiyatgecmisi": "Ürünün kaydedilmiş fiyat geçmişini kronolojik olarak gösterir; fiyatın ne zaman değiştiğini takip edersiniz.",
    "icerik-guncelle": "Sunucudaki yönetilen bilgi ve duyuru kanallarının içeriğini yeniden oluşturur; bot tarafından eklenen mesajlar güncellenir.",
    "istatistik": "Bot sahibi için sunucu, ürün, kullanıcı ve sistem kaynak kullanımı metriklerini gösterir.",
    "kanalliste": "Bulunduğunuz sunucudaki metin kanallarını listeler; bildirim kanalı seçerken yardımcı olur.",
    "karşılaştır": "İki ürünü yan yana karşılaştırır veya sunucudaki en iyi indirimli ürünleri sıralar; fiyat ve tasarruf farkını gösterir.",
    "komutlar": "Bu komut da dâhil olmak üzere botun tüm komutlarını ve ne işe yaradıklarını listeler.",
    "loglar": "Bot sahibi için son sistem loglarını gösterir; hata ayıklama ve takip amaçlıdır.",
    "ozet": "Trendcord'un genel özetini ürün, kullanıcı ve sunucu sayılarıyla birlikte gösterir.",
    "ping": "Botun Discord sunucusuna olan yanıt gecikmesini milisaniye cinsinden gösterir.",
    "provision-official": "Bot sahibi için resmî Trendcord sunucusunun rollerini, kanallarını ve içeriklerini otomatik kurar veya sıfırlar.",
    "reload": "Bot sahibi tek bir özellik modülünü (cog) yeniden yükler; kod değişikliklerini anında uygular.",
    "reloadall": "Bot sahibi tüm özellik modüllerini yeniden yükler; kapsamlı kod güncellemelerinde kullanılır.",
    "rolliste": "Bulunduğunuz sunucudaki rolleri listeler; yetki ve rol ayarlarında yardımcı olur.",
    "setup": "Botun bu sunucuda otomatik kanal/rol kurulumunu başlatır; sunucuya özel ayarları hazırlar.",
    "setup-kaldir": "Bu sunucuda botun oluşturduğu otomatik kurulum yapısını kaldırır; kanallar ve roller temizlenir.",
    "sil": "Takip ettiğiniz bir ürünü listeden kaldırır. Silinen ürünün alarm ve fiyat geçmişi de temizlenir.",
    "sistem-guncelle": "Bot sahibi tüm modülleri yeniden yükler ve slash komutlarını bütün sunucularda anında senkronize eder; botu yeniden davet etmeye gerek kalmaz.",
    "sunucuayar": "Bu sunucuya ait otomatik kurulum ve bildirim ayarlarını gösterir.",
    "sunucuistatistik": "Bu sunucudaki ürün, kullanıcı ve alarm sayılarıyla detaylı bir istatistik raporu sunar.",
    "surum": "Botun çalışan sürüm bilgisini gösterir.",
    "takiptekiler": "Bu sunucuda veya size ait takip edilen tüm ürünleri fiyatlarıyla birlikte listeler.",
    "temizle": "Bot sahibi bayat veya hatalı ürün kayıtlarını temizler; veritabanını bakıma hazırlar.",
    "toplam": "Sistemdeki toplam ürün ve kullanıcı sayısını gösterir.",
    "urunara": "Takip ettiğiniz ürünlerde isim veya ürün ID'sine göre arama yapar; eşleşenleri fiyatlarıyla listeler.",
    "urunbilgi": "Ürün ID'si ile ürünün adı, güncel fiyatı, orijinal fiyatı ve indirim bilgisini gösterir.",
    "yardım": "Tüm komutların kısa açıklamalarını ve kullanım örneklerini gösterir; botu kullanmaya yeni başlayanlar içindir.",
    "yedek": "Bot sahibi veritabanının yedeğini alır; yedek dosyası sunucuda saklanır.",
}

# Karakter farkı olan takma adlar için de aynı açıklama
COMMAND_DESCRIPTIONS["karsilastir"] = COMMAND_DESCRIPTIONS["karşılaştır"]
COMMAND_DESCRIPTIONS["yardim"] = COMMAND_DESCRIPTIONS["yardım"]
COMMAND_DESCRIPTIONS["bakim"] = COMMAND_DESCRIPTIONS["bakım"]
COMMAND_DESCRIPTIONS["bakim_kontrol"] = COMMAND_DESCRIPTIONS["bakim_kontrol"]


def get(name: str, fallback: str = "") -> str:
    return COMMAND_DESCRIPTIONS.get(str(name), fallback or "Bu komut hakkında açıklama bulunmuyor.")
