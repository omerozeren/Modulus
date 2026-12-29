import json

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from .models import Course, Enrollment, Student, StudioGroup, Jury, Review
from .jury import midterm_mark, result


def make_users(*names):
    return [get_user_model().objects.create_user(name) for name in names]


class JuryTests(TestCase):
    def setUp(self):
        self.coord, self.team, self.co, self.a, self.b, self.ref = make_users("coord", "team", "co", "a", "b", "ref")
        self.course = Course.objects.create(studio="I", term="2026 Güz", coordinator=self.coord,
                                            published_at=timezone.now())
        group = StudioGroup.objects.create(course=self.course, code="A")
        group.teachers.add(self.team, self.co)
        student = Student.objects.create(number="001", name="Gizli Soyad")
        self.entry = Enrollment.objects.create(student=student, course=self.course, group=group)
        self.url = f"/juri/{self.entry.pk}/"
        self.manage = f"/studyo/{self.course.pk}/juri/"
        self.client.force_login(self.coord)
        for action, user in (("ext_add", self.a), ("ext_add", self.b), ("mod_add", self.ref)):
            self.assertEqual(self.client.post(self.manage, dict(action=action, user=user.pk)).status_code, 302)
        self.assertEqual(self.client.post(self.manage, dict(action="distribute")).status_code, 302)
        self.panel = Jury.objects.get(entry=self.entry)

    def vote(self, user, level, action="lock", version=0, note=""):
        self.client.force_login(user)
        return self.client.post(self.url, dict(action=action, version=version, note=note,
                                **{f"k{i}": level for i in range(7)}))

    def test_distribution_fills_independent_slots(self):
        people = set(self.panel.reviews.filter(role__in=("first", "second")).values_list("reviewer", flat=True))
        self.assertEqual(people, {self.a.pk, self.b.pk})
        self.assertIsNone(self.panel.reviews.get(role="team").reviewer)

    def test_blind_referee(self):
        self.assertEqual(self.vote(self.ref, 3).status_code, 404)
        self.assertEqual(self.vote(self.team, 3, note="Ekip gerekçesi").status_code, 302)
        self.assertEqual(self.vote(self.a, 2).status_code, 302)
        self.assertEqual(self.vote(self.b, 3).status_code, 302)
        self.client.force_login(self.ref)
        page = self.client.get(self.url)
        self.assertNotContains(page, "Gizli Soyad")
        self.assertNotContains(page, "Ekip gerekçesi")
        decision = dict(action="decide", final="64.5", reason="Proje ölçeği yeterli")
        self.assertEqual(self.client.post(self.url, decision).status_code, 422)
        self.assertEqual(self.vote(self.ref, 3).status_code, 302)
        self.assertContains(self.client.get(self.url), "Ekip gerekçesi")
        self.assertEqual(self.client.post(self.url, decision).status_code, 302)
        self.assertEqual(self.client.post(self.url, decision).status_code, 409)
        self.panel.refresh_from_db()
        self.assertEqual(result(self.panel)["final"], 64.5)

    def test_draft_and_lock_by_any_group_teacher(self):
        self.assertEqual(self.vote(self.team, 1).status_code, 422)
        self.assertEqual(self.vote(self.team, 3, "draft").status_code, 302)
        self.assertIsNone(result(self.panel)["final"])
        self.assertEqual(self.vote(self.co, 2).status_code, 409)
        self.assertEqual(self.vote(self.co, 3, version=1).status_code, 302)
        self.assertEqual(self.panel.reviews.get(role="team").reviewer, self.co)
        self.assertEqual(self.vote(self.team, 4, version=2).status_code, 409)
        for user in (self.a, self.b):
            self.assertEqual(self.vote(user, 3).status_code, 302)
        self.assertEqual(result(self.panel)["final"], 75)
        self.assertEqual(self.vote(self.ref, 4).status_code, 404)

    def test_autosave_personal_draft(self):
        self.client.force_login(self.a)
        save = f"/juri/{self.entry.pk}/taslak/"
        data = json.dumps({"k": {"0": 3, "1": "9"}, "note": "ilk not"})
        self.assertEqual(self.client.post(save, {"data": data}).json(), {"ok": True})
        self.assertEqual(self.client.post(save, {"data": "[1]"}).status_code, 400)
        review = self.panel.reviews.get(reviewer=self.a)
        self.assertEqual((review.version, review.levels), (0, []))  # görüş ve sürüm değişmez
        page = self.client.get(self.url)
        self.assertRegex(page.content.decode(), r'name="k0" value="3"[^>]*checked')
        self.assertNotRegex(page.content.decode(), r'name="k1" value="\d"[^>]*checked')  # geçersiz düzey atılır
        self.assertContains(page, "ilk not")
        self.client.force_login(self.b)  # taslak kişiseldir
        self.assertNotContains(self.client.get(self.url), "ilk not")
        self.assertEqual(self.vote(self.a, 3, "confirm").status_code, 302)  # confirm = lock
        review.refresh_from_db()
        self.assertTrue(review.locked)
        self.assertFalse(review.drafts.exists())
        self.client.force_login(self.a)
        self.assertEqual(self.client.post(save, {"data": data}).status_code, 409)

    def test_results_page_visibility_blind_and_csv(self):
        other = StudioGroup.objects.create(course=self.course, code="B")
        other_teacher, = make_users("diger")
        other.teachers.add(other_teacher)
        Enrollment.objects.create(student=Student.objects.create(number="002", name="=HYPERLINK(1)"),
                                  course=self.course, group=other)
        from .jury import ensure_panels
        ensure_panels(self.course)
        self.vote(self.team, 3)
        url = f"/studyo/{self.course.pk}/sonuclar/"
        self.client.force_login(self.team)
        page = self.client.get(url)
        self.assertContains(page, "Gizli Soyad")
        self.assertNotContains(page, "HYPERLINK")  # yürütücü yalnızca kendi grubunu görür
        self.client.force_login(self.a)  # kilitlenmemiş bağımsız görevi var: kör kural
        self.assertEqual(self.client.get(url).status_code, 404)  # stüdyoda grubu yok, görünmez
        self.course.coordinator = self.a
        self.course.save()
        self.assertEqual(self.client.get(url).status_code, 403)
        self.vote(self.a, 3)
        self.assertContains(self.client.get(url), "HYPERLINK")
        csv = self.client.get(url + "?csv=1").content.decode()
        self.assertIn("'=HYPERLINK(1)", csv)
        self.assertIn("001;Gizli Soyad;A", csv)

    def test_settings_rules_criteria_lock_and_close(self):
        url = f"/studyo/{self.course.pk}/ayarlar/"
        self.client.force_login(self.team)
        self.assertContains(self.client.get(url), "Geçme sınırı 50")
        self.assertEqual(self.client.post(url, dict(act="rules")).status_code, 403)
        self.client.force_login(self.coord)
        rules_ = dict(act="rules", pass_mark="60", diff_threshold="10", vize_weight="30", final_min="40")
        self.assertEqual(self.client.post(url, {**rules_, "pass_mark": "120"}).status_code, 422)
        self.assertEqual(self.client.post(url, rules_).status_code, 302)
        self.course.refresh_from_db()
        self.assertEqual((self.course.pass_mark, self.course.vize_weight, self.course.final_min), (60, 30, 40))
        crit = {f"label{i}": f"Ölçüt {i}" for i in range(7)}
        crit.update({f"w{i}": w for i, w in enumerate(("10", "20", "10", "20", "10", "10", "20"))})
        crit.update(act="criteria", topic="Yeni konu", crit0="1", rub0_2="Asgari", ev0="Pafta")
        self.assertContains(self.client.post(url, {**crit, "w0": "11"}), "toplamı 100", status_code=422)
        self.assertEqual(self.client.post(url, crit).status_code, 302)
        self.panel.refresh_from_db()
        self.assertEqual((self.panel.criteria["labels"][0], self.panel.criteria["critical"],
                          self.panel.criteria["desc"][0], self.panel.criteria["topic"]),
                         ("Ölçüt 0", [0], "Asgari", "Yeni konu"))
        self.vote(self.team, 3)  # ilk kilitli görüş: kurallar kilitlenir
        self.client.force_login(self.coord)
        self.assertContains(self.client.post(url, rules_), "Puanlama başladığı", status_code=422)
        page = self.client.post(url, dict(act="close"))
        self.assertContains(page, "eksik tamamlanmadan", status_code=422)
        self.assertContains(self.client.get(url), "vize notu eksik")
        empty = Course.objects.create(studio="II", term="2026 Güz", coordinator=self.coord,
                                      published_at=timezone.now())
        self.assertEqual(self.client.post(f"/studyo/{empty.pk}/ayarlar/", dict(act="close")).status_code, 302)
        empty.refresh_from_db()
        self.assertTrue(empty.closed)

    def test_home_cards(self):
        self.vote(self.team, 3)
        self.assertContains(self.client.get("/"), "Final · 1/1 not kilitlendi")
        self.client.force_login(self.coord)
        self.assertContains(self.client.get("/"), "1 eksik")
        self.client.force_login(self.a)
        self.assertContains(self.client.get("/juri/"), "K-")  # bağımsız jüri görevini görür

    def test_referee_rules(self):
        self.client.force_login(self.coord)
        self.assertEqual(self.client.post(self.manage, dict(action="mod_add", user=self.coord.pk)).status_code, 422)
        backup, = make_users("yedek")
        for user in (self.a, self.co, backup):  # projeye görüş veren ve öğrencinin birimindeki kişi hakem olamaz
            self.client.post(self.manage, dict(action="mod_add", user=user.pk))
        self.vote(self.team, 3)
        self.vote(self.a, 2)
        self.vote(self.b, 3)
        self.assertEqual(self.panel.reviews.get(role="referee").reviewer, self.ref)
        self.client.force_login(self.coord)
        self.client.post(self.manage, dict(action="mod_remove", user=self.ref.pk))
        self.assertEqual(self.panel.reviews.get(role="referee").reviewer, backup)
        self.assertEqual(self.vote(self.ref, 3).status_code, 404)

    def test_manual_flag_sends_to_referee(self):
        for user in (self.team, self.a, self.b):
            self.assertEqual(self.vote(user, 3).status_code, 302)
        self.assertEqual(result(self.panel)["status"], "Tamam")
        self.client.force_login(self.coord)
        self.assertContains(self.client.get(self.manage), "Hakeme gönder")
        flag = dict(action="flag", entry=self.entry.pk, reason="kısa")
        self.assertEqual(self.client.post(self.manage, flag).status_code, 422)
        flag["reason"] = "Sunum   ile pafta  uyuşmuyor"
        self.assertEqual(self.client.post(self.manage, flag).status_code, 302)
        self.panel.refresh_from_db()
        outcome = result(self.panel)
        self.assertEqual(outcome["status"], "Hakemde")
        self.assertIn("Koordinatör incelemeye aldı: Sunum ile pafta uyuşmuyor", outcome["flags"])
        self.assertEqual(self.panel.reviews.get(role="referee").reviewer, self.ref)
        self.assertNotContains(self.client.get(self.manage), "<summary>Hakeme gönder</summary>")
        self.assertEqual(self.vote(self.ref, 3).status_code, 302)

    def test_reopen_and_correction_history(self):
        self.vote(self.team, 3)
        self.vote(self.a, 2)
        self.vote(self.b, 3)
        self.assertTrue(self.panel.reviews.filter(role="referee").exists())
        first = self.panel.reviews.get(reviewer=self.a)
        self.client.force_login(self.coord)
        data = dict(action="reopen", review=first.pk, reason="Ölçüt 3 yanlış işaretlendi")
        self.assertEqual(self.client.post(self.manage, dict(data, reason="kısa")).status_code, 422)
        self.assertEqual(self.client.post(self.manage, data).status_code, 302)
        first.refresh_from_db()
        self.assertIsNone(first.locked)
        self.assertFalse(self.panel.reviews.filter(role="referee").exists())  # kilitsiz hakem ataması kalktı
        self.assertEqual(result(self.panel)["status"], "Eksik")
        self.assertEqual(self.client.post(self.manage, data).status_code, 422)  # artık kilitli değil
        self.client.force_login(self.a)
        self.assertContains(self.client.get(self.url), "Ölçüt 3 yanlış işaretlendi")
        self.assertEqual(self.vote(self.a, 3, version=1).status_code, 409)  # eski form
        self.assertEqual(self.vote(self.a, 3, version=2).status_code, 302)
        log = first.reopens.get()
        self.assertEqual((log.old_score, log.new_score, log.relocked_by), (50, 75, self.a))
        self.assertEqual(result(self.panel)["status"], "Tamam")
        self.client.force_login(self.coord)
        self.assertContains(self.client.get(self.manage), "Düzeltme kayıtları")

    def test_no_reopen_after_decision_or_for_referee(self):
        self.vote(self.team, 3)
        self.vote(self.a, 2)
        self.vote(self.b, 3)
        self.vote(self.ref, 3)
        self.client.force_login(self.ref)
        self.client.post(self.url, dict(action="decide", final="60", reason="Gerekçeli karar"))
        self.client.force_login(self.coord)
        for review in self.panel.reviews.all():
            response = self.client.post(self.manage, dict(action="reopen", review=review.pk, reason="Düzeltme gerek"))
            self.assertContains(response, "Hakem kararı verilmiş", status_code=422)
        self.assertNotContains(self.client.get(self.manage), "<summary>Düzeltmeye aç</summary>")

    def test_blind_coordinator(self):
        self.vote(self.team, 3, note="Ekip gerekçesi")
        Review.objects.filter(jury=self.panel, role="first").update(reviewer=self.coord)
        self.client.force_login(self.coord)
        page = self.client.get(self.manage)
        self.assertContains(page, "gizli")
        self.assertNotContains(page, "Düzeltmeye aç")
        team = self.panel.reviews.get(role="team")
        response = self.client.post(self.manage, dict(action="reopen", review=team.pk, reason="Düzeltme gerek"))
        self.assertContains(response, "kilitleyene kadar", status_code=422)
        self.assertEqual(self.vote(self.coord, 3).status_code, 302)
        self.client.force_login(self.coord)
        self.assertContains(self.client.get(self.manage), "<summary>Düzeltmeye aç</summary>")

    def test_pdf_snapshot_and_blind_access(self):
        import tempfile
        from django.core.files.base import ContentFile
        from .models import Delivery

        with tempfile.TemporaryDirectory() as folder, self.settings(MEDIA_ROOT=folder):
            work = Delivery.objects.create(entry=self.entry, kind="final", version=1,
                                           pdf=ContentFile(b"old", name="old.pdf"))
            page = self.vote(self.team, 3)
            self.assertEqual(page.status_code, 409)
            self.assertNotContains(page, "Görüşünüz kilitlendi", status_code=409)
            data = dict(action="lock", version=0, files="1-0", **{f"k{i}": 3 for i in range(7)})
            self.assertEqual(self.client.post(self.url, data).status_code, 302)
            work.pdf.save("new.pdf", ContentFile(b"new"))
            self.client.force_login(self.a)
            url = self.url+"pdf/final/"
            self.assertEqual(b"".join(self.client.get(url).streaming_content), b"old")
            self.assertEqual(self.client.get(self.url+"pdf/vize1/").status_code, 404)
            self.client.force_login(self.ref)
            self.assertEqual(self.client.get(url).status_code, 404)


