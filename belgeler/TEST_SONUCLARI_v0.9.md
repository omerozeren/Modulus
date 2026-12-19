# MODULUS v0.9 · Test sonuçları

19 Aralık 2026 tarihinde Windows 10, Python 3.15.3, SQLite 3.53.4 ve Chrome (headless) ile denendi. **253 otomatik testin tamamı geçti**: v0.8'den gelen 233 test ve 20 yeni v0.9 testi. Tam takım art arda iki kez çalıştırıldı, ikisi de hatasız geçti. Testler geçici veritabanlarında ve kurgusal verilerle çalıştı. Bu belgedeki her sonuç gerçekten çalıştırılmış bir teste dayanır; denenmeyenler [Denenmeyenler ve sınırlar](#denenmeyenler-ve-sınırlar) bölümündedir.

## Otomatik testler

Geliştirme klasöründe `python -X utf8 -B -m unittest discover -s tests` komutu çalıştırıldı. Test kodu masaüstü paketine dahil değildir.

```text
Ran 253 tests in 89.854s

OK
```

| Kapsam (tests/test_v09.py) | Test sayısı |
|---|---:|
| Önceki sürümlerden gelen testler (değiştirilmeden) | 233 |
| Değerlendirme analizi: aynı proje karşılaştırması, renk sınırları ve asgari proje sayısı, ortak yürütülen grup ve konuklu jüri, eksik bağımsız görüş ve hakem, yetki ve kör değerlendirme, Excel/PDF ve notları değiştirmeme, dönem eğilimi | 7 |
| Akademik gelişim haritası: 8 stüdyo ve tekrar, yalnızca aynı yeterliliğin birleşmesi, kesinleşmemiş dönem, yetkiler, ön yargı koruması | 5 |
| Sergi ve bülten: tek tık seçim ve geri alma, seçim yetkileri, çok sayfalı önizleme ve doğrulama, bozuk PDF, yayımlama ve kaldırma, bülten ZIP'i ve katalog | 6 |
| Ölçek: bir dönemde 8 stüdyo, 400 öğrenci | 1 |
| v0.8 verisinin kayıpsız aktarımı | 1 |
| **Toplam** | **253** |

Bir önceki sürüm testi bu turda gerçek bir yetki çakışmasını yakaladı: v0.7'den beri stüdyo koordinatörünün öğrenci geçmişinde başka stüdyoların kayıtları gösterilmiyordu, ama gelişim haritası bu kayıtları gösteriyordu. Düzeltildi: koordinatör başka stüdyoların yalnızca yeterlilik ortalamalarını görür, notları, dosyaları ve görüş ayrıntılarını görmez. Mevcut test değiştirilmeden geçti.

## İstenen senaryolar

