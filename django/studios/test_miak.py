from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from .jury import TEMPLATES, ensure_panels
from .models import Course, Enrollment, MiakCurriculum, MiakHistory, Review, Setting, Student, StudioGroup


class MiakFlow(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_superuser("yonetici", password="x")
        self.coord, self.genel, self.t = (users.create_user(n) for n in ("koord", "genel", "hoca"))
        Setting.objects.create(key="genel_koordinator", value=str(self.genel.pk))
        self.course = Course.objects.create(term="2026 Güz", studio="I", coordinator=self.coord,
                                            published_at=timezone.now())
        group = StudioGroup.objects.create(course=self.course, code="A")
        group.teachers.add(self.t)
        for n in range(3):
            Enrollment.objects.create(student=Student.objects.create(number=f"00{n}", name=f"Ö {n}"),
                                      course=self.course, group=group)
        ensure_panels(self.course)
        crit = TEMPLATES["I"]
        first = Review.objects.order_by("jury_id").first().jury_id
        for i, r in enumerate(Review.objects.all()):
            levels = [1 if r.jury_id == first else 3] * len(crit["labels"])
            r.levels, r.score, r.locked = levels, sum(w * v for w, v in zip(crit["weights"], levels)) / 4, timezone.now()
            r.reviewer = self.t if r.role == "team" else get_user_model().objects.create_user(f"j{i}")
            r.save()
        self.url = f"/studyo/{self.course.pk}/miak/"
        self.n = len(crit["labels"])

    def post(self, user, url, **data):
        self.client.force_login(user)
        return self.client.post(url, data)

    def test_map_submit_review_report(self):
        mapping = {f"miak{i}": "I.4" for i in range(self.n)}
        self.post(self.coord, self.url, act="miak_map", revision=0, **mapping)
        h = MiakHistory.objects.get()
        self.assertEqual(h.criteria["miak"][0], ["I.4"])
        self.post(self.coord, self.url, act="miak_submit", revision=0, **mapping)  # eski sürüm: reddedilir
        self.assertEqual(MiakHistory.objects.count(), 1)
        self.post(self.coord, self.url, act="miak_submit", revision=h.pk, **mapping)
        last = MiakHistory.objects.first()
        self.assertEqual(last.action, "submit")
        # Kilitli: ölçütler ayarlardan değiştirilemez.
        page = self.post(self.coord, f"/studyo/{self.course.pk}/ayarlar/", act="criteria")
        self.assertContains(page, "kilitli", status_code=422)
        # Gönderen karar veremez; koordinatör onay ekranını açamaz.
        self.client.force_login(self.coord)
        self.assertEqual(self.client.get("/miak/onay/").status_code, 403)
        self.post(self.genel, f"/miak/onay/{self.course.pk}/", act="approve", revision=last.pk, reason="")
        self.assertEqual(MiakHistory.objects.first().action, "submit")  # gerekçe zorunlu
        self.post(self.genel, f"/miak/onay/{self.course.pk}/", act="approve", revision=last.pk, reason="Kurul 12")
        self.assertEqual(MiakHistory.objects.first().action, "approve")
        report = self.client.get("/miak/")
        self.assertContains(report, "<b>I.4</b> Tasarlama</a></td><td class=\"small\">Beceri</td><td class=\"small\">Stüdyo I</td>")
        self.assertContains(report, "%100")  # kritik ölçütte düşen proje hakemde: kesin notlu 2 proje
        csv = self.client.get("/miak.csv").content.decode()
        self.assertIn("I.4;", csv)
        self.assertIn("Kurul 12", csv)
        page = self.client.get(self.url)
        self.assertContains(page, "Onaylandı")
        self.post(self.coord, self.url, act="note", code="I.4", note="Eskiz desteği", owner="Koord")
        self.assertEqual(self.course.improvement_notes.get().note, "Eskiz desteği")
        self.client.force_login(self.t)
        self.assertEqual(self.client.get("/miak/").status_code, 403)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_curriculum_upload(self):
        from modulus import evidence, xlsx
        from django.core.files.uploadedfile import SimpleUploadedFile
        data = xlsx.make_xlsx([evidence.COLUMNS, ["2026 Güz", "MIM201", "Yapı", "Zorunlu", "IV.1, IV.5", "Pafta"]])
        self.client.force_login(self.admin)
        self.client.post("/miak/dersler/", {"file": SimpleUploadedFile("d.xlsx", data)})
        self.assertEqual(MiakCurriculum.objects.get().outcomes, "IV.1, IV.5")
        bad = xlsx.make_xlsx([["yanlış"], ["x"]])
        self.client.post("/miak/dersler/", {"file": SimpleUploadedFile("d.xlsx", bad)})
        self.assertEqual(MiakCurriculum.objects.count(), 1)


    def test_files_choice_dossier_zip(self):
        import io
        import zipfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .models import CourseFile, MiakChoice, MiakDossier
        pk = self.course.pk
        self.client.force_login(self.t)
        page = self.client.get(f"/studyo/{pk}/dosyalar/")
        self.assertContains(page, "Grup A · Final")
        self.assertNotContains(page, "MiAK arşivini indir")  # yürütücü rapor indiremez
        up = SimpleUploadedFile("kaynak.txt", b"okuma listesi")
        self.client.post(f"/studyo/{pk}/dosyalar/", {"unit": "A", "category": "kaynak", "file": up})
        f = CourseFile.objects.get()
        self.assertEqual(self.client.get(f"/dosya/{f.pk}/").getvalue(), b"okuma listesi")
        bad = SimpleUploadedFile("x.exe", b"MZ")
        self.client.post(f"/studyo/{pk}/dosyalar/", {"unit": "A", "category": "kaynak", "file": bad})
        self.assertEqual(CourseFile.objects.count(), 1)
        # Elle seçim gerekçesiz kaydedilmez; gerekçeyle kaydedilir.
        eid = Enrollment.objects.order_by("id").last().pk
        gid = StudioGroup.objects.get().pk
        self.client.post(f"/studyo/{pk}/ornek/", {"gid": gid, "exam": "final", "slot": "middle", "eid": eid})
        self.assertFalse(MiakChoice.objects.exists())
        self.client.post(f"/studyo/{pk}/ornek/", {"gid": gid, "exam": "final", "slot": "middle", "eid": eid,
                                                  "reason": "Temsil edici"})
        self.assertEqual(MiakChoice.objects.get().entry_id, eid)
        # Ders dosyasını yalnızca koordinatör yazar; arşiv ve PDF koordinatöre açık.
        self.assertEqual(self.client.post(f"/studyo/{pk}/ders-dosyasi/", {"plan": "x"}).status_code, 403)
        self.client.force_login(self.coord)
        self.client.post(f"/studyo/{pk}/ders-dosyasi/", {"plan": "1. hafta"})
        self.assertEqual(MiakDossier.objects.get().fields["plan"], "1. hafta")
        self.assertEqual(self.client.get(f"/studyo/{pk}/ders.pdf").content[:5], b"%PDF-")
        z = zipfile.ZipFile(io.BytesIO(b"".join(self.client.get(f"/studyo/{pk}/miak.zip").streaming_content)))
        names = z.namelist()
        self.assertIn("BENIOKU.txt", names)
        self.assertIn("Grup A/Final/Orta/", names)
        self.assertTrue(any(n.startswith("Belgeler/A/kaynak/") for n in names))
        self.assertIn("Temsil edici", z.read("MiAK_sinav_kanitlari.csv").decode())
        self.assertContains(self.client.get(self.url), "/4 tamam")
        self.client.post(f"/dosya/{f.pk}/sil/")
        self.assertFalse(CourseFile.objects.exists())
        self.client.force_login(self.genel)
        self.assertContains(self.client.get("/miak/ziyaret/"), "Seçiminize uygun onaylı stüdyo bulunamadı")