class DistributionTests(TestCase):
    def setUp(self):
        self.coord, *self.teachers = make_users("coord", "ta", "tb", "tc")
        self.course = Course.objects.create(studio="II", term="2026 Güz", coordinator=self.coord,
                                            published_at=timezone.now())
        self.groups = []
        for code, teacher in zip("ABC", self.teachers):
            group = StudioGroup.objects.create(course=self.course, code=code)
            group.teachers.add(teacher)
            self.groups.append(group)
        self.entry = Enrollment.objects.create(student=Student.objects.create(number="9", name="Ece"),
                                               course=self.course, group=self.groups[0])
        self.url = f"/studyo/{self.course.pk}/juri/"
        self.client.force_login(self.coord)

    def independents(self):
        return set(Review.objects.filter(jury__entry=self.entry, role__in=("first", "second"))
                   .values_list("reviewer", flat=True))

    def test_preview_then_distribute_and_units(self):
        page = self.client.get(self.url)
        self.assertContains(page, "2 görevi bu ön izlemeye göre dağıt")
        self.assertEqual(self.independents(), {None})
        self.client.post(self.url, dict(action="distribute"))
        self.assertEqual(self.independents(), {self.teachers[1].pk, self.teachers[2].pk})
        lonely = dict(action="units", **{f"unit_{self.groups[0].pk}": "1"})
        self.assertEqual(self.client.post(self.url, lonely).status_code, 422)
        joint = dict(action="units", **{f"unit_{g.pk}": "1" for g in self.groups[:2]})
        self.assertEqual(self.client.post(self.url, joint).status_code, 302)
        self.assertEqual(self.independents(), {self.teachers[2].pk, None})
        outsider, = make_users("dis")
        self.assertEqual(self.client.post(self.url, dict(action="ext_add", user=self.teachers[1].pk)).status_code, 422)
        self.client.post(self.url, dict(action="ext_add", user=outsider.pk))
        self.client.post(self.url, dict(action="distribute"))
        self.assertEqual(self.independents(), {self.teachers[2].pk, outsider.pk})

    def test_only_coordinator_manages(self):
        self.client.force_login(self.teachers[0])
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url, dict(action="distribute")).status_code, 404)