| Senaryo | Nasıl denendi | Sonuç |
|---|---|---|
| Aynı projelerin doğru karşılaştırılması | Bir grupta herkese 4, bir grupta herkese 1 (üç görüş aynı); bir grupta fiziksel jüri 4, bağımsız jüri 2 | Fiziksel jüri ortalamaları 100 ve 25 olan gruplarda fark 0; gevşek grupta +50. Başarı düzeyi farkı, farkı etkilemedi. |
| Farklı başarı düzeyindeki grupların yanlış yorumlanmaması | 400 öğrencili veride bir grup +1 düzey gevşek, bir grup −1 düzey sert, diğerleri tutarlı | 40 grubun farkları tam olarak −25, 0, +25 çıktı. |
| Konuk jürili ve ortak yürütülen gruplar | Konuk notu ayrı panel kaydı; iki yürütücülü grup | Fiziksel jüri notu (75) korunurken yürütücü notu (100) ayrı kullanıldı; ortak grup tek "ortak değerlendirme" satırı, kişilere bölünmedi. |
| Eksik bağımsız değerlendirme | Bir projenin 2. bağımsız görüşü kilitsiz | Proje dışarıda kaldı, grup satırında "1 projede bağımsız görüş eksik" yazdı. |
| Hakeme gönderilen projeler | Hakem kararı girildi (25 puan) | Hakeme gönderilen sayıldı; hakem kararı farkı değiştirmedi. |
| Renk sınırları ve "Yetersiz veri" | Yönetici sınırları değiştirdi; 4 projeli gruplar | Sınırlar ve asgari sayı uygulandı, geçersiz sınır reddedildi; 5'ten az projede "Yetersiz veri". |
| Kör değerlendirme gizliliği | Koordinatöre kilitsiz bağımsız görev verildi | O stüdyo-dönem analizden çıkarıldı, ekranda belirtildi. |
| Analizin notları değiştirmemesi | Analiz, Excel ve PDF öncesi/sonrası tablolar karşılaştırıldı | Görüşler, kararlar, panel notları, kayıtlar ve teslimler birebir aynı. |
| 8 stüdyoda gelişim haritası | Bir öğrenci 9 dönemde I–VIII'i aldı (III iki kez) | 9 kayıt; matris I–VIII; tekrar edilen stüdyoda iki değer (2 → 3), renk son değere göre; değerlendirilmemiş hücreler gri ve boş, sıfır değil. |
| Yalnızca aynı yeterliliğin birleşmesi | Ölçütlere farklı düzeyler verildi | Her yeterlilik değeri yalnızca ona eşlenmiş ölçütlerin ortalaması. |
| Renk aralıkları | Sınır değerleri | 1,99 kırmızı; 2 ve 2,49 sarı; 2,5 ve 2,99 açık yeşil; 3 ve 4 koyu yeşil. |
| Gelişim haritası yetkileri | Yönetici, genel koordinatör, iki stüdyo koordinatörü, ilgisiz koordinatör, kendi/başka grubun yürütücüsü, hakem, öğrenci, anonim | Yetki tablosuna uygun; yürütücüye bağımsız jüri düzeyleri gösterilmedi; öğrenci ve anonim kullanıcı yönlendirildi. |
| Ön yargı koruması | Kilitsiz bağımsız görüşü olan koordinatör, kararı verilmemiş hakem, notu kesinleşmemiş yürütücü | Üçüne de harita kapalı (403 ve açıklama); öğrenci geçmişinde de notlar gizlendi. |
| Tek tıkla sergiye/bültene ekleme | Betikli (JSON) ve betiksiz (form) yol | "Sergiye gönderildi ✓"; ikinci tık geri aldı, bülten etkilenmedi; tek kayıt, işlem kaydı yazıldı. Başka grup 403, başka stüdyo koordinatörü 403, devamsız öğrenci 409, öğrenci ve anonim kullanıcı seçemedi. |
| Çok sayfalı PDF önizlemesi | Chrome'da pdf.js ile üretilmiş gerçek JPEG'ler | Yatay ve dikey sayfalar kendi oranıyla saklandı. Yanlış özet, JPEG olmayan dosya, sınırı aşan çözünürlük, 25. sayfa, geçersiz boyut ve başka grubun kaydı reddedildi. Eksik sayfayla "bitti" reddedildi. Kapak seçimi çalıştı. PDF değişince önizleme yeniden istendi. |
| Önizleme hatasının sistemi bozmaması | Bozuk PDF | Yalnızca o proje "Önizleme oluşturulamadı"; sonuç, yönetim ve stüdyo ekranları açıldı; görseli olmayan proje yayına girmedi. |
| Yayımlama ve yayından kaldırma | Kurulum, taslak, yayın, güncelleme, kaldırma | Kurulumda sergi boş. Seçmek yayımlamadı. Taslak önizleme yalnızca yöneticiye açık. Yürütücü ve koordinatör yayımlayamadı (403). Onay kutusu olmadan yayın reddedildi. Yayında görseller açıldı; seçimden çıkarılan proje ve kaldırılan sergi hemen 404 oldu; seçki korundu. QR (PNG/SVG), bağlantı ve arşiv çalıştı. |
| Kamuya açık sayfada veri sızıntısı | Sayfa içeriği tarandı | Öğrenci numarası, "Final", "jüri", "Hakem", "Dönem notu", `/teslim`, `.pdf` yok; satır içi betik ve stil yok; içerik güvenliği başlığı var. |
| Yetkisiz kullanıcının akademik veriye erişememesi | Yürütücü, hakem, öğrenci, anonim, başka stüdyo koordinatörü | Analiz, Excel, PDF, gelişim haritası, sergi yönetimi, bülten indirmeleri: 403 ya da girişe yönlendirme. |
| Bülten ZIP'i ve katalog | 3 proje (biri final PDF'siz) | ZIP yapısı spesifikasyondaki gibi; `UYARILAR.txt` eksik dosyayı bildirdi; künyelerde numara yok. Katalog A4 yatay, 11 sayfa (kapak, dönem, içindekiler, stüdyo kapağı, 5 proje sayfası, künyeler, yürütücüler), 4 görsel; uyarı başlığı 1. Bülten sırası ↑↓ çalıştı. |
| Orijinal PDF'in kopyalanmaması | Seçim, önizleme, katalog ve ZIP öncesi/sonrası | Depolamadaki PDF dosyaları aynı; geçici katalog dosyası kalmadı. |
| 400 öğrenci, 8 stüdyo, bir dönem | 8 stüdyo × 5 grup × 10 öğrenci, hepsi puanlı; 80 proje sergiye ve bültene | 400 proje karşılaştırıldı. Süreler: analiz sayfası 0,06 sn, Excel 0,04 sn, PDF 0,05 sn, sergi yönetimi 0,04 sn, 80 projeli kamu sergisi 0,01 sn, 80 projeli katalog 0,09 sn, bülten ZIP'i 0,23 sn, gelişim haritası 0,02 sn. Kamu sayfasında 80 görselin tümü tembel yüklemeli. |
| v0.8 kayıtlarının kayıpsız korunması | Teslim edilen **MODULUS_v0.8.zip** açıldı, v0.8 koduyla 8 stüdyolu örnek veri ve 12 final PDF'i oluşturuldu, sonra v0.9 ile iki kez açıldı | Bütün v0.8 tablolarındaki her satır alan alan aynı; PDF'lerin içeriği değişmedi; 5 yeni tablo boş; yönetici, analiz, sergi, öğrenci geçmişi ve gelişim sayfaları açıldı; kamu sergisi boş. |

