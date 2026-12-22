# MODULUS v0.12 · sunucu kurulumu (Bilgi İşlem için)

Sunucuda aşağıdaki hizmeti veya Docker kurulumunu kullanın. Masaüstüne özel `--pilot` seçeneğini sunucu komutuna eklemeyin. Yeni sunucu kurulumu yöneticiyi tek kullanımlık kodla oluşturur.

Bu kurulumdan sonra bütün hocalar tek bir adresten (örneğin `https://juri.mimarlik.ktun.edu.tr`) bilgisayar, tablet ya da telefonla girer. Hiçbir hocanın bilgisayarına kurulum yapılmaz.

## Gereksinimler

- Linux sunucu ya da sanal makine. 2 çekirdek ve 2 GB bellek yeterlidir; yüklemeler belleğe alınmadan diske yazılır. Öğrenciler dönemde 4 PDF teslim eder: 100 öğrenci × 4 × 30 MB ≈ 12 GB/dönem. Sekiz stüdyo ve birkaç yıl için **en az 500 GB** ayrı disk ya da NAS önerilir. PDF klasörü `--storage` veya `MODULUS_STORAGE` ile ayrı diske alınabilir; bu durumda klasörü `modulus.service` içindeki `ReadWritePaths` satırına ekleyin.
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
sudo cp -r Modulus/flask/. /opt/modulus/
sudo cp /opt/modulus/deploy/modulus.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now modulus
sudo cat /var/lib/modulus/KURULUM_KODU.txt        # ilk sistem yöneticisi hesabı için tek kullanımlık kod
```

**nginx:** `deploy/nginx-modulus.conf` dosyasını alan adı ve sertifika yollarına göre düzenleyip etkinleştirin. Uygulama yalnızca `127.0.0.1:8071` adresini dinler; dışarıya yalnızca HTTPS açılır.

**Yedek:** `deploy/yedekle.sh` dosyasını günlük bir cron görevine ekleyin. Betik veritabanını, elle yüklenen dosyaları ve öğrenci PDF teslimlerini (artımlı) yedekler. **Veritabanı yedeği öğrenci projelerini içermez;** PDF'ler ayrı yedeklenir. Sistem yöneticisi ekrandan "Veritabanı yedeği" ve "Dosya yedeği" indirebilir.

**Yükleme sınırı:** nginx `client_max_body_size` değeri yönetici ekranındaki PDF sınırından (varsayılan 100 MB) büyük olmalıdır; örnek yapılandırmada 110 MB'tır.

**Sağlık kontrolü:** `https://<adres>/saglik` adresi `{"durum": "çalışıyor"}` döndürür.

**Güncelleme** öncesinde veri klasörünü yedekleyin. `/opt/modulus` altındaki uygulama dosyalarını yeni sürümle değiştirip `sudo systemctl restart modulus` çalıştırın. Şema kendiliğinden güncellenir. Mevcut kayıtlar ve kesinleşmiş notlar korunur. Boş bir pilot için ayrı bir veri klasörü seçin.

**Docker** kullanıyorsanız `Modulus` klasöründe `docker compose up -d --build` çalıştırın. Yeni veri biriminde kurulum kodunu `docker compose logs modulus` çıktısında veya konteynerdeki `/data/KURULUM_KODU.txt` dosyasında bulabilirsiniz. Mevcut veri birimi sonraki açılışlarda korunur.

## Güvenlik notları

- **Parolalar:** PBKDF2-SHA256 ile (600.000 tur) saklanır. Hatalı girişler sınırlanır: aynı IP adresinden 5 dakikada en çok 10 deneme yapılabilir. Öğrenci girişinde sınır numara başına 15 dakikada 6 denemedir (okul ağındaki ortak IP'ler için IP sınırı 200).
- **Proje dosyaları:** Diskte rastgele adlarla saklanır, doğrudan web adresi yoktur. Her açılışta öğrenci, grup, görev ve atama yetkisi sunucuda denetlenir; başka öğrencinin dosyası için adres değiştirmek 404 döndürür. Yüklenen dosyanın PDF olduğu sunucuda kontrol edilir.
- **Oturum ve istek güvenliği:** Formlarda CSRF koruması vardır. Oturum çerezi HttpOnly ve SameSite ayarlıdır; `MODULUS_HTTPS=1` ile yalnızca HTTPS üzerinden gönderilir.
- **İlk kurulum:** Yalnızca sunucu dosyasındaki tek kullanımlık kodla yapılabilir.
- **Kamuya açık sergi (v0.9):** `/sergi` ve `/sergi/g/…` adresleri girişsiz açılır; yalnızca yönetici ya da genel koordinatörün yayımladığı dönemlerin önizleme görsellerini ve künyelerini verir (öğrenci numarası, not, jüri bilgisi ve orijinal PDF yok). Kurulumda yayında sergi yoktur. Sergi görselleri 1 gün önbelleğe alınabilir; diğer bütün sayfalar `no-store` ile gönderilir. Uygulama kendi içerik güvenliği başlıklarını gönderir; nginx tarafında ek bir ayar gerekmez. Sergiyi yalnızca kurum içine açmak isterseniz nginx'te `location /sergi` için IP kısıtı ekleyebilirsiniz.
- **Kayıt:** Her görüş, karar, vize girişi ve ayar değişikliği işlem kaydına yazılır.
- **Dışarıya veri yok:** Uygulama dış bir servise veri göndermez. Classroom'a yalnızca hocanın tarayıcısındaki bağlantıyla gidilir.

## Kurumsal giriş (isteğe bağlı, sonraki sürüm)

Hocaların üniversite hesabıyla girmesi istenirse, LDAP ya da kurumun kimlik doğrulama sistemi (SAML veya OpenID Connect) bağlanabilir. Bunun için Bilgi İşlem'in bağlantı bilgilerini paylaşması gerekir.
