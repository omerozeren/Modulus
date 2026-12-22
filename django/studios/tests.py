from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from django.utils import timezone
from .models import Course, StudioGroup, Student, Enrollment


class StudioAccess(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.teacher = users.create_user("yurutucu", password="test-only-42")
        cls.coordinator = users.create_user("koordinator")
        cls.admin = users.create_user("yonetici", is_superuser=True, is_staff=True)
        cls.course = Course.objects.create(term="2026 Güz", studio="III", coordinator=cls.coordinator, published_at=timezone.now())
        cls.archive = Course.objects.create(term="2025 Güz", studio="I", closed=True)
        cls.other = Course.objects.create(term="2026 Güz", studio="V")
        a = StudioGroup.objects.create(course=cls.course, code="A")
        a.teachers.add(cls.teacher)
        b = StudioGroup.objects.create(course=cls.course, code="B")
        Enrollment.objects.create(course=cls.course, group=a, student=Student.objects.create(number="0001", name="Ada Test"))
        Enrollment.objects.create(course=cls.course, group=b, student=Student.objects.create(number="0002", name="Ece Test"))
        cls.url = reverse("course", args=[cls.course.pk])

    def test_login_and_logout(self):
        self.assertRedirects(self.client.get("/"), "/giris/?next=/")
        self.assertRedirects(self.client.post("/giris/", {"username": "yurutucu", "password": "test-only-42"}), "/")
        self.assertRedirects(self.client.post("/cikis/"), "/giris/")
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_teacher_only_sees_own_group(self):
        self.client.force_login(self.teacher)
        self.assertNotContains(self.client.get("/"), "Stüdyo V")
        page = self.client.get(self.url)
        self.assertContains(page, "Ada Test")
        self.assertNotContains(page, "Ece Test")
        self.assertEqual(self.client.get(reverse("course", args=[self.other.pk])).status_code, 404)

    def test_coordinator_sees_whole_studio(self):
        self.client.force_login(self.coordinator)
        page = self.client.get(self.url)
        self.assertContains(page, "Ada Test")
        self.assertContains(page, "Ece Test")

    def test_admin_archive(self):
        self.client.force_login(self.admin)
        self.assertNotContains(self.client.get("/"), "2025 Güz")
        self.assertContains(self.client.get("/?arsiv=1"), "2025 Güz")
        self.assertContains(self.client.get("/"), "Stüdyo V")

    def test_staff_flag_alone_does_not_grant_roster_access(self):
        self.client.force_login(get_user_model().objects.create_user("personel", is_staff=True))
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_unique_course(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Course.objects.create(term="2026 Güz", studio="III")

    def test_student_login_is_private(self):
        user = get_user_model().objects.create_user("0001", password="test-only-42")
        Student.objects.filter(number="0001").update(user=user, must_change=False)
        self.client.post("/giris/", {"username": "0001", "password": "test-only-42"})
        page = self.client.get("/?student=0002")
        for value in ("Ada Test", "Stüdyo III", "A Grubu", "yurutucu"):
            self.assertContains(page, value)
        self.assertNotContains(page, "Ece Test")
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.get("/karne/").status_code, 403)

    def test_student_draft_and_unassigned(self):
        user = get_user_model().objects.create_user("aday")
        student = Student.objects.create(number="0003", name="Yeni", user=user, must_change=False)
        self.client.force_login(user)
        self.assertContains(self.client.get("/"), "Henüz kesinleşmiş")
        group = StudioGroup.objects.create(course=self.other, code="Gizli")
        Enrollment.objects.create(course=self.other, student=student, group=group)
        page = self.client.get("/")
        self.assertNotContains(page, "Gizli")
        self.assertNotContains(page, "Stüdyo V")