## Tarayıcıda uçtan uca deneme

Otomatik testler sunucuyu sınar; önizleme görselleri ise hocanın tarayıcısında üretilir. Bu yüzden ayrıca gerçek bir Waitress sunucusu ve headless Chrome ile uçtan uca deneme yapıldı (`tests/tarayici_v09.py`, DevTools protokolüyle). 8 stüdyolu örnek veride bir gruba üç final PDF'i konuldu: 3 sayfalı (A1 yatay, A3 yatay, A3 dikey), 2 sayfalı (A3 dikey) ve bozuk bir dosya.

| Adım | Sonuç |
|---|---|
| Yürütücü sonuç ekranını açtı | Üç projenin önizlemesi sayfa açıkken kendiliğinden işlendi (0,7–1,2 sn). İki PDF "hazır" (3 ve 2 sayfa, 2400 ve 800 px JPEG'ler, oran korunmuş); bozuk PDF "Önizleme oluşturulamadı: Invalid PDF structure." ve **Yeniden dene**. Sayfa kendiliğinden yenilendi. |
| Kapak sayfası değiştirildi, düğmeye iki kez tıklandı | Kapak 2. sayfa oldu; "Sergiye gönder" → "Sergiye gönderildi ✓" döngüsü çalıştı. |
| Yönetici yayımladı | Yalnızca hazır iki proje yayına girdi; kapak seçimi yayına yansıdı. |
| Kamu sergisi (`/sergi`, giriş yok) | Galeri, stüdyo süzgeci, görüntüleyici (seçilen kapaktan açıldı, sayfa ileri, künye paneli, yakınlaştırma), 390 px telefon genişliği; öğrenci numarası ve dosya bağlantısı yok; tarayıcı konsolunda hata yok. |
| Katalog ve bülten paketi | Katalog pdf.js ile sayfa sayfa çizilerek incelendi: sayfa sırası, Türkçe karakterler, oranı korunmuş paftalar, bozuk dosya için "Pafta görseli yok" doğru. |
| Kişisel bilgi uyarısı | 2. sayfasında "Öğrenci No: 240001" ve öğrencinin adı yazan PDF için "PDF metninde kişisel bilgi olabilir: 2. sayfada öğrenci numarası ve adı soyadı" uyarısı üretildi. |

Analiz, gelişim haritası, yönetim ve sonuç ekranları 1300 px genişlikte ekran görüntüsü alınarak incelendi.

## Denenmeyenler ve sınırlar

- **Tarayıcılar ve cihazlar:** Yalnızca Windows'ta Chrome (headless) denendi. Safari, Firefox, Edge, iPad ve gerçek telefonlar denenmedi. Önizleme üretimi pdf.js 4.10 ile güncel tarayıcı gerektirir. Eski tarayıcıda görseller üretilemezse proje "Önizleme hazırlanıyor" durumunda kalır; başka bir hoca ya da yönetici güncel bir tarayıcıyla sayfayı açınca tamamlanır.
- **Gerçek öğrenci paftaları:** Önizlemeler yapay PDF'lerle denendi. Çok büyük ve karmaşık vektörel paftalarda (ör. 100 MB'lık A0) tarayıcıdaki çizim süresi ve bellek kullanımı ölçülmedi. Sunucu, görsel boyutunu ve sayfa sayısını sınırlar.
- **Kişisel bilgi denetimi yalnızca PDF metnini tarar.** Taranmış (görüntü) PDF'lerde ya da paftanın görsel içindeki yazılarda numara ve ad bulunamaz. Yayından önce gözle kontrol gerekir; onay kutusu bu yüzden zorunludur.
- **Tam ekran düğmesi** headless Chrome'da denenmedi (görünür tarayıcı gerektirir); yakınlaştırma, sayfa ve proje geçişi denendi.
- **QR kod** dosyalarının geçerliliği (PNG imzası, SVG) denendi; telefon kamerasıyla okutulmadı.
- **Excel dosyaları** uygulamanın kendi okuyucusuyla ve ZIP/XML yapısıyla denetlendi; Microsoft Excel'de açılmadı. Katalog Adobe Acrobat ya da macOS Önizleme'de açılmadı; basılı çıktı kalitesi denenmedi.
- **Sunucu kurulumu:** Linux, Docker, nginx ve HTTPS ile kamuya açık sergi bu turda kurulmadı. Gerçek ağda çok sayıda hocanın aynı anda önizleme üretmesi denenmedi; her önizleme ayrı kayıttır ve sunucuda yalnızca dosya yazma işidir.
- **400 öğrenci senaryosu** kurgusal veriyle ve uygulama içinde (test istemcisi) ölçüldü; ağ gecikmesi ve gerçek sunucu yükü süreye katılmadı.
- **Tarayıcı testi** (`tests/tarayici_v09.py`) Chrome gerektirdiği için otomatik test takımına dahil değildir; elle dört kez çalıştırıldı. İlk çalıştırmada yayımlama adımı yapılamadı: betik, yönetim ekranının varsayılan olarak en son dönemi gösterdiğini hesaba katmamıştı. Bu, kullanıcıların da gözden kaçırabileceği bir durum olduğu için ekrana "diğer dönemlerde N seçilmiş proje var" uyarısı eklendi. Sonraki üç çalıştırmada bütün adımlar beklenen sonucu verdi.

