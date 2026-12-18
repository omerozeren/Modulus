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