class VizeAbsentTests(TestCase):
    def setUp(self):
        self.coord, self.team, self.co, self.a, self.b = make_users("coord", "team", "co", "a", "b")
        self.course = Course.objects.create(studio="I", term="2026 Güz", coordinator=self.coord,
                                            published_at=timezone.now())
        group = StudioGroup.objects.create(course=self.course, code="A")
        group.teachers.add(self.team, self.co)
        self.entry = Enrollment.objects.create(student=Student.objects.create(number="7", name="Can"),
                                               course=self.course, group=group)
        self.course.external_raters.add(self.a, self.b)
        self.client.force_login(self.coord)
        self.client.post(f"/studyo/{self.course.pk}/juri/", dict(action="distribute"))
        self.url = f"/studyo/{self.course.pk}/vize/"
        self.roster = f"/studyo/{self.course.pk}/teslim/final/"
        self.panel = Jury.objects.get(entry=self.entry)

    def state(self, new, old=0, k=1):
        return {f"m{k}_{self.entry.pk}": new, f"om{k}_{self.entry.pk}": old}

    def grade(self, level, k=1, action="save", note="", seen=None, **levels):
        url = f"{self.url}{self.entry.pk}/?sinav=vize{k}"
        self.panel.refresh_from_db()
        data = {"action": action, "note": note, "seen": seen or midterm_mark(self.panel, f"vize{k}"),
                **{f"k{i}": level for i in range(7)}, **levels}
        return self.client.post(url, data)

    def test_vize_entry_conflict_and_clash(self):
        self.client.force_login(self.coord)  # yalnızca grubun yürütücüleri
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.force_login(self.team)
        self.assertEqual(self.client.get(f"{self.url}{self.entry.pk}/?sinav=final").status_code, 404)
        opened = midterm_mark(self.panel, "vize1")
        self.assertEqual(self.grade(3).status_code, 302)
        self.assertRedirects(self.grade(4, k=2, action="next"), self.url + "?sinav=vize2")
        self.panel.refresh_from_db()
        self.assertEqual((self.panel.midterm1, self.panel.midterm1_state, self.panel.midterm1_levels), (75, 4, [3] * 7))
        self.assertEqual(result(self.panel)["vize"], 87.5)
        self.client.force_login(self.co)  # ekranı ilk not kaydedilmeden önce açmış
        self.assertContains(self.grade(2, seen=opened), "siz ekranı açtıktan sonra değişti", status_code=409)
        self.assertContains(self.grade(2, k0=""), "Bütün ölçütleri", status_code=422)
        self.assertContains(self.grade(0), "açıklama yazın", status_code=422)
        self.assertEqual(self.grade(9).status_code, 422)
        page = self.client.post(self.url, self.state(1, old=4))
        self.assertContains(page, "birlikte kaydedilemez", status_code=409)
        self.panel.refresh_from_db()
        self.assertEqual(self.panel.midterm1, 75)
        self.assertEqual(self.grade(0, action="clear").status_code, 302)
        self.assertEqual(self.client.post(self.url, self.state(2)).status_code, 302)
        self.assertEqual(self.client.post(self.url, self.state(1)).status_code, 409)  # başkası mazeretli yapmış
        self.panel.refresh_from_db()
        self.assertEqual((self.panel.midterm1, self.panel.midterm1_state), (None, 2))
        self.assertIsNone(result(self.panel)["vize"])
        self.client.post(self.url, {f"v1_{self.entry.pk}": "95"})  # elle yazılan sayı artık not olmaz
        self.panel.refresh_from_db()
        self.assertIsNone(self.panel.midterm1)

    def test_absent_releases_and_restores_tasks(self):
        self.client.force_login(self.a)
        lock = dict(action="lock", version=0, **{f"k{i}": 3 for i in range(7)})
        self.assertEqual(self.client.post(f"/juri/{self.entry.pk}/", lock).status_code, 302)
        self.client.force_login(self.team)
        self.client.post(self.roster, dict(action="absent", entry=self.entry.pk, value="1"))
        self.entry.refresh_from_db()
        self.assertTrue(self.entry.absent)
        reviewers = dict(self.panel.reviews.values_list("role", "reviewer"))
        locked_role = self.panel.reviews.get(reviewer=self.a).role
        self.assertEqual({r for k, r in reviewers.items() if k in ("first", "second")}, {self.a.pk, None})
        self.assertEqual(result(Jury.objects.get(pk=self.panel.pk))["status"], "Devamsız")
        self.assertEqual(self.client.get(f"/juri/{self.entry.pk}/").status_code, 404)
        self.assertContains(self.client.get(self.roster + "?eksik=1"), "<h2>0 öğrenci</h2>")
        self.client.post(self.roster, dict(action="absent", entry=self.entry.pk, value="0"))
        self.assertEqual(set(self.panel.reviews.filter(role__in=("first", "second")).values_list("reviewer", flat=True)),
                         {self.a.pk, self.b.pk})
        self.assertEqual(self.panel.reviews.get(reviewer=self.a).role, locked_role)