## Önceki sürüm: MODULUS v0.8 test sonuçları

19 Aralık 2026 tarihinde Windows 10, Python 3.15.3 ve SQLite 3.53.4 ile **233 testin tamamı geçti**: v0.8 başındaki 209 test (MiAK arşiv yapısı için güncellenen 3 test dahil) ve 24 yeni v0.8 testi. Son düzeltmeden sonra tam takım art arda üç kez çalıştırıldı, üçü de hatasız geçti. Testler geçici veritabanlarında ve kurgusal verilerle çalıştı.

### Otomatik testler

Geliştirme klasöründe `python -X utf8 -B -m unittest discover -s tests` komutu çalıştırıldı. Test kodu ve örnek kayıt üreticileri masaüstü paketine dahil edilmedi.

```text
Ran 233 tests in 74.450s

OK
```

| Kapsam | Test sayısı |
|---|---:|
| Önceki sürümlerden gelen testler (aşağıdaki tablo) | 209 |
| v0.8 · Öğrenci hesabı: Excel'den otomatik hesap, ad soyadla ve geçici şifreyle ilk giriş, zorunlu şifre değişimi, kapatma, öğrencinin hoca ekranlarına erişememesi | 5 |
| v0.8 · Dönem geçişi: sonraki dönem farklı yürütücü, stüdyo tekrarı, aktif kaydı olmayan öğrenci | 2 |
| v0.8 · Teslim: dört PDF, değiştirme, hatalı/yarım/boş dosya, son tarih, ek süre, açılış tarihi, kapalı dönem, boyut sınırı | 4 |
| v0.8 · Yetki: öğrenciler arası erişim, yürütücü/bağımsız/hakem/koordinatör, jüri ekranı dosya düğmeleri, teslim takibi ve ZIP | 3 |
| v0.8 · MiAK: otomatik örneklerin PDF'e bağlanması, not değişikliği, süreç dosyası eşleşmesi, ZIP yapısı, eksik dosya | 5 |
| v0.8 · Depolama: özet, dosya yedeği, artımlı kopya, ayarlanabilir klasör | 2 |
| v0.8 · v0.7 veritabanından geçiş | 1 |
| v0.8 · Eş zamanlı ve büyük yüklemeler (gerçek Waitress sunucusu dahil) | 2 |
| **Toplam** | **233** |

