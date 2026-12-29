import re

from django.contrib.auth import get_user_model
from django.test import TestCase

from .models import Course, Department, StaffFirstLogin, StudioGroup


class StaffScreens(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_superuser("yonetici", password="Yonetici-parola-1")
        self.teacher = users.create_user("hoca", password="Hoca-parola-2026")
        self.client.force_login(self.admin)

    def test_create_staff_from_full_name(self):
        form = self.client.get("/hesaplar/").content.decode()
        field = re.search(r'<input name="username"[^>]*>', form).group()
        self.assertNotIn("pattern=", field)
        self.assertNotIn("required", field)
        for name, entered, expected in [
            ("Özge Yılmaz", "", "ozge.yilmaz"),
            ("Ayşe Işık", "Ayşe Işık", "ayse.isik"),
            ("İpek Şen", "İpek.Şen", "ipek.şen"),
        ]:
            with self.subTest(name=name):
                page = self.client.post("/hesaplar/", dict(act="create", name=name, username=entered))
                self.assertContains(page, f"<code>{expected}</code>")
                self.assertEqual(get_user_model().objects.get(username=expected).get_full_name(), name)
        repeated = self.client.post("/hesaplar/", dict(act="create", name="Özge Yılmaz"), follow=True)
        self.assertContains(repeated, "“ozge.yilmaz” kullanıcı adı kullanılıyor")
        self.assertEqual(get_user_model().objects.filter(last_name="Yılmaz").count(), 1)

    def test_create_account_first_login_and_karne(self):
        page = self.client.post("/hesaplar/", dict(act="create", name="Ayşe Yıldız", username="Ayse.Yildiz",
                                                   email="ayse@example.edu", karne="1"))
        temp = re.search(r"<code>ayse.yildiz</code></td><td><code>([^<]+)</code>", page.content.decode()).group(1)
        user = get_user_model().objects.get(username="ayse.yildiz")
        self.assertEqual((user.first_name, user.last_name), ("Ayşe", "Yıldız"))
        self.assertTrue(user.has_perm("studios.manage_karne"))
        self.assertEqual(self.client.post("/hesaplar/", dict(act="create", name="X", username="AYSE.yildiz"))
                         .status_code, 302)
        self.assertEqual(get_user_model().objects.filter(username__iexact="ayse.yildiz").count(), 1)
        self.client.logout()
        self.assertEqual(self.client.post("/giris/", dict(username="ayse.yildiz", password=temp)).status_code, 302)
        self.assertRedirects(self.client.get("/karne/"), "/parola/")
        self.client.post("/parola/", dict(old=temp, new="Kendi-parolam-26", again="Kendi-parolam-26"))
        self.assertFalse(StaffFirstLogin.objects.exists())
        self.assertEqual(self.client.get("/karne/").status_code, 200)
        self.assertEqual(self.client.get("/hesaplar/").status_code, 403)
        self.assertEqual(self.client.get("/kayitlar/").status_code, 403)
        from .models import AuditLog
        details = " ".join(AuditLog.objects.values_list("detail", flat=True))
        self.assertIn("/hesaplar/ · create", details)
        self.assertIn("Parolanız değişti", details)
        self.assertNotIn("Kendi-parolam-26", details)
        self.assertNotIn(temp, details)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get("/kayitlar/"), "Personel hesapları")

    def test_sheet_parse_and_bulk_accounts(self):
        import json
        parsed = self.client.post("/tablo/cozumle", dict(kind="accounts",
                                  text="Ad soyad\tE-posta\nCan Ak\tcan@example.edu\nDeniz Su\tbad"))
        self.assertEqual(parsed.status_code, 200)
        rows = parsed.json()["rows"]
        self.assertEqual(rows[0]["email"], "can@example.edu")
        rows.append({"name": "Ece Ay", "staff_no": "P123"})
        rows.append({"name": "Hoca Tekrar", "email": self.teacher.email or "hoca@example.edu"})
        self.teacher.email = "hoca@example.edu"
        self.teacher.save()
        dry = self.client.post("/hesaplar/", dict(act="create", rows=json.dumps(rows), dry="1")).json()["results"]
        self.assertEqual([x["status"] for x in dry], ["yeni", "hata", "yeni", "kayitli"])
        self.assertFalse(get_user_model().objects.filter(username="can").exists())
        page = self.client.post("/hesaplar/", dict(act="create", rows=json.dumps(rows), karne="1"))
        self.assertContains(page, "<code>can</code>")
        self.assertContains(page, "<code>p123</code>")
        self.assertTrue(get_user_model().objects.get(username="can").user_permissions.exists())
        self.assertTrue(StaffFirstLogin.objects.filter(user__username="p123").exists())
        self.assertEqual(self.client.post("/hesaplar/", dict(act="create", name="X Y", username="xy",
                                                             email="CAN@example.edu")).status_code, 302)
        self.assertFalse(get_user_model().objects.filter(username="xy").exists())

    def test_reset_toggle_and_permission(self):
        uid = self.teacher.pk
        self.assertContains(self.client.post("/hesaplar/", dict(act="reset", uid=uid)), "<code>hoca</code>")
        self.assertTrue(StaffFirstLogin.objects.filter(user_id=uid).exists())
        self.client.post("/gorevlendirmeler/", dict(act="grant", team="karne", user=uid))
        self.client.post("/hesaplar/", dict(act="toggle", uid=uid))
        self.teacher = get_user_model().objects.get(pk=uid)
        self.assertTrue(self.teacher.user_permissions.filter(codename="manage_karne").exists())
        self.assertFalse(self.teacher.is_active)
        self.assertEqual(self.client.post("/hesaplar/", dict(act="reset", uid=self.admin.pk)).status_code, 404)

    def test_closing_account_releases_open_tasks(self):
        from django.utils import timezone
        from .jury import TEMPLATES
        from .models import Enrollment, Jury, Review, Student
        course = Course.objects.create(term="2026 Güz", studio="I", published_at=timezone.now())
        group = StudioGroup.objects.create(course=course, code="A")
        entry = Enrollment.objects.create(student=Student.objects.create(number="1", name="Ö"), course=course,
                                          group=group)
        jury = Jury.objects.create(entry=entry, criteria=TEMPLATES["I"])
        course.external_raters.add(self.teacher)
        open_ = Review.objects.create(jury=jury, role="first", reviewer=self.teacher)
        done = Review.objects.create(jury=jury, role="second", reviewer=get_user_model().objects.create_user("b"),
                                     locked=timezone.now())
        group.teachers.add(self.teacher)
        Department.objects.create(name="Yapı Bilgisi", head=self.teacher)
        page = self.client.post("/hesaplar/", dict(act="toggle", uid=self.teacher.pk), follow=True)
        for text in ("1 bağımsız jüri görevi", "A grubunun başka yürütücüsü yok", "Yapı Bilgisi koordinatörlüğü"):
            self.assertContains(page, text)
        page = self.client.post("/hesaplar/", dict(act="toggle", uid=self.teacher.pk), follow=True)
        self.assertNotContains(page, "boşta kalanlar")
        open_.refresh_from_db()
        self.assertIsNone(open_.reviewer)
        self.assertIsNotNone(Review.objects.get(pk=done.pk).reviewer)

    def test_create_copy_assign_and_close(self):
        old = Course.objects.create(term="2025 Güz", studio="I", pass_mark=60, criteria={"labels": ["x"]})
        StudioGroup.objects.create(course=old, code="A", capacity=9, unit="A+B").teachers.add(self.teacher)
        self.client.post("/studyolar/", dict(act="create", term=" 2026  Güz ", studio="I", source=old.pk,
                                             coordinator=self.teacher.pk))
        new = Course.objects.get(term="2026 Güz", studio="I")
        group = new.groups.get()
        self.assertEqual((group.code, group.capacity, group.unit, list(group.teachers.all())),
                         ("A", 9, "A+B", [self.teacher]))
        self.assertEqual(new.coordinator, self.teacher)
        self.assertEqual((new.pass_mark, new.criteria), (60, {"labels": ["x"]}))
        self.client.post("/studyolar/", dict(act="create", term="2026 Güz", studio="I"))
        self.assertEqual(Course.objects.filter(term="2026 Güz").count(), 1)
        self.client.post("/studyolar/", dict(cid=new.pk, coordinator="", closed="1"))
        new.refresh_from_db()
        self.assertEqual((new.coordinator, new.closed), (None, True))
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get("/studyolar/").status_code, 403)  # personel yönetici ekranını açamaz
