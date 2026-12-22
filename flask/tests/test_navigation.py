import unittest
from urllib.parse import parse_qs, urlsplit

import test_v11 as prior
from test_mock import Mock, levels


class AdminNavigation(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self)
        self.client = self.m.client(self.m.admin)

    def test_status_cards_show_matching_students_only(self):
        m = self.m
        first, second = m.enrollments()[:2]
        m.score(first["id"], levels(3), levels(1), levels(1))
        home = self.client.get("/").text
        for status, included, excluded in (("Eksik", second, first), ("Hakemde", first, second)):
            url = f"/?durum={status}"
            self.assertIn(f'href="{url}#bekleyen"', home)
            page = self.client.get(url).text
            self.assertIn(included["number"], page)
            self.assertNotIn(excluded["number"], page)
            self.assertIn(f'/studyo/{m.cid}?durum={status}#liste', page)

    def test_closed_studio_excluded_from_open_view_and_status(self):
        self.m.d.execute("update courses set closed=1")
        self.m.d.commit()
        self.assertIn("2027 Güz", self.client.get("/?studios=1").text)
        self.assertNotIn("2027 Güz", self.client.get("/?studios=1&open=1").text)
        self.assertIn("Bu durumda bekleyen proje yok", self.client.get("/?durum=Eksik").text)

    def test_submission_filters_survive_changes_and_post(self):
        m = self.m
        e = m.enrollments("A")[0]
        base = f"/studyo/{m.cid}/teslimler"
        url = f'{base}?grup={e["group_id"]}&tur=final&eksik=1'
        page = self.client.get(url).text
        self.assertIn('name="eksik" value="1"', page)
        self.assertIn(f'{base}?tur=vize1&amp;eksik=1&amp;grup={e["group_id"]}', page)
        self.assertIn(f'action="{base}?tur=final&amp;eksik=1&amp;grup={e["group_id"]}"', page)
        result = m.post(self.client, url, dict(act="extension", eid=e["id"], kind="final",
                                               due="", reason="test", back=f'e{e["id"]}'), page=url)
        self.assertEqual(parse_qs(urlsplit(result.location).query), parse_qs(urlsplit(url).query))
        self.assertEqual(urlsplit(result.location).fragment, f'e{e["id"]}')


class KarneNavigation(unittest.TestCase):
    setUp = prior.Flow.setUp
    post = prior.Flow.post
    import_data = prior.Flow.import_data
    plan = prior.Flow.plan

    def test_edit_close_save_and_resume_keep_filter(self):
        plan = self.plan()
        sid = next(r["sid"] for r in plan["rows"] if r["studio"] == "I")
        url = f"/karne?tab=dagitim&plan={self.pid}&studio=I&filter=pin"
        page = self.c.get(f"{url}&edit={sid}").text
        self.assertIn('filter=pin#liste">Kapat', page)
        result = self.post("pin", path=url, sid=sid, back_s="I")
        self.assertIn("filter=pin", result.location)
        self.assertIn('name="back_filter" value="pin"', self.c.get("/karne").text)
