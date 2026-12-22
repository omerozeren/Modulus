# MODULUS v0.12 · Karne ve Dönem Planlama

## İlk açılış

ZIP’in tamamını yeni bir klasöre çıkarın. Python 3.10 veya üzeri gerekir. macOS’ta deneme için **MODULUS_Deneme.command**, pilot için **MODULUS_Baslat.command** dosyasını açın. Linux’ta proje klasöründe `bash MODULUS_Deneme.command` veya `bash MODULUS_Baslat.command` komutunu çalıştırın. Deneme verileri ayrı bir klasörde tutulur.

Mevcut v0.11 kurulumunda önce eski uygulamayı kapatın. Kullanıcı klasöründeki Modulus_Veri dizinini ve varsa harici teslim klasörünü eksiksiz yedekleyin. Veritabanı yedeği tek başına PDF’leri içermez. Özel veri ve teslim yollarını koruyun. Eski ve yeni sürümü aynı veri üzerinde birlikte çalıştırmayın. Geri dönüş gerekirse v0.12’yi kapatın. Yeni kayıtları ayrıca yedekleyin ve v0.11’i geçiş öncesindeki veri ve teslim yedeğiyle açın.

Yönetici **Ayarlar → Koordinatörler** sayfasından mevcut bir akademik personele **Karne Koordinatörü** görevini verir. Yönetici sol menüde **Karne** üzerinden, görevli personel **Görevlerim → Karne ve Dönem Planlama → Yönet** yoluyla girer. Tek çalışma alanı varsa uygulama onu açar. Bu görev akademik not değiştirme yetkisi vermez.

## 1. Öğrenciler

**Öğrenciler → Excel’den aktar** bölümünde aktarım türünü seçin. Excel’den başlıklarla birlikte kopyalayıp yapıştırın veya XLSX / CSV yükleyin. Önizlemede hatalı ve yinelenen satırları düzeltip yeniden yükleyin. Kayıt için **Aktarımı kaydet** düğmesini kullanın. Hatalı aktarımın hiçbir satırı kaydedilmez.

- **Öğrenci havuzu** ilk kayıtlar ve son bilinen stüdyo için kullanılır. Yeni öğrencide numara ve ad yeterlidir. Baştaki sıfırları korumak için Excel’de numaraları metin olarak tutun. Aynı numara mevcut hesaba bağlanır. Farklı bir ad görünürse ilgili öğrenciyi doğrulayıp havuzda düzenleyin.
- **Geçmiş stüdyolar** için öğrenci başına her dönemi ayrı satıra yazın. Aynı grubun hocalarını Yürütücü, Yürütücü 2 ve Yürütücü 3 sütunlarında belirtin. Personel numarası, kullanıcı adı veya kurumsal e-posta kullanın. Ad ile gelen kayıtlarda önerilen hesabı kontrol edin. Adaşları ayırmak için benzersiz kimlik kullanın. Eşleştiremediğiniz hocaları eksik olarak kaydedebilirsiniz.
- **Güncel OBS sonuçları** için dönem, stüdyo, harf, başarı durumu ve varsa sayısal puanı aktarın. Aynı dönem için OBS kaydı planlamada önceliklidir. MODULUS değerlendirmeleri korunur. Harf notu puana çevrilmez. Sonuç boşsa inceleme gerekir.

**Düzenle** ile öğrenci durumunu ve hesap etkinliğini ayrı yönetin. Dönemlik dağıtımdan çıkarmak için izinli, kayıt dondurmuş veya bu dönem stüdyo almıyor durumunu seçin. Kalıcı hesabı pasifleştirmek giriş erişimini kapatır. Yeniden etkinleştirme eski kayıtları korur.

## Dönem seçimi ve öğrenci kontrolü

**Öğrenciler** adımında dönem listesinden seçim yapın veya **Yeni dönem oluştur** alanına örneğin 2026–2027 Bahar yazın. Sekiz stüdyo için yeni gelenler, tekrar alanlar, öğrenci toplamı ve grup sayısı hesaplanır. Kaynak bilgiler sonradan değişirse **Havuzu yenile** ile önerileri güncelleyin.

