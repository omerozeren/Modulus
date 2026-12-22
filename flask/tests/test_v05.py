"""MODULUS v0.5 değişikliklerinin testleri.

Kapsam: tek ondalık yuvarlama, fiziksel jüri (yürütücü ekip + konuklar, eşit), final %50/%25/%25, eski dönemin
korunan kuralı (v1), tek grup / tek yürütücü, bağımsız jüri dağıtımı (çok yürütücülü, iki grup, ortak birim,
80 öğrenci/8 hoca, ön izleme, kilitli görevler, kapalı hesap, devamsızlık), aynı adlı farklı kişiler, yetki
çakışmaları, eşzamanlı vize girişi, kritik eksik, kilitli görüşü düzeltme, dönem kapatma denetimi, genel
koordinatör, hakem ataması ve eski veritabanı geçişi.
"""
import json
import re
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "vendor"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_mock import CRIT, L, P, Mock, levels, tok  # noqa: E402

from modulus import db as dbm  # noqa: E402
from modulus import rules, service  # noqa: E402
from modulus.web import create_app, fmt_score  # noqa: E402


def op(score, lv=None):
    return {"score": score, "levels": lv or [3] * L}


def course(m, *, term="2029 Güz", studio="I", people, n=None, students=None, diff=15, distribute=True, calc="v2"):
    students = students or "\n".join(f"29{i:04d};Ö {i};{g}" for i, g in enumerate(n))
    cid, _ = service.create_course(m.d, term=term, studio=studio, crit=CRIT, pass_mark=50, diff_threshold=diff,
                                   people=people, students=students, actor=m.admin, demo=True,
                                   distribute_now=distribute, calc=calc)
    m.d.commit()
    return cid


def ext_map(m, cid):
    """{kayıt: [bağımsız jüri hocaları]} ve {hoca: birim}."""
    out = {}
    for r in m.d.execute("select r.enrollment_id, r.user_id from reviews r join enrollments e on e.id=r.enrollment_id "
                         "where e.course_id=? and r.role in ('Dış 1','Dış 2')", (cid,)):
        out.setdefault(r[0], []).append(r[1])
    return out


def unit_of_teacher(m, cid):
    return {r[0]: r[1] for r in m.d.execute(
        "select gt.user_id, case when g.unit<>'' then g.unit else g.code end from group_teachers gt "
        "join groups g on g.id=gt.group_id where g.course_id=?", (cid,))}


def unit_of_student(m, cid):
    return {r[0]: r[1] for r in m.d.execute(
        "select e.id, case when g.unit<>'' then g.unit else g.code end from enrollments e "
        "join groups g on g.id=e.group_id where e.course_id=?", (cid,))}


