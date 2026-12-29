# MODULUS · Django ve PostgreSQL denemesi

Bu ilk sürüm akademik giriş, öğrenci paneli, PDF teslimleri, jüri ve hakem değerlendirmesi, açık stüdyolar, arşiv, Karne planlama, grup listeleri, MİAK dosyası, sergi, analiz ve Django yönetim panelini içerir. Flask pilotu ayrı bir uygulamadır. Uygulamalar oturum veya veritabanı paylaşmaz.

## Yerel deneme

Proje kökünde Python 3.12 ile kurulan ortamı kullanın.

```bash
cd django
.venv/bin/python demo.py
```

Yeni bir kopyada önce `django` dizininde `uv venv --python 3.12` ve `uv pip install -r requirements-demo.txt` çalıştırın. Bu başlatıcı Linux üzerinde test edildi. Docker gerektirmez.

[Deneme girişini açın](http://127.0.0.1:8072/giris/). Her başlatmada sekiz test hesabı için terminalde rastgele bir ortak parola gösterilir. Her hesap ilk girişte aydınlatma metnini bir kez görür.

| Hesap | Kapsam |
|---|---|
| admin | Bütün stüdyolar ve [yönetim paneli](http://127.0.0.1:8072/yonetim/) |
| karne | Açık stüdyolarda planlama, dağıtım ve kesinleştirme |
| miak | MİAK eşleme onayı, program raporu ve ziyaret dosyası |
| koordinator | Sorumlu olduğu stüdyoların bütün grupları |
| yurutucu | Atandığı A grupları |
| 26-I-A01 | Öğrenci paneli, kesinleşmiş Stüdyo I ve A grubu |
| juri1, juri2 | Bağımsız değerlendirme |
| hakem | İncelemeye düşen proje için kör görüş ve karar |

Ctrl+C ile kapatın. Geçici PostgreSQL verileri kapanışta silinir. Denemeye gerçek veri girmeyin. Testleri ayrı bir geçici PostgreSQL örneğinde çalıştırmak için `.venv/bin/python demo.py --test` kullanın.

## Öğrenci girişi

Öğrenci, giriş ekranında öğrenci numarası ve şifresiyle girer. Hesabını ayrıca açmak gerekmez. İlk giriş yöntemi yöneticinin **Öğrenci hesapları** ekranından seçilir:

- **Ad soyad** (Flask pilotundaki varsayılan): şifresi hiç belirlenmemiş öğrenci ilk girişte adını ve soyadını yazar. Türkçe karakter ve büyük-küçük harf farkı önemsenmez.
- **Geçici şifre** (önerilen): şifreler stüdyo kesinleşirken ve kesin listeye öğrenci eklenirken üretilir, yalnızca bir kez gösterilir.

Grubun yürütücüsü teslim ekranından bir öğrenciye ya da ilk girişini bekleyen herkese yeni geçici şifre üretebilir. Yönetici aynı işlemi **Öğrenci hesapları** ekranından numara veya adla arayarak yapar ve hesabı kapatabilir. İlk girişte öğrenci kendi şifresini belirlemeden başka sayfa açamaz. Şifre en az 8 karakterdir, ad ya da numara olamaz. Numara veya kullanıcı adı başına 15 dakikada 6 hatalı denemeden sonra giriş bekletilir. Personel parolası **Şifre** bağlantısından değiştirilir, en az 10 karakterdir. Panel yalnızca açık ve kesinleşmiş stüdyolardaki grup atamalarını gösterir.

## Aydınlatma metni (KVKK)

Her kullanıcı ilk girişte, şifresini değiştirmeden önce `/kvkk/` sayfasındaki aydınlatma metnini okuduğunu işaretler. Kayıtta kullanıcı, tarih ve metin sürümü tutulur. İşaret açık rıza değildir; metin de rıza istemez. Sistem yöneticisi veri sorumlusunu, başvuru adresini ve saklama süresini aynı sayfadan girer. Metin veya bu bilgiler değişince herkes yeni sürümü bir kez daha görür. Metin (`templates/studios/privacy_text.html`) kullanıma açılmadan önce üniversitenin KVKK birimince incelenmelidir. Sergi ve bülten yayını bu metnin dışındadır.

## Karne denemesi

1. `karne` hesabıyla giriş yapın. [Karne](http://127.0.0.1:8072/karne/) listesinde taslaklar önce gelir. **Stüdyo II · 2027 Bahar** taslağını açın.
2. Sekiz öğrenci ve altışar kişilik iki grup hazırdır. **Öğrencileri dağıt** düğmesine basın. Bir öğrencinin grubunu sabitleyip kaydedin. Yeniden dağıtımda sabit öğrencinin grubu korunur.
3. Havuzdan ekleme denemesi için `26-III-A01` ve `26-III-A02` numaralarını kullanabilirsiniz. Aynı dönemde iki stüdyoya kayıt yapılamaz. Kapasiteyi aşan öğrenciler yerleşmeyenler arasında kalır.
4. Öğrencilerin tamamı yerleşince ve gruplarda etkin yürütücüler olunca onay kutusunu işaretleyip stüdyoyu kesinleştirin. Bu sürümde kesinleşen planı yeniden açma işlemi yoktur.
5. Çıkış yapıp `yurutucu` ile giriş yapın. Stüdyo II içinde A grubunu görebilirsiniz. `koordinator` iki grubu da görür.

**Havuzdan öğrenci ekle** bölümüne Excel'den numara ve ad soyad sütunlarını birlikte yapıştırın veya Excel (.xlsx, .xlsm) ya da CSV dosyası seçin. Başlık kullanıyorsanız numara sütununa **Öğrenci no** yazın. Başlık yoksa numaraları ilk sütuna koyun. Yalnızca numara girerseniz sistem ad soyadları havuzdan alır.

**Listeyi önizle** ile numaraları ve ad soyadları kontrol edin, ardından öğrencileri stüdyoya ekleyin. Listedeki ad havuzdaki adla uyuşmazsa veya havuzda ad eksikse kayıt durur. Havuzda bulunmayan öğrencileri önce **Öğrenci havuzu → Excel'den toplu aktar** ile ekleyin.

Karne yetkisi `studios.manage_karne` ile verilir. Stüdyo koordinatörlüğü tek başına bu yetkiyi vermez. Her stüdyonun ayrı kayıt sürümü vardır. Çakışmada güncel liste gösterilir ve ikinci değişiklik uygulanmaz.

Dağıtım, ortak `flask/modulus/balance.py` algoritmasıyla sırasıyla önceki hocaya denk gelmemeyi, aynı proje konusunu yinelememeyi, grup büyüklüğünü ve tekrar edenleri, sonra not ile kız/erkek dengesini gözetir. Not, öğrencinin bütün geçmiş dönemlerinin ortalamasıdır; yalnızca harf notu olan dönem yaklaşık puana çevrilir. Grubun **Proje konusu** boşsa konu denetimi yapılmaz. Plan ekranındaki **Grup dengesi** sonucu gösterir. Cinsiyet ve proje konusu havuz ve geçmiş aktarımında isteğe bağlı sütunlardır. **Yapı Uygulama** ve **Restorasyon**, I–VIII ilerlemesine girmeyen ek projelerdir; öğrenci aynı dönemde bir stüdyoyla birlikte alabilir. Geçmiş, kesinleşmiş MODULUS kayıtları ve OBS aktarımlarından gelir. Toplu kesinleştirme Flask pilotunda kalır.

Excel önizlemesinde ve Karne planında öğrenci sayısına göre grup önerisi görünür. Hedef 11 kişidir. Dağılım mümkün olduğunda grup başına 10–12 öğrenci düşer. Öneri mevcut grupları koruyarak eksik grupları ekler. Her gruba en az bir yürütücü atanır.

Kesinleşmiş açık bir stüdyoda Karne yetkilisi öğrenci ekleyebilir, taşıyabilir ve pasifleştirebilir. Yürütücüleri değiştirebilir veya iki grubun yürütücü ekiplerini takas edebilir. Kilitli not ve notu veren hoca kayıtta kalır. Çakışan bağımsız değerlendirmeler ve açık taslaklar değişikliği durdurur. Vize notları, gruba bağlı konuk veya jüri kaydı yoksa öğrenciyle birlikte taşınır. Başlamamış bağımsız görevleri taşıma sırasında güncellemek için ilgili kutuyu işaretleyin. Değişikliklerden sonra final jüri dağılımındaki eksikleri kontrol edin.

Yönetici **Yönetim → Stüdyo yönetimi** ekranında stüdyoları tek tek veya **Deneme stüdyolarını toplu sil** bölümünden seçerek kaldırabilir. Sıfırdan büyük onaylı final notu olan stüdyo korunur. Vize notları, sıfır puanlar, taslaklar ve dosyalar silmeye engel olmaz. Onaylanan silme, seçili stüdyoların dosyalarını ve dönem kayıtlarını kalıcı olarak kaldırır. Öğrenci havuzu, hesaplar ve OBS geçmişi korunur.

### İlk kurulum ve öğrenci geçmişi

1. **Karne → Geçmiş dönemleri aktar** bölümünden örnekli Excel şablonunu indirin. Her öğrenci için her dönemi ayrı bir satıra yazın. Aynı döneme ait iki satır veya aynı numara için çelişkili adlar varsa aktarım durur.
2. Excel dosyasının ilk sayfasını doldurun veya tabloyu doğrudan yapıştırın. Öğrenci numarası, ad soyad, dönem ve stüdyonun yanında yürütücüleri, harf notunu, puanı ve sonucu girebilirsiniz. Havuzda bulunmayan öğrenciler eklenir. Giriş hesabı açılmaz.
3. Önizlemede yürütücü hesaplarını kontrol edin. Benzersiz adlar, kullanıcı adları ve e-postalar eşleşir. Aynı isimli kişiler için kullanıcı adı kullanın. Hesabı henüz açılmamış yürütücüleri yalnız adlarıyla kaydedip daha sonra **Öğrenci havuzu → Hesabı eşleşmemiş yürütücüler** bölümünden bağlayabilirsiniz.
4. Sonuç olarak Geçti, Kaldı veya Bekliyor yazın. Boş sonuçlarda her harf notunun karşılığını bir kez seçebilir veya tüm dönemler için aynı sayısal geçme sınırını belirtebilirsiniz. Sonucu beklenen öğrenci otomatik ilerletilmez.
5. Önizlemeyi onaylayın. Her dönemin tek kaydı tutulur. Aynı dönemde OBS sonucu önceliklidir. Tekrar aktarılan satırın mevcut OBS bilgileri önizlemede gösterilir. Genel öğrenci havuzu, yürütücülü geçmiş ve OBS sonucu için ayrı aktarım türleri de kullanılabilir.

### Dönem önerisi

Stüdyo kapanınca veya ilk aktarım tamamlanınca Karne ekranı gelecek normal dönem için öneriyi gösterir. Güzü Bahar, Baharı veya Yazı Güz izler. Yaz için dönem elle seçilebilir. Stüdyonun geçme sınırı ve final barajı geçerlidir. Geçen öğrenciye bir üst stüdyo, kalan öğrenciye aynı stüdyo önerilir. STD VIII’i geçenler ve kayıt donduranlar otomatik yerleştirilmez.

**Önerileri incele ve düzenle** ile istisnaları değiştirin. **Önerileri taslak planlara uygula** ile bütün önerileri birlikte işleyin. Eksik stüdyolar taslak olarak açılır. Komisyonun elle seçtiği stüdyolar ve kesinleşen listeler korunur. Yürütücüleri atadıktan sonra **Dağıt** işlemi önceki yürütücüleri, tekrarı ve not dengesini dikkate alır.

## Vize ve devamsızlık

Grubun yürütücüleri stüdyo sayfasındaki **1. Vize** ve **2. Vize** adımlarında öğrenciyi açıp finaldeki gibi ölçüt düzeylerini işaretler; puan ağırlıklardan hesaplanır. Sınav durumu liste ekranından seçilir. Önceki sürümde doğrudan girilmiş notlar geçerli kalır. Not ile katılmadı veya mazeretli birlikte kaydedilmez. Ekran açıldıktan sonra başka bir yürütücünün değiştirdiği alan ezilmez; güncel değer gösterilir. İki geçerli puan varsa vize ortalaması hesaplanır.

Dönem devamsızlığı **Devamsızlık** ekranındaki öğrenci satırından işaretlenir. Devamsız öğrenci puanlanmaz, jüri görevlerinden düşer ve eksik teslim listesinde sayılmaz. Kilitsiz bağımsız görevleri serbest kalır; girilmiş notlar silinmez. İşaret kaldırılınca eksik görevler yeniden dağıtılır.

Ölçütler **Dönem başı → Kurallar ve ölçütler** ekranından her sınav için ayrı düzenlenir (3–10 ölçüt). Kendi ölçütü olmayan vize, final ölçütlerini kullanır. Bir sınavda ilk puan verilince yalnızca o sınavın ölçütleri kilitlenir. MİAK eşlemesi ve ölçümü yalnızca final ölçütlerindedir; eşleme onaya gidince final ölçütleri kilitlenir, vizeler etkilenmez.

**Not kesintisi** vize ve final formundadır: yürütücü puanı ve gerekçeyi yazar. Kesinti hesaplanan nottan düşülür, ölçüt düzeyleri değişmez. Finalde hakem kararından sonra değiştirilemez.

Koordinatör **Sonuçlar** ekranından her sınavı ayrı ayrı öğrenciye açar. Öğrenci **Sonuçlarım** sayfasında notunu, birleşik ölçüt düzeylerini, kesintiyi ve açıklamaları hoca adı olmadan görür.

## Konuk jüri

Grubun yürütücüleri ilgili sınavın **Konuk jüri ekle** bağlantısından konuk ekler ve listeden çıkarır. Konuğun hesabı yoktur; notlarını yürütücü öğrenci başına girer. Her konuk ya bütün ölçütlerde puan verir ya da “Bu projeye katılmadı” seçilir. “Onayla” o öğrencinin konuk kayıtlarını birlikte yazar; eksik ya da hatalı bir konuk varsa hiçbiri yazılmaz. “Taslağı kaydet” yalnızca girenin hesabında görünür. Başka bir yürütücü kaydı ekran açıldıktan sonra değiştirdiyse onay reddedilir ve giriş taslakta kalır.

Her grup için 1. vize, 2. vize ve final konukları ile oranları ayrı tutulur. İlk değer yürütücü %80 ve konukların ortalaması %20'dir. Yürütücü kendi grubunun oranını değiştirir. “Katılmadı” işaretli üyeler ortalamaya girmez. Puan veren konuk yoksa yürütücü puanı kullanılır. Vizede ham yürütücü notu korunur. Finalde bekleyen konuk kaydı varsa önce tamamlanır. İlk final kilidi grubun final oranını sabitler. Kilitli eski sonuçlar korunur. Koordinatör sınav bazında konuk katkısını görebilir.

## Dersler, anabilim dalları ve etkinlikler

1. Yönetici **Yönetim → Görevlendirmeler** ekranında genel stüdyo koordinatörünü, anabilim dalı koordinatörlerini ve Karne, MİAK, etkinlik, sergi–bülten yetkililerini belirler.
2. Koordinatör **Dersler → Ders ekle** bölümünden Excel listesini yükler. Şablon isteğe bağlıdır; ders kodu ve ders adı sütunları olan liste de okunur. Kontrol ekranında eksikler satır satır gösterilir, tek hata varken hiçbir ders kaydedilmez. **Başka döneme kopyala** dersleri, hocaları ve yeterlilikleri taşır.
3. Dersin hocası 1–5 MİAK yeterliliğini, izlenceyi, vize ve finalin iyi ve sınırda geçer örneklerini ekler. Yeterlilikler aynı kodlu ders yeni dönemde açılınca kendiliğinden gelir; hoca kontrol edip kaydeder. Lisansüstü derslerde bu bilgiler isteğe bağlıdır ve lisans matrisine katılmaz.
4. Hoca isterse öğrenci teslimi açar. Öğrenci bağlantıdan kendi hesabıyla girip en çok beş PDF yükler. Hoca gelenler arasından örnekleri seçer.
5. **Etkinlikler** ekranı kaynak sayfadan ve bağlıysa bölümün Instagram hesabından öneri getirir. Yalnızca **Rapora al** denenler MiAK raporuna girer. Bu ekranı ve kaynakları etkinlik yetkilileri yönetir. Sunucunun internete çıkışı açık olmalıdır. Instagram için hesabın sahibi Meta geliştirici ekranından Instagram API erişim anahtarı üretir; anahtar veritabanında saklanır, ekranda gösterilmez.
6. **MiAK raporu → Bölüm dosyasını indir** rapor, matris, ders dosyaları ve etkinlikleri tek ZIP'te verir. Stüdyo dosyaları her stüdyonun MiAK ekranından ayrıca indirilir.
7. **Görevlerim** hocaya yeterlilikleri dönem başından, izlence ile vize ve final örneklerini dönem sonundan itibaren hatırlatır. Dönem sonu tarihini yönetici her dönem **Dersler** ekranında girer; girilmediyse güz için 1 Ocak, bahar için 1 Haziran, yaz için 1 Ağustos kullanılır.
8. Dönem bitince yönetici **Dersler** ekranının altından dönemi kapatır: ders bilgileri, dosyalar ve öğrenci teslimleri yalnızca okunur. Aynı ekrandan yeniden açılabilir. Bu, stüdyo dönemini kapatmaktan ayrıdır.

MİAK eşlemesini gönderen kişi kendisi onaylayamaz; ikinci MİAK yetkilisi yoksa genel stüdyo koordinatörü (gönderen kendisiyse yönetici) onaylar. Stüdyo koordinatörü, eşleme ekranındaki **Eski dönemden kopyala** ile adı aynı olan ölçütlerin eşlemesini taslak olarak alır.

### Yeni dönem

Hesaplar, koordinatörlükler ve yetkiler döneme bağlı değildir; siz değiştirene kadar sürer. Yönetici **Stüdyo yönetimi → Yeni dönemi aç** ile bütün stüdyoları, grupları ve dersleri hocalarıyla birlikte seçtiği dönemden getirir. Karne yetkilisi **Karne → Dönemin hocaları** listesinde değişen yürütücü ve konuları birlikte düzeltir. Derslerde aynı işi anabilim dalı koordinatörü **Dersler → Hocaları toplu düzenle** ile yapar. Öğrenciler Karne ekranından yerleştirilir. Kapatılmış hesaplar kopyalanmaz; atanması gerekenler ekranda yazılır.

### Öğrenci anketleri

1. Yönetici **Görevlendirmeler** ekranında anket yetkisi verir.
2. Yetkili **Anketler** ekranında dönemi seçip taslak oluşturur, soruları her satıra bir soru gelecek biçimde yapıştırır ve stüdyoları seçer. İşaretliyse her stüdyonun MİAK yeterlilikleri öğrenme çıktısı olarak kendiliğinden sorulur. Eski anketin soruları kopyalanabilir.
3. Anketi açınca öğrenciler panellerinde görür; her öğrenci bir kez katılır. Yetkili süre bitince kapatır. Kapanan anket yeniden açılmaz.
4. Cevapları yalnızca sistem yöneticisi, anket kapandıktan sonra görür. Beşten az cevabı olan stüdyo gösterilmez. Cevap kaydında öğrenci, saat ve sıra bilgisi yoktur; katılım ayrı tabloda tutulur ve işlem kaydına yazılmaz.

Sergi ve bülten yetkilisi hocaların gönderdiği projeleri inceler, seçkiden çıkarır, sergiyi yayımlar ve bülteni hazırlar; notları ve gönderilmemiş projeleri göremez.

## Docker ile çalıştırma

Depo kökünden:

```sh
sh django/local-ssl.sh DNS:sunucu-adi IP:10.0.0.5
DJANGO_SECRET_KEY=$(openssl rand -hex 32) PGPASSWORD=$(openssl rand -hex 16) \
DJANGO_ALLOWED_HOSTS="sunucu-adi 10.0.0.5" docker compose -f django/compose.yaml up -d --build
```

Sistem yöneticisi için `.env` dosyasına `DJANGO_SUPERUSER_USERNAME` ve `DJANGO_SUPERUSER_PASSWORD` yazılır. Konteyner açılışında bu hesap yoksa oluşturulur. Hesap varsa parolası değişmez; arayüzden değiştirilen parola korunur. Parola Django'nun parola kurallarına uymazsa konteyner başlamaz ve nedeni günlükte görünür. Bu değerler verilmezse hesap `docker compose -f django/compose.yaml exec web python manage.py createsuperuser` ile açılır.

Değerleri `django/.env` dosyasına yazarsanız her seferinde tekrar girmeniz gerekmez. Bu dosya depoya eklenmez. `PGPASSWORD` veritabanı ilk kurulurken kaydedilir, sonradan değiştirilirse uygulama bağlanamaz. Uygulama Flask pilotuyla aynı, 8071 numaralı portta açılır. Portu değiştirmek için `MODULUS_PORT`, işçi sayısını değiştirmek için `GUNICORN_WORKERS` kullanılır (varsayılan 4). Giriş adresi https://localhost:8071/giris/ olarak ayarlanmıştır. Nginx HTTPS bağlantılarını karşılar. İlk kurulumda örnekteki sunucu adını ve IP adresini kendi ağınıza göre değiştirin. Yalnızca localhost için `sh django/local-ssl.sh` yeterlidir. Betik `django/ssl` içinde bir yıllık kendinden imzalı sertifika oluşturur. Tarayıcı güven uyarısı verebilir. Genel erişimde `server.crt` için alan adınıza ait güvenilir sertifika zincirini ve `server.key` için eşleşen özel anahtarı kullanın. Sertifika değişince `docker compose -f django/compose.yaml restart nginx` çalıştırın.

Her açılışta bekleyen geçişler uygulanır. PDF teslimleri `files`, veritabanı `pgdata` biriminde tutulur.

## Kalıcı PostgreSQL ile yerel geliştirme

Yalnızca Django uygulamasına ayrılmış boş bir veritabanı ve bu veritabanında tablo oluşturabilen bir kullanıcı hazırlayın. `requirements.txt` bağımlılıklarını yükleyin. `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE` ve gerekiyorsa `PGPASSWORD` değerlerini ortamda tanımlayın. Yerel geliştirme için `DJANGO_DEBUG=1` kullanın ve `DJANGO_SECRET_KEY` değerini gizli ve sabit tutun.

```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8072
```

Bu komutlar boş şemayı oluşturur. SQLite verileri aktarılmaz. Django yönetiminden önce kullanıcıları ve öğrencileri, ardından stüdyoları oluşturun. Grupları ve yürütücüleri Karne ekranında düzenleyin. `manage.py test studios` ayrı test veritabanı oluşturma izni gerektirir.

## PDF teslimleri

1. `26-I-A01` ile giriş yapın. **PDF teslimleri** bağlantısından açık olan Final sekmesine gidin. En fazla 100 MB PDF yükleyin, indirip kontrol edin. Yeniden yükleme önceki dosyayı değiştirir.
2. `yurutucu` ile Stüdyo I içinde **Teslimleri yönet** bağlantısını açın. A grubundaki eksik teslimleri filtreleyin. Öğrenciye gerekçe yazarak ek süre verin veya verdiğiniz süreyi kaldırın.
3. `koordinator` ile aynı ekranda iki grubu görüntüleyin. Her teslim türü için Türkiye saatiyle son teslimi ve isterseniz açılışı belirleyin. Tarih tanımlanmayan türler yüklemeye kapalıdır.

Demo kapanınca dosyalar da silinir. Kalıcı geliştirme ortamında `python manage.py migrate` çalıştırın. Dosyalar `django/dosyalar/` altında saklanır. Bu klasörü web sunucusundan doğrudan yayımlamayın. Veritabanıyla birlikte ayrıca yedekleyin. Dosya kontrolü uzantı, boyut ve PDF başlangıç/bitiş işaretlerini kapsar.

## Jüri denemesi

Kesinleşen her öğrenci için ekip değerlendirmesi ve iki bağımsız görev açılır. Ekip puanını grubun yürütücülerinden biri ortak olarak girer. Bağımsız jüri, öğrencinin birimi dışındaki yürütücülere ve koordinatörün havuza eklediği başka stüdyo hocalarına yük dengelenerek dağıtılır. Hakem, stüdyonun hakem listesinden otomatik atanır.

1. Öğrenci olarak önce Final PDF’ini yükleyin.
2. `koordinator` ile Stüdyo I içinde **Jüri ve hakem dağıtımı** ekranını açın. Demo dağıtımı hazırdır: `juri1` ve `juri2` havuzda, `hakem` hakem listesindedir. Tabloda her projenin görevlilerini görürsünüz. Ortak yürüyen grupları aynı ekrandan seçebilirsiniz; yeni birime uymayan kilitsiz görevler serbest kalır ve dağıtım ön izlemesinde yeniden görünür.
3. **Görevlerim** üzerinden 26-I-A01 için `yurutucu` ile tüm ölçütlerde 3 seçip ekip puanını kilitleyin. Tablodaki iki bağımsız jüriden biri 2, diğeri 3 versin. İlk taslak veya kilit, o andaki dosya listesini ve sürümlerini sabitler. Sonraki öğrenci yüklemeleri jüriye yansımaz. PDF içindeki kişisel bilgiler otomatik temizlenmez.
4. 75, 50 ve 75 puanın ağırlıklı sonucu 68,8 olur. Fark 25 puan olduğundan proje `hakem` hesabına düşer. Hakem önce kör görüşü kilitler, ardından görüşleri inceleyip gerekçeli nihai notu verir.

Kritik ölçüte verilen 0 veya 1 açıklama gerektirir, tek başına hakeme göndermez. Hakem öğrencinin biriminden olamaz, projeye görüş vermiş olamaz. Stüdyo koordinatörü hakem listesine eklenemez. Listeden çıkan ya da hesabı kapanan hakemin kilitsiz işi başka hakeme aktarılır. Stüdyo ölçütleri jüri açılırken saklanır. Geçme sınırı 50, fark eşiği 15, vize ağırlığı %40 ve final barajı 35’tir. Koordinatör, görüşleri tamamlanmış ve hakem gerektirmeyen bir projeyi jüri dağıtımı tablosundan gerekçeyle hakeme gönderebilir; gerekçe hakemin gördüğü uyarılara eklenir ve hakem otomatik atanır. Koordinatör kilitli bir ekip değerlendirmesi veya bağımsız jüri görüşünü aynı tablodan gerekçeyle düzeltmeye açabilir. Eski değer ve gerekçe **Düzeltme kayıtları** bölümünde saklanır; değerlendirici yeniden kilitleyince yeni değer de yazılır. Hakem kararı verilmiş projede ve hakem görüşünde açma yapılmaz; kilitsiz hakem ataması kalkar. Koordinatöre bu stüdyoda kilitlenmemiş bir bağımsız görev atanmışsa, kendi görüşünü kilitleyene kadar puanlar, görevliler ve düzeltme işlemleri gizlidir.