### v0.8 kontrolleri

İstenen her senaryo otomatik testle doğrulandı:

| Senaryo | Sonuç |
|---|---|
| Excel'den eklenen öğrenciye otomatik hesap | Hesap açıldı; `0012345` baştaki sıfırla saklandı; aynı numara ikinci hesap açmadı; farklı yazılan adda kayıtlı ad korundu ve uyarı çıktı. |
| İlk giriş ve şifre değiştirme | "Şule İnce", "sule ince", "ŞULE İNCE" kabul edildi, yalnızca ad reddedildi. Şifre değişmeden teslim ekranı açılmadı; ad/numara şifre olarak reddedildi; sonra ad ile giriş kapandı. Güvenli kipte geçici şifre çalıştı, ad çalışmadı. |
| Sonraki dönem farklı yürütücü | Aynı hesap ve şifre; yeni kayıt, dört boş alan, yeni yürütücü adı; eski dönem "Geçmiş stüdyolarım"da. |
| Stüdyo tekrarı | Yeni kayıt açıldı; eski dönemin dosyası değişmedi. Aynı dönemde ikinci stüdyo engellendi. |
| Dört PDF yükleme ve değiştirme | Dört dosya yüklendi; değiştirmede sürüm 2 oldu, eski dosya ancak yenisi kaydedilince silindi. PDF olmayan, yarım (sonu kesik) ve boş dosya reddedildi, önceki dosya korundu, geçici dosya kalmadı. İndirme adı `2027_Guz_STD3_B_240001_Final.pdf`. |
| Son teslim tarihinden sonra yükleme | Reddedildi (409). Tarih girilmemiş ve açılış tarihi gelmemiş alan kapalı. Gerekçeli bireysel ek süre yalnızca o öğrenciye açıldı ve "ek sürede" işaretlendi; stüdyo geneli uzatma herkese açtı. Teslim etmeme devamsızlık ya da not üretmedi. |
| Kapalı dönem | Dosyalar korundu ve açılabildi; yükleme, tarih ve ek süre değişikliği reddedildi; teslimi olan öğrenci listeden çıkarılamadı. |
| Öğrencinin başkasının dosyasına erişimi | Dört tür için de 404; başkasının alanına yükleme 404; fiziksel yol tahmini 404. |
| Hoca ve jüri PDF erişimi | Yürütücü kendi grubu; başka grubun yürütücüsü 403; bağımsız değerlendirici ve hakem yalnızca atandıkları projede Final/Süreç, kimliksiz dosya adıyla; vize dosyası 403. Puanlama ekranında dosya düğmeleri, pasif düğme ve "Yan yana göster" görüldü. |
| MiAK otomatik seçim | İyi/orta/sınırda geçer öğrencilerin PDF'leri bağlandı, eksik uyarısı yok, ikinci kopya oluşmadı. |
| Not değişince güncelleme | Vize notu değişince "İyi" örneği ve dosyası değişti; sınava katılmayan seçilmedi. |
| Süreç dosyası eşleşmesi | Her düzeyde finaldeki öğrenciyle aynı; elle final seçimi süreç dosyasını da değiştirdi; eksik süreç dosyası uyarıldı. |
| MiAK ZIP | 4 sınav × 3 düzey klasörü tam; dosyalar doğru düzeyde ve içerik birebir; aynı öğrenci tekrar kopyalanmadı (`AYNI_OGRENCI.txt`); eski elle yüklenmiş dosya ve bütün MiAK belgeleri arşivde; diskten silinen dosya için `EKSIK.txt` ve BENIOKU uyarısı. |
| Eski v0.7 verisinin aktarımı | Aşağıda. |
| Eş zamanlı ve büyük yüklemeler | Aşağıda. |

