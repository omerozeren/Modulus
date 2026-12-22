import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

import test_v11 as prior
from test_mock import tok
from modulus import karne as k
from modulus.karne_web import draft_base


class ConcurrentPlans(unittest.TestCase):
    post = prior.Flow.post
    import_data = prior.Flow.import_data

    def setUp(self):
        prior.Flow.setUp(self)
        self.import_data(text="00101\tAda\tII\tAA\tGeçti\n00102\tEce\tIII\tBB\tGeçti")
        self.post("create", term="2028 Bahar")
        self.pid = self.d.execute("select id from karne_plans").fetchone()[0]
        self.initial = k.get(self.d, self.pid)
        self.admin_token = tok(self.admin.get("/karne").text)

    def fields(self, studio, teacher):
        return dict(pid=self.pid, rev=self.initial["rev"], studio=studio, back_s=studio,
                    low=10, target=11, high=12, **{f"g_{studio}_0_seen": 1, f"g_{studio}_0": teacher})

    def concurrent_saves(self, second):
        start = threading.Barrier(2)

        def submit(client, csrf, studio, teacher):
            data = self.fields(studio, teacher)
            start.wait(timeout=5)
            return client.post(f"/karne?tab=plan&studio={studio}", data=dict(data, csrf=csrf, act="configure"))

        with ThreadPoolExecutor(2) as pool:
            a = pool.submit(submit, self.c, self.csrf, "III", self.us[0])
            b = pool.submit(submit, self.admin, self.admin_token, second, self.us[1])
        return a.result(), b.result()

    def test_two_studios_keep_both_changes(self):
        responses = self.concurrent_saves("IV")
        self.assertEqual([r.status_code for r in responses], [302, 302])
        p = k.get(self.d, self.pid)
        self.assertEqual(p["rev"], self.initial["rev"] + 2)
        for studio, teacher in zip(("III", "IV"), self.us):
            self.assertEqual(p["groups"][studio][0]["teachers"], [teacher])

    def test_same_studio_only_first_save_wins(self):
        responses = self.concurrent_saves("III")
        self.assertCountEqual([r.status_code for r in responses], [302, 422])
        winner = next(i for i, r in enumerate(responses) if r.status_code == 302)
        self.assertIn("STD III", responses[1 - winner].text)
        p = k.get(self.d, self.pid)
        self.assertEqual(p["rev"], self.initial["rev"] + 1)
        self.assertEqual(p["groups"]["III"][0]["teachers"], [self.us[winner]])

    def test_unrelated_save_allows_draft_and_distribution_but_not_bulk(self):
        self.post("configure", **self.fields("III", self.us[0]))
        old = self.fields("IV", self.us[1])
        self.post("draft", 204, base=draft_base(self.initial, "IV"), **old)
        self.post("configure", **old)
        after = k.get(self.d, self.pid)
        self.post("again", studio="III")
        self.post("again", studio="IV", rev=after["rev"])
        self.post("again", 422, rev=after["rev"])
        self.assertCountEqual(k.get(self.d, self.pid)["distributed"], ["III", "IV"])

    def test_global_change_blocks_old_form_and_draft(self):
        self.post("configure", **self.fields("III", self.us[0]))
        self.post("refresh")
        old = self.fields("IV", self.us[1])
        self.post("configure", 422, **old)
        self.post("draft", 409, base=draft_base(self.initial, "IV"), **old)
        self.assertFalse(k.get(self.d, self.pid)["groups"]["IV"][0]["teachers"])

    def test_separate_publications_from_same_view_keep_both_rosters(self):
        for studio, uid in zip(("III", "IV"), self.us):
            self.post("configure", **self.fields(studio, uid))
            self.post("again", studio=studio)
        rev = k.get(self.d, self.pid)["rev"]
        self.post("publish", studio="III", rev=rev)
        self.post("publish", studio="IV", rev=rev)
        p = k.get(self.d, self.pid)
        self.assertTrue(p["final"])
        self.assertCountEqual(p["locked"], ["III", "IV"])
        for studio in p["locked"]:
            row = k.active(p, studio)[0]
            enrollment = self.d.execute("select e.student_id, c.studio from enrollments e join courses c "
                                        "on c.id=e.course_id where e.id=?", (row["eid"],)).fetchone()
            self.assertEqual(tuple(enrollment), (row["sid"], studio))

    def test_same_studio_stays_stale_after_another_studio_changes(self):
        self.concurrent_saves("IV")
        old = self.fields("III", self.us[1])
        conflict = self.post("configure", 422, **old)
        self.assertIn("Seçimleriniz kaydedilmedi", conflict.text)
        self.post("draft", 409, base=draft_base(k.get(self.d, self.pid), "III"), **old)
        self.assertEqual(k.get(self.d, self.pid)["groups"]["III"][0]["teachers"], [self.us[0]])