Yeni kayıt STD I’e, geçen öğrenci sonraki stüdyoya, kalan öğrenci aynı stüdyoya önerilir. STD VIII’i geçen öğrenci stüdyo derslerini tamamlamış görünür. Mezuniyet ayrıca kaydedilir. **Stüdyoya yerleşmeyen ve kontrol gereken** listesinden bekleyen sonuçları kontrol edin. Stüdyo satırını seçerek belirli öğrencinin önerisini değiştirebilir veya dağıtımdan çıkarabilirsiniz.

Her adım öğrencisi olan stüdyoların özetiyle açılır. Öğrencisi olmayan stüdyolar **Öğrencisi olmayan stüdyoları da göster** düğmesiyle açılır. Bir satıra tıklayınca yalnız o stüdyonun ayrıntıları görünür. Üstteki **Sıradaki adım** kutusu seçili stüdyoda yapılacak tek işi ve ilgili düğmeyi gösterir; tamamlanan adımlar ✓ ile işaretlenir. Stüdyo seçilmemişse kutu bekleyen stüdyoları listeler. Önceki stüdyolarından birinin yürütücüsü kayıtlı olmayan öğrenciler **Önceki hocası bilinmiyor** olarak işaretlenir. Üstteki adımlarla veya alttaki düğmelerle ileri ve geri gidebilirsiniz. Karne’ye yeniden girdiğinizde son dönem, adım ve stüdyo açılır.

## 2. Yürütücüler

Stüdyo satırını seçin. Varsayılan minimum 10, hedef 11 ve maksimum 12 öğrencidir. Üst sınır korunur. Örneğin 38 öğrenci için 10, 10, 9, 9 önerilir. 80 öğrenci için önerilen yedi grubu sekize çıkarmak isterseniz planlanan grup sayısına 8 yazıp **Planı güncelle** düğmesine basın.

Her grupta **Yürütücü seç** ile bir veya daha fazla hocayı işaretleyin. Ortak grubun kapasitesi kişi sayısıyla artar. Gerekirse hedefi ve üst sınırı değiştirin. Aynı stüdyo içinde bir yürütücü tek gruba bağlanır. Diğer stüdyolardaki görevleri ekranda görünür. Önceki grubun kadrosunu getirmek için **Önceki dönemden grup ve yürütücü önerisi al** seçeneğini kullanın.

Yürütücüler henüz belli değilse grupları boş bırakıp dağıtıma geçebilirsiniz. Boş gruplar kapasiteye, harf notuna ve tekrar dengesine göre dolar. Eski hoca kontrolü yürütücüler seçildiğinde yapılır. Kesinleştirmede her grupta en az bir yürütücü olmalıdır.

Hesabı olmayan hocaları **Yürütücü hesabı ekle** ile açın. Excel'den ad soyad ile kurumsal e-posta veya personel numarasını yapıştırın. Önce **Önizle** ile kontrol edin, sonra **Hesapları aç** düğmesine basın. Hesabı olan kişiye yeni hesap açılmaz. Yeni parolalar bir kez görüntülenir.

Seçimleriniz kişisel taslakta otomatik saklanır. **Planı kaydet** ile seçili stüdyoya uygulayın. **Taslağı geri al** son kaydedilen planı geri getirir. Grup kaldırıldığında veya kapasite mevcut öğrenci sayısının altına indiğinde eski dağılım korunur. Yeni planın uygulanması için sonraki adımda yeniden dağıtımı onaylayın.

**Aynı dönemde birlikte çalışma.** Sistem yöneticisi ve Karne Koordinatörü farklı stüdyolarda aynı anda çalışabilir. Örneğin STD III için plan kaydedildiğinde STD IV ekranındaki seçimler geçerliliğini korur. Aynı stüdyoyu iki kişi düzenlerse ilk kayıt korunur. İkinci kişi değişiklik uyarısı alır. Taslak kaydedilemediyse seçimlerinizi not edin, sayfayı yenileyin ve güncel planı kontrol ederek tekrar kaydedin.

Öğrenci havuzunu yenilemek, bir öğrencinin stüdyo önerisini değiştirmek veya tüm stüdyolara toplu işlem uygulamak açık formları geçersiz kılar. Bu işlemlerden sonra diğer ekranlarda planı yeniden açın.

