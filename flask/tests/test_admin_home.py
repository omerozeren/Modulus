import unittest
from unittest.mock import patch

from test_mock import Mock
from modulus import service
from modulus.web import create_app


class AdminHome(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self)
        self.client = self.m.client(self.m.admin)
        self.m.d.execute("update courses set closed=1")
        self.m.d.commit()

    def page(self, url, expected):
        with patch.object(service, "course_results", wraps=service.course_results) as results:
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertCountEqual([call.args[1]["id"] for call in results.call_args_list], expected)
        return response.text

    def add_open_course(self):
        cid = self.m.d.execute("insert into courses(term,studio,criteria) "
                               "select '2028 Bahar','I',criteria from courses").lastrowid
        self.m.d.commit()
        return cid

    def test_closed_only_keeps_archive(self):
        home = self.page("/", [])
        self.assertNotIn("Henüz stüdyo yok", home)
        self.assertIn("Stüdyoları aç", home)
        archive = self.page("/?studios=1", [self.m.cid])
        self.assertIn("2027 Güz", archive)
        self.assertIn("16 öğrenci", archive)

    def test_only_open_courses_count(self):
        cid = self.add_open_course()
        home = self.page("/", [cid])
        self.assertIn('class="n">1</div><div class="l">Açık stüdyo', home)
        self.assertIn('class="n">0</div><div class="l">Eksik değerlendirme', home)
        self.assertNotIn("2027 Güz", home)

    def test_filter_includes_closed_courses(self):
        self.add_open_course()
        page = self.page("/?studios=1&s=III", [self.m.cid])
        self.assertIn("2027 Güz", page)
        self.assertNotIn("2028 Bahar", page)

    def test_empty_filter(self):
        page = self.page("/?studios=1&s=II", [])
        self.assertIn("Bu stüdyoda henüz dönem açılmadı", page)
        self.assertNotIn("Henüz stüdyo yok", page)

    def test_first_setup(self):
        import tempfile
        from pathlib import Path
        from test_mock import tok
        from modulus import db
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(Path(tmp), demo=True)
            d = db.connect(app.config["DB"])
            d.execute("insert into users(username,name,role) values('a','Admin','admin')")
            d.commit()
            d.close()
            client = app.test_client()
            client.post("/giris", data={"csrf": tok(client.get("/giris").text), "uid": 1})
            for url in ("/", "/?studios=1"):
                self.assertIn("Henüz stüdyo yok", client.get(url).text)
