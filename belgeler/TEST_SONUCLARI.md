# MODULUS v0.7 · Pilot test sonuçları

18 Aralık 2026 tarihinde Windows 10, Python 3.15.3 ve SQLite 3.53.4 ile **208 testin tamamı geçti**. Testler geçici veritabanlarında çalıştı.

## Otomatik testler

Geliştirme klasöründe `python -X utf8 -B -m unittest discover -s tests` komutu çalıştırıldı. Test kodu ve örnek kayıt üreticileri masaüstü paketine dahil edilmedi.

```text
Ran 208 tests in 50.456s

OK
```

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
| **Toplam** | **208** |

## v0.7 kontrolleri

- Aynı öğrenci için aynı dönem içinde ikinci kayıt engellendi. Farklı dönemde kayıt, eski çakışmaların korunması ve yönetime gösterilmesi doğrulandı.

- İki vize ve finalin birbirine karışmadığı, ortak yürütülen şubelerin ayrı örnek seçtiği ve önceki dosyaların final olarak korunduğu sınandı.
- Not değişikliği, sınava katılmama, hiç geçen olmaması, öğretim elemanının seçim yapması ve otomatik seçime dönüş denendi.
- Dosya erişimi, kapalı dönem, diskten eksilen dosya, aynı adlı iki belge ve ZIP dizini kontrol edildi.
- Eşleme onayı, kişisel karne, tekil öğrenci ve proje sayısı, ziyaret ekranı ve hatalı Excel dosyasının kısmen kaydedilmemesi sınandı.
- Deneme verisiyle oluşturulmuş EK 3 PDF’sinde Türkçe metin ve yükleme ekranında 1280 ve 410 piksel genişlikte yerleşim incelendi.

## Akademik onay kontrolleri

- Onaya gönderme, düzeltme isteme, geri çekme, yeniden gönderme ve gerekçeli onay denendi. Kararlar ve ilgili eşlemeler geçmişte ve arşivde doğrulandı.
- Komisyon girişinde öğrenci bilgilerine, puanlara ve stüdyo dosyalarına erişilemedi. Başvuru sahibi başka bir rolde de kendi başvurusuna karar veremedi.
- İki yetkilinin aynı anda ilettiği farklı kararlardan yalnızca biri kaydedildi. Dönemi kapatıp açmak veya uygulamayı yeniden başlatmak onay kilidini kaldırmadı.
- Eski şema ile oluşturulan kapalı bir dönem, verileri korunarak taslağa geçti. Onaylı raporlar, dönem filtresi, iyileştirme kayıtları ve hakem kararını bekleyen projelerin oran dışında kalması sınandı.
- v0.6 kontrolünde Windows'ta Chrome ile iki pencere boyutunda (1360 × 960 ve 430 × 900) ölçüt seçimi, eksik başvurunun engellenmesi, gönderme ve komisyon kararı otomatik olarak denendi.

## Pilot kontrolleri

- Yeni kurulumda tek etkin hesap `admin`. Kullanıcı dışındaki tüm tablolar boş. SQLite bütünlük ve yabancı anahtar kontrolleri geçti.
- Başlangıç parolasıyla açılışta `--lan` seçilse bile uygulama `127.0.0.1` adresini dinledi. Hatalı ve parolasız giriş denemeleri reddedildi.
- İlk girişte parola değiştirilmeden stüdyo yönetimine ve yedeğe erişilemedi. Parola değişiminden sonra yönetici sayfaları ve boş raporlar açıldı.
- Geçici klasörde bir stüdyo, bir yürütücü ve bir öğrenci eklendi. Yeniden başlatmada kayıtlar ve yeni parola korundu. Başlangıç parolası artık kabul edilmedi.
- Mevcut sunucu kurulum kodu korundu. Farklı kurulumlar için tarayıcı taslak anahtarları ayrıldı.
- v0.6 kontrolünde yerel Waitress sunucusunda HTTP üzerinden sağlık kontrolü, giriş, ilk parola değişimi, boş yönetim ekranları ve oturum kapatma doğrulandı.
- Yeterlilik CSV'sinin 56 ölçütü ve 280 düzey açıklaması uygulamanın sekiz şablonuyla karşılaştırıldı.

## Sınırlar

Bu çalıştırma Windows üzerinde yapıldı. macOS, Linux, Docker, nginx, farklı Python sürümleri, gerçek ağda birden fazla cihazla eş zamanlı kullanım ve tarayıcıda elle puanlama bu turda denenmedi.
