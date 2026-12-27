# MODULUS · Django ve PostgreSQL denemesi

Bu ilk sürüm akademik giriş, öğrenci paneli, PDF teslimleri, jüri ve hakem değerlendirmesi, açık stüdyolar, arşiv, Karne planlama, grup listeleri ve Django yönetim panelini içerir. MİAK, sergi ve analizler mevcut Flask pilotunda çalışır. Uygulamalar oturum veya veritabanı paylaşmaz.

## Yerel deneme

Proje kökünde Python 3.12 ile kurulan ortamı kullanın.

```bash
cd django
.venv/bin/python demo.py
```

Yeni bir kopyada önce `django` dizininde `uv venv --python 3.12` ve `uv pip install -r requirements-demo.txt` çalıştırın. Bu başlatıcı Linux üzerinde test edildi. Docker gerektirmez.

[Deneme girişini açın](http://127.0.0.1:8072/giris/). Her başlatmada sekiz test hesabı için terminalde rastgele bir ortak parola gösterilir.

| Hesap | Kapsam |
|---|---|
| admin | Bütün stüdyolar ve [yönetim paneli](http://127.0.0.1:8072/yonetim/) |
| karne | Açık stüdyolarda planlama, dağıtım ve kesinleştirme |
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

## Karne denemesi

1. `karne` hesabıyla giriş yapın. [Karne](http://127.0.0.1:8072/karne/) listesinde taslaklar önce gelir. **Stüdyo II · 2027 Bahar** taslağını açın.
2. Sekiz öğrenci ve altışar kişilik iki grup hazırdır. **Öğrencileri dağıt** düğmesine basın. Bir öğrencinin grubunu sabitleyip kaydedin. Yeniden dağıtımda sabit öğrencinin grubu korunur.
3. Havuzdan ekleme denemesi için `26-III-A01` ve `26-III-A02` numaralarını kullanabilirsiniz. Aynı dönemde iki stüdyoya kayıt yapılamaz. Kapasiteyi aşan öğrenciler yerleşmeyenler arasında kalır.
4. Öğrencilerin tamamı yerleşince ve gruplarda etkin yürütücüler olunca onay kutusunu işaretleyip stüdyoyu kesinleştirin. Bu sürümde kesinleşen planı yeniden açma işlemi yoktur.
5. Çıkış yapıp `yurutucu` ile giriş yapın. Stüdyo II içinde A grubunu görebilirsiniz. `koordinator` iki grubu da görür.

**Havuzdan öğrenci ekle** bölümüne Excel'den numara ve ad soyad sütunlarını birlikte yapıştırın veya Excel (.xlsx, .xlsm) ya da CSV dosyası seçin. Başlık kullanıyorsanız numara sütununa **Öğrenci no** yazın. Başlık yoksa numaraları ilk sütuna koyun. Yalnızca numara girerseniz sistem ad soyadları havuzdan alır.

**Listeyi önizle** ile numaraları ve ad soyadları kontrol edin, ardından öğrencileri stüdyoya ekleyin. Listedeki ad havuzdaki adla uyuşmazsa veya havuzda ad eksikse kayıt durur. Havuzda bulunmayan öğrencileri önce **Öğrenci havuzu → Excel'den toplu aktar** ile ekleyin.

Karne yetkisi `studios.manage_karne` ile verilir. Stüdyo koordinatörlüğü tek başına bu yetkiyi vermez. Her stüdyonun ayrı kayıt sürümü vardır. Çakışmada güncel liste gösterilir ve ikinci değişiklik uygulanmaz.

Dağıtım, ortak `flask/modulus/balance.py` algoritmasıyla kapasite, sabitler, harf notu ve tekrar dengesi ile öğrencinin geçmiş, son ve kaldığı yürütücüleri dikkate alır. Geçmiş, kesinleşmiş MODULUS kayıtları ve OBS aktarımlarından gelir. Toplu kesinleştirme Flask pilotunda kalır.

Kesinleşmiş stüdyonun Karne sayfasında öğrenci eklenebilir, başka gruba taşınabilir, pasifleştirilip yeniden etkinleştirilebilir; grubun yürütücüleri ve kapasitesi düzeltilebilir. Öğrencinin vize, devam, jüri ataması veya notu, konuk girişi, düzeltme geçmişi ya da hakem kararı varsa taşıma ve pasifleştirme yapılmaz; yürütücü değişikliği gruptaki bu kayıtlar ve etkin konuk jüri varken yapılmaz. Pasif kayıt jüri, teslim ve sonuç listelerinden çıkar, teslim dosyaları korunur.

### Öğrenci havuzu ve başarı geçmişi

[Öğrenci havuzu](http://127.0.0.1:8072/karne/havuz/) sayfası Karne listesinden açılır. Üç aktarım türü vardır: öğrenci havuzu, yürütücülü başarı geçmişi ve OBS dönem sonucu. Excel/CSV dosyası ya da yapıştırılan tablo önce önizlenir. Hatalı satır varsa hiçbir kayıt değişmez. Ad benzerliği nedeniyle birden çok hesaba uyan yürütücü için hesap seçilir ya da eksik olarak kaydedilir. Önizleme ile onay arasında liste veya kayıtlar değişirse aktarım reddedilir.

Geçmiş, kesinleşmiş stüdyolardaki MODULUS sonuçları ile OBS kayıtlarından oluşur. Aynı dönemde OBS kaydı önceliklidir. Her öğrenci satırında Flask kurallarıyla önerilen stüdyo ya da dahil edilmeme nedeni görünür. Pasif öğrencinin giriş hesabı da kapatılır. Şablon dosyaları yalnızca başlık satırını içerir.

### Dönem önerisi

Karne listesindeki **Dönem önerisi** formu, seçilen dönem için önerilen stüdyoları ve taslak planlarla farklarını gösterir. **Önerileri taslak planlara uygula** düğmesi öğrencileri ekler, taşır veya çıkarır; eksik stüdyo kaydını taslak olarak açar. Kesinleşmiş stüdyolar değişmez; o stüdyoya önerilen yeni öğrenci "Kesin listeye ayrıca ekleyin" olarak işaretlenir. Öğrenci satırından elle stüdyo seçilebilir veya öğrenci dahil edilmeyebilir; seçim, öneriler yeniden uygulandığında korunur. Stüdyo planında numarayla ekleme ve plandan çıkarma da elle seçim sayılır. Sabit öğrencinin stüdyosu değişmez. Önizlemeden sonra havuz veya planlar değişirse uygulama reddedilir.

## Vize ve devamsızlık

Grubun yürütücüleri stüdyo sayfasındaki **Vize notları** bağlantısından iki vizeyi ve sınav durumunu girer: katıldı, katılmadı, mazeretli, telafiye katıldı. Puan ile katılmadı veya mazeretli birlikte kaydedilmez. Ekran açıldıktan sonra başka bir yürütücünün değiştirdiği alan ezilmez; güncel değer gösterilir. İki geçerli puan varsa vize ortalaması hesaplanır.

Dönem devamsızlığı **Teslimleri yönet** ekranındaki öğrenci satırından işaretlenir. Devamsız öğrenci puanlanmaz, jüri görevlerinden düşer ve eksik teslim listesinde sayılmaz. Kilitsiz bağımsız görevleri serbest kalır; girilmiş notlar silinmez. İşaret kaldırılınca eksik görevler yeniden dağıtılır.

## Konuk jüri

Grubun yürütücüleri stüdyo sayfasındaki **Konuk jüri** bağlantısından konuk ekler ve listeden çıkarır. Konuğun hesabı yoktur; notlarını yürütücü öğrenci başına girer. Her konuk ya bütün ölçütlerde puan verir ya da “Bu projeye katılmadı” seçilir. “Onayla” o öğrencinin konuk kayıtlarını birlikte yazar; eksik ya da hatalı bir konuk varsa hiçbiri yazılmaz. “Taslağı kaydet” yalnızca girenin hesabında görünür. Başka bir yürütücü kaydı ekran açıldıktan sonra değiştirdiyse onay reddedilir ve giriş taslakta kalır.

Kaydı bekleyen etkin konuk varken fiziksel jüri kilitlenmez; yürütücü formunu açan önce konuk formuna yönlendirilir. Kilitlenince fiziksel jüri notu yürütücü ekip puanı ile puan veren konukların eşit ortalaması, ölçüt düzeyleri de ortalamadır. Döküm jüri kaydında saklanır. Fiziksel jüri düzeltmeye açılırsa döküm düzeltme kaydına yazılır, konuk puanları formda yeniden görünür. Koordinatör jüri dağıtımı ekranında konukların proje sayısını ve yürütücüyle ortalama puan farkını görür.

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

Jüri akışı Flask pilotuyla aynıdır. Kesinleşen her öğrenci için fiziksel jüri ve iki bağımsız görev açılır. Fiziksel jüriyi grubun yürütücülerinden biri ortak olarak girer. Bağımsız jüri, öğrencinin birimi dışındaki yürütücülere ve koordinatörün havuza eklediği başka stüdyo hocalarına yük dengelenerek dağıtılır. Hakem, stüdyonun hakem listesinden otomatik atanır.

1. Öğrenci olarak önce Final PDF’ini yükleyin.
2. `koordinator` ile Stüdyo I içinde **Jüri ve hakem dağıtımı** ekranını açın. Demo dağıtımı hazırdır: `juri1` ve `juri2` havuzda, `hakem` hakem listesindedir. Tabloda her projenin görevlilerini görürsünüz. Ortak yürüyen grupları aynı ekrandan seçebilirsiniz; yeni birime uymayan kilitsiz görevler serbest kalır ve dağıtım ön izlemesinde yeniden görünür.
3. **Jüri görevlerim** üzerinden 26-I-A01 için `yurutucu` ile tüm ölçütlerde 3 seçip fiziksel jüriyi kilitleyin. Tablodaki iki bağımsız jüriden biri 2, diğeri 3 versin. İlk taslak veya kilit, o andaki dosya listesini ve sürümlerini sabitler. Sonraki öğrenci yüklemeleri jüriye yansımaz. PDF içindeki kişisel bilgiler otomatik temizlenmez.
4. 75, 50 ve 75 puanın ağırlıklı sonucu 68,8 olur. Fark 25 puan olduğundan proje `hakem` hesabına düşer. Hakem önce kör görüşü kilitler, ardından görüşleri inceleyip gerekçeli nihai notu verir.

Hakem öğrencinin biriminden olamaz, projeye görüş vermiş olamaz. Stüdyo koordinatörü hakem listesine eklenemez. Listeden çıkan ya da hesabı kapanan hakemin kilitsiz işi başka hakeme aktarılır. Stüdyo ölçütleri jüri açılırken saklanır. Geçme sınırı 50, fark eşiği 15, vize ağırlığı %40 ve final barajı 35’tir. Koordinatör, görüşleri tamamlanmış ve hakem gerektirmeyen bir projeyi jüri dağıtımı tablosundan gerekçeyle hakeme gönderebilir; gerekçe hakemin gördüğü uyarılara eklenir ve hakem otomatik atanır. Koordinatör kilitli bir fiziksel jüri veya bağımsız jüri görüşünü aynı tablodan gerekçeyle düzeltmeye açabilir. Eski değer ve gerekçe **Düzeltme kayıtları** bölümünde saklanır; değerlendirici yeniden kilitleyince yeni değer de yazılır. Hakem kararı verilmiş projede ve hakem görüşünde açma yapılmaz; kilitsiz hakem ataması kalkar. Koordinatöre bu stüdyoda kilitlenmemiş bir bağımsız görev atanmışsa, kendi görüşünü kilitleyene kadar puanlar, görevliler ve düzeltme işlemleri gizlidir.