# ============================================================================ hesap kuralları
class Calculation(unittest.TestCase):
    def test_rounding_is_one_rule_everywhere(self):
        # Stüdyo III örneği: 4,4,3,3,3,3,3 → 81,25. Önizleme 81,3 gösterip kilitlenince 81,2 olmamalı.
        sc = rules.score([4, 4, 3, 3, 3, 3, 3], [10, 15, 20, 20, 15, 10, 10])
        self.assertEqual(sc, 81.25)  # ham puan yuvarlanmadan saklanır
        self.assertEqual(rules.r1(sc), 81.3)
        self.assertEqual(fmt_score(sc), "81.3")  # sayfalardaki |r1 süzgeci
        self.assertEqual(rules.jury_score([sc, sc, sc]), 81.3)
        self.assertEqual(round(81.25, 1), 81.2)  # v0.4'teki tutarsızlığın kaynağı (bankacı yuvarlaması)
        for x, want in ((0.05, 0.1), (2.675, 2.7), (64.45, 64.5), (99.95, 100.0), (70.0, 70.0)):
            self.assertEqual(rules.r1(x), want, x)
        # Tarayıcı önizlemesi aynı formülü kullanır
        m = Mock(self)
        cem = m.client(m.uid("Cem Doğan"))
        page = cem.get(f"/studyo/{m.cid}/final?e={m.enrollments('B')[0]['id']}").text
        self.assertIn("score.js", page)
        with cem.get("/static/score.js") as script:
            self.assertIn("Math.floor(x * 10 + 0.5 + 1e-9) / 10", script.text)

    def test_rounding_end_to_end_on_locked_scores(self):
        m = Mock(self)
        e = m.enrollments("B")[0]["id"]
        lv = [4, 4, 3, 3, 3, 3, 3]
        m.score(e, lv, lv, lv)
        it = m.item(e)
        self.assertEqual((it["mean"], it["final"]), (81.3, 81.3))
        page = m.client(m.admin).get(f"/studyo/{m.cid}?sekme=degerlendirme").text
        self.assertIn("81.3", page)
        self.assertNotIn("81.2", page)

    def test_example_a_physical_jury_with_two_guests(self):
        fj = rules.panel_score([70, 80, 75])  # yürütücü 70, konuklar 80 ve 75
        self.assertEqual(fj, 75)
        self.assertEqual(rules.jury_score([fj, 60, 70]), 70.0)  # 75×0,5 + 60×0,25 + 70×0,25
        self.assertEqual(rules.panel_score([70]), 70)  # konuk yoksa yürütücü ekip puanı

    def test_example_b_weighted_final_and_threshold(self):
        self.assertEqual(rules.jury_score([80, 60, 60]), 70.0)  # v0.5
        self.assertEqual(rules.jury_score([80, 60, 60], "v1"), 66.7)  # v0.4 (eşit ortalama)
        r = rules.project_result([op(80), op(60), op(60)], None, [], CRIT["labels"], 50, diff_threshold=15)
        self.assertEqual(r["status"], "Hakemde")
        self.assertIn("Görüşler arası fark 20 puan (eşik 15)", r["flags"])
        r = rules.project_result([op(80), op(60), op(60)], None, [], CRIT["labels"], 50, diff_threshold=0)
        self.assertEqual((r["status"], r["final"]), ("Tamam", 70.0))
        # max − min eşiğe eşitse de hakeme gider
        self.assertTrue(rules.flags([op(75), op(60), op(70)], [], CRIT["labels"], 50, diff_threshold=15))

    def test_final_needs_both_independent_opinions(self):
        for ops in ([op(70)], [op(70), op(60)], [op(70), op(None), op(None)]):
            r = rules.project_result(ops, None, [], CRIT["labels"], 50)
            self.assertEqual((r["status"], r["final"]), ("Eksik", None))  # eksik görüş sıfır sayılmaz
        m = Mock(self)
        e = m.enrollments("A")[0]["id"]
        m.score(e, levels(3), levels(3), None)
        it = m.item(e)
        self.assertEqual((it["status"], it["final"], it["success"]), ("Eksik", None, "Belirsiz"))

    def test_old_period_keeps_its_rule(self):
        m = Mock(self)
        e = m.enrollments("C")[0]["id"]
        hi, lo = [3, 3, 4, 4, 3, 3, 3], [2, 2, 2, 3, 2, 2, 2]  # 85 ve 55
        m.score(e, hi, lo, lo)
        self.assertEqual(m.item(e)["mean"], 70.0)  # v2: 85×0,5 + 55×0,25 + 55×0,25
        m.d.execute("update courses set calc='v1' where id=?", (m.cid,))
        m.d.commit()
        self.assertEqual(m.item(e)["mean"], 65.0)  # v1: (85 + 55 + 55) / 3

    def test_vize_is_mean_of_two_and_default_weights(self):
        self.assertEqual(rules.vize(60, 71), 65.5)
        self.assertEqual(rules.vize(60, 70.5), 65.3)  # 65,25 → 65,3 (yarım yukarı)
        m = Mock(self)
        c = m.course()
        self.assertEqual((c["vize_weight"], c["calc"]), (40, "v2"))


# ============================================================================ kritik eksik ve hakeme gönderme
class CriticalDeficit(unittest.TestCase):
    def test_all_three_below_two_goes_to_hakem_without_auto_fail(self):
        low = [3, 3, 1, 3, 3, 3, 3]
        r = rules.project_result([op(70, low), op(70, low), op(70, low)], None, CRIT["critical"], CRIT["labels"], 50)
        self.assertEqual(r["status"], "Hakemde")
        self.assertIsNone(r["final"])  # otomatik "kaldı" yok
        fail = [1, 1, 1, 1, 1, 1, 1]
        r = rules.project_result([op(25, fail)] * 3, None, CRIT["critical"], CRIT["labels"], 50)
        self.assertEqual(r["status"], "Hakemde")  # kalan projede de üçü birden yetersizse hakem bakar

    def test_passing_with_one_low_critical_goes_to_review(self):
        hi, low = [3] * L, [3, 3, 1, 3, 3, 3, 3]
        r = rules.project_result([op(75, hi), op(75, hi), op(70, low)], None, CRIT["critical"], CRIT["labels"], 50)
        self.assertEqual(r["status"], "Hakemde")
        self.assertIn("İşlev: geçiyor ama 1 görüş kritik ölçütü yetersiz buldu", r["flags"])

    def test_manual_review_requires_reason_and_is_shown(self):
        r = rules.project_result([op(75)] * 3, None, [], CRIT["labels"], 50, manual_flag=True,
                                 manual_reason="Pafta eksik")
        self.assertEqual(r["status"], "Hakemde")
        self.assertIn("Koordinatör incelemeye aldı: Pafta eksik", r["flags"])

    def test_default_threshold_for_new_periods_only(self):
        m = Mock(self)
        admin = m.client(m.admin)
        self.assertIn('name="diff" type="number" min="0" max="100" step="1" value="15"', admin.get("/yeni").text)
        self.assertEqual(m.course()["diff_threshold"], 0)  # var olan dönemin eşiği değişmez


