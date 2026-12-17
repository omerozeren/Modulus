#!/bin/sh
# Günlük yedek (cron örneği: 30 2 * * * /opt/modulus/deploy/yedekle.sh)
set -e
DIR=/var/backups/modulus
mkdir -p "$DIR"
sqlite3 /var/lib/modulus/modulus.db ".backup '$DIR/modulus_$(date +%Y%m%d).db'"
tar -czf "$DIR/dosyalar_$(date +%Y%m%d).tar.gz" -C /var/lib/modulus dosyalar 2>/dev/null || true
find "$DIR" \( -name 'modulus_*.db' -o -name 'dosyalar_*.tar.gz' \) -mtime +60 -delete
