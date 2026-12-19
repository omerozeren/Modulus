# MODULUS v0.11 · Karne ve Dönem Planlama

## İlk açılış

Windows’ta ZIP’in tamamını yeni bir klasöre çıkarın. Örneklerle çalışmak için **MODULUS_Deneme.bat**, pilot kurulum için **MODULUS_Baslat.bat** dosyasını açın. Python 3.10 veya üzeri gerekir. Denemede veriler ayrı bir klasörde tutulur.

Mevcut v0.10 kurulumunda önce eski uygulamayı kapatın. Kullanıcı klasöründeki Modulus_Veri dizinini ve varsa harici teslim klasörünü eksiksiz yedekleyin. Veritabanı yedeği tek başına PDF’leri içermez. Özel veri ve teslim yollarını koruyun. Eski ve yeni sürümü aynı veri üzerinde birlikte çalıştırmayın. Geri dönüş gerekirse v0.11’i kapatın. Yeni kayıtları ayrıca yedekleyin ve v0.10’u geçiş öncesindeki veri ve teslim yedeğiyle açın.

Yönetici **Koordinatörler** sayfasından mevcut bir akademik personele **Karne Koordinatörü** görevini verir. Yönetici üst menüden, görevli personel **Görevlerim → Karne ve Dönem Planlama → Yönet** yoluyla girer. Tek çalışma alanı varsa uygulama onu açar. Bu görev akademik not değiştirme yetkisi vermez.

## 1. Öğrencileri hazırlayın

**Öğrenciler → Excel’den aktar** bölümünde aktarım türünü seçin. Excel’den başlıklarla birlikte kopyalayıp yapıştırın veya XLSX / CSV yükleyin. Önizlemede hatalı ve yinelenen satırları düzeltip yeniden yükleyin. Kayıt için **Aktarımı kaydet** düğmesini kullanın. Hatalı aktarımın hiçbir satırı kaydedilmez.

- **Öğrenci havuzu** ilk kayıtlar ve son bilinen stüdyo için kullanılır. Yeni öğrencide numara ve ad yeterlidir. Baştaki sıfırları korumak için Excel’de numaraları metin olarak tutun. Aynı numara mevcut hesaba bağlanır. Farklı bir ad görünürse ilgili öğrenciyi doğrulayıp havuzda düzenleyin.
- **Geçmiş stüdyolar** için öğrenci başına her dönemi ayrı satıra yazın. Aynı grubun hocalarını Yürütücü, Yürütücü 2 ve Yürütücü 3 sütunlarında belirtin. Personel numarası, kullanıcı adı veya kurumsal e-posta kullanın. Ad ile gelen kayıtlarda önerilen hesabı kontrol edin. Adaşları ayırmak için benzersiz kimlik kullanın. Eşleştiremediğiniz hocaları eksik olarak kaydedebilirsiniz.
- **Güncel OBS sonuçları** için dönem, stüdyo, harf, başarı durumu ve varsa sayısal puanı aktarın. Aynı dönem için OBS kaydı planlamada önceliklidir. MODULUS değerlendirmeleri korunur. Harf notu puana çevrilmez. Sonuç boşsa inceleme gerekir.

**Düzenle** ile öğrenci durumunu ve hesap etkinliğini ayrı yönetin. Dönemlik dağıtımdan çıkarmak için izinli, kayıt dondurmuş veya bu dönem stüdyo almıyor durumunu seçin. Kalıcı hesabı pasifleştirmek giriş erişimini kapatır. Yeniden etkinleştirme eski kayıtları korur.

## 2. Dönemi seçin ve sayıları kontrol edin

**Dönem planlama → Yeni dönem oluştur** alanına örneğin 2026–2027 Bahar yazın. Sekiz stüdyo için yeni gelenler, tekrar alanlar, öğrenci toplamı ve grup sayısı hesaplanır. Kaynak bilgiler sonradan değişirse **Havuzu yenile** ile önerileri güncelleyin.

Yeni kayıt STD I’e, geçen öğrenci sonraki stüdyoya, kalan öğrenci aynı stüdyoya önerilir. STD VIII’i geçen öğrenci stüdyo derslerini tamamlamış görünür. Mezuniyet ayrıca kaydedilir. **Plan dışı ve inceleme** listesinden bekleyen sonuçları kontrol edin. Stüdyo satırını seçerek belirli öğrencinin önerisini değiştirebilir veya dağıtımdan çıkarabilirsiniz.

