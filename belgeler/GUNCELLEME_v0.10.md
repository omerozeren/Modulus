# MODULUS v0.9’dan v0.10’a geçiş

## Önce yedek alın

1. Tüm kullanıcıların kayıtlarını tamamlamasını bekleyin. v0.9’u çalıştıran pencereyi veya sunucu hizmetini kapatın.
2. Veri klasörünün tamamını tarihli bir yedek klasörüne kopyalayın. Windows’ta varsayılan konum `%USERPROFILE%\Modulus_Veri`, macOS’ta `~/Modulus_Veri` olur. Özel kurulumda `--data` veya `MODULUS_DATA` ile belirlenen konumu kullanın.
3. Yedekte `modulus.db`, `secret.key` ve varsa `dosyalar`, `teslimler` ile önizleme dosyalarını kontrol edin. `--storage` veya `MODULUS_STORAGE` ile ayrı bir teslim klasörü seçtiyseniz onu da kopyalayın. **Veritabanı yedeği tek başına PDF’leri içermez.**

## Yeni sürümü açın

1. `MODULUS_v0.10.zip` dosyasını yeni ve boş bir klasöre çıkarın. Eski uygulama klasörünü geri dönüş için saklayın. Python 3.10 veya üzeri gerekir.
2. Varsayılan pilotta `Modulus` klasöründen Windows’ta **MODULUS_Baslat.bat**, macOS’ta **MODULUS_Baslat.command** dosyasını çalıştırın. Parolasını değiştirmiş bir pilot aynı ağdan erişime açılabilir. Yalnızca bu bilgisayardan erişim için `python app.py --pilot --open` kullanın. Özel kurulumda önceki başlatma seçeneklerini ve veri yollarını koruyun.
3. İlk açılışta mevcut kayıtlar güncellenir ve dönemlik projelere sabit kodlar verilir. **Akademik personel** ile mevcut hesabınızı kullanın. Eski stüdyolar görünmüyorsa uygulamayı kapatıp veri yolunu kontrol edin.
4. **Görevlerim** üzerinden bir grup ve bağımsız görev açın. Öğrenci sayısını, örnek bir vizeyi, bir PDF’i ve varsa sergi seçimlerini kontrol edin. **Kapanışı kontrol et** ile çelişkili eski vizeleri bulun. Yetkili kişi düzeltinceye kadar bu kayıtlar saklanır ve ortalama bekler.

Örnek verilerle yerel deneme için **MODULUS_Deneme.bat** veya **MODULUS_Deneme.command** kullanabilirsiniz. Deneme modu kendi klasöründe çalışır. Öğrenci teslimlerinde PDF içindeki kimlik bilgileri otomatik temizlenmez.

## Geri dönüş

v0.10’u kapatın. Sonradan yapılan işlemleri kaybetmemek için güncel veri ve teslim klasörlerini ayrıca saklayın. Güncelleme öncesi yedeği boş bir konuma geri yükleyip v0.9’u geri yüklenen veri ve teslim yollarıyla açın. Eski yedek, güncellemeden sonra yapılan işlemleri içermez.

[Kullanım kılavuzu](KULLANIM_KILAVUZU.md) · [Test sonuçları](TEST_SONUCLARI.md)
