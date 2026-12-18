# MODULUS v0.6 · Pilot test sonuçları

18 Aralık 2026 tarihinde Windows 10, Python 3.15.3 ve SQLite 3.53.4 ile **182 testin tamamı geçti**. Testler geçici veritabanlarında çalıştı.

## Otomatik testler

Geliştirme klasöründe `python -X utf8 -B -m unittest discover -s tests` komutu çalıştırıldı. Test kodu ve örnek kayıt üreticileri masaüstü paketine dahil edilmedi.

```text
Ran 182 tests in 35.451s

OK
```

| Kapsam | Test sayısı |
|---|---:|
| Pilot kurulumu, giriş, yeniden başlatma ve tarayıcı taslaklarının ayrılması | 5 |
| Hesap açma, benzer adları ayırt etme ve birleştirme | 19 |
| Not kuralları ve ilk kurulumdan başlayan kullanım akışı | 13 |
| MiAK, konuk jüri, koordinatörlük ve giriş türleri | 34 |
| Stüdyo işlemleri, yetkiler, CSV ve test verileri | 42 |
| Vize, devam, konuk jüri, final, taslak ve puan gizliliği | 17 |
| Excel ve CSV aktarımı, hücre doğrulama ve kayıt | 20 |
| Hesaplama, dağıtım, hakem akışı ve önceki şemadan geçiş | 32 |
| **Toplam** | **182** |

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
