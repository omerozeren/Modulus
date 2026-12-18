# MODULUS v0.6 · Pilot test sonuçları

18 Aralık 2026 tarihinde Windows 10, Python 3.15.3 ve SQLite 3.53.4 ile **191 testin tamamı geçti**. Testler geçici veritabanlarında çalıştı.

## Otomatik testler

Geliştirme klasöründe `python -X utf8 -B -m unittest discover -s tests` komutu çalıştırıldı. Test kodu ve örnek kayıt üreticileri masaüstü paketine dahil edilmedi.

```text
Ran 191 tests in 40.167s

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
| **Toplam** | **191** |

## Akademik onay kontrolleri

- Onaya gönderme, düzeltme isteme, geri çekme, yeniden gönderme ve gerekçeli onay denendi. Kararlar ve ilgili eşlemeler geçmişte ve arşivde doğrulandı.
- Komisyon girişinde öğrenci bilgilerine, puanlara ve stüdyo dosyalarına erişilemedi. Başvuru sahibi başka bir rolde de kendi başvurusuna karar veremedi.
- İki yetkilinin aynı anda ilettiği farklı kararlardan yalnızca biri kaydedildi. Dönemi kapatıp açmak veya uygulamayı yeniden başlatmak onay kilidini kaldırmadı.
- Eski şema ile oluşturulan kapalı bir dönem, verileri korunarak taslağa geçti. Onaylı raporlar, dönem filtresi, iyileştirme kayıtları ve hakem kararını bekleyen projelerin oran dışında kalması sınandı.
- Windows'ta Chrome ile iki pencere boyutunda (1360 × 960 ve 430 × 900) ölçüt seçimi, eksik başvurunun engellenmesi, gönderme ve komisyon kararı otomatik olarak denendi.

## Pilot kontrolleri

- Yeni kurulumda tek etkin hesap `admin`. Kullanıcı dışındaki tüm tablolar boş. SQLite bütünlük ve yabancı anahtar kontrolleri geçti.
- Başlangıç parolasıyla açılışta `--lan` seçilse bile uygulama `127.0.0.1` adresini dinledi. Hatalı ve parolasız giriş denemeleri reddedildi.
- İlk girişte parola değiştirilmeden stüdyo yönetimine ve yedeğe erişilemedi. Parola değişiminden sonra yönetici sayfaları ve boş raporlar açıldı.
- Geçici klasörde bir stüdyo, bir yürütücü ve bir öğrenci eklendi. Yeniden başlatmada kayıtlar ve yeni parola korundu. Başlangıç parolası artık kabul edilmedi.
- Mevcut sunucu kurulum kodu korundu. Farklı kurulumlar için tarayıcı taslak anahtarları ayrıldı.
- Yerel Waitress sunucusunda HTTP üzerinden sağlık kontrolü, giriş, ilk parola değişimi, boş yönetim ekranları ve oturum kapatma doğrulandı.
- Yeterlilik CSV'sinin 56 ölçütü ve 280 düzey açıklaması uygulamanın sekiz şablonuyla karşılaştırıldı.

## Sınırlar

Bu çalıştırma Windows üzerinde yapıldı. macOS, Linux, Docker, nginx, farklı Python sürümleri, gerçek ağda birden fazla cihazla eş zamanlı kullanım ve tarayıcıda elle puanlama bu turda denenmedi.
