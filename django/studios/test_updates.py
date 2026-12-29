"""Toplantı kararları: dağıtım dengesi, ek projeler, ölçütlü vize, kesinti, öğrenci sonuçları, MİAK yetkisi, KVKK."""
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from modulus import balance
from . import initial_history
from .jury import assign_referees, midterm_mark, result
from .models import (Course, Delivery, Enrollment, GuestEntry, Jury, JuryGuest, MiakHistory, ObsRecord, PrivacyNotice,
                     Review, Student, StudioGroup)
from .planning import apply_change
from .pool import apply_import, average, histories, population, preview, studio
from .test_jury import make_users


class KarneTests(TestCase):
    def setUp(self):
        self.karne, self.t1, self.t2 = make_users("karne", "t1", "t2")
        self.karne.user_permissions.add(Permission.objects.get(codename="manage_karne"))
        self.course = Course.objects.create(studio="III", term="2026 Güz")
        self.groups = []
        for code, teacher, topic in (("A", self.t1, "Toplu konut"), ("B", self.t2, "Müze")):
            g = StudioGroup.objects.create(course=self.course, code=code, capacity=6, topic=topic)
            g.teachers.add(teacher)
            self.groups.append(g)

    def student(self, n, gender, score, topic="", old=None):
        s = Student.objects.create(number=f"{n:03}", name=f"Öğrenci {n}", gender=gender)
        for i, value in enumerate([*(old or []), score]):
            term = f"{2024 + i} Güz"
            ObsRecord.objects.create(student=s, period=f"{2024 + i}-1", term=term, studio="I" if i == 0 else "II",
                                     result="pass", score=value, topic=topic)
        Enrollment.objects.create(student=s, course=self.course)
        return s

    def test_average_uses_every_past_term(self):
        s = self.student(1, "K", 50, old=[90])
        row = next(r for r in population("2026 Güz") if r["sid"] == s.pk)
        self.assertEqual((row["average"], row["score"], row["gender"]), (70, 50, "K"))
        self.assertEqual(average([dict(score=None, grade="AA", result="pass"), dict(score=0, grade="FF", result="fail")]), 50)

    def test_distribution_balances_gender_and_avoids_topic(self):
        for n in range(12):
            self.student(n, "K" if n < 6 else "E", 90 if n % 2 else 55, topic="Konut" if n in (0, 1, 6) else "Okul")
        self.course.refresh_from_db()
        apply_change(self.course.pk, self.karne, dict(action="distribute", revision=self.course.revision))
        entries = list(self.course.enrollments.select_related("student", "group"))
        for e in entries:
            if e.student.number in ("000", "001", "006"):
                self.assertEqual(e.group.code, "B")
        for g in self.groups:
            own = [e.student.gender for e in entries if e.group_id == g.pk]
            self.assertEqual((len(own), own.count("K")), (6, 3))
        self.client.force_login(self.karne)
        page = self.client.get(f"/karne/{self.course.pk}/")
        self.assertContains(page, "Grup dengesi")
        self.assertContains(page, "konu tekrarı 0")

    def test_extra_projects_beside_studio(self):
        s = self.student(1, "E", 80)
        extra = Course.objects.create(studio="YU", term="2026 Güz")
        self.assertEqual(str(extra), "Yapı Uygulama · 2026 Güz")
        Enrollment.objects.create(student=s, course=extra)
        self.assertEqual(s.enrollment_set.count(), 2)
        self.assertEqual((studio("Yapı Uygulama Projesi"), studio("restorasyon"), studio("3")), ("YU", "RES", "III"))
        rows = initial_history.parse_initial([["Öğrenci numarası", "Dönem", "Stüdyo", "Sonuç", "Cinsiyet", "Proje konusu"],
                      ["001", "2025 Güz", "Restorasyon", "Geçti", "erkek", "Cami"]], "50")
        records = preview(rows, "initial")
        self.assertEqual(records[0]["errors"], [])
        apply_import(records)
        s.refresh_from_db()
        self.assertEqual(s.gender, "E")
        self.assertEqual(histories(studios=("RES",))[s.pk][0]["topic"], "Cami")
        self.assertEqual(len(histories()[s.pk]), 1)  # I–VIII ilerlemesine karışmaz

    def test_topic_families(self):
        self.assertEqual(balance.topics("Toplu konut"), balance.topics("Konut projesi"))
        self.assertFalse(balance.topics("Toplu konut") & balance.topics("İlkokul"))