# ============================================================================ tek grup ve dağıtım
class Distribution(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self)

    def test_single_group_single_yurutucu_without_externals(self):
        m = self.m
        cid = course(m, people="A;Tek Yürütücü <tek@mock.edu.tr>", n="AAAA")
        res = service.course_results(m.d, m.course(cid))
        self.assertEqual([it["unassigned"] for it in res], [2] * 4)
        plan = service.distribute(m.d, cid, m.admin, dry=True)
        self.assertEqual(plan["assigned"], 0)
        self.assertEqual({v[0] for v in plan["missing"].values()}, {2})
        self.assertTrue(all("başka stüdyo" in v[1] for v in plan["missing"].values()))
        issues = service.close_issues(m.d, m.course(cid))
        self.assertTrue(any("2 bağımsız jüri atanmadı" in x for x in issues))
        # Yürütücü fiziksel jüri notunu girebilir; final yine de iki bağımsız jüri olmadan kesinleşmez
        e = m.enrollments(cid=cid)[0]["id"]
        m.score(e, levels(3), None, None)
        it = next(x for x in service.course_results(m.d, m.course(cid)) if x["e"]["id"] == e)
        self.assertEqual((it["status"], it["final"]), ("Eksik", None))
        # Koordinatör başka stüdyolardan iki hoca seçer, sistem dağıtır
        for name in ("Cem Doğan", "Deniz Ekin"):
            service.add_external_rater(m.d, m.course(cid), m.uid(name), m.admin)
        out = service.distribute(m.d, cid, m.admin)
        self.assertEqual((out["assigned"], out["missing"]), (8, {}))
        for raters in ext_map(m, cid).values():
            self.assertEqual(sorted(raters), sorted([m.uid("Cem Doğan"), m.uid("Deniz Ekin")]))

    def test_multi_yurutucu_two_groups(self):
        m = self.m
        people = "A;T1 <t1@mock.edu.tr>, T2 <t2@mock.edu.tr>\nB;T3 <t3@mock.edu.tr>, T4 <t4@mock.edu.tr>"
        cid = course(m, people=people, n="AB" * 6)
        tu, su = unit_of_teacher(m, cid), unit_of_student(m, cid)
        for eid, raters in ext_map(m, cid).items():
            self.assertEqual(len(set(raters)), 2)  # aynı hoca iki kez yok
            self.assertTrue(all(tu[r] != su[eid] for r in raters))  # kendi ekibinden yok
        load = Counter(r for rs in ext_map(m, cid).values() for r in rs)
        self.assertEqual(sorted(load.values()), [6, 6, 6, 6])  # dengeli

    def test_two_external_groups_are_preferred(self):
        m = self.m
        cid = course(m, people="A;T1 <t1@mock.edu.tr>\nB;T2 <t2@mock.edu.tr>\nC;T3 <t3@mock.edu.tr>", n="ABC" * 3)
        tu, su = unit_of_teacher(m, cid), unit_of_student(m, cid)
        for eid, raters in ext_map(m, cid).items():
            self.assertEqual(len({tu[r] for r in raters}), 2)  # iki farklı dış gruptan
            self.assertNotIn(su[eid], {tu[r] for r in raters})

    def test_joint_unit_is_one_unit_everywhere(self):
        m = self.m
        cid = course(m, people="A;T1 <t1@mock.edu.tr>, T2 <t2@mock.edu.tr>\nB;T3 <t3@mock.edu.tr>\n"
                               "C;T4 <t4@mock.edu.tr>", n="ABC" * 4, distribute=False)
        service.set_units(m.d, cid, "B,C", m.admin)
        service.distribute(m.d, cid, m.admin)
        tu, su = unit_of_teacher(m, cid), unit_of_student(m, cid)
        self.assertEqual(su[m.enrollments("B", cid)[0]["id"]], "B+C")
        for eid, raters in ext_map(m, cid).items():
            self.assertTrue(all(tu[r] != su[eid] for r in raters), eid)
        # Sonradan eklenen öğrenci de aynı kurala uyar
        service.add_student(m.d, m.course(cid), "299999", "Geç", "C", m.admin)
        e = m.d.execute("select e.id from enrollments e join students s on s.id=e.student_id where s.number='299999'"
                        ).fetchone()[0]
        self.assertTrue(all(tu[r] != "B+C" for r in ext_map(m, cid)[e]))
        # Hakem de birimin hocası olamaz
        it = next(x for x in service.course_results(m.d, m.course(cid)) if x["e"]["id"] == e)
        m.d.execute("insert into moderators values(?,?)", (cid, m.uid("T3")))
        self.assertNotIn(m.uid("T3"), service.eligible_moderators(m.d, cid, it))

    def test_eighty_students_eight_teachers_twenty_each_and_preview_matches(self):
        m = self.m
        people = "\n".join(f"{g};T{g}1 <t{g.lower()}1@mock.edu.tr>, T{g}2 <t{g.lower()}2@mock.edu.tr>" for g in "ABCD")
        cid = course(m, people=people, n="ABCD" * 20, distribute=False)
        preview = service.distribute(m.d, cid, m.admin, dry=True)
        self.assertEqual(sorted(preview["load"].values()), [20] * 8)
        self.assertEqual(sum(1 for v in ext_map(m, cid).values() for r in v if r), 0)  # ön izleme yazmaz
        real = service.distribute(m.d, cid, m.admin)
        self.assertEqual((real["load"], real["assigned"]), (preview["load"], 160))

    def test_locked_tasks_are_not_redistributed_and_closed_accounts_excluded(self):
        m = self.m
        people = "A;T1 <t1@mock.edu.tr>\nB;T2 <t2@mock.edu.tr>\nC;T3 <t3@mock.edu.tr>\nD;T4 <t4@mock.edu.tr>"
        cid = course(m, people=people, n="ABCD" * 3)
        t2 = m.uid("T2")
        locked = m.d.execute("select r.id from reviews r join enrollments e on e.id=r.enrollment_id where "
                             "e.course_id=? and r.user_id=? limit 1", (cid, t2)).fetchone()[0]
        m.lock(locked, levels(3))
        m.d.execute("update users set active=0 where id=?", (t2,))  # hesap kapandı
        out = service.distribute(m.d, cid, m.admin)
        self.assertNotIn(t2, out["internal"])
        rows = m.d.execute("select r.id, r.locked_at from reviews r join enrollments e on e.id=r.enrollment_id "
                           "where e.course_id=? and r.user_id=?", (cid, t2)).fetchall()
        self.assertEqual([r[0] for r in rows], [locked])  # yalnızca kilitli görevi kalır
        self.assertEqual(m.d.execute("select score from reviews where id=?", (locked,)).fetchone()[0], 75.0)

    def test_absence_releases_open_tasks_and_return_restores(self):
        m = self.m
        e = m.enrollments("A")[0]["id"]
        rv = m.reviews(e)
        m.lock(rv["Dış 1"]["id"], levels(3))
        m.lock(rv["Ekip"]["id"], levels(2))
        service.set_absent(m.d, m.course(), e, True, m.admin)
        rv = m.reviews(e)
        self.assertIsNone(rv["Dış 2"]["user_id"])  # kilitsiz görev serbest
        self.assertIsNotNone(rv["Dış 1"]["locked_at"])
        self.assertEqual(m.item(e)["status"], "Devamsız")
        self.assertFalse(any(m.enrollments("A")[0]["number"] in x for x in service.close_issues(m.d, m.course())))
        service.set_absent(m.d, m.course(), e, False, m.admin)
        rv = m.reviews(e)
        self.assertIsNotNone(rv["Dış 2"]["user_id"])  # görev yeniden oluştu
        self.assertEqual((rv["Dış 1"]["score"], rv["Ekip"]["score"]), (75.0, 50.0))  # puanlar korundu


