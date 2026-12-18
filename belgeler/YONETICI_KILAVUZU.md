# MODULUS v0.6 · Sistem yöneticisi kılavuzu

## Masaüstünde ilk açılış

Python 3.10 veya üzeri gerekir. Gerekli kütüphaneler uygulamanın içindedir. Windows'ta `MODULUS_Baslat.bat`, macOS'ta `MODULUS_Baslat.command` dosyasını açın. Mac'te ilk açılışta sağ tıklayıp **Aç** seçeneğini kullanabilirsiniz.

Yeni bir pilotun tek kullanıcısı `admin` hesabıdır. **Yönetici girişi** ile başlangıç parolasını (`123456`) girin. **Mevcut parola** alanına aynı parolayı, sonraki iki alana en az 10 karakterlik yeni parolanızı yazıp kaydedin. İlk ekranda **Henüz stüdyo yok** mesajını görürsünüz.

| Kullanım | Çalıştırma |
|---|---|
| Yalnız bu bilgisayar | `python app.py --pilot --open` |
| Yerel ağda pilot | Başlatıcıya çift tıklayın veya `python app.py --pilot --lan --open` çalıştırın |
| Başka bir boş klasörde yeni pilot | `python app.py --pilot --data "KLASÖR" --open` |
| Kurum sunucusu | [Sunucu kurulumunu](../deploy/SUNUCU_KURULUMU.md) izleyin. İlk hesap için tek kullanımlık kod gerekir. |

Başlangıç parolasıyla açılan oturumda sunucu yalnızca bu bilgisayarı dinler. Yerel ağdan erişim için yeni parolayı kaydettikten sonra uygulama penceresini kapatıp başlatıcıyı tekrar açın. Diğer kullanıcılar konsoldaki ağ adresine bağlanır. Kullanım süresince uygulama penceresini açık tutun. Kurumsal kullanımda HTTPS'li sunucu kurulumunu tercih edin.

## Pilotu başlatma

1. **Hesaplar** sayfasında yürütücü ve hakemleri tanımlayın. Hesapları kurumsal e-posta veya personel numarasıyla ayırın. Yeni hesap parolaları bir kez gösterilir.
2. **Koordinatörler** sayfasından görev alacak kişileri seçin. Genel koordinatör raporları izler. Stüdyo koordinatörü kendi dönemlerini yönetir.
3. **Yeni stüdyo kur** sayfasında dönemi ve şablonu seçin. I–VIII seçenekleri, ölçüt ve yeterlilik önerileri içerir. Bir dönem kaydedilene kadar bu şablonlar stüdyo listesinde görünmez.
4. Yürütücü ve öğrenci listelerini Excel'den aktarın. Öğrenci numaralarını ve grup kodlarını kontrol edin. Kayıtlı yürütücüyü listeden seçin.
5. Bağımsız jüri havuzunu, görev dağılımını ve hakemleri kontrol edin. Puanlamadan önce ağırlıkları, kritik ölçütleri ve eşikleri bölüm kararlarıyla karşılaştırın.

**Hesaplar** sayfasında yönetici bir hesabı kapatıp açabilir, eksik kimlik bilgilerini tamamlayabilir ve parolayı sıfırlayabilir. Sıfırlama eski oturumları kapatır. Hesap kapatıldığında kilitli görüşler ve geçmiş korunur. Kapanmış dönemi yalnız yönetici yeniden açabilir.

## Veri ve yedek

Varsayılan klasör Windows'ta `%USERPROFILE%\Modulus_Veri`, macOS'ta `~/Modulus_Veri` dizinidir. `--data` ile verilen klasör önce gelir. Bu seçenek yoksa uygulama `MODULUS_DATA` ortam değişkenine, ardından varsayılan klasöre bakar. Konsol kullanılan yolu gösterir.

Mevcut veritabanıyla açılış kayıtları korur. Başlatıcı yeni bir yönetici eklemez veya değiştirilen parolayı geri getirmez. Eski sürümleri aynı veri klasörüyle eş zamanlı çalıştırmayın.

**Yedek indir** yalnızca veritabanını kaydeder. Yüklenen dosyaları da içeren tam yedek için uygulamayı kapatın ve veri klasörünün tamamını erişimi sınırlı bir konuma kopyalayın. Yedeği dağıtım ZIP dosyasına eklemeyin. Geri yüklemek için uygulama kapalıyken yedek klasörü ayrı bir konuma çıkarın ve `--data` ile bu konumu seçin.
