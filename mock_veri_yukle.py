"""Sunum için örnek (mock) verileri gerçek veritabanına yükler.

Sabit sistem yöneticisi (admin / 123456) hesabını hazırlar, ardından iki örnek stüdyo ekler:
  2025–2026 Bahar · Stüdyo II  (bütün notlar girilmiş, hakem kararları var)
  2026–2027 Güz   · Stüdyo III (notların bir kısmı girilmiş)
Her stüdyoda 5 grup, 8 hoca, 80 öğrenci, konuk jüri, örnek dosyalar ve stüdyo koordinatörleri bulunur.
Hiçbir gerçek kişi bilgisi içermez.

Kullanım:
  python mock_veri_yukle.py                      varsayılan veri klasörüne (~/Modulus_Veri) yükler
  python mock_veri_yukle.py --data KLASÖR        belirtilen klasöre yükler
Docker'da (uygulama çalışırken):
  docker compose exec modulus python mock_veri_yukle.py --data /data

Örnek veriler zaten yüklüyse hiçbir şey yapmaz; tekrar çalıştırmak güvenlidir.
"""
import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "vendor"))
sys.path.insert(0, str(HERE))

from werkzeug.security import generate_password_hash  # noqa: E402

from modulus import db as dbm  # noqa: E402
from modulus import demo, service  # noqa: E402

# Sunumda hocaların hesaplarıyla da girilebilsin diye örnek hocalara verilen ortak parola.
TEACHER_PASSWORD = "123456"
MARKER = "mock_data"


def main():
    ap = argparse.ArgumentParser(description="MODULUS örnek veri yükleyici")
    ap.add_argument("--data", default=os.getenv("MODULUS_DATA"), help="veri klasörü (varsayılan ~/Modulus_Veri)")
    a = ap.parse_args()
    data = Path(a.data) if a.data else Path.home() / "Modulus_Veri"
    data.mkdir(parents=True, exist_ok=True)
    path = data / "modulus.db"
    dbm.init(path)
    admin = dbm.ensure_admin(path)

    d = dbm.connect(path)
    try:
        if d.execute("select 1 from meta where key=?", (MARKER,)).fetchone() or \
                d.execute("select 1 from courses where (term, studio) in "
                          "(values('2025–2026 Bahar','II'), ('2026–2027 Güz','III'))").fetchone():
            print("Örnek veriler bu veritabanında zaten var; değişiklik yapılmadı.")
            return
        print("Örnek veriler yükleniyor (biraz sürebilir)...")
        creds = demo.populate(d, admin, data, demo=False)
        pw_hash = generate_password_hash(TEACHER_PASSWORD, method=service.HASH)
        for _, username, _ in creds:
            d.execute("update users set pw_hash=? where username=?", (pw_hash, username))
        d.execute("insert or replace into meta values(?, '1')", (MARKER,))
        dbm.log(d, admin, "örnek veriler yüklendi", f"{len(creds)} hoca hesabı")
        d.commit()
    except Exception:
        d.rollback()
        raise
    finally:
        d.close()

    print(f"\nTamam. Veritabanı: {path}\n")
    print(f"  Sistem yöneticisi : {dbm.ADMIN_USERNAME} / {dbm.ADMIN_PASSWORD}")
    for name, username, _ in creds:
        print(f"  {name:<17} : {username} / {TEACHER_PASSWORD}")


if __name__ == "__main__":
    main()
