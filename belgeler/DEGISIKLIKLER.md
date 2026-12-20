# MODULUS v0.12 · Kullanım kolaylığı

- Planı kaydetme, yeniden dağıtım ve kesinleştirme birbirinden ayrıldı. Stüdyo ve bölüm işlemleri ayrı düğmelerle yürütülür. Kesinleşen stüdyolar toplu değişikliklerden korunur.
- Yönetici işlemleri daraltılabilir sol menüde altı başlıkta toplandı.
- Karne dört adıma ayrıldı. Son adım, dönem, stüdyo ve kaydedilmemiş yürütücü seçimleri kullanıcıya göre saklanır.
- Yürütücünün ilk ekranı Grubum oldu. Dört teslimin sayıları ve yarım kalan değerlendirmeye dönüş bağlantısı eklendi.
- Karne sadeleşti: öğrencisi olmayan stüdyolar gizlenir, seçili stüdyo için tek bir **Sıradaki adım** gösterilir, tamamlanan adımlar ✓ alır. Bütün listeler tek **İndir** menüsünde, öğrenciye ve komisyona gidenler ayrı başlıklarda. Uyarı adları sadeleşti (ör. "Önceki hocası bilinmiyor").
- MİAK sekmesi dört maddelik kontrol listesine dönüştü. Özet ile Dosyalar sayfasının eksik sayımı birleşti; grup kaynakları özete eklendi. Yürütücü kategorisi "Süreç dosyaları" → "Ara jüri ve süreç notları". MiAK raporunda stüdyolarda ölçülmeyen yeterlilikler ayrı bölümde kapalı durur; "2+ oranı" → "Yeterli öğrenci".
- Ayrı MiAK komisyonu kaldırıldı. MiAK eşlemelerini sistem yöneticisi veya genel koordinatör onaylar; gönderen kendi başvurusuna karar veremez. Eski komisyon üyeleri bu girişi artık görmez, geçmiş kararlar korunur.

[Kılavuz](KARNE_KILAVUZU.pdf) · [Testler](TEST_SONUCLARI.pdf)

---

# MODULUS v0.11 · Karne ve Dönem Planlama

- Yönetici tek bir akademik personele Karne Koordinatörü görevi verebilir.
- Öğrenci havuzu, yürütücü geçmişi ve OBS sonuçları ayrı Excel şablonlarıyla aktarılır.
- Dönem önerileri, kapasiteler, sabit öğrenciler, dengeli dağıtım, düzeltmeler ve ayrı duyuru listeleri aynı modülde yönetilir.
- Yürütücü ve stüdyo koordinatörü öğrenci listelerini görüntüleyebilir. Liste yönetimi Karne Koordinatörüne ve yöneticiye aittir.
- Akademik taslakların içeriği korunur. Bağımsız jüri atamaları stüdyo koordinatörünün kontrolündedir.

[Kılavuz](KARNE_KILAVUZU.md) · [Testler](TEST_SONUCLARI.md)

---

# MODULUS v0.10 · Görevler ve dönem yönetimi

- Personel tek girişle kendi görevlerine ulaşır. Mevcut hesabı e-posta veya personel numarasıyla eşleştirmek parolayı korur. Çelişen kimlikler birleştirilmez.
- Yürütücünün dört sekmesi öğrenci listesi ve teslimleri, vizeleri, konuk ve ekip puanlamasını, sonuçları ayırır. Koordinatörün beş sekmesinde kalan işlerden ilgili kayda geçilebilir.
- Vize notu ile katılım birlikte doğrulanır. Eski çelişkiler yetkili incelemesine bırakılır. Katılmama, mazeret ve telafi durumları kapanışta ayrı değerlendirilir.
- Bağımsız jüri ve hakem aynı dönemlik projeyi sabit, rastgele bir kodla görür. Yüklenen PDF’in içeriği aynen korunur.
- Dönem kopyalama ders ve grup yapısını seçerek aktarır. Öğrenci kayıtları, değerlendirmeler ve yayın seçimleri kaynak dönemde kalır.
- Windows’ta eşzamanlı PDF yüklemelerinde görülen klasör oluşturma sorunu düzeltildi.

[Güncelleme](GUNCELLEME_v0.10.md) · [Çalıştırılan testler](TEST_SONUCLARI.md)

---

# MODULUS v0.9 · Değerlendirme analizi, öğrenci gelişim haritası, dijital sergi ve bülten

Puanlama algoritmaları, not hesapları, kör değerlendirme, öğrenci hesapları, teslim sistemi ve MiAK değişmedi. Yeni modüller yalnızca var olan verileri okur; öğretim elemanından ek veri girişi ya da dosya yüklemesi istemez. v0.8 verisi ilk açılışta kayıpsız güncellenir (yalnızca 5 yeni tablo eklenir).

## Değerlendirme analizi

