import io
import zipfile
from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from modulus import xlsx
from . import events, lessons
from .models import Activity, ActivitySource, Department, LessonFile, MiakCurriculum as Lesson, Student

PDF = b"%PDF-1.4\n1 0 obj\nendobj\n%%EOF"


def pdf(name="odev.pdf"):
    return SimpleUploadedFile(name, PDF, "application/pdf")


class Base(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_superuser("yonetici", password="x")
        self.head = users.create_user("baskan", first_name="Ece", last_name="Fırat")
        self.other_head = users.create_user("baskan2", first_name="Can", last_name="Demir")
        self.t = users.create_user("hoca", first_name="Ayşe", last_name="Yılmaz", email="ayse@ornek.edu.tr")
        self.t2 = users.create_user("hoca2", first_name="Işıl", last_name="Çağlar")
        self.miak = users.create_user("miakci")
        self.miak.user_permissions.add(Permission.objects.get(codename="manage_miak"))
        self.dep = Department.objects.create(name="Yapı Bilgisi", head=self.head)
        self.other = Department.objects.create(name="Restorasyon", head=self.other_head)

    def post(self, user, path, status=302, /, **data):
        self.client.force_login(user)
        page = self.client.post(path, data)
        self.assertEqual(page.status_code, status, path)
        return page

    def get(self, user, url, status=200):
        self.client.force_login(user)
        page = self.client.get(url)
        self.assertEqual(page.status_code, status, url)
        return page

    def lesson(self, term="2026 Güz", code="MIM201", **data):
        row = Lesson.objects.create(**{"term": term, "code": code, "title": "Yapı", "kind": "Zorunlu", "department": self.dep, **data})
        row.teachers.add(self.t)
        return row


class LessonTests(Base):
    def save(self, user, rows, status=302, term="2026 Güz", department=None):
        data = {"act": "save", "department": (department or self.dep).pk, "term": term, "n": len(rows)}
        for i, (code, title, level, kind, people) in enumerate(rows):
            data |= {f"code{i}": code, f"title{i}": title, f"level{i}": level, f"kind{i}": kind, f"t{i}": people}
        return self.post(user, "/dersler/", status, **data)

    def test_departments_are_opened_by_admin(self):
        self.get(self.head, "/gorevlendirmeler/", 403)
        self.post(self.head, "/gorevlendirmeler/", 403, act="create", name="X")
        self.post(self.admin, "/gorevlendirmeler/", act="create", name="Bina Bilgisi", head=self.t.pk)
        self.assertEqual(Department.objects.get(name="Bina Bilgisi").head, self.t)
        self.post(self.admin, "/gorevlendirmeler/", act="create", name="bina bilgisi")
        self.assertEqual(Department.objects.count(), 3)
        self.lesson()
        self.post(self.admin, "/gorevlendirmeler/", act="delete", id=self.dep.pk)
        self.assertTrue(Department.objects.filter(pk=self.dep.pk).exists())

    def test_samples_are_asked_at_term_end(self):
        self.lesson(outcomes="II.1", contribution="Ödev")
        self.assertFalse(lessons.ending("2026 Güz", date(2026, 12, 31)))
        self.assertTrue(lessons.ending("2026 Güz", date(2027, 1, 1)))
        self.assertFalse(lessons.ending("2027 Bahar", date(2027, 5, 31)))
        self.assertTrue(lessons.ending("2026–2027 Bahar", date(2027, 6, 1)))
        with patch("studios.lessons.ending", return_value=False):
            self.assertEqual(lessons.waiting(self.t), [])
        with patch("studios.lessons.ending", return_value=True):
            self.assertContains(self.get(self.t, "/juri/"), "vize iyi örnek")
            self.post(self.admin, "/dersler/", act="close_term", term="2026 Güz")
            self.assertEqual(lessons.waiting(self.t), [])

    def test_admin_sets_term_end(self):
        self.lesson(outcomes="II.1", contribution="Ödev")
        self.post(self.head, "/dersler/", 403, act="term_end", term="2026 Güz", end="2027-01-20")
        for bad in ("", "2027-02-31", "yarın"):
            self.post(self.admin, "/dersler/", act="term_end", term="2026 Güz", end=bad)
        self.assertEqual(lessons.end_date("2026 Güz"), (date(2027, 1, 1), False))
        self.post(self.admin, "/dersler/", act="term_end", term="2026 Güz", end="2027-01-20")
        self.assertEqual(lessons.end_date("2026–2027 Güz"), (date(2027, 1, 20), True))
        self.assertFalse(lessons.ending("2026 Güz", date(2027, 1, 19)))
        self.assertTrue(lessons.ending("2026 Güz", date(2027, 1, 20)))
        self.assertFalse(lessons.ending("2027 Güz", date(2027, 1, 20)))  # her dönemin tarihi ayrıdır
        self.assertContains(self.get(self.admin, "/dersler/"), 'value="2027-01-20"')

    def test_closed_term_is_read_only(self):
        row = self.lesson(token="a" * 32, due=timezone.now() + timedelta(days=1))
        self.post(self.head, "/dersler/", 403, act="close_term", term="2026 Güz")
        self.post(self.admin, "/dersler/", 404, act="close_term", term="1999 Güz")
        self.post(self.admin, "/dersler/", act="close_term", term="2026 Güz")
        matrix = dict(act="matrix", code=["II.1"], contribution="Ödev")
        for user in (self.t, self.head, self.admin):
            self.assertContains(self.post(user, f"/ders/{row.pk}/", 422, **matrix), "kapatıldı", status_code=422)
        self.post(self.head, f"/ders/{row.pk}/", 422, act="delete")
        page = self.get(self.head, "/dersler/")
        self.assertNotContains(page, 'name="term" value="2026 Güz"')
        self.assertContains(page, "<option>2026 Güz</option>")  # tek dönem varken de yeni döneme kopyalanabilir
        self.assertNotContains(self.get(self.t, f"/ders/{row.pk}/"), 'value="matrix"')
        self.save(self.head, [("MIM999", "Yeni", "lisans", "Zorunlu", [])])
        self.save(self.head, [("MIM999", "Yeni", "lisans", "Zorunlu", [])], term="2026–2027 Güz")  # aynı dönemin öbür yazılışı
        self.assertEqual(Lesson.objects.count(), 1)
        self.assertFalse(lessons.is_open(row))
        self.post(self.head, "/dersler/", act="copy", department=self.dep.pk, source="2026 Güz", term="2027 Güz")
        self.assertEqual(Lesson.objects.filter(term="2027 Güz").count(), 1)  # kapalı dönem kaynak olabilir
        self.post(self.admin, "/dersler/", act="open_term", term="2026 Güz")
        self.post(self.t, f"/ders/{row.pk}/", **matrix)
        row.refresh_from_db()
        self.assertEqual(row.outcomes, "II.1")

    def test_second_miak_reviewer_is_advised(self):
        self.assertContains(self.get(self.admin, "/gorevlendirmeler/"), "İkiden az MİAK yetkilisi var")
        self.post(self.admin, "/gorevlendirmeler/", act="grant", team="miak", user=self.t2.pk)
        self.assertNotContains(self.get(self.admin, "/gorevlendirmeler/"), "İkiden az MİAK yetkilisi var")

    def test_partial_excel_keeps_level_and_kind(self):
        """Düzey ve tür sütunu olmayan liste, kayıtlı lisansüstü dersi lisansa çevirmez."""
        self.lesson(code="MIM530", level="lisansustu", kind="Seçmeli")
        sheet = xlsx.make_xlsx([["Ders kodu", "Ders adı"], ["MIM530", "Kuram"], ["MIM101", "Temel"]])
        rows = self.post(self.head, "/dersler/", 200, act="preview", department=self.dep.pk, term="2026 Güz",
                         file=SimpleUploadedFile("d.xlsx", sheet)).context["rows"]
        self.assertEqual([(r["level"], r["kind"]) for r in rows], [("lisansustu", "Seçmeli"), ("lisans", "")])

    def test_teachers_are_edited_in_one_list(self):
        row = self.lesson(outcomes="II.1", contribution="Ödev", copied_from="2025 Güz")
        rows = self.post(self.head, "/dersler/", 200, act="edit", department=self.dep.pk, term="2026 Güz").context["rows"]
        self.assertEqual([(r["code"], r["teachers"]) for r in rows], [("MIM201", [self.t.pk])])
        self.save(self.head, [("MIM201", "Yapı", "lisans", "Zorunlu", [self.t2.pk])])
        row.refresh_from_db()
        self.assertEqual((list(row.teachers.all()), row.outcomes, row.copied_from), ([self.t2], "II.1", "2025 Güz"))
        self.save(self.head, [("MIM201", "Yapı", "lisans", "Zorunlu", [])])
        self.assertFalse(row.teachers.exists())

    def test_lesson_without_active_teacher_is_a_gap(self):
        row = self.lesson()
        self.assertNotIn("öğretim elemanı", lessons.gaps(row))
        get_user_model().objects.filter(pk=self.t.pk).update(is_active=False)
        self.assertIn("öğretim elemanı", lessons.gaps(Lesson.objects.get()))

    def test_closed_general_coordinator_is_shown(self):
        self.post(self.admin, "/gorevlendirmeler/", act="general", user=self.t.pk)
        self.assertNotContains(self.get(self.admin, "/gorevlendirmeler/"), "hesabı kapalı")
        get_user_model().objects.filter(pk=self.t.pk).update(is_active=False)
        self.assertContains(self.get(self.admin, "/gorevlendirmeler/"), "hesabı kapalı")

    def test_excel_preview_then_save(self):
        sheet = xlsx.make_xlsx([["MİMARLIK BÖLÜMÜ DERSLERİ"], ["Dersin Kodu", "x"], ["Kodu", "Dersin Adı", "Düzey", "Türü", "Öğretim Üyesi"],
                                ["mim 201", "Yapı Bilgisi", "", "Z", "Doç. Dr. Ayşe YILMAZ"],
                                ["mim 201", "Yapı Bilgisi", "", "Z", "Dr. Öğr. Üyesi Işıl ÇAĞLAR"],
                                ["MIM530", "Koruma Kuramı", "Yüksek Lisans", "", "Bilinmeyen Kişi"]])
        page = self.post(self.head, "/dersler/", 200, act="preview", department=self.dep.pk, term="2026 Güz",
                         file=SimpleUploadedFile("d.xlsx", sheet))
        self.assertFalse(Lesson.objects.exists())
        rows = page.context["rows"]
        self.assertEqual([(r["code"], r["level"], r["kind"], r["teachers"]) for r in rows],
                         [("MIM 201", "lisans", "Zorunlu", [self.t.pk, self.t2.pk]), ("MIM530", "lisansustu", "", [])])
        self.assertContains(page, "Bilinmeyen Kişi")
        good = ("MIM 201", "Yapı Bilgisi", "lisans", "Zorunlu", [self.t.pk, self.t2.pk])
        page = self.save(self.head, [good, ("MIM530", "Koruma Kuramı", "lisansustu", "", [])], 422)  # tek hata: hiçbiri kaydedilmez
        self.assertFalse(Lesson.objects.exists())
        self.save(self.head, [good, ("MIM530", "Koruma Kuramı", "lisansustu", "Seçmeli", [])])
        self.assertEqual(Lesson.objects.count(), 2)
        self.assertEqual(set(Lesson.objects.get(code="MIM 201").teachers.all()), {self.t, self.t2})
        # Aynı ders boşluksuz yazılsa da ikinci kayıt açılmaz; başka dalın dersine dokunulamaz.
        self.save(self.head, [("MIM201", "Yapı Bilgisi 1", "lisans", "Zorunlu", [])], term="2026-2027 Güz")
        self.assertEqual(Lesson.objects.get(code="MIM 201").title, "Yapı Bilgisi 1")
        self.assertEqual(Lesson.objects.get(code="MIM 201").teachers.count(), 0)  # ekranda boş görünen boş kaydedilir
        self.save(self.other_head, [good], 422, department=self.other)
        self.save(self.other_head, [good], 403)
        self.save(self.t, [good], 403)

    def test_bad_files_and_terms(self):
        for name, data in (("a.xlsx", b"bozuk"), ("a.xlsx", xlsx.make_xlsx([["yanlış"], ["x"]])), ("a.docx", b"x")):
            self.post(self.head, "/dersler/", act="preview", department=self.dep.pk, term="2026 Güz", file=SimpleUploadedFile(name, data))
        self.post(self.head, "/dersler/", act="blank", department=self.dep.pk, term="gelecek dönem")
        self.assertEqual(self.post(self.head, "/dersler/", 200, act="blank", department=self.dep.pk, term="2026 Güz").context["rows"][0]["code"], "")
        self.get(self.head, "/dersler/sablon.xlsx")
        self.get(self.t, "/dersler/sablon.xlsx", 403)

    def test_matrix_entered_once_then_copied(self):
        old = self.lesson()
        url = f"/ders/{old.pk}/"
        self.assertContains(self.get(self.t, "/juri/"), "1 dersinizde MİAK için eksik var")
        self.post(self.t, url, 422, act="matrix", code=["IV.1"], contribution="")
        self.post(self.t, url, 422, act="matrix", code=["I.1", "I.2", "I.3", "I.4", "II.1", "II.2"], contribution="x")
        self.post(self.t2, url, 403, act="matrix", code=["IV.1"], contribution="x")
        self.post(self.miak, url, 403, act="matrix", code=["IV.1"], contribution="x")
        self.post(self.t, url, act="matrix", code=["IV.1", "IV.5"], contribution="Pafta ve sınav")
        self.assertNotContains(self.get(self.t, "/juri/"), "dersinizin MİAK")
        self.post(self.head, "/dersler/", act="copy", department=self.dep.pk, source="2026 Güz", term="2027 Güz")
        new = Lesson.objects.get(term="2027 Güz")
        self.assertEqual((new.outcomes, new.copied_from, list(new.teachers.all())), ("IV.1, IV.5", "2026 Güz", [self.t]))
        self.assertIn("kopyanın kontrolü", lessons.gaps(new))
        self.post(self.t, f"/ders/{new.pk}/", act="matrix", code=["IV.1"], contribution="Pafta")
        new.refresh_from_db()
        self.assertEqual((new.copied_from, Lesson.objects.get(pk=old.pk).outcomes), ("", "IV.1, IV.5"))
        # Excel ile açılan yeni dönem de en son kaydı alır.
        self.save(self.head, [("MIM 201", "Yapı", "lisans", "Zorunlu", [])], term="2028 Güz")
        latest = Lesson.objects.get(term="2028 Güz")
        self.assertEqual((latest.outcomes, latest.copied_from, latest.teachers.count()), ("IV.1", "2027 Güz", 1))
        # Hoca kendi başka dersinden kopyalayabilir; başkasının dersinden kopyalayamaz.
        mine = self.lesson(code="MIM300")
        self.post(self.t, f"/ders/{mine.pk}/", act="take", source=old.pk)
        mine.refresh_from_db()
        self.assertEqual(mine.outcomes, "IV.1, IV.5")
        foreign = Lesson.objects.create(term="2026 Güz", code="RES1", title="R", kind="Zorunlu", department=self.other, outcomes="I.1", contribution="x")
        self.post(self.t, f"/ders/{mine.pk}/", 403, act="take", source=foreign.pk)

    def test_student_submission_and_samples(self):
        lesson = self.lesson()
        url = f"/ders/{lesson.pk}/"
        users = get_user_model().objects
        s1, s2 = (Student.objects.create(number=f"00{i}", name=f"Öğrenci {i}", must_change=False, user=users.create_user(f"s{i}")) for i in (1, 2))
        self.post(self.t, url, 422, act="open", due="2020-01-01T10:00")
        self.post(self.t, url, act="open", due=(timezone.localtime() + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M"))
        lesson.refresh_from_db()
        link = f"/ders/teslim/{lesson.token}/"
        self.client.logout()
        self.assertEqual(self.client.get(link).status_code, 302)
        self.post(s1.user, link, 422, title="Ödev", pdf=SimpleUploadedFile("a.pdf", b"degil"))
        self.post(s1.user, link, title="Dönem ödevi", exam="final", pdf=pdf())
        row = LessonFile.objects.get()
        self.assertEqual(row.title, "Final · Dönem ödevi")
        self.assertContains(self.get(s1.user, "/"), "Ders teslimlerim")
        self.assertEqual(self.get(s1.user, f"/ders/dosya/{row.pk}/").getvalue(), PDF)
        for user in (s2.user, self.t2, self.other_head):
            self.get(user, f"/ders/dosya/{row.pk}/", 403)
        for user in (self.t, self.head, self.miak, self.admin):
            self.get(user, f"/ders/dosya/{row.pk}/")
        self.get(s1.user, url, 403)
        self.get(s1.user, "/dersler/", 403)
        self.post(s2.user, link, 404, act="drop", file=row.pk)
        self.post(self.t, url, act="rate", file=row.pk, category="final_high")
        self.post(s1.user, link, 422, act="drop", file=row.pk)  # seçilen çalışma silinemez
        self.post(self.t, url, act="upload", category="izlence", file=pdf("izlence.pdf"))
        self.post(self.t, url, 422, act="upload", category="izlence", file=SimpleUploadedFile("x.exe", b"MZ"))
        for category in ("final_pass", "vize_high", "vize_pass"):
            self.post(self.t, url, act="upload", category=category, file=pdf())
        self.post(self.t, url, 404, act="upload", category="middle", file=pdf())
        lesson.refresh_from_db()
        self.assertEqual(lessons.gaps(lesson), ["yeterlilikler"])
        self.post(self.t, url, act="close")
        self.post(s1.user, link, 422, title="Geç", pdf=pdf())
        self.post(self.head, url, 422, act="delete")  # dosyası olan ders silinmez
        self.post(self.t, url, 403, act="delete")
        lesson.outcomes, lesson.contribution = "IV.1", "Pafta"
        lesson.save()
        z = zipfile.ZipFile(io.BytesIO(b"".join(self.get(self.miak, "/miak/bolum-dosyasi.zip?donem=2026 Güz").streaming_content)))
        self.assertIn("Dersler/2026 Güz/Yapı Bilgisi/MIM201  Yapı/Final · iyi örnek 1.pdf", z.namelist())
        self.assertIn("IV.1", z.read("Dersler.csv").decode())
        self.assertNotIn("Öğrenci 1", z.read("Dersler.csv").decode() + " ".join(z.namelist()))
        self.get(self.t, "/miak/bolum-dosyasi.zip", 403)
        self.assertContains(self.get(self.miak, "/miak/ziyaret/?kod=IV.1"), "MIM201 · Yapı")
        self.assertEqual(self.get(self.admin, "/dosya-yedegi.zip").status_code, 200)

    def test_report_uses_undergraduate_lessons(self):
        self.lesson(outcomes="IV.1", contribution="Pafta")
        self.lesson(code="MIM530", level="lisansustu", title="Kuram", outcomes="II.1", contribution="Makale")
        self.lesson(code="MIM999", title="Boş")
        page = self.get(self.miak, "/miak/?donem=2026 Güz")
        names = [name for name, _ in page.context["matrix"]]
        self.assertEqual(names, ["2026 Güz · MIM201 · Yapı (Zorunlu)"])
        missing = [c for c, _ in page.context["uncovered"]]
        self.assertIn("II.1", missing)
        self.assertNotIn("IV.1", missing)
        self.assertContains(page, "Kuram")

    def test_menu_and_home(self):
        self.lesson()
        for user in (self.t, self.head):
            self.client.force_login(user)
            self.assertRedirects(self.client.get("/"), "/dersler/")
        self.assertContains(self.get(self.t, "/dersler/"), "Verdiğim dersler")
        self.assertNotContains(self.get(self.t, "/dersler/"), "Ders ekle")
        page = self.get(self.head, "/dersler/")
        self.assertContains(page, "Ders ekle")
        self.assertNotContains(page, "Restorasyon")
        page = self.get(self.miak, "/dersler/")
        self.assertContains(page, "Restorasyon")
        self.assertNotContains(page, "Ders ekle")
        self.assertNotContains(self.get(self.t2, "/dersler/"), "MIM201")
        self.post(self.head, f"/ders/{Lesson.objects.get().pk}/", act="info", title="Yeni ad", level="lisans", kind="Seçmeli", t0=[self.t2.pk])
        self.assertEqual((Lesson.objects.get().title, list(Lesson.objects.get().teachers.all())), ("Yeni ad", [self.t2]))


SITE = """<nav><a href="/x">Sergi salonu hakkında bilgi</a></nav><a href="/hakkinda">Bölüm hakkında genel bilgi</a><table>
<tr><td><a href="/d/1">Mimarlıkta Işık Semineri &#199;ağrısı</a></td><td>18.12.2026</td><td><a href="/d/1">Detay</a></td></tr>
<tr><td><a href="/d/2">Güz yarıyılı final programı</a></td><td>13.12.2026</td></tr></table>
<ul><li><span>5 Kasım 2026</span> <a href="https://www.ornek.edu.tr/d/3">Öğrenci Sergisi Açılışı</a></li>
<li><span>45.13.2026</span><a href="https://baska.com/d/4">Başka sitenin sergisi burada</a></li></ul>"""
FEED = b"""<?xml version="1.0"?><rss><channel><item><title>Teknik gezi: Konya</title><link>https://ornek.edu.tr/g</link>
<pubDate>Fri, 04 Dec 2026 10:00:00 +0300</pubDate><description>&lt;b&gt;Yer&lt;/b&gt; Konya</description></item></channel></rss>"""


class DutyTests(Base):
    def test_single_screen_assigns_everyone(self):
        url = "/gorevlendirmeler/"
        Department.objects.all().delete()
        self.post(self.admin, url, act="common")
        self.assertEqual(Department.objects.count(), 4)
        row = Department.objects.get(name="Mimarlık Tarihi")
        self.post(self.admin, url, act="save", id=row.pk, name=row.name, head=self.t.pk)
        self.post(self.admin, url, act="general", user=self.head.pk)
        for team in ("karne", "miak", "etkinlik", "sergi"):
            for user in (self.t, self.t2):
                self.post(self.admin, url, act="grant", team=team, user=user.pk)
        self.post(self.admin, url, act="revoke", team="sergi", user=self.t.pk)
        page = self.get(self.admin, url)
        self.assertEqual([len(t["rows"]) for t in page.context["teams"]], [2, 3, 2, 1, 0])
        self.assertEqual(page.context["general"], self.head.pk)
        self.assertContains(self.get(self.admin, "/hesaplar/"), "Mimarlık Tarihi koordinatörü")
        self.post(self.head, url, 403, act="grant", team="sergi", user=self.head.pk)
        self.post(self.admin, url, 404, act="grant", team="yok", user=self.t.pk)
        self.post(self.admin, url, 404, act="grant", team="miak", user=self.admin.pk)


class ActivityTests(Base):
    def setUp(self):
        super().setUp()
        self.events = get_user_model().objects.create_user("etkinlikci")
        self.events.user_permissions.add(Permission.objects.get(codename="manage_events"))

    def test_site_page_is_read(self):
        rows = events.parse_html(SITE, "https://ornek.edu.tr/duyurular")
        self.assertEqual([(r[1], r[2], r[3]) for r in rows], [
            ("Mimarlıkta Işık Semineri Çağrısı", "https://ornek.edu.tr/d/1", date(2026, 12, 18)),
            ("Güz yarıyılı final programı", "https://ornek.edu.tr/d/2", date(2026, 12, 13)),
            ("Öğrenci Sergisi Açılışı", "https://www.ornek.edu.tr/d/3", date(2026, 11, 5))])
        self.assertEqual(events.parse_feed(FEED)[0][1:], ("Teknik gezi: Konya", "https://ornek.edu.tr/g", date(2026, 12, 4), "Yer Konya"))

    def test_internal_addresses_are_refused(self):
        for url in ("http://127.0.0.1/", "http://localhost:8000/", "http://10.0.0.5/", "http://169.254.169.254/latest", "file:///etc/passwd",
                    "http://[::1]/", "http://a:b@example.com/"):
            with self.assertRaises(ValueError, msg=url):
                events.check_url(url)

    def test_fetch_approve_report(self):
        for user in (self.t, self.head, self.miak):  # yalnızca bu işe atananlar
            self.get(user, "/etkinlikler/", 403)
        self.client.force_login(self.events)
        self.assertRedirects(self.client.get("/"), "/etkinlikler/")
        self.get(self.events, "/miak/", 403)
        with patch("studios.events.check_url"), patch("studios.events.download", return_value=(SITE.encode(), "utf-8", "https://ornek.edu.tr/d")):
            self.post(self.head, "/etkinlikler/", 403, act="source_add", kind="site", url="https://ornek.edu.tr/d")
            self.post(self.events, "/etkinlikler/", act="source_add", kind="site", url="https://ornek.edu.tr/d")
            self.assertEqual(Activity.objects.count(), 3)
            self.post(self.events, "/etkinlikler/", act="fetch")
        self.assertEqual(Activity.objects.count(), 3)  # yinelenmez
        page = self.get(self.events, "/etkinlikler/")
        self.assertEqual((len(page.context["likely"]), len(page.context["others"])), (2, 1))
        self.assertNotContains(self.get(self.miak, "/miak/"), "Işık Semineri")  # onaysız kayıt rapora girmez
        row = Activity.objects.get(title__contains="Işık")
        self.post(self.events, "/etkinlikler/", act="accept", id=row.pk, title=row.title, date="", kind="seminer")
        row.refresh_from_db()
        self.assertEqual(row.state, "oneri")
        self.post(self.events, "/etkinlikler/", act="accept", id=row.pk, title=row.title, date="2026-12-22", kind="seminer", place="Salon")
        self.assertContains(self.get(self.miak, "/miak/?donem=2026 Güz"), "Işık Semineri")
        self.assertNotContains(self.get(self.miak, "/miak/?donem=2027 Bahar"), "Işık Semineri")
        self.assertIn("Işık Semineri", self.get(self.miak, "/miak.csv").content.decode())
        self.post(self.events, "/etkinlikler/", act="skip_others", ids=[a.pk for a in page.context["others"]])
        self.assertEqual(Activity.objects.filter(state="gec").count(), 1)
        self.post(self.events, "/etkinlikler/", act="add", title="Kent gezisi", date="2027-03-05", kind="gezi", url="javascript:alert(1)")
        self.assertFalse(Activity.objects.filter(title="Kent gezisi").exists())
        self.post(self.events, "/etkinlikler/", act="add", title="Kent gezisi", date="2027-03-05", kind="gezi")
        self.assertContains(self.get(self.miak, "/miak/?donem=2027 Bahar"), "Kent gezisi")

    def test_instagram_token_is_renewed_and_hidden(self):
        token, calls = "IGAA" + "x" * 40, []

        def fake(url):
            calls.append(url)
            if "refresh_access_token" in url:
                return b'{"access_token": "IGAAyeni"}', "utf-8", url
            return ('{"data": [{"id": "1", "caption": "Atölye günü\\nayrıntı", "permalink": "https://www.instagram.com/p/1/", '
                    '"timestamp": "2026-10-03T10:00:00+0000"}]}').encode(), "utf-8", url
        with patch("studios.events.download", side_effect=fake):
            self.post(self.admin, "/etkinlikler/", act="source_add", kind="instagram", token=token)
            row = Activity.objects.get()
            self.assertEqual((row.title, row.kind, row.date), ("Atölye günü", "atolye", date(2026, 10, 3)))
            self.assertNotContains(self.get(self.admin, "/etkinlikler/"), token)
            ActivitySource.objects.update(token_at=timezone.now() - timedelta(days=8))
            self.post(self.admin, "/etkinlikler/", act="fetch")
        self.assertEqual(ActivitySource.objects.get().token, "IGAAyeni")
        self.assertIn("IGAAyeni", calls[-1])
        with patch("studios.events.download", side_effect=ValueError("Karşı taraf isteği reddetti (HTTP 400).")):
            self.post(self.admin, "/etkinlikler/", act="fetch")
        self.assertIn("süresi dolmuş", ActivitySource.objects.get().error)
