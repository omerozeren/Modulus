# MODULUS v0.10 · Test sonuçları

19 Aralık 2026 · Windows · Python 3.15.3 · Chrome · Yerel Waitress ve Flask test istemcisi

**Son tam çalıştırma** · 285 test geçti, 0 başarısız, 0 atlandı. Süre 109,045 saniye. Bunların 32’si v0.10 test dosyasındadır. Tarayıcı kontrolleri ve paketin boş klasörden açılması bu sayıya dahil değildir.

Tüm kayıtlar kurgusaldı. Geçici klasörler ve yalnızca bu bilgisayardan erişilebilen sunucular kullanıldı. Gerçek veri açılmadı, internette sergi yayımlanmadı.

## Kabul senaryoları

| Durum | Senaryo | Gözlenen sonuç |
|---|---|---|
| Geçti | Yedekli v0.9 → v0.10 yükseltmesi | İki açılıştan sonra eski tablo sütunlarındaki tüm değerler ve PDF içerikleri korundu. SQLite bütünlük ve yabancı anahtar kontrolleri geçti. |
| Geçti | Tek görev, birden fazla görev, öğrenci girişi | Tek yürütücülük doğrudan açıldı. 80 öğrenci ve 8 grupta aynı hesabın **Grubum 0/10** ve **Bağımsız jüri 0/20** sayaçları ayrı göründü. Öğretim kadrosu pasifken aktif öğrenci giriş yapabildi. |
| Geçti | Hesap ve görev yetkileri | Kayıtlı kişiye görev eklenince parolası korundu. Çelişkili kimlikler birleştirilmedi. Bağımsız görevde grup, vize, toplu dosya ve koordinatör işlemleri engellendi. |
| Geçti | Grup düzeni ve öğrenci işlemleri | Tek grup ve ortak yürütücüler, Excel listesi, dört teslim, ek süre, geçici şifre ve notu veya teslimi bulunan kaydın korunması denendi. |
| Geçti | Ardışık iki öğrenci ve konuk | Konuk → ekip → sonraki konuk sırası izlendi. Ekip 50 ve konuk 100 için grup jürisi 75 oldu. Katılmayan konuk, konuksuz grup ve toplu giriş de denendi. |
| Geçti | Vize tutarlılığı | v0.9’da 80 ile katılmama aynı anda kaydedildi, ikinci not 60 iken yanlış ortalama 70 çıktı. v0.10 yeni çelişkiyi reddetti. Önceden çelişkili kayıt değişmedi ve ortalama bekledi. |
| Geçti | Mazeret, telafi ve eşzamanlı düzenleme | Katılım ve puan birlikte doğrulandı. Ortalama, MİAK örnekleri ve kapanış gerekçeleri karşılaştırıldı. Katılmama otomatik sıfır veya dönem devamsızlığı oluşturmadı. |
| Geçti | Bağımsız jüri ve hakem | Kodla arama, liste, form, dosya adı ve PDF erişimi kontrol edildi. Öğrenci numarasıyla arama sonuç vermedi. Hakem kör görüşünü kilitledikten sonra karar formu açıldı. |
| Geçti | Koordinatörün beş sekmesi | Kalan sayılar ilgili listeyi süzdü. Bir proje birden fazla örnek düzeyine uyduğunda mükerrer dosya beklenmedi. Engelli MİAK indirmesinde gerekçe ve görev bağlantısı gösterildi. |
| Geçti | Analiz ve gelişim | Bir adet 75/75/75 ve beş adet 75/50/75 için işaretli fark **+10,4**, bağımsızlar arası ortalama mutlak fark **20,8** çıktı. Eksik yedinci proje dışarıda kaldı. Gelişim sayfası ve analiz PDF’i açıldı. |
| Geçti | Tek yüklemeyle MİAK ve bülten | İki sayfalık final PDF’i bir kez yüklendi. MİAK ZIP’indeki ve bülten paketindeki PDF içerikleri aslıyla eşleşti. Bülten iki pafta görseli içerdi. |
| Geçti | Yerel sergi | Taslak, önizleme, yerel yayın ve yayından kaldırma denendi. Kaldırıldıktan sonra oturumsuz ziyaretçi sergiyi göremedi. |
| Geçti | Yeni dönem | Seçili yapı aktarıldı, MİAK eşlemesi taslak oldu. Yeni dönemde öğrenci ve not yoktu. Yeni ölçüt değişikliği eski dönemi etkilemedi. Mükerrer dönem reddedildi, pasif hesap kapalı kaldı. |
| Geçti | Büyük dosya ve eşzamanlı teslim | Waitress üzerinden 80 MB ve eşzamanlı 8 × 4 MB denendi. Windows’taki aralıklı klasör oluşturma hatasının düzeltmesinden sonra 20 yüklemelik senaryo 30 kez, toplam 600 istekle geçti. |
| Geçti | Paket ve veri ayrımı | Arşiv bütünlüğü ve kaynak dosyalarla eşleşme kontrol edildi. Windows’ta `py -3` ile Python sürümü doğrulandı. Boş klasörde `app.py` üzerinden pilot ve deneme modlarının giriş ve sağlık sayfaları açıldı. Pilot yalnızca yöneticiyle başladı. Deneme, harici teslim ve yedek ayarlarını devralmadı. |

