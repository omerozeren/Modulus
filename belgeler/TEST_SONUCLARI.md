# MODULUS v0.11 · Test sonuçları

## Bölüm ölçeğinde dağıtım

Windows üzerinde 302 otomatik test 122,080 saniyede geçti. Başarısız veya atlanan test yok. Bu sayıya Karne modülüne özel 17 test dahil. Chrome kontrolü ayrıca yapıldı.

440 kurgusal öğrenci sekiz stüdyoya yerleşti. Her stüdyoda 45 yeni gelen ve 10 tekrar alan öğrenci vardı. 40 farklı yürütücü 39 grupta görev aldı. Kapasite aşımı, açıkta kalan öğrenci ve geçmiş yürütücüyle yeniden eşleşme görülmedi.

| Stüdyo | Grup | Öğrenci sayıları | Tekrar | En düşük | En yüksek | Çakışma |
| --- | --- | --- | --- | --- | --- | --- |
| STD I | 5 | 11 + 11 + 11 + 11 + 11 | 10 | 40,00 | 40,50 | 0 |
| STD II | 5 | 11 + 11 + 11 + 11 + 11 | 10 | 69,82 | 70,00 | 0 |
| STD III | 4 | 22 + 11 + 11 + 11 | 10 | 69,91 | 69,91 | 0 |
| STD IV | 5 | 11 + 11 + 11 + 11 + 11 | 10 | 69,91 | 69,91 | 0 |
| STD V | 5 | 11 + 11 + 11 + 11 + 11 | 10 | 69,64 | 70,09 | 0 |
| STD VI | 5 | 11 + 11 + 11 + 11 + 11 | 10 | 69,82 | 70,00 | 0 |
| STD VII | 5 | 11 + 11 + 11 + 11 + 11 | 10 | 69,73 | 70,18 | 0 |
| STD VIII | 5 | 11 + 11 + 11 + 11 + 11 | 10 | 69,82 | 70,00 | 0 |

En düşük ve en yüksek değerler, grupların önceki puan ortalamalarıdır. Çakışma, daha önceki bir yürütücüyle tekrar eşleşen öğrenci sayısıdır. STD I’de 45 yeni kaydın geçmişi yoktu. Her grubun ortalaması yalnız puanı bulunan iki tekrar öğrencisinden hesaplandı.

## STD III için harf dağılımı

| Grup | Kişi | Ort. | AA | BA | BB | CB | CC | FF | Tekrar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A | 22 | 69,91 | 3 | 4 | 4 | 4 | 3 | 4 | 4 |
| B | 11 | 69,91 | 2 | 1 | 2 | 2 | 2 | 2 | 2 |
| C | 11 | 69,91 | 2 | 2 | 1 | 2 | 2 | 2 | 2 |
| D | 11 | 69,91 | 2 | 2 | 2 | 1 | 2 | 2 | 2 |

A grubunun iki yürütücüsü ve 24 kişilik kapasitesi vardı. Diğer üç grubun her biri en çok 12 kişilikti. Tekrar sütunu aynı öğrencileri ayrıca sayar. Sekiz stüdyonun her birinde grup büyüklüğü, tekrar ve harf dağılımı denetimleri geçti.

Dağıtım adımı bu örnekte 0,123 saniye sürdü. Aktarım ve kesinleştirme süreye dahil edilmedi. Eşdeğer seçenekleri aynı sırayla sınamak için örnekte sabit başlangıç değerleri kullanıldı. Puan ortalamaları yerel değişimlerle iyileştirilir. Her veri kümesinde mutlak en iyi ortalama farkı garanti edilmez.

## Kapasite ve yürütücü geçmişi

**Kısıtlı kadro.** İkinci 440 kişilik denemede her stüdyoda aynı beş yürütücü yıllar boyunca görev aldı. STD V’te 10, STD VI, VII ve VIII’de 55’er öğrenci tüm seçeneklerle daha önce çalışmıştı. Zorunlu tekrar sayısı 175 oldu. Açıkta kalan olmadı.

**Grup sayıları.** 13 kişi 7 + 6, 25 kişi 9 + 8 + 8, 38 kişi 10 + 10 + 9 + 9 dağıldı. 80 kişi için yedi grup önerildi. Sekiz grup seçildiğinde her biri 10 öğrenci aldı. Üç, iki ve bir yürütücülü gruplarda 66 öğrenci 33 + 22 + 11 yerleşti.

**Sınırlamalar.** 12 kişilik tek gruba 13 öğrenci verilince biri açıkta kaldı. Kapasiteyi aşan sabitler reddedildi. Ortak ve önceki yürütücüler, birden fazla başarısızlık, sabitleme, takas ve yeniden dağıtım sınandı. 60 öğrencinin 12’si tekrar alırken altı gruba ikişer tekrar öğrencisi yerleşti.

## Kayıtlar, yetkiler ve kullanım

**Veri güvenliği.** Zorlanan hata sonrası yarım kayıt kalmadı. Yeniden kesinleştirme kayıt çoğaltmadı. Yeni öğrenci ekleme, taşıma, pasifleştirme, yeniden açma ve grup düzeltme sınandı. Dört teslim alanı ve yüklenen dosya bağlantısı korundu. Notu olan öğrencinin çelişkili taşıması engellendi. 440 öğrenci için 1.320 bağımsız jüri yeri atamasız kaldı.

**Geçiş.** v0.10 deneme veritabanı yeni sürümle iki kez açıldı. Önceki tablolardaki tüm eski değerler, 170 öğrenci ve 250 dönem kaydı korundu. Bütünlük ve yabancı anahtar kontrolleri geçti. Yeniden test için MODULUS_v0.10.zip dosyasını app.py yanına koyun ve python -m unittest discover -s tests komutunu çalıştırın.

**Erişim ve aktarım.** Yeni görev sınırlarına uyarlanan testlerle yetkisiz erişim ve görev iptali kontrol edildi. Jüri, değerlendirme, MİAK, teslim, gelişim, sergi ve bülten testleri geçti. Üç XLSX şablonunda 00231001 korundu. Duyuru Excel’inde yalnızca stüdyo, grup, numara, ad ve yürütücüler vardı.

**Tarayıcı.** Chrome’da 1366 × 800 boyutunda personel girişinden sonra 22 öğrenci Excel biçiminde yapıştırıldı. Önizleme, kayıt, dönem, iki yürütücü, 11 + 11 dağıtım ve kesin liste doğrulandı. JavaScript çalışma hatası görülmedi.

**Kapsam.** Geçici veritabanları kullanıldı. Canlı OBS, kurum sunucusu, gerçek kayıtlar, macOS ve masaüstü Excel uygulaması sınanmadı. Örnek Excel ve PDF raporları Ornekler klasöründedir.