- Yönetici ve genel koordinatör için **Değerlendirme analizi** menüsü; stüdyo koordinatörü yalnızca kendi stüdyosunu görür. Yürütücü, hakem ve öğrenci erişemez.
- Süzgeçler: akademik yıl, dönem, stüdyo, grup, yürütücü. Varsayılan etkin dönemdir; **Bütün dönemler** ile hepsi görülür.
- **Grup bazlı karşılaştırma:** her öğrenci için `fark = fiziksel jüri notu − iki bağımsız jüri notunun ortalaması`; grup satırında proje sayısı, ortalamalar, ortalama fark ve mutlak fark. Yalnızca üç ana görüşü kilitli **aynı projeler** karşılaştırılır; grup ortalamaları karşılaştırılmadığı için başarı düzeyi farklı gruplar yanlış yorumlanmaz. Hakem öncesi ağırlıklı not ve hakem kararı karşılaştırmaya girmez. Bağımsız görüşü eksik projeler dışarıda kalır ve sayısı gösterilir.
- Renkler (mutlak ortalama fark): 0–5 yeşil, 5–10 sarı, 10–15 turuncu, 15 üzeri kırmızı. Sınırlar ve asgari proje sayısı (varsayılan 5; altı "Yetersiz veri") yönetici tarafından değiştirilebilir. Renklerin performans sınıflandırması olmadığı ekranda yazar; sıralama yapılmaz.
- **Bireysel yürütücü analizi:** yürütücünün kendi notu (konuklu jüride konuk notları ayrı tutulur) ile bağımsız jüri ortalaması. Ortak yürütülen gruplar tek kişiye bölünmez, "ortak değerlendirme" satırında gösterilir.
- **Uyum göstergeleri** (kart ve grafik): ortalama işaretli fark, ortalama mutlak fark, 15 puandan fazla fark (sayı ve %), iki bağımsız jüri arasındaki mutlak fark, hakeme yönlendirilen (sayı ve %).
- **Ölçüt karşılaştırması** (0–4), her stüdyonun kendi ölçütleriyle; **dönemler arası eğilim** tablosu ve grafikleri (yürütücü süzgeciyle kişi/ekip eğilimi).
- **Excel** (5 sayfa) ve **PDF** raporu. Kullanıcının henüz kilitlemediği bağımsız görüşü bulunan stüdyo-dönem analize alınmaz (kör değerlendirme gizliliği). Analiz hiçbir notu değiştirmez.

## Öğrenci akademik gelişim haritası

- Öğrenci geçmişi ekranına **Akademik gelişim** bölümü ve ayrı sayfası eklendi (yeni öğrenci bilgi sistemi yok).
- Matris: MiAK yeterlilikleri × STD I–VIII. Her hücre, o stüdyoda bu yeterliliğe eşlenmiş ölçütlerin notu kesinleşmiş projedeki ortalamasıdır; yalnızca aynı yeterliliğe eşlenmiş ölçütler birleştirilir. Stüdyoların zorluk düzeyinin farklı olduğu notu ekrandadır.
- Renkler: 0–1,99 kırmızı, 2–2,49 sarı, 2,50–2,99 açık yeşil, 3–4 koyu yeşil, değerlendirilmemiş gri (sıfır sayılmaz). Hücreye tıklayınca stüdyo, dönem, ölçütler ve hesaplamanın dayandığı görüşler açılır.
- Seçilen yeterlilik için çizgi grafik; tamamlanan ve tekrar edilen stüdyolar (iki kayıt da korunur, değerler önceki → sonraki); asgari düzeyin altındaki ölçütler; dönemler boyunca sonuçlar ve teslim edilen dosyalar. "Başarılı/başarısız" etiketi kullanılmaz. **PDF raporu** indirilebilir.
- Yetki: yönetici ve genel koordinatör tümü; stüdyo koordinatörü kendi stüdyosunda kaydı olan öğrenciler (başka stüdyoların yalnızca yeterlilik ortalamaları; notları ve dosyaları gizli); yürütücü kendi öğrencisi, bu dönemki notu kesinleştikten sonra ve bağımsız jürilerin tek tek düzeyleri olmadan. Bağımsız jüri, hakem ve öğrenci göremez.
- **Ön yargı koruması:** bir öğrenci için kilitlemediği görüşü ya da vermediği hakem kararı olan kişi (koordinatör dahil) o öğrencinin gelişim haritasını ve geçmiş notlarını göremez; yönetici hariç.

## Dijital sergi ve bölüm bülteni

