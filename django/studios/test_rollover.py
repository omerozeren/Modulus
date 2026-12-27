from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from modulus.db import academic_key
from modulus.xlsx import make_xlsx, read_file

from .initial_history import COLUMNS
from .jury import ensure_panels
from .models import Course, Enrollment, ObsRecord, Student, StudioGroup
from .pool import population
from .suggest import following_term


class Rollover(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.planner = users.create_user("karne")
        self.planner.user_permissions.add(Permission.objects.get(codename="manage_karne"))
        self.a = users.create_user("hoca1", first_name="İpek", last_name="Yalçın")
        self.b = users.create_user("hoca2", first_name="Mert", last_name="Kaya")
        self.c = users.create_user("hoca3", first_name="Sevgi", last_name="Kaya")
        self.client.force_login(self.planner)
        self.pool = reverse("pool")
        self.plans = reverse("plans")
        self.suggest = reverse("suggest") + "?donem=2027+Bahar"

    def preview(self, **data):
        return self.client.post(self.pool, dict(act="preview", kind="initial", **data))

    def save(self, page, **data):
        return self.client.post(self.pool, dict(act="import", kind="initial", data=page.context["raw"], **data))

    def test_paste_multiple_terms_then_assign_avoiding_last_teacher(self):
        text = ("Öğrenci no\tAd soyad\tDönem\tStüdyo\tYürütücü\tHarf notu\tPuan\tSonuç\n"
                "0007\tÖrnek Öğrenci\t2026 Bahar\tSTD II\thoca3\tBB\t85\tGeçti\n"
                "0007\tÖRNEK ÖĞRENCİ\t2026 Güz\t3\tİPEK YALÇIN\tBA\t88,5\tGeçti\n"
                "0008\tİkinci Öğrenci\t2026 Güz\tSTD IV\thoca2\tFF\t35\tKaldı")
        page = self.preview(text=text)
        self.assertContains(page, "2 yeni öğrenci")
        self.assertContains(page, "İpek Yalçın")
        self.assertNotContains(page, "Hesap seçin")
        self.assertFalse(Student.objects.exists())
        self.assertRedirects(self.save(page), self.plans)
        self.assertEqual((Student.objects.count(), ObsRecord.objects.count()), (2, 3))
        self.assertFalse(Student.objects.filter(user__isnull=False).exists())
        self.assertFalse(Course.objects.exists())
        self.assertContains(self.client.get(self.plans), "Gelecek dönem önerisi · 2027 Bahar")
        row = population("2027 Bahar")[0]
        self.assertEqual((row["past"], row["last"], row["score"], row["grade"]),
                         ([self.c.pk, self.a.pk], [self.a.pk], 88.5, "BA"))
        self.assertContains(self.client.get(self.pool), "Geçmiş · 2 kayıt")
        page = self.client.get(self.suggest)
        self.assertContains(page, "STD III → STD IV")
        self.assertEqual(self.client.post(self.suggest, dict(act="apply", source=page.context["source"])).status_code, 302)
        course = Course.objects.get()
        self.assertEqual(course.studio, "IV")
        for name, teacher in [("A", self.a), ("B", self.b)]:
            g = StudioGroup.objects.create(code=name, course=course, capacity=1)
            g.teachers.add(teacher)
        self.client.post(reverse("plan", args=[course.pk]), dict(action="distribute", revision=course.revision))
        self.assertEqual(dict(course.enrollments.values_list("student__number", "group__code")),
                         {"0007": "B", "0008": "A"})

    def test_excel_assigns_results_by_letter_once_and_numeric_only_if_requested(self):
        sheet = self.client.get(reverse("pool_template", args=["initial"]))
        self.assertEqual(read_file("ilk.xlsx", sheet.content), [COLUMNS])
        table = [COLUMNS, ["001", "Ad Soyad", "2026 Güz", "III", "hoca1", "BB", "", "", "hoca2"],
                 ["002", "Ad Soyad 2", "2026 Güz", "III", "hoca1", "BB"],
                 ["003", "Ad Soyad 3", "2026 Güz", "III", "hoca2", "", 59],
                 ["004", "Ad Soyad 4", "2026 Güz", "III", "hoca1", "", 70, "Kaldı"]]
        page = self.preview(file=SimpleUploadedFile("ders.xlsx", make_xlsx(table, text_cols={0})), threshold="60")
        self.assertEqual(page.context["grades"], {"grade_0": "BB"})
        self.assertEqual(self.save(page).status_code, 422)
        self.assertFalse(Student.objects.exists())
        self.assertRedirects(self.save(page, grade_0="Geçti"), self.plans)
        self.assertEqual(list(ObsRecord.objects.order_by("student__number").values_list("result", flat=True)),
                         ["pass", "pass", "fail", "fail"])
        self.assertEqual(ObsRecord.objects.get(student__number="001").teachers, [self.a.pk, self.b.pk])

    def test_unresolved_teacher_can_be_matched_after_import(self):
        page = self.preview(text="003\tÖğrenci Adı\t2026 Güz\tSTD III\tEski Hoca\tCC\t70\tGeçti")
        key = page.context["matches"][0][0]
        self.assertRedirects(self.save(page, **{key: "unknown"}), self.plans)
        self.assertContains(self.client.get(self.pool), "Eski Hoca · 1 kayıt")
        self.assertEqual(population("2027 Bahar")[0]["last"], [])
        self.client.post(self.pool, {"act": "resolve_teacher", "name": "Eski Hoca", "teacher": self.a.pk})
        self.assertEqual(population("2027 Bahar")[0]["last"], [self.a.pk])
        self.assertFalse(ObsRecord.objects.get().unresolved)

    def test_no_silent_duplicates_and_stale_updates(self):
        first = "001\tTest Adı\t2026 Güz\tIII\thoca1\tBB\t77\tGeçti"
        self.assertContains(self.preview(text=first + "\n" + first.replace("2026 Güz", "2026–2027 Güz")),
                            "Mükerrer öğrenci ve dönem")
        self.assertContains(self.preview(text=first + "\n" + first.replace("Test Adı", "Başka Ad")),
                            "farklı bir ad soyad", status_code=422)
        page = self.preview(text=first)
        self.assertRedirects(self.save(page), self.plans)
        page = self.preview(text=first)
        ObsRecord.objects.update(score=78)
        self.assertEqual(self.save(page).status_code, 422)
        self.assertEqual(ObsRecord.objects.get().score, 78)

    def test_term_and_closure_apply_only_after_committee_review(self):
        self.assertEqual(following_term("2026–2027 Güz"), "2027 Bahar")
        self.assertEqual(following_term("2027 Bahar"), "2027 Güz")
        self.assertEqual(following_term("2027 Yaz"), "2027 Güz")
        self.assertFalse(following_term("Deneme"))
        c = Course.objects.create(term="2026 Güz", studio="III", coordinator=self.planner,
                                  pass_mark=70, published_at=timezone.now())
        g = StudioGroup.objects.create(code="A", course=c)
        g.teachers.add(self.a)
        for num in ("001", "002"):
            e = Enrollment.objects.create(course=c, student=Student.objects.create(number=num, name="Ad " + num), group=g)
            ensure_panels(c)
            points = 80 if num == "001" else 65
            e.jury.midterm1 = e.jury.midterm2 = points
            e.jury.save()
            for r, user in zip(e.jury.reviews.order_by("role"), (self.a, self.b, self.c)):
                r.score, r.levels, r.reviewer, r.locked = points, [3] * 7, user, timezone.now()
                r.save()
        self.assertIsNone(self.client.get(self.plans).context["upcoming"])
        self.assertFalse(self.client.get(self.suggest).context["changes"])
        done = self.client.post(reverse("course_settings", args=[c.pk]), dict(act="close"))
        self.assertEqual(done.status_code, 302)
        page = self.client.get(self.plans)
        self.assertEqual(page.context["upcoming"]["groups"], [("III", 1), ("IV", 1)])
        self.assertEqual(Course.objects.count(), 1)
        page = self.client.get(self.suggest)
        self.assertEqual([r["target"] for r in page.context["rows"]], ["IV", "III"])
        sid = Student.objects.get(number="001").pk
        self.client.post(self.suggest, dict(act="choose", sid=sid, desired="III"))
        page = self.client.get(self.suggest)
        self.client.post(self.suggest, dict(act="apply", source=page.context["source"]))
        self.assertEqual(list(Enrollment.objects.filter(period=academic_key("2027 Bahar"))
                              .values_list("course__studio", flat=True)), ["III", "III"])
        self.assertEqual(self.client.get(self.plans).context["upcoming"]["changes"], 0)

    def test_empty_system_leads_to_history_import(self):
        self.assertRedirects(self.client.get(reverse("home")), self.plans)
        self.assertContains(self.client.get(self.plans), self.pool + "?ilk=1#gecmis")
        self.client.force_login(get_user_model().objects.create_superuser("yonetici"))
        page = self.client.get(reverse("home"))
        for url in (reverse("staff_accounts"), self.pool + "?ilk=1#gecmis", self.plans):
            self.assertContains(page, f'<li><a href="{url}">')
        Course.objects.create(term="2026 Güz", studio="III", coordinator=self.planner)
        self.assertNotContains(self.client.get(reverse("home")), "İlk kurulum")

    def test_pending_completed_and_frozen_not_advanced(self):
        for num, status, result in [("01", "active", "pending"), ("02", "active", "pass"), ("03", "frozen", "fail")]:
            s = Student.objects.create(number=num, name="Öğrenci " + num, status=status)
            ObsRecord.objects.create(student=s, studio="VIII", term="2026 Güz", period=academic_key("2026 Güz"),
                                     result=result)
        self.assertFalse(self.client.get(self.suggest).context["changes"])
        self.assertEqual(self.client.get(self.plans).context["upcoming"]["waiting"], 1)