**v0.7 verisinin aktarımı:** v0.7 kaynak kodu (git 70f9dcf) ile deneme verisi oluşturuldu, ardından v0.8 ile açıldı. 24 eski tablonun 1.803 satırı alan alan aynı kaldı, yüklenmiş 17 dosyanın SHA-256 özetleri değişmedi; 4 yeni tablo ve öğrenci hesap sütunları eklendi, 170 öğrenci "ilk giriş bekleniyor" durumunda. Aktarılan veride 8 stüdyonun yönetici, yürütücü ve öğrenci sayfaları hatasız açıldı; eski elle yüklenmiş MiAK dosyaları yeni ZIP yapısında yer aldı. İkinci açılış veriyi değiştirmedi.

**Eş zamanlı ve büyük yüklemeler:** Gerçek Waitress sunucusuna HTTP üzerinden 80 MB'lık PDF 0,6 saniyede yüklendi; Python bellek kullanımının tepe değeri 3,0 MB'tı (dosya belleğe alınmadı). 50 MB sınırında aynı dosya 413 ile reddedildi, kayıt oluşmadı. Sekiz öğrenci aynı anda 4 MB'lık dosya yükledi (0,2 sn, hepsi başarılı). Uygulama içinde 16 öğrencinin eş zamanlı final yüklemesi ve aynı öğrencinin dört ayrı oturumdan aynı alanı eş zamanlı değiştirmesi denendi: tek kayıt, sürüm 4, diskte yetim dosya yok.

**Ekran kontrolü:** Öğrenci ekranı 375 piksel telefon genişliğinde, teslim takibi, puanlama ekranındaki dosya düğmeleri ve yönetici depolama ekranı 1360 piksel genişlikte Chrome ile görüntülenerek incelendi.

### v0.7 kontrolleri

- Aynı öğrenci için aynı dönem içinde ikinci kayıt engellendi. Farklı dönemde kayıt, eski çakışmaların korunması ve yönetime gösterilmesi doğrulandı.

- İki vize ve finalin birbirine karışmadığı, ortak yürütülen şubelerin ayrı örnek seçtiği ve önceki dosyaların final olarak korunduğu sınandı.
- Not değişikliği, sınava katılmama, hiç geçen olmaması, öğretim elemanının seçim yapması ve otomatik seçime dönüş denendi.
- Dosya erişimi, kapalı dönem, diskten eksilen dosya, aynı adlı iki belge ve ZIP dizini kontrol edildi.
- Eşleme onayı, kişisel karne, tekil öğrenci ve proje sayısı, ziyaret ekranı ve hatalı Excel dosyasının kısmen kaydedilmemesi sınandı.
- Deneme verisiyle oluşturulmuş EK 3 PDF’sinde Türkçe metin ve yükleme ekranında 1280 ve 410 piksel genişlikte yerleşim incelendi.

### Akademik onay kontrolleri

- Onaya gönderme, düzeltme isteme, geri çekme, yeniden gönderme ve gerekçeli onay denendi. Kararlar ve ilgili eşlemeler geçmişte ve arşivde doğrulandı.
- Komisyon girişinde öğrenci bilgilerine, puanlara ve stüdyo dosyalarına erişilemedi. Başvuru sahibi başka bir rolde de kendi başvurusuna karar veremedi.
- İki yetkilinin aynı anda ilettiği farklı kararlardan yalnızca biri kaydedildi. Dönemi kapatıp açmak veya uygulamayı yeniden başlatmak onay kilidini kaldırmadı.
- Eski şema ile oluşturulan kapalı bir dönem, verileri korunarak taslağa geçti. Onaylı raporlar, dönem filtresi, iyileştirme kayıtları ve hakem kararını bekleyen projelerin oran dışında kalması sınandı.
- v0.6 kontrolünde Windows'ta Chrome ile iki pencere boyutunda (1360 × 960 ve 430 × 900) ölçüt seçimi, eksik başvurunun engellenmesi, gönderme ve komisyon kararı otomatik olarak denendi.

