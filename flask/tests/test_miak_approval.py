"""Akademik kararlar ve onaylı MiAK raporları. Yalnızca geçici veritabanları kullanılır."""
import io
import json
import sqlite3
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from test_mock import CRIT, Mock, tok
from modulus import db, miak, service
from modulus.web import STUDIOS


class Approval(unittest.TestCase):
    def setUp(self):
        self.m = m = Mock(self)
        self.studio = f"/studyo/{m.cid}"
        self.queue = "/miak/onay"
        self.review = f"{self.queue}/{m.cid}"
        self.coord_id = m.uid("Cem Doğan")
        self.member_id = m.uid("Ayşe Kaya")
        m.d.execute("insert into studio_coordinators values('III',?)", (self.coord_id,))
        service.set_general_coordinator(m.d, m.outsider, m.admin)
        m.d.commit()
        self.admin = m.client(m.admin)
        self.coord = m.client(self.coord_id, mode="coord:III")
        self.genel = m.client(m.outsider, mode="genel")
        self.approver = self.admin  # MiAK eşlemesine yönetici veya genel koordinatör karar verir

    def last(self):
        return miak.current(self.m.d, self.m.cid)

    def send(self, action="miak_submit", mapping=None, who=None, rev=None):
        if rev is None:
            rev = self.last()["id"] if self.last() else 0
        if mapping is None:
            mapping = STUDIOS["III"]["miak"]
        data = {"act": action, "revision": rev, **{f"miak{i}": v for i, v in enumerate(mapping)}}
        return self.m.post(who or self.coord, self.studio + "/islem", data, follow_redirects=True)

    def decide(self, action="approve", who=None, reason="Karar 12/7", rev=None):
        if rev is None:
            rev = self.last()["id"] if self.last() else 0
        return self.m.post(who or self.approver, self.review,
                           {"act": action, "revision": rev, "reason": reason}, follow_redirects=True)

    def test_review_return_and_resubmit(self):
        self.assertIn("miak-editor", self.coord.get(self.studio + "?sekme=miak").text)
        self.assertIn("Taslak", self.send("miak_map").text)
        self.assertEqual(self.approver.get(self.review).status_code, 404)
        self.assertIn("Onay bekliyor", self.send().text)
        page = self.approver.get(self.review).text
        self.assertIn("Onayla ve kilitle", page)
        self.assertIn("Tasarlama", page)
        self.assertIn(f'name="revision" value="{self.last()["id"]}"', page)
        self.assertIn("Karar gerekçesini", self.decide("return", reason="  ").text)
        self.assertEqual(self.last()["action"], "submit")
        self.decide("return", reason="Bağlam kanıtını inceleyin")
        page = self.coord.get(self.studio + "?sekme=miak").text
        self.assertIn("Bağlam kanıtını inceleyin", page)
        self.assertIn("miak-editor", page)
        self.send(mapping=[["I.1", "I.2"]] * 7)
        self.assertIn("kilitlendi", self.decide(who=self.genel).text)
        self.assertEqual(self.last()["actor_mode"], "genel")
        history = list(reversed(miak.history(self.m.d, self.m.cid)))
        self.assertEqual([h["action"] for h in history], ["save", "submit", "return", "submit", "approve"])
        self.assertEqual(db.criteria(history[1])["miak"], STUDIOS["III"]["miak"])
        self.assertEqual(db.criteria(history[-1])["miak"], [["I.1", "I.2"]] * 7)
        self.assertIn("Karar 12/7", self.admin.get(self.studio + "?sekme=miak").text)
        self.assertIn("Karar 12/7", self.admin.get("/kayitlar").text)

    def test_locked_before_scoring_and_after_reopening(self):
        self.send()
        frozen = self.m.course()["criteria"]
        for status in ("submit", "approve"):
            if status == "approve":
                self.decide()
                self.m.d.execute("update courses set closed=1")
                self.m.d.commit()
                self.m.post(self.admin, self.studio + "/islem", {"act": "reopen"})
                self.assertIn("bekleyen bir başvuru yok", self.send("miak_withdraw").text)
            self.assertEqual(self.last()["action"], status)
            self.assertNotIn("miak-editor", self.admin.get(self.studio + "?sekme=miak").text)
            for action in ("miak_map", "miak_submit", "criteria"):
                self.assertIn("kilitli", self.send(action, who=self.admin).text)
            with self.assertRaises(sqlite3.IntegrityError):
                self.m.d.execute("update courses set criteria='{}'")
            self.m.d.rollback()
            self.assertEqual(self.m.course()["criteria"], frozen)
        db.init(self.m.app.config["DB"])
        self.assertEqual(self.last()["action"], "approve")
        self.assertEqual(self.m.d.execute("pragma foreign_key_check").fetchall(), [])

    def test_no_self_approval_and_no_unauthorized_changes(self):
        self.send(who=self.admin)
        self.assertEqual(self.last()["actor_id"], self.m.admin)
        self.assertNotIn("Onayla ve kilitle", self.admin.get(self.review).text)
        self.assertIn("Başka onaycı gerekli", self.admin.get(self.queue).text)
        self.assertIn("Kendi gönderdiğiniz", self.decide(who=self.admin).text)
        self.assertEqual(self.last()["action"], "submit")
        teacher = self.m.client(self.member_id, mode="yurutucu")
        for client in (self.coord, teacher):
            self.assertEqual(client.get(self.queue).status_code, 403)
            self.assertEqual(self.decide(who=client).status_code, 403)
        for client in (self.genel, teacher):
            self.assertEqual(self.send("miak_map", who=client).status_code, 403)
        self.assertIn("kilitlendi", self.decide(who=self.genel).text)
        self.assertEqual(self.last()["actor_mode"], "genel")

    def test_admin_approves_and_sees_pending(self):
        self.send()
        self.assertIn("MiAK onayları", self.admin.get("/").text)
        self.assertIn("Onay bekleyen MiAK eşlemesi", self.admin.get("/").text)
        self.assertIn("İncele", self.admin.get(self.queue).text)
        self.assertIn("kilitlendi", self.decide(who=self.admin).text)
        self.assertEqual(self.last()["actor_mode"], "admin")

    def test_committee_role_removed(self):
        self.m.d.execute("update users set miak_member=1 where id=?", (self.member_id,))
        self.m.d.commit()
        user = self.m.d.execute("select * from users where id=?", (self.member_id,)).fetchone()
        self.assertNotIn("miak", service.login_modes(self.m.d, user))
        self.assertNotIn("komisyon", self.admin.get("/koordinatorler").text.lower())
        self.send()
        teacher = self.m.client(self.member_id)
        self.assertEqual(teacher.get(self.queue).status_code, 403)
        self.assertEqual(self.decide(who=teacher).status_code, 403)
        self.assertEqual(self.last()["action"], "submit")

    def test_admin_alone_is_warned_to_appoint_general_coordinator(self):
        service.set_general_coordinator(self.m.d, None, self.m.admin)
        self.m.d.commit()
        self.send(who=self.admin)
        self.assertIn("genel koordinatör atayın", self.admin.get(self.studio + "?sekme=miak").text)

    def test_stale_forms_and_withdrawal(self):
        self.send()
        old = self.last()["id"]
        self.assertIn("geri çekildi", self.send("miak_withdraw").text)
        self.assertIn("sizden sonra değişti", self.send("miak_map", rev=0).text)
        self.send(mapping=[["V.2"]] * 7)
        current = self.last()["id"]
        self.assertIn("sizden sonra değişti", self.decide(rev=old).text)
        self.assertEqual(self.last()["action"], "submit")
        self.decide()
        self.assertIn("sizden sonra değişti", self.decide("return", self.genel, rev=current).text)
        self.assertEqual(self.last()["action"], "approve")
        self.assertEqual(db.criteria(self.m.course())["miak"], [["V.2"]] * 7)

    def test_invalid_submission_keeps_saved_draft(self):
        self.send("miak_map", [["I.4"]])
        old = self.last()["id"]
        for mapping in ([], [["I.4"]], [["X.2"]] * 7, [list(miak.OUTCOMES)[:6]] * 7):
            self.send(mapping=mapping)
            self.assertEqual(self.last()["id"], old)
        self.assertEqual(db.criteria(self.m.course())["miak"], [["I.4"]] + [[] for _ in range(6)])
        self.assertEqual(self.approver.get(self.review).status_code, 404)

    def test_two_reviewers_cannot_record_conflicting_decisions(self):
        self.send()
        revision = self.last()["id"]
        ready = Barrier(2, timeout=10)

        def decide(client, action):
            csrf = tok(client.get(self.review).text)
            ready.wait()
            return client.post(self.review, data={"act": action, "revision": revision, "csrf": csrf,
                                                  "reason": "Kurul kararı"}, follow_redirects=True)

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = [pool.submit(decide, self.approver, "approve"), pool.submit(decide, self.genel, "return")]
            pages = [r.result() for r in responses]
        self.assertTrue(all(r.status_code == 200 for r in pages))
        self.assertEqual(sum("sizden sonra değişti" in r.text for r in pages), 1)
        self.assertEqual(len(miak.history(self.m.d, self.m.cid)), 2)
        self.assertIn(self.last()["action"], ("approve", "return"))

    def test_existing_database_starts_in_draft_and_keeps_data(self):
        m = self.m
        original = {**CRIT, "miak": STUDIOS["III"]["miak"]}
        m.d.executescript("drop trigger miak_lock; drop view miak_current; drop table miak_history;"
                          "alter table users drop column miak_member;")
        m.d.execute("update courses set criteria=?, closed=1", (json.dumps(original),))
        m.d.commit()
        db.init(m.app.config["DB"])
        self.assertIsNone(self.last())
        self.assertEqual(db.criteria(m.course()), original)
        self.assertEqual(m.course()["closed"], 1)
        self.assertEqual(len(m.enrollments()), 16)
        self.assertEqual(m.d.execute("select sum(miak_member) from users").fetchone()[0], 0)
        self.assertIn("Taslak", self.admin.get("/miak").text)
        self.assertIn("Onay bekliyor", self.send().text)
        self.assertIn("kilitlendi", self.decide(who=self.genel).text)
        self.assertEqual(m.course()["closed"], 1)

    def test_approved_report_improvement_and_archive(self):
        m = self.m
        eid = m.enrollments()[0]["id"]
        weak = [3, 1, 3, 2, 3, 3, 3]  # Tasarlama ortalaması 1,5. Kritik ölçütlerin ikisi de en az 2.
        m.score(eid, weak, weak, weak)
        before = m.item(eid)["final"]
        self.assertIsNotNone(before)
        self.send()
        self.assertNotIn("Stüdyo III · Mock konut;X", self.admin.get("/miak.csv").text)
        archive = zipfile.ZipFile(io.BytesIO(self.admin.get(self.studio + "/miak.zip").data))
        self.assertIn("Ön izleme", archive.read("MiAK_yeterlilik_raporu.csv").decode())
        self.decide()
        self.assertEqual(m.item(eid)["final"], before)
        m.post(self.admin, self.studio + "/islem", {"act": "note", "code": "I.4", "note": "Eskiz; alternatif"})
        self.assertIn("Eskiz; alternatif", self.genel.get("/miak").text)
        report = self.admin.get("/miak.csv").text
        self.assertIn("Stüdyo III · Mock konut;X", report)
        self.assertIn('"Eskiz; alternatif"', report)
        self.assertIn("Karar 12/7", report)
        self.assertNotIn("Stüdyo III · Mock konut;X", self.admin.get("/miak.csv?donem=Yok").text)
        archive = zipfile.ZipFile(io.BytesIO(self.admin.get(self.studio + "/miak.zip").data))
        self.assertIn("Karar 12/7", archive.read("MiAK_karar_gecmisi.csv").decode())
        self.assertIn("Eskiz; alternatif", archive.read("MiAK_iyilestirme.csv").decode())
        self.assertIn("Onaylandı", archive.read("Ders_dosyasi_ozeti.txt").decode())
        next_id, _ = service.create_course(m.d, term="2028 Güz", studio="III", crit={**CRIT, "miak": [["V.1"]] * 7},
                                            pass_mark=50, diff_threshold=0, people="A;Yeni", students="901;Test;A",
                                            actor=m.admin, demo=True)
        m.d.commit()
        self.assertIsNone(miak.current(m.d, next_id))
        self.assertIn("Eskiz; alternatif", self.admin.get(f"/studyo/{next_id}?sekme=miak").text)
        self.assertNotIn("Stüdyo III · Mock konut;X", self.admin.get("/miak.csv?donem=2028%20Güz").text)
