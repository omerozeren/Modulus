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
2. **Koordinatörler** sayfasından stüdyo koordinatörlerini seçin. MiAK başvurularını incelemek üzere genel koordinatör veya en az bir komisyon üyesi atayın.
3. **Yeni stüdyo kur** sayfasında dönemi ve şablonu seçin. I–VIII seçenekleri, ölçüt ve yeterlilik önerileri içerir. Bir dönem kaydedilene kadar bu şablonlar stüdyo listesinde görünmez.
4. Yürütücü ve öğrenci listelerini Excel'den aktarın. Öğrenci numaralarını ve grup kodlarını kontrol edin. Kayıtlı yürütücüyü listeden seçin.
5. Bağımsız jüri havuzunu, görev dağılımını ve hakemleri kontrol edin. Puanlamadan önce ağırlıkları, kritik ölçütleri ve eşikleri bölüm kararlarıyla karşılaştırın.
6. **Stüdyolar → İlgili dönem → MiAK eşlemesi** bağlantısından öneriyi kontrol edin. Stüdyo koordinatörü veya yönetici eşlemeyi onaya gönderebilir.

**Hesaplar** sayfasında yönetici bir hesabı kapatıp açabilir, eksik kimlik bilgilerini tamamlayabilir ve parolayı sıfırlayabilir. Sıfırlama eski oturumları kapatır. Hesap kapatıldığında kilitli görüşler ve geçmiş korunur. Kapanmış dönemi yalnız yönetici yeniden açabilir.

## MiAK onay yetkisi

**Koordinatörler → MiAK komisyonu** bölümünde mevcut hoca hesaplarını işaretleyip **Komisyonu kaydet** düğmesine basın. Bu işlem üstteki koordinatör atamalarından bağımsızdır. Yetkiyi kaldırmak için işareti kaldırıp tekrar kaydedin. Komisyon girişi öğrenci bilgilerine, puanlara ve stüdyo dosyalarına erişim vermez.

Genel koordinatör veya görevlendirilen üyelerden biri gerekçeli karar verir. Başvuruyu gönderen kişi başka bir rolle giriş yapsa bile kendi başvurusunu karara bağlayamaz. Yönetici üyeleri belirler ve süreci izler. Onay veren kişinin hesabı ayrı olmalıdır.

Güncellemede eski dönemlerin eşlemeleri ve öğrenci notları korunur. Kayıtlı akademik kararı bulunmayan dönemler **Taslak** durumundadır. Önceki dönemleri program raporuna almak için her birinin eşlemesini onaya gönderin. Kapanmış dönemin taslağını da gönderebilirsiniz. Dönemi yeniden açmak onay kilidini kaldırmaz.

**MiAK raporu** ekranında dönem filtresi, onay durumu, yeterlilik düzeyleri, ders–yeterlilik matrisi ve iyileştirme raporu yer alır. Tüm dönemler seçildiğinde matris, her stüdyonun en son oluşturulan onaylı dönemini kullanır. Başarı oranları ise seçilen onaylı dönemlerin tamamından hesaplanır. Hedef oranı yalnızca sistem yöneticisi değiştirir.

## Veri ve yedek

Varsayılan klasör Windows'ta `%USERPROFILE%\Modulus_Veri`, macOS'ta `~/Modulus_Veri` dizinidir. `--data` ile verilen klasör önce gelir. Bu seçenek yoksa uygulama `MODULUS_DATA` ortam değişkenine, ardından varsayılan klasöre bakar. Konsol kullanılan yolu gösterir.

Mevcut veritabanıyla açılış kayıtları korur. Başlatıcı yeni bir yönetici eklemez veya değiştirilen parolayı geri getirmez. Eski sürümleri aynı veri klasörüyle eş zamanlı çalıştırmayın.

**Yedek indir** yalnızca veritabanını kaydeder. Yüklenen dosyaları da içeren tam yedek için uygulamayı kapatın ve veri klasörünün tamamını erişimi sınırlı bir konuma kopyalayın. Yedeği dağıtım ZIP dosyasına eklemeyin. Geri yüklemek için uygulama kapalıyken yedek klasörü ayrı bir konuma çıkarın ve `--data` ile bu konumu seçin.