class GradingTests(TestCase):
    def setUp(self):
        self.coord, self.team, self.a, self.b, self.ref = make_users("coord", "team", "a", "b", "ref")
        self.course = Course.objects.create(studio="I", term="2026 Güz", coordinator=self.coord,
                                            published_at=timezone.now())
        group = StudioGroup.objects.create(course=self.course, code="A")
        group.teachers.add(self.team)
        self.user, self.other = make_users("ogr", "ogr2")
        self.entry = Enrollment.objects.create(course=self.course, group=group, student=Student.objects.create(
            number="1", name="Ada Can", user=self.user, must_change=False))
        self.second = Enrollment.objects.create(course=self.course, group=group, student=Student.objects.create(
            number="2", name="Efe Su", user=self.other, must_change=False))
        self.course.external_raters.add(self.a, self.b)
        self.client.force_login(self.coord)
        self.client.post(f"/studyo/{self.course.pk}/juri/", dict(action="distribute"))
        self.panel = Jury.objects.get(entry=self.entry)
        self.settings_url = f"/studyo/{self.course.pk}/ayarlar/"
        self.results = f"/studyo/{self.course.pk}/sonuclar/"

    def fresh(self):
        return Jury.objects.get(pk=self.panel.pk)

    def midterm(self, level, k=1, note="", n=7):
        self.client.force_login(self.team)
        return self.client.post(f"/studyo/{self.course.pk}/vize/{self.entry.pk}/?sinav=vize{k}", dict(
            {f"k{i}": level for i in range(n)}, note=note, seen=midterm_mark(self.fresh(), f"vize{k}")))

    def final(self, *levels):
        for user, level in zip((self.team, self.a, self.b), levels):
            self.client.force_login(user)
            r = self.client.post(f"/juri/{self.entry.pk}/", dict(
                {f"k{i}": level for i in range(7)}, action="lock", version=0, note=f"Yorum {user.username}"))
            self.assertEqual(r.status_code, 302)

    def penalty(self, exam, points, reason="Kesit paftası eksik", user=None):
        self.client.force_login(user or self.team)
        return self.client.post(f"/kesinti/{self.entry.pk}/?sinav={exam}", dict(points=points, reason=reason), follow=True)

    def criteria(self, exam, labels, weights, **more):
        self.client.force_login(self.coord)
        data = {f"label{i}": v for i, v in enumerate(labels)} | {f"w{i}": v for i, v in enumerate(weights)}
        return self.client.post(self.settings_url, dict(data, act="criteria", sinav=exam, topic="Konut", **more))

    def test_vize_has_its_own_criteria(self):
        self.assertEqual(self.criteria("vize1", ["Kavram", "Maket", "Anlatım"], [50, 30, 20]).status_code, 302)
        self.assertEqual(self.midterm(3, n=3).status_code, 302)
        self.assertEqual(self.fresh().midterm1, 75)
        self.assertEqual(len(self.fresh().criteria["labels"]), 7)
        self.assertContains(self.criteria("vize1", ["A", "B", "C"], [50, 30, 20]), "puanlaması başladığı", status_code=422)
        self.assertEqual(self.criteria("vize2", ["A", "B", "C"], [50, 30, 20]).status_code, 302)
        self.client.post(self.settings_url, dict(act="criteria_same", sinav="vize2"))
        self.assertNotIn("vize2", self.fresh().vize_criteria)

    def test_final_criteria_change_keeps_scored_vize(self):
        self.midterm(3)
        old = self.fresh().crit("vize1")["labels"]
        crit = self.course.criteria or self.panel.criteria
        mapped = dict(crit, miak=[["I.1"], *[[] for _ in crit["labels"][1:]]])
        Course.objects.filter(pk=self.course.pk).update(criteria=mapped)
        self.assertEqual(self.criteria("final", ["Bir", "İki", "Üç", "Dört"], [40, 30, 20, 10]).status_code, 302)
        panel = self.fresh()
        self.assertEqual((panel.crit("vize1")["labels"], panel.midterm1), (old, 75))
        self.assertEqual((len(panel.criteria["labels"]), len(panel.crit("vize2")["labels"])), (4, 4))
        self.course.refresh_from_db()
        self.assertEqual(self.course.criteria["miak"], [["I.1"], [], [], []])

    def test_submitted_mapping_locks_only_final(self):
        MiakHistory.objects.create(course=self.course, action="submit", actor=self.coord, actor_name="c",
                                   actor_mode="coord:I", criteria=self.panel.criteria)
        self.assertEqual(self.criteria("final", ["A", "B", "C"], [50, 30, 20]).status_code, 422)
        self.assertEqual(self.criteria("vize1", ["A", "B", "C"], [50, 30, 20]).status_code, 302)

    def test_penalty_on_vize_and_final(self):
        self.midterm(3)
        self.assertContains(self.penalty("vize1", 10, reason=""), "gerekçesini yazın")
        self.assertContains(self.penalty("vize1", "abc"), "tam sayı")
        self.penalty("vize1", 10)
        exam = result(self.fresh())["exams"][0]
        self.assertEqual((exam["value"], exam["gross"], exam["penalty"]), (65, 75, 10))
        self.assertEqual(self.penalty("final", 5, user=self.a).status_code, 404)
        self.final(3, 3, 3)
        self.penalty("final", 5)
        it = result(self.fresh())
        self.assertEqual((it["final"], it["gross"], it["penalty"]), (70, 75, 5))
        self.assertEqual(self.fresh().reviews.get(role="team").levels, [3] * 7)  # MİAK düzeyleri değişmez
        self.penalty("final", 0)
        self.assertEqual(result(self.fresh())["final"], 75)
        Course.objects.filter(pk=self.course.pk).update(closed=True)
        self.assertEqual(self.penalty("final", 5).status_code, 403)

    def test_low_critical_level_does_not_need_referee(self):
        for number, first in enumerate((3, 1)):  # yalnız bir görüş, sonra üç görüş birden kritik ölçüte 1 veriyor
            entry = (self.entry, self.second)[number]
            critical = self.panel.criteria["critical"][0]
            for user, low in ((self.team, first), (self.a, first), (self.b, 1)):
                self.client.force_login(user)
                data = {f"k{i}": 3 for i in range(7)} | {f"k{critical}": low, "action": "lock", "version": 0}
                if low == 1:
                    self.assertEqual(self.client.post(f"/juri/{entry.pk}/", data).status_code, 422)  # açıklama zorunlu
                self.client.post(f"/juri/{entry.pk}/", dict(data, note="Kritik ölçüt zayıf"))
            it = result(Jury.objects.get(entry=entry))
            self.assertEqual((it["status"], it["flags"]), ("Tamam", []))
        # Eski kuraldan kalan açık hakem görevi, bir sonraki atamada kalkar.
        old = Review.objects.create(jury=self.panel, role="referee", reviewer=self.coord)
        assign_referees(self.course)
        self.assertFalse(Review.objects.filter(pk=old.pk).exists())

    def test_final_parts_hidden_until_three_locks(self):
        self.client.force_login(self.team)
        self.client.post(f"/juri/{self.entry.pk}/", dict({f"k{i}": 4 for i in range(7)}, action="lock", version=0))
        self.client.force_login(self.coord)
        page = self.client.get(f"/studyo/{self.course.pk}/juri/")
        self.assertContains(page, "Yürütücü ekip · %50")
        self.assertNotContains(page, "<b>100,0</b>")
        for user, level in ((self.a, 3), (self.b, 3)):
            self.client.force_login(user)
            self.client.post(f"/juri/{self.entry.pk}/", dict({f"k{i}": level for i in range(7)}, action="lock", version=0))
        self.client.force_login(self.coord)
        page = self.client.get(f"/studyo/{self.course.pk}/juri/")
        self.assertContains(page, "<b>100,0</b>")
        self.assertContains(page, "87,5")
        self.assertContains(self.client.get(self.results), "Bağımsız 1 %25")

    def test_student_sees_released_results_anonymously(self):
        url = f"/sonuclarim/{self.entry.pk}/"
        guest = JuryGuest.objects.create(course=self.course, group=self.entry.group, exam="final", name="Selin Konuk")
        GuestEntry.objects.create(jury=self.panel, guest=guest, status="puan", levels=[3] * 7, note="Kesit güçlü",
                                  updated_by=self.team)
        self.midterm(2, note="Ölçek çalışılmalı")
        self.final(3, 3, 3)
        self.penalty("final", 5)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(url), "Henüz açıklanan not yok")
        self.client.force_login(self.team)
        self.assertEqual(self.client.post(self.results, dict(exam="final", on=1)).status_code, 403)
        self.client.force_login(self.coord)
        for exam in ("vize1", "final"):
            self.assertEqual(self.client.post(self.results, dict(exam=exam, on=1)).status_code, 302)
        self.client.force_login(self.user)
        page = self.client.get(url)
        for text in ("50,0", "70,0", "Kesit paftası eksik", "Kesit güçlü", "Ölçek çalışılmalı", "Yorum team"):
            self.assertContains(page, text)
        for text in ("Selin", "Konuk", "Bağımsız", "Hakem", "Yürütücü ekip", "2. Vize</small>"):
            self.assertNotContains(page, text)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.team)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_unfinished_final_does_not_reveal_process(self):
        self.course.released = ["final"]
        self.course.save()
        self.final(4, 1, 1)
        self.client.force_login(self.user)
        page = self.client.get(f"/sonuclarim/{self.entry.pk}/")
        self.assertContains(page, "Değerlendirme sürüyor")
        self.assertNotContains(page, "Yorum")

    def test_independent_work_is_one_task(self):
        self.client.force_login(self.a)
        page = self.client.get("/juri/")
        self.assertContains(page, "0 / 2 proje tamamlandı", count=1)
        self.assertContains(page, "Sıradaki projeyi değerlendir", count=1)
        self.assertNotContains(page, "Ada Can")
        self.client.post(f"/juri/{self.entry.pk}/", dict({f"k{i}": 3 for i in range(7)}, action="lock", version=0))
        self.assertContains(self.client.get(f"/juri/{self.entry.pk}/"), f"/juri/{self.second.pk}/")
        self.assertContains(self.client.get("/juri/"), "1 / 2 proje tamamlandı")

    def test_pdf_inline_and_download(self):
        d = Delivery.objects.create(entry=self.entry, kind="final", version=1,
                                    pdf=SimpleUploadedFile("x.pdf", b"%PDF-1.4 %%EOF"))
        self.addCleanup(d.pdf.delete, save=False)
        url = f"/teslim/{self.entry.pk}/final/indir/"
        self.client.force_login(self.user)
        for query, kind in (("", "inline"), ("?indir=1", "attachment")):
            r = self.client.get(url + query)
            self.assertTrue(r["Content-Disposition"].startswith(kind))
            self.assertEqual((r["Content-Type"], r["X-Frame-Options"]), ("application/pdf", "SAMEORIGIN"))
            b"".join(r.streaming_content)
        self.client.force_login(self.a)
        r = self.client.get(f"/juri/{self.entry.pk}/pdf/final/")
        self.assertIn(f"K-{self.entry.pk:03}", r["Content-Disposition"])
        b"".join(r.streaming_content)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)


