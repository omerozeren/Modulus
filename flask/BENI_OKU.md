# MODULUS v0.12 · Pilot

Mimarlık stüdyoları için jüri değerlendirme sistemi. Linux ve macOS'ta Python 3.10 veya üzeri gerekir. Uygulama kütüphaneleri `vendor` klasöründedir.

**Önceki sürümden geçiyorsanız** önce uygulamayı kapatıp veri klasörü ve teslimleri yedekleyin. [Güncelleme ve geri dönüş](belgeler/KARNE_KILAVUZU.md)

[Django ve PostgreSQL denemesi](../django/README.md) ayrı bir ortamda çalışır. Aşağıdaki yönergeler Flask pilotu içindir.

## İlk giriş

1. ZIP dosyasını kullanıyorsanız önce tamamını çıkarın. `Modulus` klasörünü açın.
2. Linux’ta `bash MODULUS_Baslat.command` komutunu çalıştırın, macOS'ta **MODULUS_Baslat.command** dosyasını açın.
3. Yeni pilotta **Akademik personel** seçilidir. Kullanıcı adı `admin`, başlangıç parolası `123456`. İlk girişte en az 10 karakterlik yeni parolanızı kaydedin.
4. Mevcut personel hesaplarınızdan birini **Ayarlar → Koordinatörler → Karne Koordinatörü** olarak seçin. Yönetici de üst menüden planlama yapabilir.
5. **Karne** bölümünde Öğrenciler, Yürütücüler, Dağıtım ve Kesinleştirme adımlarını izleyin. Her adımda stüdyo satırını seçerek ayrıntıları açın. [Kılavuz](belgeler/KARNE_KILAVUZU.md) · [Excel şablonları](belgeler/Excel_Sablonlari/)

İlk çalıştırma bu bilgisayarla sınırlıdır. Yeni parolayı kaydettikten sonra başlatıcıyı kapatıp yeniden açarsanız aynı ağdaki kullanıcılar konsolda gösterilen adresten bağlanabilir. Yalnız bu bilgisayarda kullanmak için `python app.py --pilot --open` çalıştırın.

**Kayıtlar** kullanıcı klasörünüzdeki `Modulus_Veri` dizinindedir. Pakette veritabanı yoktur. Yeni kurulumda yalnızca yönetici oluşturulur. Tekrar başlatma mevcut verileri veya parolayı sıfırlamaz. Pilot için tek bilgisayarda çalıştırın ve diğer kullanıcılarla o bilgisayarın adresini paylaşın.

## v0.12 ile çalışma

Sol menüyü üstteki düğmeyle daraltıp genişletin. Açık stüdyolar ve bekleyen işler ana sayfada görünür. **Karne** son adımı ve seçili stüdyoyu hatırlar. **Planı kaydet** dağılımı korur. Yeniden dağıtım ve kesinleştirme için seçili stüdyo ile bölümün tamamı ayrı seçeneklerdir. Kesinleşen stüdyolar toplu işlemlere girmez.

[Yazdırılabilir kılavuz](belgeler/KARNE_KILAVUZU.pdf)

## Görevler ve dönem işlemleri

- Tek göreviniz doğrudan açılır. Birden çok göreviniz varsa **Görevlerim** üzerinden stüdyoyu ve görevi seçin.
- Yürütücüler **Grubum** sekmesinde teslimleri ve öğrenci listesini, **Vize** sekmesinde katılım ve puanları, **Final** sekmesinde konuk ve ekip formlarını, **Sonuçlar** sekmesinde kesinleşen notları ve sergi seçimlerini bulur.
- Koordinatörler **Genel bakış** üzerinden kalan işleri süzebilir. **Yeni stüdyo kur → Önceki dönemden kopyala** ile seçilen akademik ayarlar yeni döneme aktarılır.
- Önceden kaydedilen çelişkili vize notları inceleme için korunur. Bağımsız jüri ve hakemler proje kodunu görür. Öğrenci yüklemeden önce PDF içindeki kimlik bilgilerini kendisi kaldırmalıdır.

## Analiz, gelişim haritası, sergi ve bülten