- Yürütücünün **Grubumun sonuçları** ekranına her öğrenci için **Sergiye gönder** ve **Bültene gönder** düğmeleri eklendi. Tek tıkla seçer ("Sergiye gönderildi ✓"), ikinci tıklama geri alır; ikisi bağımsızdır, mükerrer kayıt oluşmaz, öğrenci onayı istenmez. Koordinatör kendi stüdyosu, yönetici ve genel koordinatör hepsi için aynı işlemi yapabilir.
- **Künye** var olan verilerden kendiliğinden oluşur: öğrenci adı, akademik yıl, dönem, stüdyo, grup, proje konusu, yürütücüler, final PDF ve kapak görseli. Öğrenci numarası, notlar ve jüri bilgisi kamuya açık sergide yer almaz.
- **Kapak görseli** öğrencinin final PDF'inin ilk sayfasından üretilir; yürütücü başka bir sayfayı kapak seçebilir. Oran korunur, kırpılmaz. Her sayfa için galeri (800 px) ve büyük görüntüleme (2400 px) JPEG'i bir kez üretilir ve PDF'in SHA-256 özetine bağlı saklanır; PDF değişirse yeniden üretilir. Görseller yetkili hocanın tarayıcısında, pakete gömülü **pdf.js** ile üretilir (sunucuya ek program gerekmez). PDF metninde öğrenci numarası ya da adı geçiyorsa yayından önce kontrol uyarısı gösterilir. Bozuk PDF yalnızca o projeyi etkiler; hata ekranda gösterilir.
- **Sergi ve bülten** menüsü (yönetici, genel koordinatör; koordinatör kendi stüdyosu): **Dijital sergi** ve **Bölüm bülteni** sekmeleri; yıl, dönem, stüdyo, yürütücü ve seçim süzgeçleri; eksik ya da hatalı dosya listesi.
- **Yayımlama:** sergiye göndermek yayımlamak değildir. Her dönem için tek **Sergiyi yayımla** düğmesi; kurumsal izin ve kişisel bilgi kontrolünün onay kutusuyla teyidi zorunludur. Yayın o andaki seçkinin anlık görüntüsüdür; **Sergiyi güncelle** ile yenilenir, **Yayından kaldır** ile kapanır. Seçimden çıkarılan proje yayından hemen kalkar. Önizleme, bağlantıyı kopyalama, QR kod (PNG/SVG), geçmiş dönemler arşivi. Yayımlama ve kaldırma yalnızca yönetici ve genel koordinatördedir. Kurulumda hiçbir şey kamuya açık değildir.
- **Kamuya açık sergi** (`/sergi`, giriş gerekmez): sade beyaz mimari portfolyo düzeni, [Tümü] [STD I…VIII] süzgeci, 3–4 sütunlu galeri, kartlarda kapak, proje konusu, öğrenci adı, stüdyo ve yürütücüler; büyük görüntüleyicide yakınlaştırma, tam ekran, sayfalar arası geçiş, önceki/sonraki proje ve künye. Görseller ihtiyaç oldukça yüklenir. Orijinal PDF'e erişim verilmez; sayfa sıkı içerik güvenliği politikasıyla (satır içi betik ve dış kaynak yok) sunulur.
- **Bölüm bülteni:** dönem havuzu, stüdyo içinde sıralama (↑↓), çıkarma; künye Excel'i, pafta görselleri ZIP'i, orijinal PDF'ler ZIP'i, **PDF katalog** (A4 yatay: kapak, dönem, içindekiler, stüdyo bölüm kapakları, en az bir sayfa proje, künyeler, yürütücü bilgileri) ve tam **bülten paketi**: `Stüdyo X/Proje künyeleri|Pafta görselleri|PDF dosyaları`, `Tüm proje künyeleri.xlsx`, `Dönem kataloğu.pdf`; eksik ya da hatalı dosyalar `UYARILAR.txt` ile ve ekranda bildirilir.

## Depolama

- Orijinal PDF'ler kopyalanmaz: teslim, jüri, MiAK, sergi, bülten ve gelişim haritası aynı dosyayı kullanır. Yalnızca önizleme görselleri üretilir (`onizleme/` klasörü, depolama dizininde; dosya yedeğine dahildir). Katalog ve ZIP'ler indirme sırasında üretilir, kalıcı kopya bırakılmaz.
- Paket içine iki açık kaynak bileşen eklendi: **pdf.js 4.10.38** (Mozilla, Apache-2.0; `static/pdfjs`) ve **segno 1.6.6** (QR kod, BSD; `vendor/segno`). Kurulum değişmedi, internet bağlantısı gerekmez.

# MODULUS v0.8 · Öğrenci girişi, dijital teslim ve otomatik MiAK arşivi

Puanlama algoritmaları, not hesapları, yetkiler, kör değerlendirme ve MiAK onay altyapısı değişmedi. v0.7 verisi ilk açılışta kayıpsız güncellenir.

## Öğrenci girişi ve kalıcı hesap

- Giriş ekranına **Öğrenci girişi** eklendi: öğrenci numarası (baştaki sıfırlar korunur) ve şifre. Serbest kayıt yoktur.
- Hesap, öğrenci bir stüdyo listesine eklendiğinde (stüdyo kuruluşu, koordinatörün öğrenci eklemesi, yürütücünün Excel aktarımı) kendiliğinden açılır. Aynı numara ikinci hesap açmaz, mevcut şifre değişmez; ad farklı yazılmışsa kayıtlı ad korunur ve uyarı gösterilir.
- İlk giriş yöntemi yönetici ayarıdır: **ad soyad** (Türkçe karakterli/karaktersiz, büyük/küçük harf ve boşluk fark etmez) ya da **sistemin ürettiği geçici şifre**. İlk girişte öğrenci kendi şifresini belirlemek zorundadır (en az 8 karakter; ad ya da numara olamaz). Şifreler PBKDF2-SHA256 ile özetlenir.
- Yürütücü ve koordinatör kendi öğrencileri için geçici şifre üretebilir. Yönetici hesabı kapatabilir (mezuniyet); dosyalar ve notlar korunur.
- Hesap dönemlerden bağımsızdır: her yeni dönem aynı hesaba bağlı yeni bir kayıt ve dört boş teslim alanı açar. Stüdyo tekrarı eski kaydın üzerine yazmaz. Dönem başına tek proje kuralı korunur.

## Dijital proje teslimi

