import io
import zipfile

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile
from django.test import TestCase
from django.utils import timezone

from .models import Course, Delivery, Enrollment, Setting, Student, StudioGroup

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF"


class Exports(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_superuser("yonetici", password="x")
        self.t, self.other, self.karne, self.genel = (users.create_user(n) for n in ("hoca", "diger", "karne", "genel"))
        self.karne.user_permissions.add(Permission.objects.get(codename="manage_karne"))
        Setting.objects.create(key="genel_koordinator", value=str(self.genel.pk))
        self.course = Course.objects.create(term="2026 Güz", studio="II", published_at=timezone.now())
        self.a = StudioGroup.objects.create(course=self.course, code="A")
        self.a.teachers.add(self.t)
        su = users.create_user("ogr")
        st = Student.objects.create(number="2601", name="Öğrenci Bir", user=su, must_change=False)
        self.entry = Enrollment.objects.create(student=st, course=self.course, group=self.a)
        w = Delivery(entry=self.entry, kind="final", uploaded=timezone.now())
        w.pdf.save("t.pdf", ContentFile(PDF))
        self.student = su

    def zip_of(self, response):
        return zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content)))

    def test_deliveries_zip_scoped(self):
        url = f"/studyo/{self.course.pk}/teslimler.zip"
        self.client.force_login(self.t)
        z = self.zip_of(self.client.get(url))
        self.assertIn("Teslim_listesi.csv", z.namelist())
        self.assertTrue(any(n.startswith("Grup A/Final/") and n.endswith(".pdf") for n in z.namelist()))
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_backup_overview_health(self):
        self.client.force_login(self.t)
        self.assertEqual(self.client.get("/dosya-yedegi.zip").status_code, 403)
        self.assertEqual(self.client.get("/genel/").status_code, 403)
        self.client.force_login(self.admin)
        z = self.zip_of(self.client.get("/dosya-yedegi.zip"))
        self.assertIn("BENIOKU.txt", z.namelist())
        self.assertTrue(any(n.startswith("teslimler/") for n in z.namelist()))
        self.client.force_login(self.genel)
        self.assertContains(self.client.get("/genel/"), "Stüdyo II")
        self.client.logout()
        self.assertEqual(self.client.get("/saglik").json(), {"durum": "çalışıyor"})

    def test_student_past(self):
        self.client.force_login(self.student)
        self.assertContains(self.client.get("/teslimlerim/gecmis/"), "Henüz kapanmış")
        Course.objects.filter(pk=self.course.pk).update(closed=True)
        self.assertContains(self.client.get("/teslimlerim/gecmis/"), "Stüdyo II")
        page = self.client.get(f"/teslimlerim/gecmis/{self.entry.pk}/")
        self.assertContains(page, "Teslim edildi")
        got = self.client.get(f"/teslim/{self.entry.pk}/final/indir/")
        self.assertEqual(b"".join(got.streaming_content), PDF)

    def test_karne_exports(self):
        self.client.force_login(self.t)
        self.assertEqual(self.client.get(f"/karne/{self.course.pk}/indir/excel").status_code, 403)
        self.client.force_login(self.karne)
        for kind in ("excel", "class", "lists", "staff", "plan", "balance"):
            r = self.client.get(f"/karne/{self.course.pk}/indir/{kind}" + ("?tum=1" if kind in ("plan", "staff") else ""))
            self.assertEqual(r.status_code, 200, kind)
            self.assertTrue(r.content[:4] in (b"PK\x03\x04", b"%PDF"), kind)
        self.assertEqual(self.client.get(f"/karne/{self.course.pk}/indir/class?group=Z").status_code, 404)

    def test_general_coordinator_reads_results(self):
        from .jury import ensure_panels
        ensure_panels(self.course)
        self.client.force_login(self.genel)
        self.assertEqual(self.client.get(f"/studyo/{self.course.pk}/").status_code, 200)
        self.assertContains(self.client.get(f"/studyo/{self.course.pk}/sonuclar/"), "2601")
        self.assertEqual(self.client.post(f"/studyo/{self.course.pk}/ayarlar/", {"act": "rules"}).status_code, 403)
