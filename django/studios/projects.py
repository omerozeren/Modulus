"""Sekiz stüdyonun yanındaki projelerin başlangıç ölçütleri. Koordinatör dönem başında Ayarlar ekranından değiştirir."""

LEVELS = ("Bu ölçüte ilişkin çalışma sunulmamış.", "Çalışma var; temel kararlar eksik ya da tutarsız.", None,
          "Kararlar ayrıntılı, tutarlı ve gerekçeli.", "Kararlar eleştirel biçimde geliştirilmiş, özgün ve bütünlüklü.")


def _template(topic, minimum, aim, outcomes, rows):
    return dict(topic=topic, minimum=minimum, aim=aim, outcomes=outcomes, labels=[r[0] for r in rows],
                weights=[r[1] for r in rows], critical=[i for i, r in enumerate(rows) if r[2]],
                desc=[r[3] for r in rows], miak=[[r[4]] for r in rows], evidence=[r[5] for r in rows],
                rubric=[[text or r[3] for text in LEVELS] for r in rows])


PROJECTS = {
    "YU": _template(
        "Yapı uygulama projesi",
        "Bir mimari projeyi taşıyıcı sistem, kabuk ve servis sistemleriyle uyumlu biçimde uygulama projesi ve detay "
        "düzeyine getirir.",
        "Mimari kararların yapım bilgisine dönüştürülmesini; uygulama çizimi, detay ve sistem bütünleştirmesi "
        "becerilerini geliştirmek.",
        ["Mimari projeyi uygulama ölçeğinde geliştirir.", "Taşıyıcı sistemi mimari kararlarla bütünleştirir.",
         "Malzeme ve kabuk detaylarını çözer.", "Çizim standartlarına uygun, eşgüdümlü bir pafta seti hazırlar."],
        [("Proje geliştirme", 15, False, "Mimari kararları uygulama ölçeğinde tutarlı biçimde geliştirir.", "V.2",
          "Uygulama ölçeğinde kat planları, kesitler ve görünüşler."),
         ("Taşıyıcı sistem", 20, True, "Taşıyıcı sistemi mimariyle uyumlu ve doğru yerleştirir.", "IV.2",
          "Aks sistemi, kalıp planı ve taşıyıcı şeması."),
         ("Bina kabuğu ve detay", 20, True, "Kabuk, çatı ve zemin birleşimlerini yapılabilir biçimde detaylandırır.",
          "IV.4", "Sistem kesiti ve nokta detayları."),
         ("Malzeme", 10, False, "Malzemeleri özelliklerine ve kullanım yerlerine uygun seçer.", "IV.4",
          "Mahal listesi ve malzeme lejantı."),
         ("Sistem bütünleştirme", 15, True, "Tesisat, güvenlik ve servis sistemlerini mimariyle çakışmadan yerleştirir.",
          "IV.7", "Şaft, tesisat ve kaçış yollarını gösteren paftalar."),
         ("Çizim ve ölçülendirme", 20, False, "Uygulama çizim standartlarına uygun, ölçülü ve okunaklı paftalar hazırlar.",
          "I.2", "Ölçü, kot, poz ve referansları tamamlanmış pafta seti.")]),
    "RES": _template(
        "Restorasyon projesi",
        "Tarihi bir yapıyı belgeleyip değerlerini ve sorunlarını saptar; koruma ilkelerine uygun müdahale ve yeniden "
        "kullanım önerir.",
        "Kültür varlıklarını belgeleme, değerlendirme ve koruma ilkeleri doğrultusunda müdahale kararı geliştirme "
        "becerisi kazandırmak.",
        ["Tarihi yapıyı doğru biçimde belgeler.", "Dönem ve değer çözümlemesi yapar.",
         "Bozulmaları saptar ve müdahale kararı geliştirir.", "Koruma ilkelerine uygun yeniden kullanım önerir."],
        [("Belgeleme ve rölöve", 20, True, "Yapının mevcut durumunu ölçülü ve güvenilir biçimde belgeler.", "I.3",
          "Rölöve plan, kesit ve görünüşleri; fotoğraf belgelemesi."),
         ("Tarihsel araştırma", 15, False, "Yapıyı dönemi, çevresi ve benzer örneklerle ilişkilendirir.", "II.2",
          "Kaynak taraması ve karşılaştırmalı çözümleme."),
         ("Değer ve sorun çözümlemesi", 15, True, "Yapının değerlerini, dönem eklerini ve bozulmalarını saptar.", "II.3",
          "Dönem, malzeme ve bozulma analiz paftaları."),
         ("Restitüsyon ve koruma yaklaşımı", 15, False, "Restitüsyon ve koruma kararlarını kanıtlara dayandırır.", "II.3",
          "Restitüsyon paftaları ve koruma gerekçesi."),
         ("Müdahale ve yeniden kullanım", 20, True, "Yapıyla uyumlu, en az müdahaleyi gözeten bir kullanım önerir.", "I.4",
          "Restorasyon projesi ve müdahale paftaları."),
         ("Sunum ve çizim", 15, False, "Kararlarını koruma projesi çizim diliyle okunaklı aktarır.", "I.2",
          "Lejantlı pafta seti ve kısa rapor.")]),
}