- Öğrenci ekranı (telefon öncelikli): ad—numara, dönem, stüdyo, grup ve yürütücü, "Teslimlerim – 2/4 tamamlandı" listesi. Menü yalnızca Teslimlerim, Geçmiş stüdyolarım, Şifre değiştir ve Çıkış'tır. Not, jüri, MiAK ve diğer öğrenciler görünmez.
- Dört teslim: 1. Vize, 2. Vize, Final, Süreç dosyası. Tek PDF, varsayılan 100 MB (yönetici ayarı), yükleme yüzdesi, tarih/saat/boyut, görüntüleme ve indirme, son tarihe kadar değiştirme.
- Yeni dosya tamamen kaydedilmeden eski dosya silinmez; yarım ya da hatalı yükleme sayılmaz. PDF imzası ve dosya sonu sunucuda denetlenir. Her yükleme, değiştirme ve ret kayda geçer (boyut, SHA-256, IP).
- Dosyalar sistemce adlandırılır: `2026_Guz_STD3_B_231405012_Final.pdf`. Diskteki fiziksel ad rastgeledir ve kimlik içermez.
- **Teslim tarihleri:** Stüdyo koordinatörü dört teslimin açılış ve son teslim zamanını tek ekranda bütün gruplar için girer (Türkiye saati). Alan zamanı gelince kendiliğinden kapanır. Stüdyo geneli uzatma ve yürütücünün gerekçeli bireysel ek süresi kayda geçer. Kapalı dönemde her şey salt okunurdur. Teslim etmemek devamsızlık ya da sıfır üretmez.

## Hoca ekranları

- Stüdyo sekmelerine **Teslimler** eklendi: ✓/— tablosu, toplam/teslim eden/etmeyen özeti, teslim etmeyenleri süzme, grup ve sınav ZIP indirme.
- Final, konuk jüri ve vize ekranlarında **[1. Vize] [2. Vize] [Final] [Süreç Dosyası]** düğmeleri; PDF yeni sekmede ya da geniş ekranda formun yanında açılır, girilen puanlar kaybolmaz. Yüklenmeyen dosyanın düğmesi pasiftir.
- Bağımsız jüri ve hakem yalnızca atandıkları projelerin Final ve Süreç dosyasını kimliksiz dosya adıyla görür. Öğrenciler paftalarına kimlik bilgisi koymamaları konusunda uyarılır.

## Otomatik MiAK arşivi

- Öğrenci PDF'leri mevcut otomatik seçime (her şube ve sınav için iyi, orta, sınırda geçer) kendiliğinden bağlanır; ikinci fiziksel kopya oluşmaz. Not değişince seçki ve dosyalar güncellenir. Gerekçeli öğretim elemanı seçimi korunur.
- **Süreç dosyaları** final için seçilen öğrencilerden gelir. Eksik PDF uyarılır ("Dosya bekleniyor" / "Dosya eksik"). Elle yüklenmiş eski MiAK dosyaları korunur, elle ekleme sürer.
- MiAK ZIP yeni klasör yapısı: `Grup A/1. Vize|2. Vize|Final|Süreç dosyaları/İyi|Orta|Sınırda geçer`. Aynı öğrenci iki düzeydeyse dosya bir kez konur. EK 3 PDF, CSV tabloları ve karar geçmişi önceki gibi arşivdedir.

## Depolama, yedek ve yetki

- PDF'ler veritabanına yazılmaz; veritabanı yol, öğrenci, dönem, stüdyo, tür, boyut ve özet tutar. Varsayılan klasör veri klasöründeki `teslimler`; `--storage` / `MODULUS_STORAGE` ile ayrı disk ya da NAS seçilebilir. Yüklemeler belleğe alınmadan parça parça diske yazılır.
- Yönetici ekranında depolama özeti (toplam dosya, kullanılan ve boş alan). **Veritabanı yedeğinin projeleri içermediği** açıkça yazar; ayrı **Dosya yedeği** (akış hâlinde ZIP), sunucu klasörüne artımlı kopya ve `--dosya-yedegi` komutu eklendi.
- Yetki matrisi sunucuda uygulanır: öğrenci yalnızca kendi dosyası, yürütücü kendi grubu, bağımsız değerlendirici ve hakem atandığı projeler, stüdyo koordinatörü kendi stüdyosu, genel koordinatör ve yönetici tümü. Adres değiştirerek başka dosya açılamaz.
- Gelecekteki sekiz stüdyo gelişim analizi için `ogrenci_gelisimi` görünümü eklendi (analiz ekranı yoktur).
- [Test sonuçları](TEST_SONUCLARI.md)

# MODULUS v0.7 · MiAK pilotu

- Öğrenci numarasıyla aynı dönemde ikinci proje kaydı engellenir. Eski çakışmalar Genel bakış sayfasında gösterilir.
- 1. vize, 2. vize ve final için her şubede ayrı iyi, orta ve sınırda geçer örnekleri, gerekçeli öğretim elemanı seçimi ve sınav bazlı dosyalar eklendi.
- EK 3 ders dosyası PDF’si, eksik kanıt listesi, dosya dizini, kaynak ve süreç klasörleri eklendi.
- Öğrenci yeterlilik karnesi, tekil öğrenci sayısı, öğretim elemanı oranları ve ziyaret ekranı eklendi.
- Stüdyonun 1–5 temel yeterliliği dışındaki ölçütler onay kutusuyla yalnızca jüri puanlamasında kullanılabilir. Önceki kararlar korunur.
- Diğer mesleki dersler Excel veya CSV ile aktarılabilir. İyileştirmeler sorumlu, tarih, kanıt ve sonraki dönem oranlarıyla izlenebilir.