# ============================================================================ kimlik ve yetkiler
class IdentityAndPermissions(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self)

    def test_same_name_different_people_are_never_merged(self):
        m = self.m
        with self.assertRaisesRegex(ValueError, "adında hesap var"):
            service.resolve_teacher(m.d, "Cem Doğan", True, m.admin)
        a, _ = service.resolve_teacher(m.d, "Cem Doğan <baska.cem@mock.edu.tr>", True, m.admin)
        self.assertNotEqual(a, m.uid("Cem Doğan"))
        b, _ = service.resolve_teacher(m.d, P["Cem Doğan"], True, m.admin)
        self.assertEqual(b, m.d.execute("select id from users where email='cem.dogan@mock.edu.tr'").fetchone()[0])
        c, _ = service.resolve_teacher(m.d, "Cem Doğan [P-1234]", True, m.admin)
        self.assertEqual(service.resolve_teacher(m.d, "Başka Ad [P-1234]", True, m.admin)[0], c)  # personel no kimlik
        self.assertEqual(m.d.execute("select count(*) from users where name='Cem Doğan'").fetchone()[0], 3)
        with self.assertRaisesRegex(ValueError, "e-posta ya da personel"):
            service.create_account(m.d, "Kimliksiz Hoca", "yurutucu", m.admin, True)

    def test_student_identity_is_number_and_name_not_overwritten(self):
        m = self.m
        e = m.enrollments("A")[0]
        m.score(e["id"], levels(3), levels(3), levels(3))
        c = m.client(m.uid("Ayşe Kaya"))
        m.post(c, f"/studyo/{m.cid}/liste", {"act": "import", "roster": f"{e['number']}\tBaşka Kişi\n299001\tYeni Kişi"},
               page=f"/studyo/{m.cid}/vize")
        st = m.d.execute("select name from students where number=?", (e["number"],)).fetchone()[0]
        self.assertNotEqual(st, "Başka Kişi")  # eski sonuçlar başka bir kişiye bağlanmaz
        self.assertFalse(m.d.execute("select 1 from enrollments en join students s on s.id=en.student_id "
                                    "where s.number='299001' and en.course_id=?", (m.cid,)).fetchone())

    def test_studio_coordinator_rights(self):
        m = self.m
        deniz = m.uid("Deniz Ekin")
        m.d.execute("insert into studio_coordinators values('III', ?)", (deniz,))
        m.d.commit()
        c = m.client(deniz, mode="coord:III")
        for act in ("reset", "toggle", "identity"):
            self.assertEqual(m.post(c, "/hesaplar", {"act": act, "user_id": m.outsider}, page="/hesaplar").status_code,
                             403)
        for kind in ("koordinator", "genel"):
            self.assertEqual(m.post(c, "/hesaplar", {"act": "create", "name": "X Y", "kind": kind,
                                                     "email": "x@mock.edu.tr"}, page="/hesaplar").status_code, 403)
        self.assertEqual(c.get("/yedek").status_code, 403)
        # Koordinatör başka birinin görüşüne not giremez (yönetim notu doğrudan değiştiremez)
        rid = m.reviews(m.enrollments("A")[0]["id"])["Ekip"]["id"]
        y = m.client(deniz, mode="yurutucu")
        r = m.post(y, f"/studyo/{m.cid}/puanla/{rid}", {f"k{i}": "4" for i in range(L)}, page=f"/studyo/{m.cid}/puanla")
        self.assertEqual(r.status_code, 403)

    def test_general_coordinator(self):
        m = self.m
        admin = m.client(m.admin)
        r = m.post(admin, "/hesaplar", {"act": "create", "name": "Genel Hoca", "kind": "genel",
                                        "email": "genel@mock.edu.tr"}, page="/hesaplar", follow_redirects=True)
        self.assertIn("Genel koordinatör hesabı açıldı", r.text)
        gid = m.uid("Genel Hoca")
        self.assertEqual(service.general_coordinator(m.d), gid)
        u = m.d.execute("select * from users where id=?", (gid,)).fetchone()
        self.assertEqual(service.login_modes(m.d, u)[0], "genel")
        self.assertNotIn("Genel koordinatör girişi", m.app.test_client().get("/giris").text)  # v0.10: rol seçimi yok
        g = m.client(gid, mode="genel")
        self.assertIn("Genel bakış", g.get("/", follow_redirects=True).text)
        self.assertEqual(g.get(f"/studyo/{m.cid}").status_code, 200)  # izler
        self.assertEqual(g.get("/miak").status_code, 200)
        self.assertEqual(g.get(f"/studyo/{m.cid}/csv").status_code, 200)
        self.assertEqual(g.get("/koordinatorler").status_code, 403)
        self.assertEqual(g.get("/yedek").status_code, 403)
        # yürütücü ve hakem açar; yönetici ya da koordinatör açamaz
        ok = m.post(g, "/hesaplar", {"act": "create", "name": "Genelden Hakem", "kind": "hakem",
                                     "email": "gh@mock.edu.tr"}, page="/hesaplar")
        self.assertEqual(ok.status_code, 302)
        for kind in ("koordinator", "genel", "admin"):
            self.assertEqual(m.post(g, "/hesaplar", {"act": "create", "name": "X Y", "kind": kind,
                                                     "email": "x@mock.edu.tr"}, page="/hesaplar").status_code, 403)
        # stüdyo ayarlarını değiştiremez, not giremez
        r = m.post(g, f"/studyo/{m.cid}/islem", {"act": "settings", "pass_mark": "60"}, page=f"/studyo/{m.cid}")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(m.course()["pass_mark"], 50)
        # hakem olamaz (puanları görebilir)
        m.d.execute("insert into moderators values(?,?)", (m.cid, gid))
        e = m.enrollments("C")[0]["id"]
        m.score(e, levels(3), levels(1), levels(1))
        self.assertNotIn(gid, service.eligible_moderators(m.d, m.cid, m.item(e)))

    def test_management_cannot_see_scores_before_own_independent_review(self):
        m = self.m
        deniz = m.uid("Deniz Ekin")
        m.d.execute("insert into studio_coordinators values('III', ?)", (deniz,))
        m.d.commit()
        m.score(m.enrollments("A")[0]["id"], levels(4), None, None)
        c = m.client(deniz, mode="coord:III")
        self.assertIn("gizli", c.get(f"/studyo/{m.cid}").text)
        self.assertEqual(c.get(f"/studyo/{m.cid}/csv").status_code, 302)