### Pilot kontrolleri

- Yeni kurulumda tek etkin hesap `admin`. Kullanıcı dışındaki tüm tablolar boş. SQLite bütünlük ve yabancı anahtar kontrolleri geçti.
- Başlangıç parolasıyla açılışta `--lan` seçilse bile uygulama `127.0.0.1` adresini dinledi. Hatalı ve parolasız giriş denemeleri reddedildi.
- İlk girişte parola değiştirilmeden stüdyo yönetimine ve yedeğe erişilemedi. Parola değişiminden sonra yönetici sayfaları ve boş raporlar açıldı.
- Geçici klasörde bir stüdyo, bir yürütücü ve bir öğrenci eklendi. Yeniden başlatmada kayıtlar ve yeni parola korundu. Başlangıç parolası artık kabul edilmedi.
- Mevcut sunucu kurulum kodu korundu. Farklı kurulumlar için tarayıcı taslak anahtarları ayrıldı.
- v0.6 kontrolünde yerel Waitress sunucusunda HTTP üzerinden sağlık kontrolü, giriş, ilk parola değişimi, boş yönetim ekranları ve oturum kapatma doğrulandı.
- Yeterlilik CSV'sinin 56 ölçütü ve 280 düzey açıklaması uygulamanın sekiz şablonuyla karşılaştırıldı.

### Sınırlar

Bu çalıştırma Windows üzerinde yapıldı. macOS, Linux, Docker, nginx, farklı Python sürümleri, gerçek ağda birden fazla cihazla eş zamanlı kullanım, gerçek telefonlarda yükleme ve tarayıcıda elle puanlama bu turda denenmedi. Yükleme yüzdesi çubuğu ve yan yana PDF görünümü tarayıcı betiğidir; otomatik testler sunucu tarafını sınar. Bir tam çalıştırmada eş zamanlı yükleme testinin 20 yüklemesinden biri başarısız oldu: test, aynı test oturumunu beş iş parçacığında paylaşıyordu. Test, gerçek kullanımdaki gibi ayrı oturumlarla yeniden yazıldı; sonraki tam çalıştırmalar ve 8 süreçli paralel tekrar hatasız geçti.

### Önceki sürüm testleri (v0.7)

| Kapsam | Test sayısı |
|---|---:|
| Pilot kurulumu, giriş, yeniden başlatma ve tarayıcı taslaklarının ayrılması | 5 |
| Hesap açma, benzer adları ayırt etme ve birleştirme | 19 |
| Not kuralları ve ilk kurulumdan başlayan kullanım akışı | 13 |
| MiAK, konuk jüri, koordinatörlük ve giriş türleri | 34 |
| Akademik onay, komisyon yetkileri, eş zamanlı kararlar, dönem kilidi ve iyileştirme raporu | 9 |
| Stüdyo işlemleri, yetkiler, CSV ve test verileri | 42 |
| Vize, devam, konuk jüri, final, taslak ve puan gizliliği | 17 |
| Excel ve CSV aktarımı, hücre doğrulama ve kayıt | 20 |
| Hesaplama, dağıtım, hakem akışı ve önceki şemadan geçiş | 32 |
| Sınav bazlı MiAK kanıtları, EK 3, karne, müfredat ve yükseltme | 11 |
| Aynı dönemde tek proje, grup aktarımı, geçmiş dönem ve veritabanı denetimi | 6 |
| **Toplam (v0.7 sonunda)** | **208** |

v0.8 başında takımda 209 test vardı. Bunlardan üçü (şube başına MiAK bölüm sayısı, vize dosyasının ZIP yolu ve final dosyasının ZIP yolu) yeni süreç dosyası bölümü ve klasör yapısı için güncellendi; geri kalanlar değiştirilmeden geçti.
