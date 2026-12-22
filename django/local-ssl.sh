#!/bin/sh
set -eu
cd "$(dirname "$0")"
umask 077
mkdir -p ssl
if [ -e ssl/server.key ] || [ -e ssl/server.crt ]; then
    echo "Mevcut sertifika veya anahtarın üzerine yazılmadı." >&2
    exit 1
fi
san='DNS:localhost,IP:127.0.0.1,IP:::1'
for entry in "$@"; do
    san="$san,$entry"
done
openssl req -x509 -newkey rsa:3072 -nodes -days 365 \
    -subj '/CN=localhost' -addext "subjectAltName=$san" \
    -addext 'basicConstraints=critical,CA:FALSE' \
    -addext 'extendedKeyUsage=serverAuth' \
    -keyout ssl/server.key -out ssl/server.crt
chmod 644 ssl/server.crt