class MiakPermissionTests(TestCase):
    def test_admin_grants_and_reviewer_scope(self):
        admin, coord, rev = make_users("admin", "coord", "rev")
        admin.is_superuser = admin.is_staff = True
        admin.save()
        course = Course.objects.create(studio="II", term="2026 Güz", coordinator=coord, published_at=timezone.now())
        from .jury import criteria
        crit = dict(criteria(course))
        MiakHistory.objects.create(course=course, action="submit", actor=coord, actor_name="c", actor_mode="coord:II",
                                   criteria=crit)
        self.client.force_login(rev)
        self.assertEqual(self.client.get("/miak/onay/").status_code, 403)
        self.client.force_login(admin)
        self.client.post("/gorevlendirmeler/", dict(act="grant", team="miak", user=rev.pk))
        self.client.force_login(rev)
        self.assertRedirects(self.client.get("/"), "/miak/onay/")
        self.assertContains(self.client.get("/juri/"), "1 eşleme onayınızı bekliyor")
        for url in ("/miak/", "/miak/ziyaret/", f"/miak/onay/{course.pk}/", f"/studyo/{course.pk}/miak/?bolum=esleme",
                    f"/studyo/{course.pk}/miak/", f"/studyo/{course.pk}/dosyalar/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        for url in ("/genel/", "/analiz/", f"/studyo/{course.pk}/teslimler.zip"):
            self.assertIn(self.client.get(url).status_code, (403, 404), url)
        self.assertEqual(self.client.get(f"/studyo/{course.pk}/sonuclar/").status_code, 404)
        h = MiakHistory.objects.first()
        MiakHistory.objects.filter(pk=h.pk).update(actor=rev)  # kendi gönderdiği: kimin onaylayacağı yazılır
        self.assertContains(self.client.get("/miak/onay/"), "Onaylayabilecekler: admin")
        MiakHistory.objects.filter(pk=h.pk).update(actor=coord)
        self.client.post(f"/miak/onay/{course.pk}/", dict(act="approve", revision=h.pk, reason="Kurul 12"))
        last = MiakHistory.objects.first()
        self.assertEqual((last.action, last.actor_mode), ("approve", "miak"))
        self.client.force_login(admin)
        self.client.post("/gorevlendirmeler/", dict(act="revoke", team="miak", user=rev.pk))
        self.client.force_login(rev)
        self.assertEqual(self.client.get("/miak/onay/").status_code, 403)


@override_settings(PRIVACY_NOTICE_REQUIRED=True)
class PrivacyTests(TestCase):
    def test_notice_before_password_and_after_change(self):
        admin, user = make_users("admin", "ogr")
        admin.is_superuser = True
        admin.save()
        Student.objects.create(number="1", name="Ada", user=user, must_change=True)
        self.client.force_login(user)
        self.assertRedirects(self.client.get("/parola/"), "/kvkk/")
        page = self.client.get("/kvkk/")
        self.assertContains(page, "bilgilendirildim")
        self.assertNotContains(page, "onaylıyorum")
        version = page.context["version"]
        self.assertEqual(self.client.post("/kvkk/", dict(version=version)).status_code, 422)
        self.assertEqual(self.client.post("/kvkk/", dict(version="eski", read=1)).status_code, 422)
        self.client.post("/kvkk/", dict(version=version, read=1))
        self.assertEqual(PrivacyNotice.objects.get().user, user)
        self.assertRedirects(self.client.get("/"), "/parola/")
        self.client.post("/kvkk/", dict(act="info", controller="Yetkisiz"))  # öğrenci kurum bilgisini değiştiremez
        self.client.force_login(admin)
        self.client.post("/kvkk/", dict(act="info", controller="Örnek Üniversitesi", contact="kvkk@ornek.edu.tr"))
        self.client.force_login(user)
        self.assertRedirects(self.client.get("/parola/"), "/kvkk/")
        self.assertContains(self.client.get("/kvkk/"), "Örnek Üniversitesi")
        self.client.logout()
        self.assertEqual(self.client.get("/kvkk/").status_code, 200)
