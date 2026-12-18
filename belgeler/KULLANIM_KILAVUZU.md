# MODULUS v0.7 · Kısa kullanım kılavuzu

Hocalar ve koordinatörler için. Sistem yöneticisinin işleri ayrı kılavuzdadır (YONETICI_KILAVUZU.md).

## Listeleri Excel'den aktarma (bütün ekranlarda aynı)

Öğrenci, yürütücü, koordinatör ve hakem listelerinde özel biçim (noktalı virgül, virgül, `<e-posta>`) gerekmez. Dört adım:

1. Excel'i (OBS listesi, Numbers ya da Google E-Tablolar da olur) açın.
2. Gerekli hücreleri seçip kopyalayın (Ctrl+C / Mac'te ⌘+C). Başlık satırı, "Sıra No" sütunu ya da ayrı "Adı" / "Soyadı" sütunları sorun değildir.
3. MODULUS'taki tabloya tıklayıp yapıştırın (Ctrl+V / ⌘+V) ya da "Excel dosyası yükle" ile .xlsx / .csv seçin.
4. Kontrol edip kaydedin.

MODULUS başlık satırını tanır, sütunları eşleştirir (yanlışsa tablonun üstündeki seçimden düzeltin; tablo hemen güncellenir), ad ve soyadı birleştirir, boş satırları atar, numaralardaki baştaki sıfırları korur. Eksik zorunlu hücre, geçersiz numara/e-posta ve listede iki kez geçen kayıt kırmızıyla işaretlenir. Hücreleri tek tek düzeltebilir, "Satır ekle" ile elle yazabilir, satır silebilirsiniz; Enter alt satıra geçer. "Kontrol et" hiçbir şeyi kaydetmeden her satırın sonucunu gösterir (yeni, kayıtlı, hata). Kayıtta hatalı bir satır diğerlerini engellemez: hatasız satırlar kaydedilir, kaydedilemeyenler girildiği hâliyle tabloda kalır. Kayıtlı kayıtlar ve girilmiş notlar korunur; adı ya da e-postası eksik kişi sonradan tamamlanabilir.

## Giriş ve roller

Giriş sayfasında kullanıcı adı ve parolanızla birlikte **giriş türünü** seçersiniz: Yönetici, Genel koordinatör, Stüdyo N koordinatörü, Yürütücü ya da Hakem. Birden fazla göreviniz varsa giriş yaptıktan sonra üst menüden parola sormadan tür değiştirebilirsiniz. Ana sayfanın üstünde her görevinizde kaç işin beklediği yazar.

| Rol | Ne yapar |
|---|---|
| Sistem yöneticisi (1 kişi) | Bütün hesap türlerini açar; hesap kapatma, parola sıfırlama, kimlik tamamlama ve yedek yalnızca ondadır. Kapanmış dönemi yeniden açar. |
| Genel koordinatör (1 kişi) | Stüdyoları izler ve raporlar. MiAK başvurularını karara bağlar. Yürütücü ve hakem hesabı açar. Not girmez, stüdyo ayarı değiştirmez, hakem olamaz. |
| MiAK komisyonu üyesi | Kendisine açılan komisyon girişinde eşlemeleri inceler, onaylar veya gerekçesiyle düzeltme ister. Öğrenci bilgileri ve notlar bu girişte görünmez. |
| Stüdyo koordinatörü (her stüdyoya 1) | Kendi stüdyosunun dönemini kurar, görevleri atar, bağımsız jüri dağıtımını yapar, dönemi kapatır. Yürütücü ve hakem hesabı açar; hesap kapatamaz, parola sıfırlayamaz. |
| Yürütücü | Kendi grubunun vize notlarını ve fiziksel jüri notunu girer; kendisine atanan projelere bağımsız jüri görüşü verir; grubunun öğrenci listesini Excel'den aktarır. |
| Hakem | Yalnızca kendisine atanan projelerde önce kör görüş, sonra gerekçeli nihai not verir. |

Hesap açmak göreve atamak değildir. Hesap **Hesaplar** sayfasında açılır (kimlik: kurumsal e-posta ya da personel numarası; ad soyad kimlik sayılmaz). Dönemlik görevler (gruba yürütücü, bağımsız jüri havuzu, hakem) stüdyo sayfasında atanır.

## Yeni dönemlerde not nasıl hesaplanır?

1. **Ölçüt puanı:** Her görüş 7 ölçütü 0–4 düzeyle işaretler. Puan = Σ (ağırlık × düzey) / 4. Ara değer yuvarlanmaz.
2. **Fiziksel jüri notu** = yürütücü ekip puanı ile o projeye puan veren her konuğun puanının **eşit ortalaması**. Konuk yoksa yürütücü ekip puanıdır. Örnek: yürütücü 70, konuklar 80 ve 75 → 75.
3. **Final** = fiziksel jüri × 0,50 + bağımsız jüri 1 × 0,25 + bağımsız jüri 2 × 0,25. Örnek: 75, 60, 70 → 70. Örnek: 80, 60, 60 → 70 (eski kuralla 66,7 olurdu).
4. **Vize** = iki vize jürisinin ortalaması. **Dönem notu** = vize × %40 + final × %60 (varsayılan; puanlama başlamadan değiştirilebilir).
5. İki bağımsız jüri tamamlanmadan final kesinleşmez. Eksik görüş sıfır sayılmaz.
6. **Yuvarlama:** Gösterilen ve kaydedilen sonuç notları tek ondalığa, **yarım yukarı** yuvarlanır (81,25 → 81,3; 64,45 → 64,5). Ekrandaki canlı önizleme de aynı kuralı kullanır, kilitledikten sonra sayı değişmez. Dönem notu, ekranda görülen (yuvarlanmış) vize ve final notlarından hesaplanır; böylece herkes çıktıdaki sayılardan aynı sonuca ulaşır.

Eski (v0.4) dönemler kendi kurallarıyla korunur: final üç görüşün eşit ortalamasıdır; kesinleşmiş notlar yeniden hesaplanmaz. Stüdyo sayfasının başında hangi kuralın geçerli olduğu yazar.

## Proje ne zaman hakeme gider

- Görüşlere göre dönem notu geçme sınırının ya da final barajının iki yanında kalıyorsa,
- üç ana görüş de bir kritik ölçütü 2'nin altında bulduysa (not ne olursa olsun),
- proje geçtiği hâlde herhangi bir görüş kritik ölçütü 2'nin altında bulduysa,
- en yüksek ve en düşük görüş arasındaki fark **hakeme gönderme puan farkına** (yeni dönemlerde varsayılan 15) ulaştıysa,
- koordinatör gerekçe yazarak incelemeye aldıysa.

Sistem hiçbir projeye otomatik "kaldı" kararı vermez ve hakeme formülle not önermez.

## Yürütücü

Stüdyo sayfasındaki sekmeler ayrı çalışma alanlarıdır: **Vize · Konuk jüri · Final · Bağımsız görevlerim · Grubumun sonuçları**. Vize toplu tablodur; diğer sekmelerde ekranda her zaman tek öğrencinin formu açıktır. Listeyi numarayla arayabilir, "Bekliyor / Taslak / Tamamlandı" durumuna göre süzebilirsiniz.

1. **Vize:** Tabloda numara, ad, 1. vize, 2. vize, vize ortalaması ve devam durumu vardır; üstte değerlendirmedeki ve dönem devamsızı öğrenci sayısı görünür.
   - **"Vizeye katılmadı"** her vize için ayrıdır. Öğrenciyi devamsız yapmaz ve 0 puan üretmez. Eksik not "Not bekleniyor" olarak görünür; tek not ortalama yerine kullanılmaz. Mazeret ya da telafi sonrası not girilebilir.
   - **"Dönem devamsızı işaretle"** öğrenciyi puanlama, bekleyen görevler ve başarı hesaplarından çıkarır. Onay penceresinde ad, numara ve etkisi yazar. Notlar silinmez; geri alınınca korunur ve eksik görevler yeniden oluşur. Devam düğmesine basmak, yazdığınız ama kaydetmediğiniz vize notlarını da kaydeder.
   - Yalnızca değiştirdiğiniz alanlar kaydedilir; ortak yürütücünün siz ekranı açtıktan sonra değiştirdiği alan ezilmez.
   - Kapalı dönemde ekran yalnızca görüntülemedir.
   - Öğrenci listesi aynı sayfadaki tablodadır (Excel'den yapıştırma).
2. **Konuk jüri:** Konukları ekleyip çıkarabilirsiniz; konuklara hesap açılmaz. Konuk varken üye bölümü kapanır, "Üyeleri düzenle" ile açılır.
   - Ekranda yalnızca konuk sütunları vardır; yürütücü notu ve fiziksel jüri ortalaması burada görünmez.
   - Her konuk için ya bütün ölçütleri işaretleyin ya da **"Bu projeye katılmadı"** seçin. Katılmayan konuk ortalamaya girmez. Hücre durumları birbirinden ayrılır: "Girilmedi", "Taslak", "Kaydedildi", "Katılmadı".
   - **"Konuk girişini temizle"** tek konuğun girişini boşaltır.
   - Eksik ölçüt ya da eksik gerekçe varsa yalnızca o alan işaretlenir; diğer seçimler kaybolmaz.
   - **"Onayla ve sonraki öğrenciye geç"** yalnızca bu öğrencinin konuk kayıtlarını ekip kaydına dönüştürür. Yürütücü notu gerekmez ve fiziksel jüri bu adımda kilitlenmez.
3. **Final (kendi grubunuz):** Yürütücü ekip notunu siz girersiniz. Konuk notları, Konuk jüri sekmesinden salt okunur gelir; yeniden girilmez. "Düzelt" bağlantısı aynı öğrencinin konuk ekranını açar ve taslağınız korunur.
   - Fiziksel jüri notu, yürütücü ve puan veren konukların eşit ortalamasıdır. Örnek: 70 / 77,5 / 80 → 75,8. Bu, nihai final notu değildir.
   - Ortak yürütücüler tek bir ekip notu girer.
   - Kilitleme onayında öğrenci adı, numarası, üye sayısı ve fiziksel jüri notu yazar.
   - Kaydı bekleyen bir konuk varsa kilitlenmez ve konuğun adı gösterilir. Yürütücü ve konuk notları birlikte kilitlenir.
4. **Bağımsız görevlerim:** Yalnızca size atanan projeler ve kendi görüşünüz görünür: tek öğrenci, tek puan sütunu. Fiziksel jüri notunu ve diğer görüşleri görmezsiniz.
5. **Grubumun sonuçları:** Vize, fiziksel jüri ve süreç durumu görünür. Final ve dönem notu kesinleşince görünür. Bağımsız jüri hocalarının tek tek puanları, düzeyleri, gerekçeleri ve kimlikleri hiçbir yürütücü ekranına, veri yanıtına ya da indirilen dosyaya gönderilmez.
6. **Taslaklar:** Her işaretleme kendiliğinden kişisel taslak olarak kaydedilir.
   - Taslak, kullanıcı + görev + dönem + stüdyo + öğrenci (+ konuk) için ayrıdır. Aynı bilgisayarda başka hesapla girildiğinde önceki kullanıcının onaylanmamış seçimleri görünmez.
   - "Cihazda bekliyor": bağlantı yok, seçim yalnızca bu cihazda. "Kaydedildi hh:mm": sunucu kaydı aldı.
   - Bağlantı gelince bekleyen taslak gönderilir. Kayıt bu arada başka bir yürütücü tarafından değiştirilmiş ya da kilitlenmişse taslak uygulanmaz; "Güncel kaydı yükle" bağlantısı çıkar.
   - Bağlantı yokken onay gönderilmez. Sayfa kapanıp yeniden açılınca taslak geri gelir.
   - Kilitlenen görüş değiştirilemez; düzeltme gerekirse koordinatör gerekçeyle yeniden açar (konuk kayıtları da geri gelir).

## Stüdyo koordinatörü

1. **Yeni stüdyo kur:** Dönem, stüdyo, kurallar (geçme sınırı, vize ağırlığı, final barajı, hakeme gönderme puan farkı), gruplar ve öğrenciler. Tek grup ve tek yürütücü olabilir; bir grupta birden fazla yürütücü olabilir. Gruplar ve yürütücüler bir tabloya (Grup | Ad soyad | Kurumsal e-posta), öğrenciler isteğe bağlı ikinci tabloya (Öğrenci numarası | Ad soyad | Grup) yapıştırılır. Bir gruba birden çok yürütücü için alt satırların grup hücresi boş bırakılabilir. Öğrenci tablosu boş kalabilir; yürütücüler kendi listelerini sonra ekler. Hatalı hücre varken stüdyo kurulmaz, girilenler kaybolmaz.
2. **Bağımsız jüri dağıtımı (stüdyo sayfası, "Bağımsız jüri dağıtımı"):** Gerekirse başka stüdyolardan hocaları bir kez havuza ekleyin. Ön izleme her hocanın yükünü ve atanamayan görev sayısını nedeniyle gösterir; onaylayınca dağıtılır. Öncelik: iki farklı dış gruptan birer yürütücü → diğer gruptan iki yürütücü → havuzdan başka stüdyo hocası. Aynı hoca bir öğrenciye iki kez, kendi ekibine hiç atanmaz; ortak yürüyen gruplar tek birim sayılır; kapalı hesaplar ve devamsızlar dışarıda kalır; kilitli görevler yeniden dağıtılmaz.
3. **Görevliler:** Gruba yürütücü eklemek için kayıtlı hesabı aranabilir listeden seçin ya da her grubun yürütücü tablosuna Ad soyad ve Kurumsal e-posta yapıştırın. E-postası kayıtlı kişi yeni hesap açılmadan atanır; olmayan için hesap açılır ve parolası bir kez gösterilir. Ortak yürüyen gruplar "Ayarlar" altındaki açılır listelerden seçilir. Hakem listesi de buradadır. Hakemde bekleyen her proje uygun hakemler arasında yük dengelenerek tek hakeme atanır; uygun hakem yoksa sayfa uyarır.
4. **Hakeme gönder:** Öğrenci satırında gerekçe yazarak.
5. **Kilitli görüşü düzeltmeye açma:** Öğrenci satırında "Diğer → Düzeltmeye aç", zorunlu gerekçeyle. Eski not, gerekçe, açan, zaman saklanır; değerlendirici yeni notu girince o da kaydedilir. Koordinatör notu kendisi değiştiremez.
6. **Ayarlar ve ölçütler:** Geçme sınırı, ağırlıklar, baraj, fark eşiği, ölçütler, düzey açıklamaları ve kanıtlar puanlama başlayana kadar düzenlenebilir; sonra kilitlenir.
7. **Dönemi kapat:** Eksik vize, kilitlenmemiş görüş, atanmamış bağımsız jüri ya da bekleyen hakem kararı varsa dönem kapanmaz; bütün eksikler tek listede gösterilir (devamsızlar hariç).
8. **MiAK eşlemesini** dönem başında kontrol edip onaya gönderin. Yeterlilik tablosunda hedef altında kalan yeterlilikler için iyileştirme notu yazabilirsiniz. Aynı stüdyonun bir sonraki döneminde bu not gösterilir.

## Dönem başına tek proje

Öğrenci numarası aynı dönemde yalnızca bir stüdyoda kayıtlı olabilir. Bu kontrol stüdyo kuruluşunda, öğrenci eklerken ve liste aktarırken yapılır. Vize ve final aynı projenin değerlendirme aşamalarıdır. Devamsızlık veya stüdyonun kapatılması ikinci kayıt hakkı vermez. Yanlış kayıt varsa önce kayıtlı olduğu stüdyoda kontrol edin. Eski dönemlerdeki çakışmalar Genel bakış ekranında listelenir. Kayıtlar kendiliğinden silinmez.

## Vize ve final kanıtları

1. **Vize → Vize örneklerini yükle** veya **Dosyalar ve MiAK** bölümünü açın. İlgili şubede **1. Vize**, **2. Vize** veya **Final** satırını seçin. Ortak yürütülen şubelerin örnekleri ayrı tutulur.
2. **İyi** en yüksek puanı, **Orta** geçenlerin ortancasını, **Sınırda geçer** stüdyonun geçme puanına ulaşan en düşük puanı gösterir. Her sınav kendi puanlarıyla sıralanır. Dönem ortalaması ve final barajı bu seçimi etkilemez. Puanlar eşitse kayıt sırası kullanılır. Tek çalışma birden fazla düzeye karşılık gelebilir. Geçen yoksa orta örnek tüm katılımcılardan seçilir ve sınırda geçen alanı eksik kalır.
3. Dersin geçme puanı her sınav için öneri sınırı olarak kullanılır. Dönem devamsızları, ilgili vizeye katılmayanlar ve kesinleşmemiş finaller otomatik seçilmez. **Öğrenci seç** veya **Seçimi değiştir** ile gerekçe yazarak öğretim elemanı seçimi yapabilirsiniz. Not gelmeden seçilen çalışma not girilene kadar beklemede görünür. Geçme puanı altındaki bir çalışma sınırda geçen olarak kaydedilemez. **Otomatik seçime dön** ile önerileri yeniden kullanabilirsiniz.
4. PDF, görsel veya diğer desteklenen dosyaları seçip **Yükle** düğmesine basın. İsterseniz ilgili yeterliliği ve pafta ya da sayfa bilgisini girin. Aynı öğrenci farklı sınavlarda farklı dosya kullanır. Aynı sınavda iki düzeye denk gelen öğrencinin dosyasını bir kez yüklemek yeterlidir. Başka bir sistemden veya teslim bağlantısından dosya indirilmez.
5. Notlar değişince otomatik öneriler yenilenir. Eski dosyalar ilgili öğrencide saklanır. Seçki dışında kalanları şubenin altındaki listeden bulabilirsiniz. v0.6 örnek dosyaları final olarak kabul edilir. Güncel seçkiye girmeyenler MiAK ZIP dosyasına eklenmez. Yedek indirerek tüm kayıtları koruyun.

## MiAK raporları ve ziyaret

- **Kanıt kontrolü** onay, sınav örnekleri, dosyaların diskte bulunması, kaynaklar, süreç ve ders bilgilerini kontrol eder. Orta düzey örnekler isteğe bağlıdır. Vize ağırlığı sıfırsa ve vize notu yoksa o sınavın dosyası beklenmez. Kontrol listesi akademik yeterlilik kararı vermez.
- **Ders dosyası · EK 3** bölümünde stüdyo koordinatörü veya yönetici eksik bilgileri doldurur. Şablonun amaç ve çıktıları başlangıç önerisidir. PDF'de ders bilgileri, ölçütler, örnekler, kaynaklar, şube oranları ve eksikler bulunur. Uygulama öğrenci paftalarının içeriğini PDF’ye dönüştürmez. Asıl dosyalar ZIP içinde saklanır.
- **MiAK arşivi** içinde `MiAK_sinav_kanitlari.csv` her sınavın seçimini, pafta bilgisini ve dosya yolunu verir. `MiAK_ornek_projeler.csv` final örneklerini listeler. Vize dosyaları `vize1` ve `vize2` altında, final örnekleri `Birim_` ile başlayan şube klasörlerinde, kaynak ve süreç dosyaları `Belgeler` altında bulunur. ZIP öğrenci bilgisi içerir. Dışarı açmadan önce içeriği ve paylaşım izinlerini kontrol edin.
- **MiAK raporu → Ziyaret ve kanıtlar** bölümünde yönetici ve genel koordinatör dönem ve yeterliliğe göre onaylı stüdyoları süzer. Jüri açıklamaları ile işaretlenmiş dosyaları görüntüleyebilir. Etiketsiz çalışmalar genel örneklerdir. Ziyaret sırasında yetkili kullanıcı ekranı gösterir. Dışarıya otomatik erişim verilmez.
- **Öğrenci geçmişi** ekranındaki karne onaylı stüdyolarda kesinleşen proje ölçümlerini gösterir. Bir öğrenci aynı dönemde yalnızca bir proje alabilir. Dönemler birlikte raporlanırken öğrencinin her dönemdeki projesi ayrı sayılır. Oranlar proje sayısıyla hesaplanır. Tekil öğrenci sayısı ayrıca gösterilir.
- **İyileştirme notu** alanına sorumlu, hedef tarih, sonuç veya uygulama kanıtı ekleyin. Aynı stüdyonun bir sonraki döneminde önceki onaylı dönemle 2+ oranları karşılaştırılır. Öğrenci grubu veya ölçüt değiştiğinde farkı yorumlarken bunu dikkate alın.
- **Diğer mesleki dersler** bölümünde yönetici Excel şablonunu indirir. Örnek satırı kendi dersleriyle değiştirip yükler. Aynı dönem ve ders kodu güncellenir. Aktarılan zorunlu ve seçmeli derslerin katkıları matriste yer alır. Bu kayıtlar stüdyo onayı veya öğrenci başarı yüzdesi üretmez.

## MiAK eşlemesi ve akademik karar

1. **Stüdyo koordinatörü** olarak stüdyoyu açın. Üstteki **MiAK eşlemesi** bağlantısını seçin. Şablon ölçütleriyle kurulan dönemde sistem öneri getirir. Özel ölçüt kullandıysanız ilişkileri kontrol edin.
2. **Eşlemeyi düzenle ve onaya gönder** bölümünde ölçüt adını açın. Stüdyoda ölçülen 1–5 temel yeterliliği seçin. Bazı ölçütler yalnızca jüri puanına katılacaksa ilgili kutuyu işaretleyin. Aynı yeterlilik birden fazla ölçüte bağlanabilir. MODULUS bir dönem için en fazla beş farklı yeterlilikle başvuru alır. Eksik eşlemeyi **Taslağı kaydet** ile saklayabilirsiniz.
3. İsterseniz akademik açıklama ekleyin. **Onaya gönder** ile o anda görünen seçimler kaydedilir. İnceleme sırasında ölçütler ve eşleme kilitlenir. Karar verilmeden önce **Başvuruyu geri çek** ile tekrar düzenleyebilirsiniz.
4. **Genel koordinatör** veya **MiAK komisyonu** girişiyle **MiAK onayları → İncele** sayfasını açın. Karar gerekçesini veya kurul karar numarasını yazın. **Düzeltme iste** ile öneriyi açıklamanızla birlikte geri gönderebilirsiniz. Koordinatör düzenledikten sonra yeniden başvurur.
5. **Onayla ve kilitle** işlemi o dönemin ölçütlerini ve eşlemesini kalıcı olarak kilitler. Başvuruyu gönderen kişi kendi başvurusunu onaylayamaz. Yeni dönem kendi taslağıyla başlar.

Jüri üyeleri yalnızca olağan değerlendirmeyi yapar. Eşleme değişiklikleri notları değiştirmez. Stüdyo ekranı onay öncesi sonuçları ön izleme olarak gösterir. Program raporu ve matris yalnızca onaylı dönemleri kapsar. Eksik, devamsız ve hakem kararı bekleyen projeler yeterlilik oranına katılmaz.

**Karar ve değişiklik geçmişi** bölümünde her işlemdeki eşlemeyi, işlemi yapan kişiyi, görevini, zamanı ve açıklamayı görebilirsiniz. Stüdyo MiAK arşivindeki `MiAK_karar_gecmisi.csv` ve `MiAK_iyilestirme.csv` dosyalarında kararlar ve iyileştirme kayıtları yer alır.

Kendi stüdyonuzda size atanmış bir bağımsız jüri göreviniz varsa, onu kilitleyene kadar stüdyonun puanları ve raporları size gizlidir.

## Hakem

Hakem girişinde size atanan projeler listelenir. Önce diğer puanları görmeden kör görüşünüzü kilitlersiniz. Ardından üç ana görüş, **hakem öncesi jüri notu** (ağırlıklı) ve sizin görüşünüz ayrı ayrı gösterilir; nihai notu ve gerekçesini kendiniz yazarsınız.

## Genel koordinatör

"Genel bakış" sekiz stüdyonun dönemlerini yan yana gösterir: öğrenci, kesinleşen, hakemde, hakem kararı, geçen, final ortalaması, görüş farkı ortalaması, eşik üstü fark, kritik eksik, atanmamış bağımsız jüri. Altında son hakem kararları vardır. Öğrenci gelişimi "Öğrenci geçmişi"nde, yeterlilikler ve iyileştirme notları "MiAK raporu" ve stüdyo sayfalarındadır. Grup ortalamaları otomatik eşitlenmez.

## Mükerrer hesaplar

- **Koordinatör:**
  - Grup yürütücülerini yazarken kayıtlı hocayı ad hücresinde listeden seçin.
  - Listede yoksa kurumsal e-postasını yazın. E-posta sütununa kayıtlı bir kullanıcı adı da yazılabilir.
  - Yazdığınız ad kayıtlı bir hesaba benziyorsa satır durur. Aynı kişi için kayıtlı kullanıcı adını, farklı kişi için kurumsal e-postasını yazın.
  - Yürütücü listesinde "giriş yok" görünen hesap hiç kullanılmamıştır; hoca başka bir hesapla giriyor olabilir.
- **Hoca:** Ana sayfada "Hesabınıza bağlı stüdyo yok" görüyorsanız kullanıcı adınızı koordinatörünüze iletin.
- **Sistem yöneticisi:** Hesaplar → "Olası mükerrer hesaplar" bölümünde asıl hesabı (hocanın girdiği hesap) seçin, "Ön izle" ile neyin taşınacağını görün, sonra onaylayın. Fazla hesap kapatılır, puanlar ve kilitler değişmez. Listede çıkmayan iki hesap için alttaki "Listede olmayan iki hesabı birleştir" bölümünü kullanın.
