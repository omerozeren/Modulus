from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.utils import timezone

from modulus.db import academic_key

from .models import Course, Enrollment, ObsRecord, Student, StudioGroup

TERM = "2026 Güz"
URL = "/karne/donem/?donem=" + TERM


class SuggestTests(TestCase):
    def setUp(self):
        planner = get_user_model().objects.create_user("karne")
        planner.user_permissions.add(Permission.objects.get(codename="manage_karne"))
        self.client.force_login(planner)
        self.new = Student.objects.create(number="001", name="Yeni", status="new")
        self.passed = Student.objects.create(number="002", name="Geçen")
        ObsRecord.objects.create(student=self.passed, period=academic_key("2025–2026 Bahar"), term="2025–2026 Bahar",
                                 studio="II", result="pass")
        Student.objects.create(number="003", name="Donduran", status="frozen")
        self.draft = Course.objects.create(term=TERM, studio="I")

    def apply(self, status=302):
        page = self.client.get(URL)
        response = self.client.post(URL, dict(act="apply", source=page.context["source"]))
        self.assertEqual(response.status_code, status, response.content[-400:])

    def placed(self):
        return dict(Enrollment.objects.values_list("student__number", "course__studio"))

    def test_apply_creates_missing_studio_and_skips_excluded(self):
        self.assertEqual(len(self.client.get(URL).context["changes"]), 2)
        self.apply()
        self.assertEqual(self.placed(), {"001": "I", "002": "III"})
        self.assertTrue(Course.objects.filter(term=TERM, studio="III", published_at__isnull=True).exists())
        self.assertEqual(self.client.get(URL).context["changes"], [])

    def test_stale_preview_is_rejected(self):
        page = self.client.get(URL)
        Student.objects.create(number="004", name="Sonradan", status="new")
        response = self.client.post(URL, dict(act="apply", source=page.context["source"]))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Enrollment.objects.count(), 0)

    def test_manual_choice_survives_reapply(self):
        self.apply()
        self.client.post(URL, dict(act="choose", sid=self.new.pk, desired="-"))
        self.client.post(URL, dict(act="choose", sid=self.passed.pk, desired="II"))
        self.assertEqual(self.placed(), {"002": "II"})
        self.apply()
        self.assertEqual(self.placed(), {"002": "II"})
        self.client.post(URL, dict(act="choose", sid=self.new.pk, desired="auto"))
        self.assertEqual(self.placed(), {"001": "I", "002": "II"})
        frozen = Student.objects.get(number="003")
        self.assertEqual(self.client.post(URL, dict(act="choose", sid=frozen.pk, desired="I")).status_code, 422)

    def test_published_and_pinned_students_stay(self):
        self.draft.published_at = timezone.now()
        self.draft.save()
        group = StudioGroup.objects.create(course=self.draft, code="A")
        Enrollment.objects.create(student=self.passed, course=self.draft, group=group)
        page = self.client.get(URL)
        rows = {r["number"]: r for r in page.context["rows"]}
        self.assertEqual(rows["001"]["reason"], "Kesin listeye ayrıca ekleyin")
        self.assertTrue(rows["002"]["fixed"])
        self.assertEqual(page.context["changes"], [])
        self.assertEqual(self.client.post(URL, dict(act="choose", sid=self.passed.pk, desired="IV")).status_code, 422)

        other = Course.objects.create(term=TERM, studio="IV")
        group = StudioGroup.objects.create(course=other, code="A")
        Enrollment.objects.create(student=self.new, course=other, group=group, pinned=True)
        self.assertContains(self.client.post(URL, dict(act="choose", sid=self.new.pk, desired="-")),
                            "sabitlemeyi kaldırın", status_code=422)
        self.apply(status=422)

    def test_plan_page_enroll_counts_as_choice(self):
        self.client.post(f"/karne/{self.draft.pk}/", dict(action="enroll", numbers="002", revision=0))
        self.apply()
        self.assertEqual(self.placed(), {"001": "I", "002": "I"})

    def test_bad_term_redirects(self):
        self.assertRedirects(self.client.get("/karne/donem/?donem=bozuk"), "/karne/")
