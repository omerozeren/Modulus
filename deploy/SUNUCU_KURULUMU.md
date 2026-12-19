# MODULUS v0.7 · sunucu kurulumu (Bilgi İşlem için)

Sunucuda aşağıdaki hizmeti veya Docker kurulumunu kullanın. Masaüstüne özel `--pilot` seçeneğini sunucu komutuna eklemeyin. Yeni sunucu kurulumu yöneticiyi tek kullanımlık kodla oluşturur.

Bu kurulumdan sonra bütün hocalar tek bir adresten (örneğin `https://juri.mimarlik.ktun.edu.tr`) bilgisayar, tablet ya da telefonla girer. Hiçbir hocanın bilgisayarına kurulum yapılmaz.

## Gereksinimler

- Linux sunucu ya da sanal makine. 1 çekirdek ve 1 GB bellek yeterlidir. Disk için en az 50 GB önerilir, çünkü paftalar ve süreç dosyaları sunucuda saklanır.
- Python 3.10 veya üstü. Ek paket gerekmez; kütüphaneler `vendor/` klasöründedir.
- Kurum alan adı altında bir alt alan adı ve SSL sertifikası.
- Veriler tek bir SQLite dosyasında tutulur ve kurum sunucusunda, Türkiye'de kalır (KVKK).

## Docker'da ilk giriş parolasını değiştirme

Güncellemeden sonra günlükte “İlk giriş yalnızca bu bilgisayardan yapılabilir” uyarısı varsa uygulama yalnızca konteyner içinden erişilebilir. Mevcut veri birimini koruyun. Compose dosyasının bulunduğu dizinde çalıştırın.

```sh
docker compose up -d --build
docker compose exec modulus python app.py --data /data --change-admin-password admin
```

CasaOS'ta güncel imajı kullanıyorsanız konteyner terminalinde doğrudan `python app.py --data /data --change-admin-password admin` çalıştırın. Kullanıcı adınız farklıysa sondaki `admin` değerini değiştirin.

Mevcut parolanızı ve en az 12 karakterlik yeni parolanızı girin. Terminal parolaları göstermez. Yeni parolayı tekrar girip başarı mesajını bekleyin. İşlem ilgili yöneticinin açık oturumlarını kapatır. Birden fazla etkin yönetici için parola değişikliği gerekiyorsa her biri için tekrarlayın.

Ardından CasaOS'tan konteyneri yeniden başlatın veya `docker compose restart modulus` çalıştırın. Compose varsayılan olarak 8071 portunu tüm ağ arayüzlerinde yayımlar. İnternete doğrudan HTTP erişimini kapalı tutun.

## systemd ile kurulum

```sh
sudo useradd -r -s /usr/sbin/nologin modulus
sudo mkdir -p /opt/modulus /var/lib/modulus && sudo chown modulus: /var/lib/modulus
sudo cp -r Modulus/. /opt/modulus/
sudo cp /opt/modulus/deploy/modulus.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now modulus
sudo cat /var/lib/modulus/KURULUM_KODU.txt        # ilk sistem yöneticisi hesabı için tek kullanımlık kod
```

**nginx:** `deploy/nginx-modulus.conf` dosyasını alan adı ve sertifika yollarına göre düzenleyip etkinleştirin. Uygulama yalnızca `127.0.0.1:8071` adresini dinler; dışarıya yalnızca HTTPS açılır.

**Yedek:** `deploy/yedekle.sh` dosyasını günlük bir cron görevine ekleyin. Betik veritabanını ve yüklenen dosyaları yedekler; yedekler 60 gün saklanır. Sistem yöneticisi ekrandaki "Yedek indir" ile de anlık yedek alabilir.

**Sağlık kontrolü:** `https://<adres>/saglik` adresi `{"durum": "çalışıyor"}` döndürür.

**Güncelleme** öncesinde veri klasörünü yedekleyin. `/opt/modulus` altındaki uygulama dosyalarını yeni sürümle değiştirip `sudo systemctl restart modulus` çalıştırın. Şema kendiliğinden güncellenir. Mevcut kayıtlar ve kesinleşmiş notlar korunur. Boş bir pilot için ayrı bir veri klasörü seçin.

**Docker** kullanıyorsanız `Modulus` klasöründe `docker compose up -d --build` çalıştırın. Yeni veri biriminde kurulum kodunu `docker compose logs modulus` çıktısında veya konteynerdeki `/data/KURULUM_KODU.txt` dosyasında bulabilirsiniz. Mevcut veri birimi sonraki açılışlarda korunur.

## Güvenlik notları

- **Parolalar:** PBKDF2-SHA256 ile (600.000 tur) saklanır. Hatalı girişler sınırlanır: aynı IP adresinden 5 dakikada en çok 10 deneme yapılabilir.
- **Oturum ve istek güvenliği:** Formlarda CSRF koruması vardır. Oturum çerezi HttpOnly ve SameSite ayarlıdır; `MODULUS_HTTPS=1` ile yalnızca HTTPS üzerinden gönderilir.
- **İlk kurulum:** Yalnızca sunucu dosyasındaki tek kullanımlık kodla yapılabilir.
- **Kayıt:** Her görüş, karar, vize girişi ve ayar değişikliği işlem kaydına yazılır.
- **Dışarıya veri yok:** Uygulama dış bir servise veri göndermez. Classroom'a yalnızca hocanın tarayıcısındaki bağlantıyla gidilir.

## Kurumsal giriş (isteğe bağlı, sonraki sürüm)

Hocaların üniversite hesabıyla girmesi istenirse, LDAP ya da kurumun kimlik doğrulama sistemi (SAML veya OpenID Connect) bağlanabilir. Bunun için Bilgi İşlem'in bağlantı bilgilerini paylaşması gerekir.
