"""Sunum için örnek (mock) verileri AYRI bir veri klasörüne yükler; gerçek verilerle karışmaz.

Sekiz stüdyo (I–VIII), genel koordinatör, stüdyo koordinatörleri, hakemler, konuk jüri, örnek notlar, hakemde bekleyen
projeler ve dosyalar oluşturur. Hiçbir gerçek kişi bilgisi içermez.

Kullanım:
  python mock_veri_yukle.py                      ~/Modulus_Sunum klasörüne yükler
  python mock_veri_yukle.py --data KLASÖR        belirtilen (boş) klasöre yükler
Ardından:
  python app.py --data ~/Modulus_Sunum           sunum verisiyle açar (gerçek veri klasörü ~/Modulus_Veri ayrıdır)

Klasörde zaten kullanıcı varsa hiçbir şey yapmaz: gerçek bir veritabanına örnek veri eklenmez.
"""
import argparse
import os
import secrets
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "vendor"))
sys.path.insert(0, str(HERE))

from werkzeug.security import generate_password_hash  # noqa: E402

from modulus import db as dbm  # noqa: E402
from modulus import demo, service  # noqa: E402

MARKER = "mock_data"


def main():
    ap = argparse.ArgumentParser(description="MODULUS örnek veri yükleyici")
    ap.add_argument("--data", default=os.getenv("MODULUS_SUNUM"), help="veri klasörü (varsayılan ~/Modulus_Sunum)")
    a = ap.parse_args()
    data = Path(a.data) if a.data else Path.home() / "Modulus_Sunum"
    if data.resolve() == (Path.home() / "Modulus_Veri").resolve():
        sys.exit("Örnek veriler gerçek veri klasörüne (~/Modulus_Veri) yüklenmez. Başka bir klasör seçin.")
    data.mkdir(parents=True, exist_ok=True)
    path = data / "modulus.db"
    dbm.init(path)
    d = dbm.connect(path)
    try:
        if d.execute("select 1 from users").fetchone():
            print("Bu klasörde zaten kullanıcılar var; örnek veri eklenmedi (gerçek veriyle karışmasın diye).")
            return
        print("Örnek veriler yükleniyor...")
        admin_pw = secrets.token_urlsafe(9)
        d.execute("insert into users(username,name,role,pw_hash) values('admin','Sistem Yöneticisi','admin',?)",
                  (generate_password_hash(admin_pw, method=service.HASH),))
        admin = d.execute("select id from users where username='admin'").fetchone()[0]
        creds = demo.populate(d, admin, data, demo=False)
        # Sunumda hesaplar arası geçiş kolay olsun diye bütün örnek hesaplara aynı (rastgele) parola verilir.
        shared = secrets.token_urlsafe(6)
        pw_hash = generate_password_hash(shared, method=service.HASH)
        for _, username, _ in creds:
            d.execute("update users set pw_hash=? where username=?", (pw_hash, username))
        d.execute("insert or replace into meta values(?, '1')", (MARKER,))
        dbm.log(d, admin, "örnek veriler yüklendi", f"{len(creds)} hesap")
        d.commit()
    except Exception:
        d.rollback()
        raise
    finally:
        d.close()

    print(f"\nTamam. Sunum veritabanı: {path}\n")
    print(f"  Sistem yöneticisi : admin / {admin_pw}")
    print(f"  Diğer bütün örnek hesaplar için ortak parola: {shared}")
    for name, username, _ in creds:
        print(f"  {name:<20} : {username}")
    print(f"\nAçmak için: python app.py --data \"{data}\"")


if __name__ == "__main__":
    main()
