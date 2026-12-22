from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from .jury import TEMPLATES, ensure_panels
from .models import Course, Enrollment, Review, Setting, Student, StudioGroup


class AnalysisFlow(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_superuser("yonetici", password="x")
        self.coord, self.t, self.other = (users.create_user(n) for n in ("koord", "hoca", "baska"))
        self.course = Course.objects.create(term="2026 Güz", studio="I", coordinator=self.coord,
                                            published_at=timezone.now())
        group = StudioGroup.objects.create(course=self.course, code="A")
        group.teachers.add(self.t)
        for n in range(3):
            Enrollment.objects.create(student=Student.objects.create(number=f"00{n}", name=f"Ö {n}"),
                                      course=self.course, group=group)
        ensure_panels(self.course)
        crit = TEMPLATES["I"]
        self.ext = users.create_user("dis")
        for i, r in enumerate(Review.objects.all()):
            levels = [3] * len(crit["labels"])
            r.levels, r.score, r.locked = levels, sum(w * v for w, v in zip(crit["weights"], levels)) / 4, timezone.now()
            r.reviewer = self.t if r.role == "team" else users.create_user(f"j{i}")
            r.save()

    def get(self, user, url):
        self.client.force_login(user)
        return self.client.get(url)

    def test_analysis_permissions_exports_settings(self):
        page = self.get(self.coord, "/analiz/")
        self.assertContains(page, "Karşılaştırılabilir proje")
        self.assertContains(page, "<div class=\"n\">3</div>", html=False)
        self.assertEqual(self.get(self.t, "/analiz/").status_code, 403)
        self.assertEqual(self.get(self.other, "/analiz/").status_code, 403)
        self.assertEqual(self.get(self.coord, "/analiz.pdf").content[:5], b"%PDF-")
        self.assertEqual(self.get(self.coord, "/analiz.xlsx").content[:2], b"PK")
        self.assertEqual(self.client.post("/analiz/", {"a": "4", "b": "8", "c": "12", "n": "2"}).status_code, 403)
        self.client.force_login(self.admin)
        self.client.post("/analiz/", {"a": "4", "b": "8", "c": "12", "n": "2"})
        self.assertEqual(Setting.objects.get(key="analiz_esikler").value, "4,8,12")
        self.client.post("/analiz/", {"a": "9", "b": "8", "c": "12", "n": "2"})  # sırasız: kaydedilmez
        self.assertEqual(Setting.objects.get(key="analiz_esikler").value, "4,8,12")

    def test_development_access(self):
        self.assertContains(self.get(self.coord, "/ogrenci/000/gelisim/"), "Akademik gelişim")
        self.assertEqual(self.get(self.admin, "/ogrenci/000/gelisim.pdf").content[:5], b"%PDF-")
        self.assertContains(self.get(self.t, "/ogrenci/000/gelisim/"), "Akademik gelişim")  # not kesinleşti
        self.assertEqual(self.get(self.other, "/ogrenci/000/gelisim/").status_code, 403)
        # Kilitlemediği bağımsız görüşü olan kişi haritayı göremez.
        r = Review.objects.filter(role="first", jury__entry__student__number="001").get()
        r.locked = None
        r.save()
        self.assertContains(self.get(r.reviewer, "/ogrenci/001/gelisim/"), "kilitlemediğiniz", status_code=403)
        page = self.get(self.coord, "/ogrenci/?no=000")
        self.assertContains(page, "MiAK yeterlilik karnesi")
        self.assertContains(self.get(self.coord, "/ogrenci/?no=Ö"), "Eşleşenler")
