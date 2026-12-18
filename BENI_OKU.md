# MODULUS v0.7 · Pilot

Mimarlık stüdyoları için jüri değerlendirme sistemi. Windows ve macOS'ta Python 3.10 veya üzeri gerekir. Uygulama kütüphaneleri `vendor` klasöründedir.

## İlk giriş

1. ZIP dosyasını kullanıyorsanız önce tamamını çıkarın. `Modulus` klasörünü açın.
2. Windows'ta **MODULUS_Baslat.bat**, macOS'ta **MODULUS_Baslat.command** dosyasını açın.
3. Yeni pilotta **Yönetici girişi** seçilidir. Kullanıcı adı `admin`, başlangıç parolası `123456`. İlk girişte en az 10 karakterlik yeni parolanızı kaydedin.
4. **Yeni stüdyo kur** ile dönemi ve ölçüt şablonunu seçin. Yürütücü ve öğrenci listelerini ekleyin. Gerekirse önce **Hesaplar** ve **Koordinatörler** sayfalarından görevleri tanımlayın.

İlk çalıştırma bu bilgisayarla sınırlıdır. Yeni parolayı kaydettikten sonra başlatıcıyı kapatıp yeniden açarsanız aynı ağdaki kullanıcılar konsolda gösterilen adresten bağlanabilir. Yalnız bu bilgisayarda kullanmak için `python app.py --pilot --open` çalıştırın.

**Kayıtlar** kullanıcı klasörünüzdeki `Modulus_Veri` dizinindedir. Pakette veritabanı yoktur. Yeni kurulumda yalnızca yönetici oluşturulur. Tekrar başlatma mevcut verileri veya parolayı sıfırlamaz. Pilot için tek bilgisayarda çalıştırın ve diğer kullanıcılarla o bilgisayarın adresini paylaşın.

## v0.7 ile sınav dosyaları

**Dosyalar ve MiAK** sayfasında 1. Vize, 2. Vize ve Final örneklerini her şubede ayrı yükleyin. Notlar girildiğinde sistem iyi, orta ve sınırda geçer örneklerini önerir. Koordinatör ders dosyasını PDF olarak ve arşivi ZIP olarak indirebilir. [Dosya yükleme ve ziyaret raporları](belgeler/KULLANIM_KILAVUZU.md#vize-ve-final-kanıtları)

Önceki sürümden geçerken önce **Yedek indir** ile yedek alın ve eski uygulamayı kapatın. Aynı kullanıcı klasöründeki mevcut veriler korunur. Eski örnek dosyaları final olarak açılır.

## MiAK onayı

**Koordinatörler** sayfasından genel koordinatörü veya MiAK komisyonu üyelerini atayın. Stüdyo koordinatörü eşlemeyi kontrol edip onaya gönderir. Başka bir yetkili **MiAK onayları** ekranında gerekçeli karar verir. Onaylanan eşleme dönem için kilitlenir. Program matrisi ve iyileştirme raporu otomatik güncellenir. [Adım adım kullanım](belgeler/KULLANIM_KILAVUZU.md#miak-eşlemesi-ve-akademik-karar)

## Belgeler

- [Yönetici kılavuzu](belgeler/YONETICI_KILAVUZU.md) kurulum, hesaplar ve yedeklemeyi anlatır.
- [Kullanım kılavuzu](belgeler/KULLANIM_KILAVUZU.md) liste aktarma, puanlama ve jüri işlemlerini anlatır.
- [Yeterlilik tablosu](belgeler/YETERLILIK_TABLOSU.md) ve [Excel için CSV](belgeler/YETERLILIK_TABLOSU.csv) sekiz boş şablonun ölçütlerini içerir.
- [Sürüm notları](belgeler/DEGISIKLIKLER.md) ve [test sonuçları](belgeler/TEST_SONUCLARI.md) pilotun kapsamını açıklar.
- [Sunucu kurulumu](deploy/SUNUCU_KURULUMU.md) kurum sunucusunda tek kullanımlık kurulum kodu ve HTTPS ile çalıştırmayı anlatır.
