#!/bin/bash
# MODULUS jüri sistemini başlatır (macOS). Çift tıklayın; Terminal penceresini kapatınca sistem durur.
# İlk açılışta macOS "tanımlanmamış geliştirici" uyarısı verirse: dosyaya sağ tıklayıp "Aç"ı seçin.
cd "$(dirname "$0")" || exit 1
export PYTHONUTF8=1
PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.10 veya üstü bulunamadı. https://www.python.org adresinden kurun ve tekrar deneyin."
  read -r -p "Kapatmak için Enter'a basın." _
  exit 1
fi
echo "MODULUS v0.11 açılıyor..."
"$PY" app.py --pilot --lan --open "$@"
echo
echo "MODULUS durdu."
read -r -p "Kapatmak için Enter'a basın." _