class GuestJuryTests(TestCase):
    def setUp(self):
        self.coord, self.team, self.co, self.a, self.b = make_users("coord", "team", "co", "a", "b")
        self.course = Course.objects.create(studio="I", term="2026 Güz", coordinator=self.coord,
                                            published_at=timezone.now())
        group = StudioGroup.objects.create(course=self.course, code="A")
        group.teachers.add(self.team, self.co)
        self.entry = Enrollment.objects.create(student=Student.objects.create(number="5", name="Ada"),
                                               course=self.course, group=group)
        self.course.external_raters.add(self.a, self.b)
        self.client.force_login(self.coord)
        self.client.post(f"/studyo/{self.course.pk}/juri/", dict(action="distribute"))
        self.panel = Jury.objects.get(entry=self.entry)
        self.list = f"/studyo/{self.course.pk}/konuk/"
        self.form = f"{self.list}{self.entry.pk}/"
        self.vote_url = f"/juri/{self.entry.pk}/"
        self.client.force_login(self.team)
        self.assertContains(self.client.post(self.list, dict(action="add", name="Al"), follow=True), "adını ve soyadını")
        for name in ("Selin Konuk", "Mert Misafir"):
            self.client.post(self.list, dict(action="add", name=name, institution="X Mimarlık"))
        self.assertContains(self.client.post(self.list, dict(action="add", name="selin  konuk"), follow=True),
                            "zaten var")
        from .models import JuryGuest
        self.g1, self.g2 = JuryGuest.objects.order_by("pk")

    def guest(self, g, level=None, version=0, absent=False, note=""):
        data = {f"g{g.pk}_v": version, f"g{g.pk}_note": note}
        if absent:
            data[f"g{g.pk}_st"] = "katilmadi"
        elif level is not None:
            data.update({f"g{g.pk}_k{i}": level for i in range(7)})
        return data

    def lock(self, user, level=3, seen=None, version=0):
        self.client.force_login(user)
        data = dict(action="lock", version=version, **{f"k{i}": level for i in range(7)})
        if seen is not None:
            data["seen"] = json.dumps(seen)
        return self.client.post(self.vote_url, data)

    def test_exam_scope_and_weighted_midterm(self):
        from .evidence_views import guest_report
        from .guests import contributions
        first, second = "?sinav=vize1", "?sinav=vize2"
        vize = f"/studyo/{self.course.pk}/vize/"
        for name in ("Selin Konuk", "Oya Konuk"):
            self.client.post(self.list + first, dict(action="add", name=name))
        g1, g2 = self.entry.group.guests.filter(exam="vize1").order_by("pk")
        page = self.client.get(self.form + first)
        self.assertContains(page, 'type="radio"', count=70)
        self.assertNotContains(page, "Mert Misafir")
        self.assertNotContains(self.client.get(self.form + second), "Selin Konuk")
        self.assertEqual(self.client.post(self.form + second, self.guest(g1, 3)).status_code, 404)
        self.assertEqual(self.client.post(self.list + second, dict(action="toggle", guest=g1.pk)).status_code, 404)
        self.assertEqual(self.client.post(self.list + second, dict(action="weight", weight=66,
                                                                  sinav="vize1")).status_code, 404)
        grade = f"{vize}{self.entry.pk}/"
        marks = {f"k{i}": 3 for i in range(7)}
        self.client.post(grade + first, {**marks, "seen": midterm_mark(self.panel, "vize1")})
        self.panel.refresh_from_db()
        self.assertEqual((self.panel.midterm1, self.panel.midterm2), (75, None))
        self.assertIsNone(result(self.panel)["exams"][0]["value"])
        self.client.post(grade + second, {**marks, "k0": 4, "seen": midterm_mark(self.panel, "vize2")})
        self.client.post(self.form, dict(self.guest(self.g1, 2), action="draft"))
        data = dict(self.guest(g1, 4), **self.guest(g2, 2), action="confirm_final")
        self.assertRedirects(self.client.post(self.form + first, data), grade + first)
        from .models import GuestDraft
        self.assertTrue(GuestDraft.objects.filter(guest=self.g1).exists())
        self.panel.refresh_from_db()
        self.assertEqual(result(self.panel)["exams"][0]["value"], 75)
        self.client.post(self.list + first, dict(action="weight", weight=60, previous=80))
        self.client.post(self.list + first, dict(action="weight", weight=50, previous=80))
        self.client.post(self.list + first, dict(action="weight", weight=101))
        self.panel.refresh_from_db()
        self.assertEqual(result(self.panel)["exams"][0]["value"], 75)
        self.assertEqual(self.panel.midterm1, 75)
        self.assertEqual(self.panel.entry.group.final_weight, 80)
        self.assertContains(self.client.get(vize + first), "Yürütücü %60")
        self.assertContains(self.client.get(vize + second), "Yürütücü %80")
        self.assertEqual([row["diff"] for row in contributions(self.course)], [None, None, 25, -25])
        self.assertEqual(list(guest_report(self.course))[-1][3], "1. Vize")
        self.client.force_login(self.coord)
        summary = f"/studyo/{self.course.pk}/juri/" + first
        overview = self.client.get(summary)
        self.assertContains(overview, "Yürütücü %60")
        self.assertContains(overview, "Oya Konuk")
        self.assertNotContains(overview, "Mert Misafir")
        self.assertEqual(self.client.post(summary, dict(action="distribute")).status_code, 403)
        self.client.force_login(self.team)
        self.assertEqual(self.client.post(self.form + first, dict(action="clear:" + str(g1.pk),
                                                                 **self.guest(g1, version=1))).status_code, 302)
        self.assertIsNone(result(self.panel)["exams"][0]["value"])
        self.client.force_login(self.a)
        self.assertEqual(self.client.post(self.list + first, dict(action="weight", weight=0)).status_code, 404)

    def test_final_lock_and_midterm_independence(self):
        self.client.post(self.list, dict(action="weight", weight=60))
        self.client.post(self.form, dict(self.guest(self.g1, 4), **self.guest(self.g2, 2), action="confirm"))
        self.assertEqual(self.lock(self.team, level=2).status_code, 302)
        self.panel.refresh_from_db()
        self.assertEqual(self.panel.reviews.get(role="team").score, 60)
        self.assertEqual([r["weight"] for r in self.panel.panel], [60, 20, 20])
        self.client.post(self.list, dict(action="weight", weight=20))
        self.assertContains(self.client.get(self.list), "Yürütücü %60")
        self.client.post(self.list + "?sinav=vize2", dict(action="add", name="Son Konuk"))
        g = self.entry.group.guests.get(exam="vize2")
        self.client.post(self.form + "?sinav=vize2", dict(self.guest(g, absent=True), action="confirm"))
        self.panel.midterm2 = 50
        self.panel.save()
        self.assertEqual(result(self.panel)["exams"][1]["value"], 50)
        self.assertTrue(self.panel.guest_entries.filter(guest=g, status="katilmadi").exists())

    def test_task_cards_and_step_links(self):
        from .jury import ensure_panels
        Enrollment.objects.create(course=self.course, group=self.entry.group,
                                  student=Student.objects.create(number="6", name="Başka Öğrenci"))
        ensure_panels(self.course)
        page = self.client.get("/juri/")
        for label in ("1. Vize", "2. Vize", "Final"):
            self.assertContains(page, f"<b>{label}</b>", count=1)
        self.assertNotContains(page, "<h2>Bağımsız değerlendirme</h2>")
        self.assertNotContains(page, "<h2>Hakemlik</h2>")
        root = f"/studyo/{self.course.pk}/"
        page = self.client.get(root + "final/")
        for title in ("Final teslim tarihi", "Süreç teslim tarihi", "Konuk jüri not girişi", "Yürütücü not girişi"):
            self.assertContains(page, title)
        self.assertContains(self.client.get(root + "devamsizlik/"), "Dönem devamsızlığı")
        self.assertContains(self.client.get(root + "vize/?sinav=vize2"), "2. vize not girişi")

    def test_guest_flow_and_weighted_average(self):
        self.assertRedirects(self.client.get(self.vote_url), self.form)
        self.assertEqual(self.lock(self.team).status_code, 409)  # bekleyen konuk varken kilitlenmez
        partial = {**self.guest(self.g1, 4), f"g{self.g2.pk}_v": 0}
        self.assertEqual(self.client.post(self.form, dict(partial, action="confirm")).status_code, 422)
        self.assertFalse(self.panel.guest_entries.exists())  # hepsi ya da hiçbiri
        self.client.post(self.form, dict(self.guest(self.g1, 2), action="draft"))
        self.client.force_login(self.co)
        self.assertNotContains(self.client.get(self.form), "Taslak (sizin)")  # taslak kişiseldir
        confirm = dict(self.guest(self.g1, 4, note="Güçlü kesit"), **self.guest(self.g2, absent=True), action="confirm_final")
        self.assertRedirects(self.client.post(self.form, confirm), self.vote_url, fetch_redirect_response=False)
        self.client.force_login(self.team)
        stale = dict(self.guest(self.g1, 3), **self.guest(self.g2, absent=True), action="confirm")
        self.assertEqual(self.client.post(self.form, stale).status_code, 409)  # co ekran açıldıktan sonra onayladı
        self.assertContains(self.client.get(self.form), "Taslak (sizin)")  # kendi girişi taslakta kaldı
        page = self.client.get(self.vote_url)
        self.assertContains(page, "Selin Konuk · 100,0")
        self.assertContains(page, "Mert Misafir")
        self.assertEqual(self.lock(self.team, seen={str(self.g1.pk): "0"}).status_code, 409)
        seen = {str(e.guest_id): str(e.version) for e in self.panel.guest_entries.all()}
        self.assertEqual(self.lock(self.team, seen=seen).status_code, 302)
        team = self.panel.reviews.get(role="team")
        self.assertEqual((team.score, team.levels[0], team.reviewer), (80, 3.2, self.team))
        self.assertIn("Konuk Selin Konuk: Güçlü kesit", team.note)
        self.panel.refresh_from_db()
        self.assertEqual([row["guest"] for row in self.panel.panel], [0, self.g1.pk])
        from .models import GuestDraft
        self.assertFalse(GuestDraft.objects.exists())
        for user in (self.a, self.b):
            self.client.force_login(user)
            self.client.post(self.vote_url, dict(action="lock", version=0, **{f"k{i}": 3 for i in range(7)}))
        self.assertEqual(result(Jury.objects.get(pk=self.panel.pk))["mean"], 77.5)  # 80×0,5 + 75×0,25 + 75×0,25
        self.client.force_login(self.coord)
        self.assertContains(self.client.get(f"/studyo/{self.course.pk}/juri/"), "+25,0")

    def test_reopen_keeps_guest_scores_and_marks_new_guest_absent(self):
        self.client.post(self.form, dict(self.guest(self.g1, 4), **self.guest(self.g2, absent=True), action="confirm"))
        seen = {str(e.guest_id): str(e.version) for e in self.panel.guest_entries.all()}
        self.assertEqual(self.lock(self.team, seen=seen).status_code, 302)
        self.client.post(self.list, dict(action="toggle", guest=self.g1.pk))  # listeden çıkan konuk sütunu kalır
        self.client.post(self.list, dict(action="add", name="Yeni Konuk"))
        team = self.panel.reviews.get(role="team")
        self.client.force_login(self.coord)
        self.client.post(f"/studyo/{self.course.pk}/juri/", dict(action="reopen", review=team.pk, reason="Ekip notu hatalı"))
        log = team.reopens.get()
        self.assertEqual((log.old_score, len(log.old_panel)), (80, 2))
        statuses = dict(self.panel.guest_entries.values_list("guest__name", "status"))
        self.assertEqual(statuses, {"Selin Konuk": "puan", "Mert Misafir": "katilmadi", "Yeni Konuk": "katilmadi"})
        self.client.force_login(self.team)
        self.assertContains(self.client.get(self.form), "Selin Konuk")
        seen = {str(e.guest_id): str(e.version) for e in self.panel.guest_entries.all()}
        self.assertEqual(self.lock(self.co, level=2, seen=seen, version=2).status_code, 302)
        log.refresh_from_db()
        self.assertEqual((log.new_score, log.relocked_by), (60, self.co))  # 50 × %80 + 100 × %20
