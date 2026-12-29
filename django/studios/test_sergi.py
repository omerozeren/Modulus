import hashlib
import io
import zipfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.utils import timezone

from .jury import ensure_panels
from .models import Course, Delivery, Enrollment, ExhibitionItem, Setting, Showcase, Student, StudioGroup

FIX = Path(__file__).resolve().parents[2] / "flask" / "tests" / "veri09"
JPG = {k: (FIX / f"{k}.jpg").read_bytes() for k in ("yatay_b", "yatay_k")}
PDF = b"%PDF-1.4\nbody\n%%EOF"


class SergiFlow(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_superuser("yonetici", password="x")
        self.coord, self.genel, self.t, self.other = (users.create_user(n) for n in ("koord", "genel", "hoca", "baska"))
        Setting.objects.create(key="genel_koordinator", value=str(self.genel.pk))
        self.course = Course.objects.create(term="2026 Güz", studio="I", coordinator=self.coord,
                                            published_at=timezone.now())
        group = StudioGroup.objects.create(course=self.course, code="A")
        group.teachers.add(self.t)
        self.e = Enrollment.objects.create(student=Student.objects.create(number="001", name="Ada Yılmaz"),
                                           course=self.course, group=group)
        ensure_panels(self.course)
        d = Delivery(entry=self.e, kind="final", uploaded=timezone.now(), version=1)
        d.pdf.save("final.pdf", ContentFile(PDF))
        self.sha = hashlib.sha256(PDF).hexdigest()

    def fetch(self, url, **data):
        return self.client.post(url, data, headers={"X-Requested-With": "fetch"})

    def build_preview(self):
        eid = self.e.pk
        st = self.client.get(f"/onizleme/{eid}/durum").json()
        self.assertEqual((st["state"], st["sha"]), ("gerekli", self.sha))  # eski kayıtta özet dosyadan hesaplanır
        for size, key in (("b", "yatay_b"), ("k", "yatay_k")):
            r = self.fetch(f"/onizleme/{eid}/sayfa", sha=self.sha, page=1, size=size,
                           file=SimpleUploadedFile("s.jpg", JPG[key]))
            self.assertEqual(r.status_code, 200, r.content)
        bad = self.fetch(f"/onizleme/{eid}/sayfa", sha=self.sha, page=1, size="k",
                         file=SimpleUploadedFile("s.jpg", JPG["yatay_b"]))
        self.assertEqual(bad.status_code, 422)  # galeri görseli 1000 px sınırını aşıyor
        self.assertEqual(self.fetch(f"/onizleme/{eid}/bitti", sha=self.sha, pages=2).status_code, 422)  # 2. sayfa yok
        self.assertEqual(self.fetch(f"/onizleme/{eid}/bitti", sha=self.sha, pages=1).json()["state"], "hazir")

    def test_select_preview_publish_public(self):
        eid = self.e.pk
        self.client.force_login(self.other)
        self.assertEqual(self.fetch(f"/sergi-secimi/{eid}/sergi/").status_code, 403)
        self.client.force_login(self.t)
        r = self.fetch(f"/sergi-secimi/{eid}/sergi/").json()
        self.assertEqual((r["on"], r["preview"]), (True, "gerekli"))
        self.fetch(f"/sergi-secimi/{eid}/bulten/")
        self.assertContains(self.client.get(f"/studyo/{self.course.pk}/sonuclar/"), "Sergiye gönderildi ✓")
        self.build_preview()
        self.assertEqual(self.client.get(f"/onizleme/{eid}/1-k.jpg").getvalue(), JPG["yatay_k"])
        # Yürütücü yayımlayamaz ve yönetim ekranını açamaz; yayımlanmadan kamuya bir şey çıkmaz.
        self.assertEqual(self.client.get("/sergi-yonetimi/").status_code, 403)
        public = Client()
        self.assertContains(public.get("/sergi/"), "Şu anda yayımlanmış sergi bulunmuyor")
        token = Showcase.objects.get().token
        self.assertEqual(public.get(f"/sergi/g/{token}/1-k.jpg").status_code, 404)
        self.assertEqual(public.get("/sergi/?onizleme=2026guz").status_code, 404)
        # Sergi yetkilisi yalnızca gönderilmiş projeyi açar; not ekranlarını ve gönderilmemiş projeleri açamaz.
        curator = self.other
        curator.user_permissions.add(Permission.objects.get(codename="manage_showcase"))
        hidden = Enrollment.objects.create(student=Student.objects.create(number="002", name="Can Ak"),
                                           course=self.course, group=self.e.group)
        d = Delivery(entry=hidden, kind="final", uploaded=timezone.now(), version=1)
        d.pdf.save("final2.pdf", ContentFile(PDF))
        self.client.force_login(curator)
        self.assertRedirects(self.client.get("/"), "/sergi-yonetimi/")
        self.assertEqual(self.client.get(f"/teslim/{eid}/final/indir/").getvalue(), PDF)
        self.assertEqual(self.client.get(f"/teslim/{hidden.pk}/final/indir/").status_code, 404)
        self.assertEqual(self.client.get(f"/teslim/{eid}/vize1/indir/").status_code, 404)
        self.assertEqual(self.fetch(f"/sergi-secimi/{hidden.pk}/sergi/").status_code, 403)
        self.assertEqual(self.client.get(f"/onizleme/{hidden.pk}/durum").status_code, 403)
        for url in (f"/studyo/{self.course.pk}/sonuclar/", f"/studyo/{self.course.pk}/", "/genel/", "/analiz/", "/miak/"):
            self.assertIn(self.client.get(url).status_code, (403, 404), url)
        # Yayımlama yetkisi olmayan koordinatöre açılmayacak önizleme bağlantısı gösterilmez.
        self.assertContains(self.client.get("/sergi-yonetimi/"), "?onizleme=")
        self.client.force_login(self.coord)
        self.assertNotContains(self.client.get("/sergi-yonetimi/"), "?onizleme=")
        self.client.force_login(curator)
        # Onay kutusuyla yayımlar.
        page = self.client.get("/sergi-yonetimi/")
        self.assertContains(page, "2026 Güz sergisi")
        key = page.context["terms"][0]["key"]
        self.client.post("/sergi-yonetimi/", {"act": "publish", "term": key})
        self.assertFalse(ExhibitionItem.objects.exists())  # onay kutusu zorunlu
        self.client.post("/sergi-yonetimi/", {"act": "publish", "term": key, "checked": "1"})
        self.assertEqual(ExhibitionItem.objects.get().entry_id, eid)
        html = public.get("/sergi/").content.decode()
        self.assertIn("Ada Yılmaz", html)
        self.assertNotIn("001", html.split('id="sergi-data"')[1])  # numara kamuya çıkmaz
        self.assertEqual(b"".join(public.get(f"/sergi/g/{token}/1-k.jpg").streaming_content), JPG["yatay_k"])
        self.assertEqual(public.get(f"/sergi/g/{token}/2-k.jpg").status_code, 404)
        self.assertEqual(self.client.get(f"/sergi-yonetimi/qr.png?donem={key}").content[:4], b"\x89PNG")
        # Bülten dışa aktarımları.
        q = "tum=1"
        self.assertEqual(self.client.get(f"/bulten/katalog.pdf?{q}").getvalue()[:5], b"%PDF-")
        self.assertEqual(self.client.get(f"/bulten/kunyeler.xlsx?{q}").content[:2], b"PK")
        z = zipfile.ZipFile(io.BytesIO(b"".join(self.client.get(f"/bulten/bulten.zip?{q}").streaming_content)))
        names = z.namelist()
        self.assertIn("Dönem kataloğu.pdf", names)
        self.assertTrue(any(n.endswith("_Final.pdf") for n in names))
        self.assertTrue(any(n.endswith("_s01.jpg") for n in names))
        # Seçimden çıkarılan proje yayından hemen kalkar.
        self.client.post("/sergi-yonetimi/", {"act": "remove", "kind": "sergi", "eid": eid})
        self.assertFalse(ExhibitionItem.objects.exists())
        self.assertEqual(public.get(f"/sergi/g/{token}/1-k.jpg").status_code, 404)


class EmptyAdmin(TestCase):
    def test_admin_opens_without_courses(self):
        self.client.force_login(get_user_model().objects.create_superuser("bos"))
        self.assertEqual(self.client.get("/sergi-yonetimi/").status_code, 200)
