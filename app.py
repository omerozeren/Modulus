"""MODULUS · mimarlık stüdyoları için jüri değerlendirme sistemi.

Kullanım:
  python app.py --pilot --open  masaüstü pilotu (ilk açılışta yalnızca yönetici)
  python app.py --data KLASÖR   sunucu kurulumu (yeni veritabanında tek kullanımlık kod)
  python app.py --pilot --lan   parola değişiminden sonra aynı ağa açar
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
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--pilot", action="store_true", help="yeni masaüstü kurulumunda admin hesabını hazırla")
    ap.set_defaults(demo=False)
    if (HERE / "modulus" / "demo.py").is_file():
        mode.add_argument("--demo", action="store_true", help="ayrı klasörde yerel deneme kipi")
    ap.add_argument("--lan", action="store_true", help="aynı ağdan erişime aç")
    ap.add_argument("--port", type=int, default=int(os.getenv("PORT", "0")) or None)
    ap.add_argument("--data")
    ap.add_argument("--open", action="store_true", help="tarayıcıyı aç")
    a = ap.parse_args()
    if a.demo:
        from modulus import demo
        if a.data or a.lan:
            ap.error("Deneme kipi yalnızca kendi klasöründe ve bu bilgisayarda çalışır.")
        data = Path.home() / f"Modulus_Deneme_{demo.DEMO_VERSION}"
        if (data / "modulus.db").exists() and not demo.is_current(data / "modulus.db"):
            ap.error("Deneme klasöründe farklı bir veritabanı var.")
        app = create_app(data, demo=True)
        demo.seed(app.config["DB"], data)
    else:
        data = Path(a.data or os.getenv("MODULUS_DATA") or Path.home() / "Modulus_Veri")
        app = create_app(data, pilot=a.pilot)
    if app.config.get("SETUP_CODE"):
        from modulus import db as dbm
        print("Henüz sistem yöneticisi yok. Tarayıcıda açılan 'İlk kurulum' sayfasına şu kodu yazın:")
        print(f"   Kurulum kodu: {app.config['SETUP_CODE']}")
        print(f"   (Kod ayrıca {data / dbm.SETUP_FILE} dosyasında; kullanılınca silinir.)")
    port = free_port(a.port or (8070 if a.demo else 8071))
    host = "0.0.0.0" if a.lan else os.getenv("HOST", "127.0.0.1")
    if a.demo or app.config.get("INITIAL_PASSWORD"):
        host = "127.0.0.1"
    if app.config.get("INITIAL_PASSWORD"):
        print("İlk giriş yalnızca bu bilgisayardan yapılabilir. Parolayı değiştirin.")
        print("Aynı ağdan erişim için ardından MODULUS'u yeniden başlatın.")
    url = f"http://127.0.0.1:{port}"
    print(f"\nMODULUS v0.7 çalışıyor: {url}")
    print(f"Veriler: {data}")
    if a.lan and host == "0.0.0.0":
        for ip in local_ips():
            print(f"Aynı ağdaki hocalar için: http://{ip}:{port}")
    print("Kapatmak için bu pencereyi kapatın.\n", flush=True)
    if a.open:
        threading.Timer(1.2, webbrowser.open, args=[url]).start()
    from waitress import serve
    serve(app, host=host, port=port, threads=8)


if __name__ == "__main__":
    main()