## 3. Yürütücüleri belirleyin

Varsayılan minimum 10, hedef 11 ve maksimum 12 öğrencidir. Üst sınır korunur. Örneğin 38 öğrenci için 10, 10, 9, 9 önerilir. 80 öğrenci için önerilen yedi grubu sekize çıkarmak isterseniz planlanan grup sayısına 8 yazıp **Planı güncelle** düğmesine basın.

Her grupta **Yürütücü seç** ile bir veya daha fazla hocayı işaretleyin. Ortak grubun kapasitesi kişi sayısıyla artar. Gerekirse hedefi ve üst sınırı değiştirin. Aynı stüdyo içinde bir yürütücü tek gruba bağlanır. Diğer stüdyolardaki görevleri ekranda görünür. Önceki grubun kadrosunu getirmek için **Önceki dönemden grup ve yürütücü önerisi al** seçeneğini kullanın.

Stüdyo koordinatörü ders bilgilerini, ölçütleri ve MİAK eşlemesini önceki dönemden akademik taslağa kopyalayabilir. Aynı dönemin boş taslağı kesinleştirmede kullanılır. Taslak yoksa mevcut stüdyo şablonu kullanılır. Öğrencisi bulunan veya kapalı stüdyonun üzerine yeni dağılım yazılmaz.

## 4. Dağıtın ve inceleyin

**Öğrencileri dengeli dağıt** düğmesi bir taslak oluşturur. **Grup dağıtımı** sekmesinde öğrenci sayısı, önceki puanların ortalaması, harf dağılımı ve yürütücü tekrarlarını inceleyin. Uyarılar ilgili öğrenci listesine gider. Bilinmeyen puanlar ortalamaya katılmaz. Geçmişi eksik öğrencilerde yalnız kayıtlı hocalar kontrol edilebilir.

Öncelik doğru stüdyo, tek kayıt, üst kapasite ve sabitlerdedir. Sistem daha sonra yürütücü tekrarlarını, grup büyüklüklerini, tekrar alan öğrencileri ve harf dağılımını dengeler. Uygun öğrenci değişimleriyle ortalama farkını azaltır. Tüm hedeflerin aynı anda sağlanması her zaman mümkün olmayabilir.

**Düzenle / Geçmiş** ile bir öğrenciyi taşıyın, başka bir öğrenciyle yer değiştirin veya sabitleyin. **Yeniden dağıt** sabitleri korur. Kontenjan yetmiyorsa kapasiteyi veya grup sayısını düzenleyin. Atanamayan öğrenci varken kesinleştirme yapılamaz.

## 5. Kesinleştirin ve sınıf listelerini alın

Plan dışı öğrencileri ve uyarıları inceleyip **Kesinleştir** düğmesine basın. Stüdyolar, gruplar, yürütücüler ve öğrenci bağlantıları birlikte kaydedilir. Dört teslim alanı açılır. Teslim tarihlerini ve bağımsız jüri dağıtımını stüdyo koordinatörü ayrıca belirler. Geçici şifre yönteminde yeni şifreler bir kez görüntülenir.

**Kesinleşen listeler** bölümünde önce stüdyoyu seçin. **Yeni öğrenci ekle** ile havuzdaki bir öğrenciyi seçin veya yeni numara ve ad girin. Öğrenci satırından grubu değiştirebilir veya dönem kaydını pasifleştirebilirsiniz. Grup satırındaki **Düzenle** ile yürütücüyü ve kapasiteyi güncelleyin. Teslim dosyaları kayıtla birlikte korunur. Not, atama, konuk girişi veya bağlı kanıt varsa ekran etkilenen kayıtları gösterir ve çelişen işlem engellenir.

**Öğrencilere yalnızca Duyuru listeleri veya Sınıf Excel / PDF dosyalarını iletin.** Komisyon Excel’i, denge raporu ve tekrar listeleri akademik bilgi içerir. Görev değişiklikleri ve manuel düzenlemeler işlem geçmişinde izlenebilir.
