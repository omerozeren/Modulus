# MODULUS v0.12 · Test sonuçları

## Sekiz stüdyo ve 440 öğrenci

**309 otomatik test geçti.** Windows’ta 120,304 saniye süren çalıştırmada hata veya atlanan test yoktu. Yedi yeni test, sürümün dört değişikliğini kapsıyor. Chrome ve v0.11 arşivinden geçiş kontrolleri ayrıca çalıştırıldı.

Bölüm örneğinde 40 yürütücü ve 39 grup kullanıldı. Her stüdyoda 45 yeni gelen ve 10 tekrar alan öğrenci vardı. STD III’te iki yürütücünün ortak grubu 22, diğer üç grup 11’er öğrenci aldı. Diğer yedi stüdyoda beşer grup 11’er öğrenciden oluştu.

| Stüdyo | Grup | Öğrenci sayısı | Tekrar | Yerleşen | Açıkta | Çakışma |
| --- | --- | --- | --- | --- | --- | --- |
| STD III | 4 | 55 | 10 | 55 | 0 | 0 |
| Diğer 7 | 35 | 385 | 70 | 385 | 0 | 0 |
| Bölüm | 39 | 440 | 80 | 440 | 0 | 0 |

Çakışma, önceki yürütücüsüyle tekrar eşleşen öğrenci sayısıdır. Tablo ilk dağılımı gösterir. Ayrıntılı listeler Ornekler klasöründedir.

## Bir stüdyodaki işlem diğerlerini etkiledi mi?

**Kaydetme.** STD III planı kaydedildi. Ardından A grubunun üst sınırı 24’ten 23’e indirildi. Dağılım korundu. Diğer yedi stüdyodaki 385 öğrencinin ve grupların kayıtları aynı kaldı.

**Yeniden dağıtım.** STD III’te bir öğrenci sabitlendi. Seçili stüdyoda bazı atamalar değişti. Sabit öğrencinin grubu ve diğer yedi stüdyonun dağılımı değişmedi. Onaysız yeniden dağıtım ve yanlış kapsamla kesinleştirme reddedildi.

**Kesinleştirme.** Önce STD III’ün 4 grubu ve 55 öğrencisi kaydedildi. STD IV’te kaydetme ve dağıtım, ardından havuz yenileme ve toplu yeniden dağıtım yapıldı. Kalan 7 stüdyo, 35 grup ve 385 öğrenci ayrı onayla kesinleşti.

**Son karşılaştırma.** STD III’ün stüdyo, grup, yürütücü, öğrenci ve jüri kayıtları birebir aynı kaldı. İkinci kesinleştirme kayıt çoğaltmadı. Toplam 8 stüdyo, 39 grup, 440 dönem kaydı ve 1.320 jüri yeri doğrulandı.

## Geçiş ve kayıt güvenliği

**v0.11 verileri.** Önceki ZIP’teki uygulamayla 440 öğrencilik aynı dönemin taslak ve kesinleşmiş iki ayrı kopyası üretildi. v0.12 ile açılıştan sonra iki kopyanın da 36 tablosundaki eski değerler korundu. SQLite bütünlük ve yabancı anahtar denetimlerinde hata çıkmadı. Taslakta sekiz stüdyo düzenlenebilir kaldı. Kesinleşmiş sekiz stüdyo kilitli açıldı.

**Kesinti.** İlk stüdyo kesinleştikten sonra kalanları kaydederken yapay hata verildi. İlk stüdyo korundu, diğer yedi stüdyo için yarım kayıt oluşmadı. Sonraki denemede işlem tamamlandı.

**Kapasite.** 20 kişilik iki grup planı tek gruba indirildi. Kaydetme eski atamaları korudu. Onaydan sonra 12 kişilik gruba sığmayan 8 öğrenci açıkta gösterildi. Ayrı bir senaryoda diğer stüdyonun yürütücüsü seçilmeden ilk stüdyo kesinleşti ve listeye öğrenci eklendi.

## Kullanıcı akışı

**Karne.** Dört adımın özetlerinde sekiz stüdyo göründü. Seçili ayrıntılarda yalnız ilgili stüdyonun öğrencileri yer aldı. Yeniden girişte adım ve kişisel taslak geri geldi. Başka hesap bu taslağı görmedi.

**Tarayıcı.** Yerel Chrome’da 22 öğrenci yapıştırılarak aktarıldı. Yürütücülerin seçimleri adım değiştirip geri gelince korundu. Yeniden dağıtım iptal edildi. Kesinleştirme onayında 1 stüdyo, 2 grup ve 22 öğrenci doğrulandı. Grubum ve yönetici menüsü açıldı. Sol menü daraltıldı. 390 piksel genişlikte sayfa taşması kontrol edildi.

**Yürütücü.** Grubum özetinde ilk durumda dört teslim 0/4 olarak göründü. Dosya yüklendiğinde ilk vize 1/4 oldu. Yarım vize ve final taslağında devam bağlantısının ilgili ekrana gittiği sınandı.

**Kapsam.** Kurgusal kayıtlar kullanıldı. Canlı kurum verileri, macOS ve fiziksel telefon sınanmadı. Testleri tekrarlamak için python -m unittest discover -s tests komutunu kullanın. v0.10 geçiş testi için ilgili arşiv app.py yanında olmalıdır.