# MODULUS v0.6 · Pilot sürümü

## MiAK akademik onayı

- Stüdyo koordinatörü veya yönetici eşlemeyi taslak olarak kaydedebilir, onaya gönderebilir ve karar öncesi geri çekebilir.
- Ayrı bir yetkili genel koordinatör veya MiAK komisyonu girişiyle düzeltme ister ya da onay verir. Her kararın açıklaması, tarihi, sahibi ve ilgili ölçütler saklanır.
- Onaylanan dönemin eşlemesi ve ölçütleri kilitlenir. Mevcut kararsız dönemler taslak olarak korunur. Öğrenci puanları değişmez.
- Matris, program raporu ve CSV seçilen onaylı dönemleri kullanır. Yeterlilik oranı hakem kararı bekleyen projeleri dışarıda bırakır. MiAK arşivine karar geçmişi ve iyileştirme tablosu eklenmiştir.

## Kurulum

- Masaüstü başlatıcısı yeni veritabanına tek yönetici hesabı ekler. İlk girişte parola değişir. Başlangıç parolası geçerliyken uygulama yalnızca bu bilgisayardan açılır.
- Yönetici dışında etkin hesap yoksa giriş ekranında yalnızca yönetici seçeneği görünür. İlk öğretim elemanı eklendiğinde diğer görev türleri açılır.
- Masaüstü dağıtımı veritabanı, oturum anahtarı, yüklenmiş proje dosyaları, kullanıcı listesi, örnek veri yükleyicisi ve deneme başlatıcısı içermez. İlk kurulumda stüdyo, öğrenci ve jüri kayıtları boştur.
- Yeni stüdyo için sekiz ölçüt şablonu korunur. Puanlama ve not hesaplama kuralları v0.5 ile aynıdır.
- Tarayıcıdaki puan taslakları ve hatırlanan giriş türü her kurulum için ayrı tutulur.
- Mevcut kurulumlar açılışta sıfırlanmaz. Sunucuda tek kullanımlık kodla kurulum devam eder.
- [Test sonuçları](TEST_SONUCLARI.md) pilotta doğrulanan işlemleri ve sınırları listeler.

---

# v0.5 sürümünden devralınan özellikler

## 1. Veri kaybı ve hesap tutarlılığı

- **Eşzamanlı vize girişi:** Yalnızca değişen alanlar kaydedilir. Ekran açıldıktan sonra başka bir yürütücü aynı alanı değiştirdiyse üzerine yazılmaz; güncel değer alanın altında gösterilir, kullanıcının diğer girişleri ve girdiği değer korunur.
- **Yuvarlama:** Sunucu ve tarayıcı aynı kuralı kullanır: tek ondalık, yarım yukarı (81,25 → 81,3). Ara değerler yuvarlanmaz; ölçüt puanları ham saklanır. Dönem notu görünen (yuvarlanmış) vize ve finalden hesaplanır. Stüdyo III örneği (4,4,3,3,3,3,3 = 81,25) artık önizlemede de kilitte de 81,3'tür.
- **Konuk notu yarım kalırsa:** Yürütücünün 7 seçimi ve not kaybolmaz; hatalı konuk satırı işaretlenir; "Konuk notunu temizle" tek tıkla boşaltır; boş konuk ortalamaya girmez. Kilitlenmemiş işaretlemeler tarayıcıda taslak olarak saklanır; sayfa yenilenirse geri gelir, kaydedilmemiş veriyle çıkılırken uyarı verilir. Geçersiz düzey değeri (0–4 dışı) eksik sayılır.
- **Dönem kapatma:** Eksik vize, kilitlenmemiş görüş, atanmamış bağımsız jüri ya da bekleyen hakem kararı varsa dönem kapanmaz; devamsızlar hariç bütün eksikler tek listede gösterilir.
- **Kilitli kayıt düzeltme:** Koordinatör/yönetici zorunlu gerekçeyle görüşü "düzeltmeye açar"; eski düzeyler, eski not, gerekçe, açan ve zaman saklanır; değerlendirici yeni notu kilitleyince yeni değer, düzelten ve zaman da yazılır. Yönetim rolleri notu doğrudan değiştiremez. Stüdyo sayfasında "Düzeltme kayıtları" tablosu vardır.

## 2. Fiziksel jüri ve final

- Fiziksel jüri = yürütücü ekip puanı ile puan veren her konuğun **eşit ortalaması** (konuk yoksa ekip puanı). (v0.5 öncesi ara sürümdeki "yürütücü %50, konuklar %50" yorumu kaldırıldı.)
- Final = fiziksel jüri × 0,50 + bağımsız jüri 1 × 0,25 + bağımsız jüri 2 × 0,25. Test A (70; 80, 75 → 75; 60, 70 → 70) ve Test B (80, 60, 60 → 70; eşik 15 ile hakem) otomatik testlerde doğrulanır.
- Grup karşılaştırması iki bağımsız jürinin ortalamasını kullanmaya devam eder. MiAK hesabı finalden ayrıdır ve değişmedi. Vize iki notun ortalamasıdır; varsayılan vize %40, final %60.
- Geçme sınırı, baraj, ağırlıklar, fark eşiği, ölçütler ve tanımlar puanlama başlamadan değiştirilebilir, sonra kilitlenir (teslim bağlantısı hariç).
- **Eski dönemler korunur:** Her dönem kendi hesap kuralını saklar. v0.4 dönemleri `v1` (eşit ortalama, eski yuvarlama, eski kritik kuralı) ile gösterilir; kesinleşmiş notlar yeniden hesaplanmaz.

