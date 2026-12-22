from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.utils import timezone

from modulus.db import academic_key

from .jury import ensure_panels
from .models import Course, Enrollment, Jury, ObsRecord, Student, StudioGroup
from .pool import population

URL = "/karne/havuz/"


class PoolTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.planner = users.create_user("karne")
        self.planner.user_permissions.add(Permission.objects.get(codename="manage_karne"))
        self.ayse = users.create_user("ayilmaz", first_name="Ayşe", last_name="Yılmaz")
        self.ayse2 = users.create_user("ayse.yilmaz", first_name="Ayşe", last_name="Yılmaz")
        self.client.force_login(self.planner)

    def preview(self, kind, text, status=200):
        page = self.client.post(URL, dict(act="preview", kind=kind, text=text))
        self.assertEqual(page.status_code, status, page.content[-600:])
        return page

    def test_pool_import_then_history_with_teacher_choice(self):
        page = self.preview("pool", "Öğrenci no\tAd soyad\tSon stüdyo\tHarf notu\tBaşarı durumu\tÖğrenci durumu\n"
                                    "100\tBir Öğrenci\tSTD II\tBB\tGeçti\tAktif öğrenci\n"
                                    "101\tİki Öğrenci\t\t\t\tYeni kayıt\n")
        self.assertContains(page, "2 kaydı aktar")
        response = self.client.post(URL, dict(act="import", kind="pool", data=page.context["raw"]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Student.objects.get(number="101").status, "new")
        self.assertEqual(ObsRecord.objects.get(student__number="100").studio, "II")

        page = self.preview("history", "Öğrenci no\tDönem\tStüdyo\tYürütücü\tHarf notu\tSonuç\tPuan\n"
                                       "100\t2025 Güz\tSTD III\tAyşe Yılmaz\tFF\tKaldı\t42\n")
        key, name, options = page.context["matches"][0]
        self.assertEqual({uid for uid, _ in options}, {self.ayse.pk, self.ayse2.pk})
        data = dict(act="import", kind="history", data=page.context["raw"])
        self.assertEqual(self.client.post(URL, data).status_code, 422)  # hesap seçilmedi
        self.assertEqual(self.client.post(URL, dict(data, **{key: self.ayse.pk})).status_code, 302)
        record = ObsRecord.objects.get(student__number="100", term="2025 Güz")
        self.assertEqual((record.result, record.score, record.teachers), ("fail", 42.0, [self.ayse.pk]))

        rows = {r["number"]: r for r in population()}
        self.assertEqual((rows["100"]["suggested"], rows["100"]["repeat"], rows["100"]["failed"]),
                         ("III", True, [self.ayse.pk]))
        self.assertEqual(rows["101"]["suggested"], "I")

    def test_rejects_bad_rows_and_changed_preview(self):
        Student.objects.create(number="200", name="Kayıtlı Ad")
        page = self.preview("pool", "Öğrenci no\tAd soyad\tSon stüdyo\n200\tBaşka Ad\tSTD IX\n")
        self.assertContains(page, "Kayıtlı ad farklı")
        self.assertContains(page, "Stüdyo I ile VIII")
        self.assertNotContains(page, "kaydı aktar")
        self.assertEqual(self.client.post(URL, dict(act="import", kind="pool", data='[{"number":"x"}]')).status_code,
                         422)
        self.assertEqual(self.client.post(URL, dict(act="import", kind="pool", data="bozuk")).status_code, 400)

    def test_student_edit_and_deactivate(self):
        self.client.post(URL, dict(act="student", number="300", name="Yeni Kişi", status="new", active="1"))
        student = Student.objects.get(number="300")
        self.assertEqual(self.client.post(URL, dict(act="student", number="300", name="X", status="new")).status_code,
                         422)
        self.client.post(URL, dict(act="student", sid=student.pk, name="Yeni Kişi", status="frozen"))
        row = next(r for r in population() if r["number"] == "300")
        self.assertEqual((row["active"], row["reason"]), (False, "Pasif hesap"))

    def test_modulus_result_counts_and_obs_overrides(self):
        course = Course.objects.create(term="2025 Güz", studio="IV", published_at=timezone.now())
        group = StudioGroup.objects.create(course=course, code="A")
        group.teachers.add(self.ayse)
        student = Student.objects.create(number="400", name="Dört")
        Enrollment.objects.create(student=student, course=course, group=group)
        ensure_panels(course)
        panel = Jury.objects.get(entry__student=student)
        panel.midterm1 = panel.midterm2 = 80
        panel.save()
        panel.reviews.update(levels=[3] * 7, score=80, locked=timezone.now())
        row = next(r for r in population() if r["number"] == "400")
        self.assertEqual((row["suggested"], row["last"], row["history"][-1]["source"]), ("V", [self.ayse.pk], "MODULUS"))
        self.assertEqual(next(r for r in population("2025 Güz") if r["number"] == "400")["history"], [])
        ObsRecord.objects.create(student=student, period=academic_key("2025 Güz"), term="2025 Güz", studio="IV", result="fail")
        row = next(r for r in population() if r["number"] == "400")
        self.assertEqual((row["suggested"], row["history"][-1]["source"], len(row["history"])), ("IV", "OBS", 1))

    def test_requires_permission(self):
        self.client.force_login(self.ayse)
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.assertEqual(self.client.get("/karne/sablon/pool.xlsx").status_code, 403)