## Yükseltme sırasında korunan kayıtlar

Masaüstündeki v0.9 dağıtımı geçici bir klasöre çıkarıldı. Örnek veri üreticisiyle stüdyolar oluşturuldu, 12 PDF kaydedildi ve 12 proje sergiye seçildi. Yükseltmeden önce tam kopya alındı. Yedekte eski tablo yapısı korundu.

| Kayıt | v0.9 | v0.10 |
|---|---:|---:|
| Stüdyo ve dönem | 8 | 8 |
| Öğrenci | 170 | 170 |
| Dönemlik öğrenci kaydı | 250 | 250 |
| En az bir vize puanı olan kayıt | 250 | 250 |
| Jüri görüş kaydı | 831 | 831 |
| Değerlendirici atanmış görüş | 781 | 781 |
| Kilitli görüş | 649 | 649 |
| Karar | 39 | 39 |
| PDF teslimi | 12 | 12 |
| Sergi seçimi | 12 | 12 |

## Tarayıcıda yapılan kontroller

Chrome’da 1366 × 800 piksel pencere, 80 öğrenci, 8 grup ve hem koordinatör hem jüri üyesi olan hesap kullanıldı. Aynı test verisiyle düzenleme öncesinde **Değerlendirme** 8.732 piksel yüksekliğindeydi. Son ölçümler sayfanın kaydırılabilir toplam yüksekliğidir.

| Genel bakış | Gruplar | Değerlendirme | MİAK | Ayarlar |
|---:|---:|---:|---:|---:|
| 1.217 px | 2.061 px | 2.225 px | 970 px | 1.097 px |

Bu hesaptaki bağımsız jüri görevleri henüz bitmemişti. Bu nedenle MİAK ekranının kısıtlı görünümü ölçüldü. Vizeye 80 yazıldığında **Katıldı** seçildi. **Katılmadı** seçildiğinde gönderim durdu ve puan korundu.

İki sayfalık otomatik arşiv testi hazır JPEG örnekleri kullandı. Ayrı Chrome denemesinde PDF.js iki geçerli PDF’in toplam beş sayfasından büyük ve küçük görseller üretti. Kapak değişimi, yerel galeri, yakınlaştırma ve bülten ZIP’i denendi. Bilerek bozuk verilen örnek için uyarı çıktı. Tarayıcıda yakalanmamış JavaScript hatası görülmedi.

Öğrenci ekranı testinde rastgele kurulum kimliğine “75” denk geldiğinde oluşan yanlış alarm düzeltildi. Ayrı bir kontrolle kimlikteki sayının yok sayıldığı ve sayfaya eklenen yapay 75 puanının test tarafından hâlâ yakalandığı doğrulandı.

## Kalan ve çalıştırılmayan kontroller

| Durum | Kapsam |
|---|---|
| Başarısız | Son çalıştırmada başarısız kabul senaryosu yok. |
| Çalıştırılmadı | Başlatıcılara çift tıklama, macOS kurulumu, diğer tarayıcılar, fiziksel mobil cihazlar ve farklı Python sürümleri. |
| Çalıştırılmadı | Gerçek kurum verisi, canlı sunucu, kurum ağı, NAS ve internet yayını. Yerel yük denemeleri kurumun eşzamanlı kullanıcı kapasitesini ölçmez. |

**Anonimlik sınırı** · Kodlar arayüzde ve dosya adında kullanılır. PDF’in sayfalarında veya belge özelliklerinde kalan kişisel bilgiler otomatik silinmez.

## Yeniden çalıştırma

Boş bir test ortamında, uygulama klasöründe çalıştırın. Harici veri, teslim ve yedek klasörleri tanımlıysa önce test ortamından kaldırın. Testler önceki sürümlerin yeni sekme ve rol kurallarına uyarlanmış kontrollerini de içerir.

```text
python -X utf8 -B -m unittest discover -s tests -v
python -X utf8 -B tests/tarayici_v10.py
python -X utf8 -B tests/tarayici_v09.py
```

Tarayıcı denemeleri Chrome gerektirir. Yükseltme testleri için v0.7 Git geçmişi ve kullanıcının Desktop klasöründe orijinal `MODULUS_v0.8.zip` ile `MODULUS_v0.9.zip` gerekir. Eksik kaynaklara bağlı testler atlanır. Bu kaynaklar dağıtım paketinde bulunmaz.

[Güncelleme kılavuzu](GUNCELLEME_v0.10.md) · [Önceki sürümün test raporu](TEST_SONUCLARI_v0.9.md)