## 3. Gruplar ve bağımsız jüri dağıtımı

- Tek grup ve tek yürütücü kurulabilir; bir grupta birden fazla yürütücü olabilir.
- Stüdyo kurulumu ile bağımsız jüri dağıtımı ayrıldı. Koordinatör başka stüdyolardan hocaları bir kez havuza ekler; sistem dağıtır.
- Tercih sırası: iki farklı dış gruptan birer yürütücü → diğer gruptan iki yürütücü → bir yürütücü + başka stüdyo hocası. Aynı hoca bir öğrenciye iki kez, kendi ekibine hiç atanmaz. Eksik görev sayısı ve nedeni gösterilir; eksik görüş sıfır sayılmaz; iki bağımsız jüri tamamlanmadan final kesinleşmez.
- Ortak yürüyen gruplar dağıtımda, öğrenci eklemede ve hakem seçiminde tek birimdir. Kapalı hesaplar ve devamsızlar dağıtım dışıdır. Devamsızlık kaldırılınca puanlar korunur, eksik görevler yeniden oluşur. Yük otomatik dengelenir (80 öğrenci, 8 hoca → hoca başına 20). Dağıtımdan önce hoca başına yük ön izlenir; ön izleme ile gerçek dağıtım aynıdır. Kilitli görevler yeniden dağıtılmaz.

## 4. Roller ve kimlik

- Bir sistem yöneticisi, bir **genel koordinatör** (yeni rol ve giriş seçeneği), sekiz stüdyo koordinatörü.
- Yönetici bütün hesap türlerini açar; hesap kapatma, parola sıfırlama, kimlik tamamlama ve yedek yalnızca yöneticidedir. Koordinatörün kapatma/sıfırlama yetkisi kaldırıldı.
- Sunucuda ilk yönetici için tek kullanımlık kurulum kodu gerekir.
- Genel koordinatör yürütücü/hakem hesabı açar, bütün stüdyoları izler ve raporlar; yönetici ya da koordinatör hesabı açamaz, not giremez, hakem olamaz.
- Kimlik e-posta ya da personel numarasıdır; aynı adlı kişiler asla otomatik birleştirilmez. Eski hesapların eksik kimlik bilgisi yönetici ekranından tamamlanır.
- Hesap açma ile dönemlik görev atama ayrıldı. Yürütücü kendi grubunun listesini Excel'den aktarır; var olan öğrencinin adı sessizce değiştirilmez (numara kimliktir).
- Birden fazla görevi olan kişi girişten sonra her görevde bekleyen iş sayısını görür. Kendi bağımsız jüri görevini kilitlemeyen yönetim rolü o stüdyonun puanlarını göremez.

## 5. Hakem

- Yeni dönemlerde "hakeme gönderme puan farkı" varsayılanı 15; en yüksek − en düşük ≥ eşik → hakem. Eski dönemlerin eşiği değişmez.
- Üç görüş de bir kritik ölçütü 2'nin altında bulursa → hakem; geçen projede herhangi bir görüş kritik ölçütü 2'nin altında bulursa → hakem. Otomatik "kaldı" yok. Geçme sınırı / baraj iki yanında kalma ve gerekçeli manuel inceleme korunur.
- Hakem yalnızca atanır; projeye görüş vermiş, öğrencinin biriminden ya da puanları görebilen (koordinatör, genel koordinatör) biri olamaz. Uygun hakem yoksa koordinatör uyarılır. Yük dengelenir.
- Hakem önce kör görüş verir; sonra hakem öncesi jüri notu, kendi görüşü ve gerekçeli kararı ayrı ayrı görünür. "Dört görüşün ortalaması" kaldırıldı; nihai not için formül önerilmez.

## 6. İçerik ve ekranlar

- Asgari yeterlilikler ve 280 açıklama değiştirilmedi. Her stüdyoya **eğitim amacı, öğrenme çıktıları ve ölçüt başına somut proje kanıtı önerisi** eklendi (bkz. YETERLILIK_TABLOSU). Bunlar puanlama başlamadan düzenlenebilir.
- "Dış 1/2" → "Bağımsız jüri 1/2"; "Ek fark eşiği" → "Hakeme gönderme puan farkı". "Değerlendirme durumu" (görüşlerin tamamlanması) ile "Akademik başarı" (geçti/kaldı) ayrı sütunlardır. Grup ortalamaları otomatik eşitlenmez.
- Genel bakış ekranı: stüdyo/dönem karşılaştırması, görüş farkları, kritik eksikler, hakem kararları, MiAK arşivi bağlantıları. Hedefin altındaki MiAK yeterliliği için isteğe bağlı kısa iyileştirme notu; sonraki dönemde gösterilir.

## 6a. Excel'den kolay veri aktarımı