# ============================================================================ veri kaybı ve eşzamanlılık
class DataSafety(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self)

    def test_concurrent_vize_edits_do_not_overwrite(self):
        m, cid = self.m, self.m.cid
        page = f"/studyo/{cid}/vize"
        ayse, burak = m.client(m.uid("Ayşe Kaya")), m.client(m.uid("Burak Çelik"))  # ikisi de Grup A
        e1, e2 = [e["id"] for e in m.enrollments("A")[:2]]
        tb = tok(burak.get(page).text)  # Burak ekranı açtı (alanlar boş)
        m.post(ayse, page, {f"v1_{e1}": "60", f"ov1_{e1}": ""}, page=page)  # Ayşe kaydetti
        r = burak.post(page, data={"csrf": tb, f"v1_{e1}": "70", f"ov1_{e1}": "",  # eski ekrandan
                                   f"v1_{e2}": "80", f"ov1_{e2}": "", f"v2_{e1}": "", f"ov2_{e1}": ""})
        self.assertEqual(r.status_code, 409)
        self.assertIn("Başka bir hoca 60 olarak kaydetti", r.text)
        self.assertIn('value="70"', r.text)  # Burak'ın girdiği değer kaybolmaz
        self.assertEqual(m.d.execute("select vize1 from enrollments where id=?", (e1,)).fetchone()[0], 60)
        self.assertEqual(m.d.execute("select vize1 from enrollments where id=?", (e2,)).fetchone()[0], 80)  # diğeri
        # Burak güncel değeri görüp yeniden kaydederse bilerek üzerine yazar
        orig = re.search(rf'name="ov1_{e1}" value="([^"]*)"', r.text).group(1)
        self.assertEqual(orig, "60")
        m.post(burak, page, {f"v1_{e1}": "70", f"ov1_{e1}": orig}, page=page)
        self.assertEqual(m.d.execute("select vize1 from enrollments where id=?", (e1,)).fetchone()[0], 70)
        # Değiştirilmeyen alan başkasının kaydını ezmez
        m.post(ayse, page, {f"v1_{e2}": "", f"ov1_{e2}": ""}, page=page)
        self.assertEqual(m.d.execute("select vize1 from enrollments where id=?", (e2,)).fetchone()[0], 80)

    def test_partial_guest_keeps_all_selections(self):
        m, cid = self.m, self.m.cid
        cem = m.client(m.uid("Cem Doğan"))
        m.post(cem, f"/studyo/{cid}/konuk-davet", {"act": "add", "name": "Zeynep Konuk"}, page="/")
        z = m.d.execute("select id from jury_guests").fetchone()[0]
        e = m.enrollments("B")[0]["id"]
        rid = m.reviews(e)["Ekip"]["id"]
        # Konuk jüri ekranı: yarım konuk girişi onaylanmaz, seçimler kaybolmaz, eksik alan işaretlenir
        data = {"act": "confirm", f"g{z}_v": "0", **{f"g{z}_k{i}": "4" for i in range(L - 2)}, f"g{z}_note": "taslak"}
        r = m.post(cem, f"/studyo/{cid}/konuk/{e}", data, page="/")
        self.assertEqual(r.status_code, 422)
        self.assertIn("Zeynep Konuk: eksik ölçüt", r.text)
        self.assertEqual(len(re.findall(rf'name="g{z}_k\d" value="4"[^>]* checked', r.text)), L - 2)
        self.assertIn('value="taslak"', r.text)
        self.assertIn("Konuk girişini temizle", r.text)
        self.assertEqual(r.text.count("colbad"), 1 + 2)  # sütun başlığı + iki eksik ölçüt hücresi
        self.assertIsNone(m.d.execute("select 1 from guest_entries").fetchone())
        # Final ekranında yürütücü seçimleri taslak olarak durur; bekleyen konuk adıyla gösterilir
        r = m.post(cem, f"/studyo/{cid}/puanla/{rid}", {"act": "draft", **{f"k{i}": "3" for i in range(L)}}, page="/")
        self.assertEqual(r.status_code, 302)
        # v0.10: konuk kaydı bekleyen öğrencide önce konuk formu açılır; yürütücü formu ekip=1 ile doğrudan açılır
        self.assertTrue(cem.get(f"/studyo/{cid}/final?e={e}").headers["Location"].endswith(f"/konuk?e={e}"))
        page = cem.get(f"/studyo/{cid}/final?e={e}&ekip=1").text
        self.assertEqual(len(re.findall(r'name="k\d" value="3"[^>]* checked', page)), L)
        self.assertIn("Konuk kaydı bekleniyor: <b>Zeynep Konuk</b>", page)
        r = m.post(cem, f"/studyo/{cid}/puanla/{rid}", {f"k{i}": "3" for i in range(L)}, page="/")
        self.assertEqual(r.status_code, 409)
        self.assertIsNone(m.reviews(e)["Ekip"]["locked_at"])
        # Yanlışlıkla başlatılan konuk girişi tek işlemle temizlenir; "katılmadı" ortalamaya girmez
        m.post(cem, f"/studyo/{cid}/konuk/{e}", {"act": "confirm", f"g{z}_v": "0", f"g{z}_st": "katilmadi"}, page="/")
        m.post(cem, f"/studyo/{cid}/konuk/{e}", {"act": f"clear:{z}", f"g{z}_v": "1"}, page="/")
        self.assertIsNone(m.d.execute("select 1 from guest_entries").fetchone())
        m.post(cem, f"/studyo/{cid}/konuk/{e}", {"act": "confirm", f"g{z}_v": "0", f"g{z}_st": "katilmadi"}, page="/")
        r = m.post(cem, f"/studyo/{cid}/puanla/{rid}", {f"k{i}": "3" for i in range(L)}, page="/")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(m.reviews(e)["Ekip"]["score"], 75.0)
        self.assertIsNone(m.d.execute("select 1 from score_drafts").fetchone())  # kilitlenince taslaklar silinir

    def test_close_check_lists_everything_missing(self):
        m = self.m
        r = m.post(m.client(m.admin), f"/studyo/{m.cid}/islem", {"act": "close"}, page=f"/studyo/{m.cid}")
        self.assertEqual(r.status_code, 409)
        issues = service.close_issues(m.d, m.course())
        self.assertTrue(any("vize notu eksik" in x for x in issues))
        self.assertTrue(any("kilitlenmemiş görüş" in x for x in issues))
        # Hepsi tamamlanınca kapanır; hakem bekleyen proje engel olur
        for e in m.enrollments():
            m.score(e["id"], levels(3), levels(3), levels(3))
        m.d.execute("update enrollments set vize1=60, vize2=60")
        e0 = m.enrollments()[0]["id"]
        m.d.execute("update enrollments set manual_flag=1, manual_reason='Kontrol' where id=?", (e0,))
        m.d.commit()
        self.assertEqual([x for x in service.close_issues(m.d, m.course()) if "hakem" in x].__len__(), 1)
        m.d.execute("update enrollments set manual_flag=0 where id=?", (e0,))
        m.d.commit()
        self.assertEqual(service.close_issues(m.d, m.course()), [])
        r = m.post(m.client(m.admin), f"/studyo/{m.cid}/islem", {"act": "close"}, page=f"/studyo/{m.cid}")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(m.course()["closed"], 1)

    def test_locked_review_correction_keeps_history(self):
        m = self.m
        e = m.enrollments("C")[0]["id"]
        m.score(e, levels(3), levels(3), levels(3))
        rv = m.reviews(e)["Dış 1"]
        rater = rv["user_id"]
        admin = m.client(m.admin)
        act = lambda data: m.post(admin, f"/studyo/{m.cid}/islem", data, page=f"/studyo/{m.cid}",
                                  follow_redirects=True)
        self.assertIn("gerekçe", act({"act": "review_reopen", "rid": rv["id"], "reason": "x"}).text)
        act({"act": "review_reopen", "rid": rv["id"], "reason": "Yanlış öğrenciye girilmiş"})
        row = m.reviews(e)["Dış 1"]
        self.assertEqual((row["locked_at"], row["score"], row["user_id"]), (None, None, rater))
        self.assertEqual(m.item(e)["status"], "Eksik")
        # Değerlendirici düzeltir
        c = m.client(rater)
        page = c.get(f"/studyo/{m.cid}/bagimsiz?r={rv['id']}").text
        self.assertIn("düzeltme için yeniden açıldı", page)
        m.post(c, f"/studyo/{m.cid}/puanla/{rv['id']}", {f"k{i}": "2" for i in range(L)}, page="/")
        h = service.reopen_history(m.d, m.cid)[0]
        self.assertEqual((h["old_score"], h["new_score"], h["reason"], h["opened_by"], h["relocked_by"]),
                         (75.0, 50.0, "Yanlış öğrenciye girilmiş", m.admin, rater))
        self.assertIsNotNone(h["opened_at"])
        self.assertIsNotNone(h["relocked_at"])
        self.assertIn("Düzeltme kayıtları", admin.get(f"/studyo/{m.cid}?sekme=degerlendirme").text)


