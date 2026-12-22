"""v0.6 masaüstü pilotu. Bütün işlemler geçici veri klasöründe yapılır."""
import re
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app
from modulus import db
from werkzeug.security import check_password_hash


def csrf(response):
    return re.search(r'name="csrf" value="([^"]+)"', response.text)[1]


class Pilot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "modulus.db"

    def launch(self, expected_host):
        argv = ["app.py", "--pilot", "--lan", "--data", str(self.root)]
        with patch.object(sys, "argv", argv), patch("waitress.serve") as serve, \
                patch.object(app, "free_port", return_value=8071), patch.object(app, "local_ips", return_value=[]), \
                redirect_stdout(StringIO()):
            app.main()
        self.assertEqual(serve.call_args.kwargs["host"], expected_host)
        return serve.call_args.args[0]

    def login(self, client, password):
        return client.post("/giris", data={"csrf": csrf(client.get("/giris")), "mode": "admin",
                                          "username": "admin", "password": password}, follow_redirects=True)

    def change_from_terminal(self, *answers):
        argv = ["app.py", "--data", str(self.root), "--change-admin-password", "admin"]
        with patch.object(sys, "argv", argv), patch("sys.stdin.isatty", return_value=True), \
                patch("app.getpass", side_effect=answers), patch("waitress.serve") as serve:
            app.main()
            serve.assert_not_called()

    def test_terminal_password_change(self):
        with self.assertRaises(SystemExit):
            self.change_from_terminal()
        self.assertFalse(self.path.exists())
        web = self.launch("127.0.0.1")
        client = web.test_client()
        old = db.LEGACY_ADMIN_PASSWORD
        new = "test-yeni-yonetici-parolasi"
        self.login(client, old)
        for args in [("yanlis",), (old, "kisa"), (old, new, "farkli")]:
            with self.assertRaises(SystemExit):
                self.change_from_terminal(*args)
        self.launch("127.0.0.1")
        self.change_from_terminal(old, new, new)
        with self.assertRaises(SystemExit):
            self.change_from_terminal()
        self.assertEqual(client.get("/", follow_redirects=True).request.path, "/giris")
        restarted = self.launch("0.0.0.0")
        self.assertEqual(self.login(restarted.test_client(), new).request.path, "/")

    def test_only_admin_and_no_data(self):
        web = self.launch("127.0.0.1")
        self.assertFalse((self.root / db.SETUP_FILE).exists())
        self.assertFalse((self.root / "dosyalar").exists())
        with closing(sqlite3.connect(self.path)) as d:
            users = d.execute("select username, role, active, must_change, pw_hash from users").fetchall()
            self.assertEqual(len(users), 1)
            self.assertEqual(users[0][:4], ("admin", "admin", 1, 1))
            self.assertTrue(check_password_hash(users[0][4], "123456"))
            for table, in d.execute("select name from sqlite_master where type='table' and name!='users'"):
                self.assertEqual(d.execute(f"select count(*) from {table}").fetchone()[0], 0, table)
            self.assertEqual(d.execute("pragma integrity_check").fetchone()[0], "ok")
            self.assertFalse(d.execute("pragma foreign_key_check").fetchall())
        c = web.test_client()
        page = c.get("/giris")
        self.assertIn('value="personel" checked', page.text)
        self.assertNotIn('value="ogrenci"', page.text)  # öğrenci kaydı yokken öğrenci girişi gösterilmez
        self.assertNotIn("koordinatör girişi", page.text)
        self.assertNotIn("123456", page.text)
        self.assertIn("hatalı", c.post("/giris", data={"csrf": csrf(page), "uid": "1"}).text)
        self.assertEqual(c.get("/ilk-kurulum").status_code, 302)
        self.assertIn("hatalı", self.login(c, "yanlis").text)
        self.assertEqual(self.login(c, "123456").request.path, "/parola")
        for url in ("/", "/yedek", "/yeni", "/hesaplar"):
            self.assertEqual(c.get(url).location, "/parola")

    def test_first_use_then_restart_preserves_password_and_pilot_data(self):
        web = self.launch("127.0.0.1")
        c = web.test_client()
        change = self.login(c, "123456")
        new = "test-icin-yeni-parola"
        home = c.post("/parola", data={"csrf": csrf(change), "old": "123456", "new": new, "again": new},
                      follow_redirects=True)
        self.assertIn("Henüz stüdyo yok", home.text)
        self.assertIn("Yalnızca sistem yöneticisi <code>admin</code> kayıtlı.", c.get("/hesaplar").text)
        self.assertNotIn("Stüdyo VIII", c.get("/genel").text)
        for path in ("/genel", "/ogrenci", "/miak", "/miak.csv", "/hesaplar", "/koordinatorler",
                     "/kayitlar", "/yedek", "/yeni"):
            self.assertEqual(c.get(path).status_code, 200, path)
        form = {"csrf": csrf(home), "term": "Pilot", "studio": "I", "people": "A;Örnek Yürütücü",
                "students": "001;Test;A", "pass_mark": "50", "diff": "15"}
        for i, weight in enumerate([10, 15, 20, 20, 15, 10, 10]):
            form[f"label{i}"] = f"Ölçüt {i}"
            form[f"w{i}"] = str(weight)
        self.assertIn("yalnızca bir kez", c.post("/yeni", data=form).text)
        again = self.launch("0.0.0.0")
        self.assertEqual(web.jinja_env.globals["instance_id"], again.jinja_env.globals["instance_id"])
        c = again.test_client()
        self.assertIn("hatalı", self.login(c, "123456").text)
        self.assertIn("Stüdyo I", self.login(c, new).text)
        self.assertIn('value="ogrenci"', c.get("/giris").text)
        with closing(sqlite3.connect(self.path)) as d:
            self.assertEqual(d.execute("select number from students").fetchall(), [("001",)])
            self.assertEqual(d.execute("select count(*) from users").fetchone()[0], 2)

    def test_existing_server_setup_is_not_overwritten(self):
        server = app.create_app(self.root)
        again = app.create_app(self.root, pilot=True)
        self.assertEqual(again.config["SETUP_CODE"], server.config["SETUP_CODE"])
        self.assertFalse(db.has_admin(self.path))

    def test_different_installations_keep_browser_drafts_separate(self):
        one = app.create_app(self.root, pilot=True)
        two = app.create_app(self.root / "second", pilot=True)
        self.assertNotEqual(one.jinja_env.globals["instance_id"], two.jinja_env.globals["instance_id"])
        page = one.test_client().get("/giris").text
        self.assertIn(f'data-instance="{one.jinja_env.globals["instance_id"]}"', page)
        self.assertNotIn(one.secret_key, page)
        js = (app.HERE / "static" / "score.js").read_text(encoding="utf-8")
        self.assertIn("g${gidOf(m)}:db${document.body.dataset.instance}", js)

    def test_no_demo_with_pilot_or_selected_database(self):
        with self.assertRaises(ValueError):
            app.create_app(self.root, demo=True, pilot=True)
        with patch.object(sys, "argv", ["app.py", "--demo", "--data", str(self.root)]), \
                patch.object(sys, "stderr", StringIO()), self.assertRaises(SystemExit):
            app.main()
        self.assertFalse(self.path.exists())