- Bütün liste girişleri (yürütücünün öğrenci listesi, yeni stüdyoda gruplar/yürütücüler ve öğrenciler, stüdyo sayfasında gruba yürütücü ekleme, hesap açma) noktalı virgüllü metin kutuları yerine düzenlenebilir tablodur. Özel biçim, grup kodu ya da `<e-posta>` yazımı gerekmez.
- Excel'den Ctrl+V / ⌘+V ile çok hücreli yapıştırma, .xlsx ve .csv yükleme (eski .xls kabul edilmez; Excel'de .xlsx olarak kaydedilmeli), elle giriş, satır ekleme/silme, hücre düzenleme.
- Otomatik başlık tanıma, farklı sütun sıraları için eşleştirme seçimi, ayrı Ad / Soyad sütunlarının birleştirilmesi, tek ya da çok sütun, baştaki sıfırların korunması, boş satırların atılması, mükerrer ve geçersiz hücrelerin işaretlenmesi, kaydetmeden "Kontrol et" ön izlemesi.
- Satır satır kayıt: hatalı satır diğerlerini engellemez, kaydedilemeyen satırlar tabloda kalır. Kayıtlı öğrenciler ve notlar korunur; kayıtlı numara değiştirilemez, notlu öğrenci silinemez, eksik ad sonradan tamamlanabilir.
- Yürütücü ataması: kayıtlı kişi e-postasıyla tanınır ve yeni hesap açılmadan atanır; aranabilir açılır liste; bir gruba birden çok yürütücü. Ortak birimler açılır listeyle; koordinatörler sayfasında ad ve e-posta ayrı kutularda.
- Eski metin biçimleri (`Grup;Yürütücü`, `Numara;Ad;Grup`) sunucuda hâlâ kabul edilir; eski kayıtlar ve testler etkilenmez. Puanlama ekranı bu adımda değişmedi (bkz. 8. bölüm).

## 8. Vize, konuk jüri ve öğrenci bazlı puanlama (19. madde, güncel biçim)

- **Ayrı çalışma alanları:** Vize, Konuk jüri, Final, Bağımsız görevlerim ve Grubumun sonuçları ayrı sekmelerdir. Eski tek "puanlama" sayfası kaldırıldı; eski adres doğru sekmeye yönlendirir.
  - Vize toplu tablo olarak kalır.
  - Diğer sekmelerde bir anda yalnızca bir öğrencinin formu açıktır. Örnek: 30 öğrenci ve 17 bağımsız görev olsa da ekranda tek öğrenci görünür.
  - Her formda öğrenci numarası, etiketi, sıra/toplam ve kalan sayısı görünür. Ad yalnızca yetkili grupta görünür.
  - Alt düğmeler: "Önceki öğrenci", "Taslak kaydet", "Onayla ve sonraki öğrenciye geç", "Öğrenci listesine dön".
  - Onay başarılı olmadan öğrenci değişmez. Son öğrenciden sonra liste açılır.
- **Vize ve devam:**
  - "Vizeye katılmadı" 1. ve 2. vize için ayrı işarettir. Öğrenciyi devamsız yapmaz, 0 üretmez ve "Not bekleniyor" gösterir. Not sonradan girilebilir.
  - "Dönem devamsızı" onay penceresinde ad, numara ve etkisi yazar. Notlar korunur. Geri alınınca eksik görevler yeniden oluşur.
  - Devam düğmesi kaydedilmemiş vize girişlerini de kaydeder. Ortak yürütücü kayıtları ezilmez. Kapalı dönem yalnızca görüntülemedir.
- **Konuk jüri:**
  - Yalnızca konuk sütunları görünür; yürütücü notu ve fiziksel jüri ortalaması görünmez.
  - "Bu projeye katılmadı" seçeneği eklendi; boş, girilmemiş ve katılmadı durumları ayrıdır.
  - "Konuk girişini temizle" tek işlemdir. Eksik alan işaretlenir, diğer seçimler korunur.
  - Konuk onayı yürütücü notu olmadan yapılır ve fiziksel jüriyi kilitlemez.
  - Konuk kayıtları ekip kaydıdır (`guest_entries`, sürüm numaralı).
- **Final:**
  - Konuk notları salt okunur gelir.
  - Kilit onayında ad, numara, üye sayısı ve fiziksel jüri notu gösterilir.
  - Bekleyen konuk varsa kilitlenmez. Konuk kayıtları ekran açıldıktan sonra değiştiyse de kilitlenmez; kullanıcı güncel kaydı görür.
  - Yürütücü ve konuk notları birlikte kilitlenir. Düzeltme kaydı tutulmaya devam eder.
  - Koordinatör yeniden açınca konuk kayıtları geri yüklenir.
- **Gizlilik:**
  - Yürütücü sayfalarına ve taslak yanıtlarına başka hocaların bağımsız puanları, düzeyleri, gerekçeleri ve kimlikleri sunucuda hiç konmaz.
  - "Grubumun sonuçları" yalnızca vize, fiziksel jüri, süreç durumu ve kesinleşmiş final/dönem notunu gösterir.
  - Koordinatör raporları ve hakem kör akışı değişmedi.
