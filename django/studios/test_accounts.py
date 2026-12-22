from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from .models import Course, Enrollment, Setting, Student, StudioGroup


def login(client, username, password):
    return client.post("/giris/", {"username": username, "password": password})


class StudentLoginTests(TestCase):
    def setUp(self):
        cache.clear()
        users = get_user_model().objects
        self.teacher = users.create_user("hoca", password="hoca-parola-2026")
        self.other = users.create_user("hoca2")
        self.course = Course.objects.create(term="2026 Güz", studio="I", published_at=timezone.now())
        self.a = StudioGroup.objects.create(course=self.course, code="A")
        self.b = StudioGroup.objects.create(course=self.course, code="B")
        self.a.teachers.add(self.teacher)
        self.b.teachers.add(self.other)
        self.ayse = Student.objects.create(number="1001", name="Ayşe Yılmaz")
        self.can = Student.objects.create(number="1002", name="Can Demir")
        Enrollment.objects.create(course=self.course, group=self.a, student=self.ayse)
        Enrollment.objects.create(course=self.course, group=self.b, student=self.can)

    def test_name_first_login_forces_own_password(self):
        self.assertRedirects(login(self.client, "1001", "ayse yilmaz"), "/", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/"), "/parola/")
        page = self.client.post("/parola/", {"old": "Ayşe Yılmaz", "new": "ayseyilmaz", "again": "ayseyilmaz"})
        self.assertContains(page, "adınız ya da öğrenci numaranız olamaz", status_code=422)
        self.assertEqual(self.client.post("/parola/", {"old": "x", "new": "gizli-sifre", "again": "gizli-sifre"}
                                          ).status_code, 422)
        self.client.post("/parola/", {"old": "Ayşe Yılmaz", "new": "gizli-sifre", "again": "gizli-sifre"})
        self.assertEqual(self.client.get("/").status_code, 200)
        self.client.logout()
        self.assertEqual(login(self.client, "1001", "Ayşe Yılmaz").status_code, 200)  # ad artık geçmez
        self.assertEqual(login(self.client, "1001", "gizli-sifre").status_code, 302)

    def test_temp_mode_publish_issues_once_and_upgrades_hash(self):
        Setting.objects.create(key="ogrenci_ilk_giris", value="gecici")
        page = login(self.client, "1001", "Ayşe Yılmaz")
        self.assertContains(page, "Geçici şifrenizi yürütücünüzden alın")
        planner = get_user_model().objects.create_user("karne")
        planner.user_permissions.add(Permission.objects.get(codename="manage_karne"))
        draft = Course.objects.create(term="2027 Bahar", studio="II")
        group = StudioGroup.objects.create(course=draft, code="A")
        group.teachers.add(self.teacher)
        Enrollment.objects.create(course=draft, group=group, student=self.ayse)
        self.client.force_login(planner)
        page = self.client.post(f"/karne/{draft.pk}/", {"action": "publish", "confirm": "yes", "revision": 0})
        self.assertContains(page, "Geçici şifre")
        number, password = page.context["creds"][0][1:]
        self.assertEqual(number, "1001")
        self.client.logout()
        self.assertEqual(login(self.client, "1001", password).status_code, 302)
        self.ayse.refresh_from_db()
        self.assertTrue(self.ayse.user.password.startswith("pbkdf2_sha256$"))  # ilk girişte güçlendi
        self.assertRedirects(self.client.get("/"), "/parola/")

    def test_teacher_issues_only_own_group(self):
        self.client.force_login(self.teacher)
        page = self.client.post(f"/studyo/{self.course.pk}/teslim/final/", {"action": "temp_list"})
        self.assertEqual([c[1] for c in page.context["creds"]], ["1001"])
        entry = Enrollment.objects.get(student=self.can)
        self.assertEqual(self.client.post(f"/studyo/{self.course.pk}/teslim/final/",
                                          {"action": "temp_one", "entry": entry.pk}).status_code, 404)

    def test_rate_limit_and_closed_account(self):
        for _ in range(6):
            login(self.client, "1001", "yanlis")
        self.assertContains(login(self.client, "1001", "Ayşe Yılmaz"), "Çok sayıda hatalı deneme")
        self.can.active = False
        self.can.save()
        self.assertContains(login(self.client, "1002", "Can Demir"), "hesabı kapatılmış")

    def test_staff_password_and_admin_screen(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get("/ogrenci-hesaplari/").status_code, 403)
        self.assertEqual(self.client.post("/parola/", {"old": "hoca-parola-2026", "new": "kisa", "again": "kisa"}
                                          ).status_code, 422)
        self.assertEqual(self.client.post("/parola/", {"old": "hoca-parola-2026", "new": "yeni-parola-2027",
                                                       "again": "yeni-parola-2027"}).status_code, 302)
        admin = get_user_model().objects.create_user("yonetici", is_superuser=True)
        self.client.force_login(admin)
        self.client.post("/ogrenci-hesaplari/", {"act": "settings", "mode": "gecici"})
        self.assertEqual(Setting.objects.get(key="ogrenci_ilk_giris").value, "gecici")
        page = self.client.post("/ogrenci-hesaplari/", {"act": "temp", "sid": self.can.pk})
        self.assertEqual(page.context["creds"][0][1], "1002")
        self.client.post("/ogrenci-hesaplari/", {"act": "toggle", "sid": self.can.pk})
        self.can.refresh_from_db()
        self.assertFalse(self.can.active or self.can.user.is_active)


class AddStudent(__import__("django.test").test.TestCase):
    def test_admin_adds_student_from_accounts(self):
        from django.contrib.auth import get_user_model
        from .models import Student
        self.client.force_login(get_user_model().objects.create_superuser("y"))
        self.client.post("/ogrenci-hesaplari/", {"act": "add", "number": "2701", "name": "Ayşe Nur Yılmaz",
                                                 "status": "new", "active": "1"})
        self.assertEqual(Student.objects.get(number="2701").name, "Ayşe Nur Yılmaz")
        r = self.client.post("/ogrenci-hesaplari/", {"act": "add", "number": "2701", "name": "X", "status": "new"},
                             follow=True)
        self.assertContains(r, "Bu numara kayıtlı")