Stüdyo koordinatörü ders bilgilerini, ölçütleri ve MİAK eşlemesini önceki dönemden akademik taslağa kopyalayabilir. Aynı dönemin boş taslağı kesinleştirmede kullanılır. Taslak yoksa mevcut stüdyo şablonu kullanılır. Öğrencisi bulunan veya kapalı stüdyonun üzerine yeni dağılım yazılmaz.

## 3. Dağıtım

Seçtiğiniz stüdyoda **Dengeli dağıt** ile ilk dağılımı oluşturun. **Yeniden dağıt** yalnız seçili stüdyoyu etkiler. **Tüm bölümü yeniden dağıt** kesinleşmemiş stüdyoları birlikte işler. Uyarıda kapsamı kontrol edin. **Vazgeç** ile yerleşimi değiştirmeden dönebilirsiniz.

**Dağıtım** adımında öğrenci sayısı, önceki puanların ortalaması, harf dağılımı ve yürütücü tekrarlarını inceleyin. Uyarılar ilgili öğrenci listesine gider. Bilinmeyen puanlar ortalamaya katılmaz. Geçmişi eksik öğrencilerde yalnız kayıtlı hocalar kontrol edilebilir.

Öncelik doğru stüdyo, tek kayıt, üst kapasite ve sabitlerdedir. Sistem daha sonra yürütücü tekrarlarını, grup büyüklüklerini, tekrar alan öğrencileri ve harf dağılımını dengeler. Uygun öğrenci değişimleriyle ortalama farkını azaltır. Tüm hedeflerin aynı anda sağlanması her zaman mümkün olmayabilir.

**Düzenle / Geçmiş** ile bir öğrenciyi taşıyın, başka bir öğrenciyle yer değiştirin veya sabitleyin. **Yeniden dağıt** sabitleri korur. Kontenjan yetmiyorsa kapasiteyi veya grup sayısını düzenleyin. Atanamayan öğrenci varken kesinleştirme yapılamaz.

Yürütücüleri dağıtımdan sonra seçtiyseniz stüdyo ekranında **Önerilen yürütücü eşleşmesi** görünür. Sistem, öğrencilerin eski hocalarıyla en az karşılaşacağı yerleşimi önerir. **Önerilen eşleşmeyi uygula** yalnız yürütücülerin yerini değiştirir. Öğrenciler gruplarında kalır. Ortak gruplar yalnız aynı sayıda yürütücüsü olan gruplarla yer değiştirir. Öğrencileri de eski hocalarına göre yerleştirmek için **Yeniden dağıt** kullanılabilir.

## 4. Kesinleştirme

Tek stüdyo için ilgili satırı ve stüdyo adını taşıyan kesinleştirme düğmesini seçin. **Tüm dönemi kesinleştir** kalan stüdyoların hepsi hazır olduğunda kullanılabilir. Etkilenecek stüdyo, grup ve öğrenci sayılarını inceleyip onaylayın. Daha önce kesinleştirdiğiniz stüdyolar bu sayılara dahil edilmez.

Stüdyolar, gruplar, yürütücüler ve öğrenci bağlantıları birlikte kaydedilir. Dört teslim alanı açılır. Teslim tarihlerini ve bağımsız jüri dağıtımını stüdyo koordinatörü ayrıca belirler. Geçici şifre yönteminde yeni şifreler bir kez görüntülenir.

Kesinleşen bir stüdyonun satırını seçin. **Yeni öğrenci ekle** ile havuzdaki bir öğrenciyi seçin veya yeni numara ve ad girin. Öğrenci satırından grubu değiştirebilir veya dönem kaydını pasifleştirebilirsiniz. Grup satırındaki **Düzenle** ile yürütücüyü ve kapasiteyi güncelleyin. Teslim dosyaları kayıtla birlikte korunur. Not, atama, konuk girişi veya bağlı kanıt varsa ekran etkilenen kayıtları gösterir ve çelişen işlem engellenir.

Bütün listeler sağ üstteki **İndir** menüsündedir. **Öğrencilere yalnızca menünün öğrencilere duyurulabilir bölümündeki sınıf ve duyuru listelerini iletin.** Komisyon Excel’i, denge raporu ve tekrar listeleri akademik bilgi içerir. Görev değişiklikleri ve manuel düzenlemeler işlem geçmişinde izlenebilir.
