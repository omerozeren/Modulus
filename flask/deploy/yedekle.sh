#!/bin/sh
# Günlük yedek (cron örneği: 30 2 * * * /opt/modulus/deploy/yedekle.sh)
set -e
DIR=/var/backups/modulus
mkdir -p "$DIR"
sqlite3 /var/lib/modulus/modulus.db ".backup '$DIR/modulus_$(date +%Y%m%d).db'"
# Veritabanı yedeği öğrenci PDF'lerini içermez: teslimler ve elle yüklenen dosyalar ayrıca yedeklenir.
tar -czf "$DIR/dosyalar_$(date +%Y%m%d).tar.gz" -C /var/lib/modulus dosyalar 2>/dev/null || true
# Öğrenci teslimleri: büyük olduğu için her gece yalnızca yeni/değişen dosyalar kopyalanır.
cd /opt/modulus && python3 app.py --data /var/lib/modulus --dosya-yedegi "$DIR/dosya_yedegi"
find "$DIR" \( -name 'modulus_*.db' -o -name 'dosyalar_*.tar.gz' \) -mtime +60 -delete