- **Taslak güvenliği** için aynı tarayıcıyı kullanan kişilerin onaylanmamış seçimleri birbirinden ayrıldı.
  - Taslaklar artık sunucuda kişisel kayıttır (`score_drafts`: kullanıcı + görev + konuk).
  - Tarayıcı kopyasının anahtarı kullanıcı, stüdyo/dönem, görev ve konuğu içerir.
  - Eski, kullanıcısız anahtarlar sayfa açılınca silinir.
  - Her işaretlemede taslak kendiliğinden kaydedilir: "Cihazda bekliyor" ya da "Kaydedildi hh:mm".
  - Bağlantı yokken kayıt onaylanmış gösterilmez.
  - Bağlantı gelince kayıt yeniden denenir. Başka yürütücünün değiştirdiği ya da kilitlediği kayıt ezilmez: sürüm denetimiyle 409 döner ve taslak uygulanmaz.
- **Hesap değişmedi:**
  - Fiziksel jüri = yürütücü + puan veren konukların eşit ortalaması.
  - Final = %50 fiziksel jüri + %25 + %25. Ara yuvarlama yoktur.
  - Eski dönemler (v1), kilitli görüşler ve konuk notları korunur.
  - Veritabanına yalnızca iki tablo ve iki sütun eklendi (`vize1_absent`, `vize2_absent`). Eski veritabanları ilk açılışta kendiliğinden geçer.
- Yeni test dosyası `tests/test_scoring.py` (17 test).

## 9. Mükerrer hesapların önlenmesi ve birleştirilmesi

Aynı kişi için ikinci bir hesap açıldığında görevler iki hesaba dağılabiliyordu. Benzer adlar artık uyarı üretir. Hesapları birleştirmek için yönetici onayı gerekir.

- **Önleme:**
  - Stüdyo kurulumundaki ve stüdyo sayfasındaki yürütücü tablolarında e-postasız yazılan ad kayıtlı bir hesaba benziyorsa satır durur ve benzer hesaplar listelenir. Karşılaştırmada unvan (Prof., Dr., Doç. …), büyük/küçük harf ve Türkçe karakter farkı sayılmaz; "ad baş harfi + soyadı" biçimi de yakalanır.
  - Aynı kişiyse e-posta sütununa kayıtlı kullanıcı adı yazılır ve o hesap bağlanır. Farklı kişiyse yeni kişinin kurumsal e-postası yazılır.
  - Kurulum tablosunda artık kayıtlı hesaplar listeden seçilebiliyor; seçilince e-posta ya da kullanıcı adı kendiliğinden gelir. Bu, e-postası kayıtlı olmayan hesapların listeden seçilememesi hatasını da gideriyor.
  - Hesaplar sayfasında e-posta zorunlu olduğu için benzer adda kayıt durmuyor; satır sarı uyarıyla işaretleniyor.
- **Erken fark etme:**
  - Görevi olmayan hocanın ana sayfasında "Hesabınıza bağlı stüdyo ya da jüri görevi yok" uyarısı ve kullanıcı adı görünüyor.
  - Koordinatörün yürütücü listesinde kullanıcı adları ve hiç girilmemiş hesaplar için "giriş yok" işareti var. Son giriş zamanı artık kaydediliyor; bu sürümden önceki girişler bilinmiyor.
- **Birleştirme (yalnızca sistem yöneticisi):** Hesaplar → "Olası mükerrer hesaplar".
  - Önce ön izleme gösterilir. Onaylanınca fazla hesabın dönem görevleri, bağımsız jüri ve hakem görevleri, jüri havuzu kayıtları, koordinatörlükleri, taslakları ve kayıtlardaki yazar bilgisi asıl hesaba geçer.
  - Fazla hesap silinmez, kapatılır; işlem kayıt defterine yazılır.
  - Puanlar, kilitler ve kararlar değişmez. Asıl hesabın kendi birimine düşen kilitsiz bağımsız görevler serbest bırakılır.
  - Birleştirme şu durumlarda durur ve hiçbir şey değişmez: iki hesap aynı stüdyoda ayrı gruplardaysa, aynı öğrencide iki görevleri varsa ya da kilitli bir görev asıl hesabın kendi birimine düşüyorsa.
- Veritabanına bir sütun eklendi (`users.last_login`). Yeni test dosyası: `tests/test_accounts.py` (19 test).

## Bölüm kararı bekleyen konular

Uygulamada bir varsayımla çalışır hâle getirildi; bölüm onayı gerekir:

1. **Yuvarlama yöntemi:** tek ondalık, yarım yukarı; dönem notu yuvarlanmış vize ve finalden.
2. **Kritik ölçüt kuralı (v2):** "üç görüş de < 2" not ne olursa olsun hakeme gönderir; "herhangi bir görüş < 2" yalnızca geçen projede uygulanır.
3. **Kural kilidi:** geçme sınırı, ağırlıklar, baraj, fark eşiği ve ölçütler ilk kilitli görüşten sonra değiştirilemez.
4. **Eğitim amaçları, öğrenme çıktıları, somut proje kanıtları ve MiAK eşlemeleri:** öneri niteliğinde.
5. **Öğrenci adı:** var olan öğrencinin adı listede farklı yazılırsa değiştirilmez; ad düzeltmesi için ayrı bir yetki/süreç tanımlanmalı.
6. **Hakem uygunluğu:** stüdyo koordinatörü ve genel koordinatör, puanları görebildikleri için hakem olamaz.
7. **"Önceki 19. madde" (öğrenci bazlı puanlama):** "Vize, konuk jüri ve öğrenci bazlı puanlama" belgesindeki güncel biçimiyle yeniden uygulandı (bkz. 8. bölüm).
