# MODULUS v0.12 · Sistem yöneticisi kılavuzu

## Masaüstünde ilk açılış

Python 3.10 veya üzeri gerekir. Gerekli kütüphaneler uygulamanın içindedir. Windows'ta `MODULUS_Baslat.bat`, macOS'ta `MODULUS_Baslat.command` dosyasını açın. Mac'te ilk açılışta sağ tıklayıp **Aç** seçeneğini kullanabilirsiniz.

Mevcut bir kurulumda önce [v0.12 güncelleme adımlarını](KARNE_KILAVUZU.md#ilk-açılış) uygulayın.

Yeni bir pilotun tek kullanıcısı `admin` hesabıdır. **Akademik personel** ile başlangıç parolasını (`123456`) girin. **Mevcut parola** alanına aynı parolayı, sonraki iki alana en az 10 karakterlik yeni parolanızı yazıp kaydedin. İlk ekranda **Henüz stüdyo yok** mesajını görürsünüz.

| Kullanım | Çalıştırma |
|---|---|
| Yalnız bu bilgisayar | `python app.py --pilot --open` |
| Yerel ağda pilot | Başlatıcıya çift tıklayın veya `python app.py --pilot --lan --open` çalıştırın |
| Başka bir boş klasörde yeni pilot | `python app.py --pilot --data "KLASÖR" --open` |
| Kurum sunucusu | [Sunucu kurulumunu](../deploy/SUNUCU_KURULUMU.md) izleyin. İlk hesap için tek kullanımlık kod gerekir. |

Başlangıç parolasıyla açılan oturumda sunucu yalnızca bu bilgisayarı dinler. Yerel ağdan erişim için yeni parolayı kaydettikten sonra uygulama penceresini kapatıp başlatıcıyı tekrar açın. Diğer kullanıcılar konsoldaki ağ adresine bağlanır. Kullanım süresince uygulama penceresini açık tutun. Kurumsal kullanımda HTTPS'li sunucu kurulumunu tercih edin.

## Yönetici menüsü

Sol üstteki Menü düğmesiyle gezinme alanını daraltıp genişletin. Ana sayfa açık dönemleri ve bekleyen işleri gösterir. **Stüdyolar** içinden sekiz stüdyonun dönemlerini ve akademik işlemlerini açın. **Karne** üzerinden dönem planlayın. **Raporlar** altında genel bakış, öğrenci geçmişi ve gelişimi, değerlendirme analizi ve MİAK raporu bulunur. **Yayınlar** sergi ve bülteni açar. **Ayarlar** altında hesaplar, koordinatörler, depolama, veritabanı yedeği ve işlem kayıtları bulunur.

## Pilotu başlatma

1. **Hesaplar** sayfasında yürütücü ve hakemleri tanımlayın. Hesapları kurumsal e-posta veya personel numarasıyla ayırın. Yeni hesap parolaları bir kez gösterilir.
2. **Koordinatörler** sayfasından stüdyo koordinatörlerini seçin. MiAK başvurularını incelemek üzere genel koordinatör veya en az bir komisyon üyesi atayın.
3. **Koordinatörler** sayfasından Karne Koordinatörünü belirleyin. Stüdyo koordinatörü ders içeriğini yeni bir taslakta hazırlayabilir.
4. [Karne ve Dönem Planlama](KARNE_KILAVUZU.md) üzerinden öğrencileri aktarın, dönem önerilerini inceleyin ve grup planını kesinleştirin.
5. Bağımsız jüri havuzunu, görev dağılımını ve hakemleri kontrol edin. Puanlamadan önce ağırlıkları, kritik ölçütleri ve eşikleri bölüm kararlarıyla karşılaştırın.
6. **Stüdyolar → İlgili dönem → MiAK eşlemesi** bağlantısından öneriyi kontrol edin. Stüdyo koordinatörü veya yönetici eşlemeyi onaya gönderebilir.

**Hesaplar** sayfasında yönetici bir hesabı kapatıp açabilir, eksik kimlik bilgilerini tamamlayabilir ve parolayı sıfırlayabilir. Sıfırlama eski oturumları kapatır. Hesap kapatıldığında kilitli görüşler ve geçmiş korunur. Kapanmış dönemi yalnız yönetici yeniden açabilir.

## MiAK onay yetkisi

**Koordinatörler → MiAK komisyonu** bölümünde mevcut hoca hesaplarını işaretleyip **Komisyonu kaydet** düğmesine basın. Bu işlem üstteki koordinatör atamalarından bağımsızdır. Yetkiyi kaldırmak için işareti kaldırıp tekrar kaydedin. Komisyon girişi öğrenci bilgilerine, puanlara ve stüdyo dosyalarına erişim vermez.

Genel koordinatör veya görevlendirilen üyelerden biri gerekçeli karar verir. Başvuruyu gönderen kişi başka bir rolle giriş yapsa bile kendi başvurusunu karara bağlayamaz. Yönetici üyeleri belirler ve süreci izler. Onay veren kişinin hesabı ayrı olmalıdır.

Güncellemede eski dönemlerin eşlemeleri ve öğrenci notları korunur. Kayıtlı akademik kararı bulunmayan dönemler **Taslak** durumundadır. Önceki dönemleri program raporuna almak için her birinin eşlemesini onaya gönderin. Kapanmış dönemin taslağını da gönderebilirsiniz. Dönemi yeniden açmak onay kilidini kaldırmaz.

**MiAK raporu** ekranında dönem filtresi, onay durumu, yeterlilik düzeyleri, ders–yeterlilik matrisi ve iyileştirme raporu yer alır. Tüm dönemler seçildiğinde matris, her stüdyonun en son oluşturulan onaylı dönemini kullanır. Başarı oranları ise seçilen onaylı dönemlerin tamamından hesaplanır. Hedef oranı yalnızca sistem yöneticisi değiştirir.

## Öğrenci hesapları ve teslim ayarları (v0.8)

**Ayarlar → Öğrenciler ve depolama** sayfası yalnızca yöneticiye açıktır.

- **İlk giriş yöntemi:** *Öğrencinin adı soyadı* (pilot için kolay; ilk şifre ad soyaddır) ya da *Sistemin ürettiği geçici şifre* (önerilen; yeni öğrenciler için şifre listeye eklendiği anda üretilir ve bir kez gösterilir). Her iki yöntemde de öğrenci ilk girişte kendi şifresini belirlemek zorundadır. Kendi şifresini belirlemiş öğrencinin şifresi yöntem değişince değişmez.
- **PDF boyut sınırı (MB):** Her teslim için üst sınır; varsayılan 100. nginx kullanıyorsanız `client_max_body_size` değerini bu sınırın üstünde tutun.
- **Öğrenci hesapları:** Numara ya da adla arayın. Mezun olan ya da ayrılan öğrencinin hesabını **Kapat** ile kapatın; açık oturumu da kapanır, dosyaları ve notları silinmez. **Geçici şifre** öğrencinin şifresini sıfırlar.
- Öğrenciler kendi kendine kayıt olamaz. Hesaplar, öğrenci bir stüdyo listesine eklendiğinde numarayla açılır ve dönemlerden bağımsızdır. Şifreler PBKDF2-SHA256 ile özetlenerek saklanır; ad soyadla ilk giriş için veritabanına şifre yazılmaz.
- Öğrenci girişinde aynı numaraya 15 dakikada 6, aynı IP adresinden 5 dakikada 200 hatalı deneme sınırı vardır (okul ağında çok sayıda öğrenci aynı IP'den gelebilir).

## Değerlendirme analizi, gelişim haritası, sergi ve bülten (v0.9)

Üç modül de var olan verileri kullanır; kurulum ya da ek ayar gerekmez. Yetkiler sunucuda denetlenir:

| İşlem | Yönetici | Genel koordinatör | Stüdyo koordinatörü | Yürütücü |
|---|---|---|---|---|
| Değerlendirme analizi | Tümü | Tümü | Kendi stüdyosu | — |
| Akademik gelişim haritası | Tümü | Tümü | Stüdyosundaki öğrenciler | Kendi öğrencisi, notu kesinleşince |
| Sergiye / bültene gönderme | Tümü | Tümü | Kendi stüdyosu | Kendi grubu |
| Sergiyi yayımlama ve kaldırma | Evet | Evet | — | — |
| Bülten dışa aktarma ve PDF katalog | Tümü | Tümü | Kendi stüdyosu | — |

- **Analiz renk sınırları:** **Değerlendirme analizi** sayfasının altındaki **Renk sınırları** bölümünden yeşil, sarı ve turuncu üst sınırları (varsayılan 5, 10, 15) ve "Yetersiz veri" için asgari proje sayısını (varsayılan 5) değiştirirsiniz. Değişiklik kayıtlara geçer.
- **Sergiyi yayımlama:** Kurulumda hiçbir sergi yayında değildir. Yayımlamadan önce **Önizle** ile taslağı açın, uyarı listesindeki kişisel bilgi uyarılarını ve kurumsal izinleri kontrol edin, onay kutusunu işaretleyip **Sergiyi yayımla**'ya basın. Kamuya açık adres `https://SUNUCU/sergi` (belirli dönem için `/sergi?donem=…`); QR kodu PNG ya da SVG olarak indirebilirsiniz. Yerel ağ pilotunda bu adres yalnızca o ağdan açılır; sergiyi internete açmak için uygulamanın HTTPS'li kurum sunucusunda çalışması gerekir.
- **Kamuya açık sayfa güvenliği:** `/sergi` girişsiz açılır ama yalnızca yayımlanmış dönemlerin önizleme görsellerini ve künyelerini gösterir. Görsel adresleri tahmin edilemez bir anahtar içerir; yayından kaldırılan ya da seçimden çıkarılan projenin görseli hemen erişilemez olur. Orijinal PDF'ler, öğrenci numarası, notlar ve jüri bilgileri bu sayfadan erişilemez. Sayfa sıkı içerik güvenliği politikasıyla sunulur.

**Önizleme görselleri:** Görseller, yetkili hocanın tarayıcısında pakete gömülü pdf.js (Mozilla, Apache-2.0, `static/pdfjs`) ile üretilip sunucuya yüklenir; sunucuya ek program kurmak gerekmez. Sunucu her görselin JPEG olduğunu, çözünürlüğünü (galeri en çok 1000 px, büyük görüntü en çok 4200 px), sayfa sayısını (en çok 24) ve PDF özetini denetler. Görseller teslim klasöründe `onizleme/` altında, PDF başına yaklaşık 0,3–1 MB yer kaplar. **Dosya yedeği** ZIP'i yalnızca PDF'leri içerir; görseller gerekirse yeniden üretilir. **Sunucudaki yedek klasörüne kopyala** ve `--dosya-yedegi` komutu teslim klasörünün tamamını, görsellerle birlikte kopyalar. Orijinal PDF'ler sergi ve bülten için kopyalanmaz; katalog ve ZIP'ler indirme sırasında üretilir, sunucuda kalıcı kopya bırakmaz.

QR kodlar pakete gömülü segno kütüphanesiyle (BSD) üretilir.

## Proje dosyalarının saklanması

Öğrenci PDF'leri veritabanına yazılmaz. Veritabanında yalnızca dosya yolu, öğrenci, dönem, stüdyo, teslim türü, boyut, SHA-256 özeti ve tarih tutulur. Dosyalar varsayılan olarak veri klasöründeki `teslimler` dizininde `dönem/kayıt/tür-rastgele.pdf` biçiminde saklanır; fiziksel adlar tahmin edilemez ve kimlik içermez. Dosyalara doğrudan bağlantı yoktur: her açılışta yetki sunucuda denetlenir.

| Ayar | Komut satırı | Ortam değişkeni |
|---|---|---|
| Teslim klasörü (ayrı disk, NAS bağlantısı) | `--storage KLASÖR` | `MODULUS_STORAGE` |
| "Sunucudaki yedek klasörüne kopyala" hedefi | `--yedek KLASÖR` | `MODULUS_YEDEK` |

Teslim klasörünü değiştirirseniz uygulama kapalıyken mevcut `teslimler` içeriğini yeni konuma aynı yapıyla kopyalayın. Yönetici ana sayfasındaki **Depolama özeti** toplam teslim sayısını, kullanılan ve boş alanı gösterir. Yaklaşık hesap: 100 öğrenci × 4 teslim × 30 MB ≈ 12 GB/dönem.

## Veri ve yedek

Varsayılan klasör Windows'ta `%USERPROFILE%\Modulus_Veri`, macOS'ta `~/Modulus_Veri` dizinidir. `--data` ile verilen klasör önce gelir. Bu seçenek yoksa uygulama `MODULUS_DATA` ortam değişkenine, ardından varsayılan klasöre bakar. Konsol kullanılan yolu gösterir.

Mevcut veritabanıyla açılış kayıtları korur. Başlatıcı yeni bir yönetici eklemez veya değiştirilen parolayı geri getirmez. Eski sürümleri aynı veri klasörüyle eş zamanlı çalıştırmayın.

**İki ayrı yedek vardır; ikisini de alın.**

- **Veritabanı yedeği** (eski adıyla Yedek indir) notları, hesapları, kararları ve dosya kayıtlarını içerir; **öğrenci projelerini (PDF'leri) içermez.**
- **Dosya yedeği** (Öğrenciler ve depolama sayfası) öğrenci teslimlerini (`teslimler/`) ve elle yüklenen MiAK/kaynak dosyalarını (`dosyalar/`) ZIP olarak indirir; veritabanını içermez. Büyük olabilir; dosya belleğe alınmadan akış hâlinde gönderilir.
- **Sunucudaki yedek klasörüne kopyala** aynı dosyaları sunucuda `--yedek` klasörüne artımlı kopyalar (yalnızca yeni ve değişen dosyalar). Komut satırından aynı işlem: `python app.py --data VERİ --dosya-yedegi HEDEF`. Gece cron göreviyle çalıştırılabilir.

Tam yedek için uygulamayı kapatıp veri klasörünün tamamını erişimi sınırlı bir konuma kopyalamak da yeterlidir. Yedeği dağıtım ZIP dosyasına eklemeyin. Geri yüklemek için uygulama kapalıyken yedek klasörü ayrı bir konuma çıkarın ve `--data` ile bu konumu seçin.