- **Değerlendirme analizi** (yönetici, genel koordinatör; koordinatör kendi stüdyosu): aynı projelere fiziksel jüri ve bağımsız jürilerin verdiği notları karşılaştırır, grup ve yürütücü bazında uyum göstergeleri, ölçüt karşılaştırması, dönem eğilimi, Excel ve PDF raporu verir. Notları değiştirmez, sıralama yapmaz. [Kullanım](belgeler/KULLANIM_KILAVUZU.md#değerlendirme-analizi)
- **Akademik gelişim haritası**: öğrenci geçmişi ekranında MiAK yeterlilikleri × STD I–VIII matrisi, grafik ve PDF raporu. Öğrenciler görmez; öğrenciyi henüz değerlendirmekte olan kişiye kapalıdır. [Kullanım](belgeler/KULLANIM_KILAVUZU.md#akademik-gelişim-haritası)
- **Dijital sergi ve bülten**: yürütücü sonuç ekranında tek tıkla **Sergiye gönder** / **Bültene gönder**. Künye ve görseller final PDF'inden kendiliğinden hazırlanır. Yönetici ya da genel koordinatör dönemin sergisini yayımlar (`/sergi`, QR kod). Bülten için künye Excel'i, PDF katalog ve ZIP paketi indirilir. [Kullanım](belgeler/KULLANIM_KILAVUZU.md#dijital-sergi-ve-bülten) · [Yayın ve güvenlik](belgeler/YONETICI_KILAVUZU.md#değerlendirme-analizi-gelişim-haritası-sergi-ve-bülten-v09)

## Öğrenci girişi ve dijital teslim

Öğrenci hesabı açıldığında girişte **Öğrenci** seçeneği görünür. Öğrenciler numaraları ve şifreleriyle girer, iki vize, final ve süreç için dört PDF yükler. Koordinatör teslim tarihlerini **Ayarlar** üzerinden belirler. Yürütücü **Grubum** üzerinden teslimleri izler. [Öğrenci ve teslim kılavuzu](belgeler/KULLANIM_KILAVUZU.md#öğrenci-proje-teslimi)

PDF'ler veritabanında değil, veri klasöründeki `teslimler` dizininde saklanır. **Veritabanı yedeği projeleri içermez:** yönetici **Öğrenciler ve depolama** sayfasından ayrıca **Dosya yedeği** almalıdır. [Depolama ve yedek](belgeler/YONETICI_KILAVUZU.md#proje-dosyalarının-saklanması)

## Sınav dosyaları

Öğrencilerin PDF teslimleri MiAK örneklerine otomatik bağlanır. Gerekirse yetkili kullanıcı ek dosya yükleyebilir. Koordinatör ders dosyasını PDF olarak ve arşivi ZIP olarak indirebilir. [Dosya yükleme ve ziyaret raporları](belgeler/KULLANIM_KILAVUZU.md#vize-ve-final-kanıtları)

## MiAK onayı

Stüdyo koordinatörü eşlemeyi kontrol edip onaya gönderir. Sistem yöneticisi veya genel koordinatör **MiAK onayları** ekranında gerekçeli karar verir; kimse kendi başvurusunu onaylayamaz. Onaylanan eşleme dönem için kilitlenir. Program matrisi ve iyileştirme raporu otomatik güncellenir. [Adım adım kullanım](belgeler/KULLANIM_KILAVUZU.md#miak-eşlemesi-ve-akademik-karar)

## Belgeler

- [Yönetici kılavuzu](belgeler/YONETICI_KILAVUZU.md) kurulum, hesaplar ve yedeklemeyi anlatır.
- [Kullanım kılavuzu](belgeler/KULLANIM_KILAVUZU.md) liste aktarma, puanlama ve jüri işlemlerini anlatır.
- [Yeterlilik tablosu](belgeler/YETERLILIK_TABLOSU.md) ve [Excel için CSV](belgeler/YETERLILIK_TABLOSU.csv) sekiz boş şablonun ölçütlerini içerir.
- [Sürüm notları](belgeler/DEGISIKLIKLER.md) pilotun kapsamını açıklar.
- [Sunucu kurulumu](deploy/SUNUCU_KURULUMU.md) kurum sunucusunda tek kullanımlık kurulum kodu ve HTTPS ile çalıştırmayı anlatır.
