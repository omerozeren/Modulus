**Konu:** Mimarlık Bölümü stüdyo jüri değerlendirme sistemi için sunucu talebi

Sayın Bilgi İşlem Daire Başkanlığı,

Bölümümüzde mimari proje stüdyolarının final jürilerinde, değerlendirmenin hocalar arasında tutarlı ve denetlenebilir olması amacıyla "MODULUS" adlı bir web uygulamasının pilot uygulamasını başlatmak istiyoruz. Uygulama MiAK akreditasyon süreci için de kanıt üretecektir.

Uygulama için talebimiz şunlardır:

1. Bir Linux sanal sunucu: 1 çekirdek, 1 GB bellek, en az 50 GB disk (stüdyo dosyaları ve MiAK arşivi için).
2. `juri.mimarlik.ktun.edu.tr` benzeri bir alt alan adı ve SSL sertifikası.
3. Kurulumun ekteki "SUNUCU_KURULUMU.md" belgesine göre yapılması ve günlük yedek alınması.

Uygulamanın teknik özellikleri:

- Python ile yazılmıştır ve ek paket kurulumu gerektirmez.
- Veriler kurum sunucusunda tek bir dosyada tutulur; dış bir servise veri gönderilmez.
- Öğrenci verisi olarak yalnızca öğrenci numarası, ad soyad, jüri puanları ve MiAK örnek proje dosyaları işlenir.

Pilot uygulamanın 2026–2027 Bahar döneminde Stüdyo III'te başlaması planlanmaktadır.

Gereğini arz ederim.

[Ad Soyad, unvan]
Mimarlık Bölümü, MiAK Koordinatörü
[Tarih]

**Ek:** MODULUS kurulum paketi ve SUNUCU_KURULUMU.md