# ============================================================================ hakem
class Moderation(unittest.TestCase):
    def test_assignment_is_balanced_and_excludes_raters(self):
        m = Mock(self)
        second = service.ensure_teacher(m.d, "İkinci Hakem", True)[0]
        m.d.execute("insert into moderators values(?,?)", (m.cid, second))
        es = [e["id"] for e in m.enrollments("C")] + [e["id"] for e in m.enrollments("D")]
        for e in es:
            m.score(e, levels(3), levels(1), levels(1))
        service.assign_moderators(m.d, m.course())
        load = Counter(m.reviews(e)["Moderatör"]["user_id"] for e in es)
        self.assertEqual(sorted(load.values()), [4, 4])
        # Projeye görüş vermiş hoca hakem olamaz
        rater = m.reviews(es[0])["Dış 1"]["user_id"]
        m.d.execute("insert into moderators values(?,?)", (m.cid, rater))
        self.assertNotIn(rater, service.eligible_moderators(m.d, m.cid, m.item(es[0])))

    def test_blind_first_then_weighted_jury_shown_separately(self):
        m = Mock(self)
        e = m.enrollments("C")[0]["id"]
        m.score(e, levels(3), levels(1), levels(1))
        c = m.client(m.mod)
        page = f"/studyo/{m.cid}/hakem"
        self.assertNotIn("Hakem öncesi jüri notu", c.get(page).text)  # körden önce görünmez
        m.post(c, f"{page}/{e}", {"act": "blind", **{f"k{i}": "2" for i in range(L)}}, page=page)
        text = c.get(page).text
        self.assertIn("Hakem öncesi jüri notu", text)
        self.assertIn("Sizin kör görüşünüz", text)
        self.assertNotIn("dört görüşün ortalaması", text)
        self.assertIsNone(re.search(rf'id="fin{e}"[^>]*value=', text))  # otomatik formül önerilmez
        m.post(c, f"{page}/{e}", {"act": "decide", "final": "55", "reason": "Gerekçeli karar"}, page=page)
        it = m.item(e)
        self.assertEqual((it["status"], it["final"], it["mean"]), ("Hakem kararı", 55.0, 50.0))

    def test_no_eligible_hakem_is_reported(self):
        m = Mock(self)
        m.d.execute("delete from moderators")
        e = m.enrollments("C")[0]["id"]
        m.score(e, levels(3), levels(1), levels(1))
        m.d.commit()
        self.assertIn("uygun hakemi yok", m.client(m.admin).get(f"/studyo/{m.cid}").text)


