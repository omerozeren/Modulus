"""MODULUS · mimarlık stüdyoları için jüri değerlendirme sistemi.

Kullanım:
  python app.py --demo          örnek verilerle dener (parola sorulmaz)
  python app.py                 gerçek kullanım (sistem yöneticisi: admin / 123456, kodda sabit)
  python app.py --lan           aynı ağdaki hocalar da erişebilir
Seçenekler: --port 8080  --data KLASÖR  --open (tarayıcıyı açar)
"""
import argparse
import os
import socket
import sys
import threading
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "vendor"))
sys.path.insert(0, str(HERE))

from modulus.web import create_app  # noqa: E402


def local_ips():
    out = set()
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if not ip.startswith("127."):
                out.add(ip)
    except OSError:
        pass
    return sorted(out)


def free_port(start: int) -> int:
    """İstenen adres meşgulse (ör. eski bir sürüm hâlâ açıksa) sıradaki boş adresi kullanır."""
    for port in range(start, start + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                print(f"{port} numaralı adres kullanımda (büyük olasılıkla eski bir MODULUS penceresi açık); "
                      f"{port + 1} deneniyor.")
    return start


def main():
    ap = argparse.ArgumentParser(description="MODULUS jüri sistemi")
    ap.add_argument("--demo", action="store_true", help="örnek verilerle deneme kipi")
    ap.add_argument("--lan", action="store_true", help="aynı ağdan erişime aç")
    ap.add_argument("--port", type=int, default=int(os.getenv("PORT", "0")) or None)
    ap.add_argument("--data", default=os.getenv("MODULUS_DATA"))
    ap.add_argument("--open", action="store_true", help="tarayıcıyı aç")
    a = ap.parse_args()
    if a.demo:
        from modulus import demo
    # Her sürümün deneme verisi ayrı klasörde durur: eski bir sürüm açık kalsa bile dosyalar çakışmaz.
    data = Path(a.data) if a.data else Path.home() / (f"Modulus_Deneme_{demo.DEMO_VERSION}" if a.demo else "Modulus_Veri")
    port = free_port(a.port or (8070 if a.demo else 8071))
    if a.demo and (data / "modulus.db").exists() and not demo.is_current(data / "modulus.db"):
        print("Uyarı: bu klasördeki deneme verileri başka bir sürüme ait.")
    app = create_app(data, demo=a.demo)
    if a.demo:
        demo.seed(app.config["DB"], data)
    else:
        from modulus import db as dbm
        dbm.ensure_admin(app.config["DB"])
        print(f"Sistem yöneticisi: kullanıcı adı '{dbm.ADMIN_USERNAME}', parola '{dbm.ADMIN_PASSWORD}'")
    host = "0.0.0.0" if a.lan else os.getenv("HOST", "127.0.0.1")
    url = f"http://127.0.0.1:{port}"
    print(f"\nMODULUS çalışıyor: {url}")
    print(f"Veriler: {data}")
    if a.lan:
        for ip in local_ips():
            print(f"Aynı ağdaki hocalar için: http://{ip}:{port}")
    print("Kapatmak için bu pencereyi kapatın.\n", flush=True)
    if a.open:
        threading.Timer(1.2, webbrowser.open, args=[url]).start()
    from waitress import serve
    serve(app, host=host, port=port, threads=8)


if __name__ == "__main__":
    main()