# ============================================================================ eski veritabanı
class Migration(unittest.TestCase):
    def test_old_database_gets_v1_rule_and_keeps_results(self):
        m = Mock(self)
        e = m.enrollments("C")[0]["id"]
        hi, lo = [3, 3, 4, 4, 3, 3, 3], [2, 2, 2, 3, 2, 2, 2]
        m.score(e, hi, lo, lo)
        # v0.4 veritabanını taklit et: v0.5 sütunları yok
        for col in ("calc",):
            m.d.execute(f"alter table courses drop column {col}")
        m.d.execute("drop index if exists ux_users_email")
        m.d.execute("alter table users drop column email")
        m.d.commit()
        path = m.app.config["DB"]
        dbm.init(path)
        d = dbm.connect(path)
        self.addCleanup(d.close)
        c = d.execute("select * from courses where id=?", (m.cid,)).fetchone()
        self.assertEqual(c["calc"], "v1")  # eski dönem eski kuralıyla
        it = next(x for x in service.course_results(d, c) if x["e"]["id"] == e)
        self.assertEqual(it["mean"], 65.0)  # eski kuralla: (85 + 55 + 55) / 3 (v2 olsaydı 70)
        self.assertIn("email", [r[1] for r in d.execute("pragma table_info(users)")])
        dbm.init(path)  # tekrar çalıştırmak zararsız

    def test_legacy_admin_password_must_be_changed(self):
        from werkzeug.security import generate_password_hash
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        root = Path(t.name)
        dbm.init(root / "modulus.db")
        d = dbm.connect(root / "modulus.db")
        d.execute("insert into users(username,name,role,pw_hash) values('admin','Yönetici','admin',?)",
                  (generate_password_hash(dbm.LEGACY_ADMIN_PASSWORD, method="pbkdf2:sha256:1000"),))
        d.commit()
        d.close()
        app = create_app(root, demo=False)
        self.assertNotIn("SETUP_CODE", app.config)  # yönetici var: kurulum kodu üretilmez
        c = app.test_client()
        t_ = tok(c.get("/giris").text)
        c.post("/giris", data={"csrf": t_, "username": "admin", "password": dbm.LEGACY_ADMIN_PASSWORD})
        r = c.get("/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/parola", r.headers["Location"])


if __name__ == "__main__":
    unittest.main()
