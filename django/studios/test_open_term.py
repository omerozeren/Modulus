from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.utils import timezone

from .jury import TEMPLATES
from .models import Course, Department, Enrollment, MiakCurriculum as Lesson, Setting, Student, StudioGroup
from .rollover import proposal

URL = "/studyolar/"


class OpenTerm(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_superuser("yonetici", password="x")
        self.coord, self.t, self.gone, self.ext, self.ref = (users.create_user(n) for n in ("koord", "hoca", "giden", "dis", "hakem"))
        self.crit = {**TEMPLATES["I"], "note": "özel"}
        self.old = Course.objects.create(term="2026 Güz", studio="I", coordinator=self.coord, closed=True, pass_mark=55,
                                         published_at=timezone.now(), criteria=self.crit, vize_criteria={"vize1": self.crit})
        self.old.external_raters.add(self.ext, self.gone)
        self.old.moderators.add(self.ref)
        a = StudioGroup.objects.create(course=self.old, code="A", capacity=9, topic="Konut", vize1_weight=70)
        a.teachers.add(self.t)
        StudioGroup.objects.create(course=self.old, code="B").teachers.add(self.gone)
        self.student = Student.objects.create(number="1", name="Ö")
        Enrollment.objects.create(student=self.student, course=self.old, group=a)
        Course.objects.create(term="2026 Güz", studio="III", coordinator=self.gone)
        dep = Department.objects.create(name="Yapı Bilgisi")
        lesson = Lesson.objects.create(term="2026 Güz", code="MIM201", title="Yapı", kind="Zorunlu", department=dep,
                                       outcomes="II.1", contribution="Ödev")
        lesson.teachers.add(self.t)
        self.gone.is_active = False
        self.gone.save()
        self.client.force_login(self.admin)

    def open(self, term="2027 Güz", source="2026 Güz"):
        return self.client.post(URL, dict(act="open_term", term=term, source=source), follow=True)

    def test_everything_continues(self):
        page = self.open()
        self.assertContains(page, "2 stüdyo ve 1 ders")
        self.assertContains(page, "Stüdyo I B grubu yürütücüsü")
        self.assertContains(page, "Stüdyo III koordinatörü")
        new = Course.objects.get(term="2027 Güz", studio="I")
        self.assertEqual((new.coordinator, new.pass_mark, new.criteria, new.vize_criteria), (self.coord, 55, self.crit, {"vize1": self.crit}))
        self.assertEqual((new.closed, new.published_at, new.released, new.enrollments.count()), (False, None, [], 0))
        self.assertEqual((list(new.external_raters.all()), list(new.moderators.all())), ([self.ext], [self.ref]))
        a = new.groups.get(code="A")
        self.assertEqual((a.capacity, a.topic, a.vize1_weight, list(a.teachers.all())), (9, "Konut", 70, [self.t]))
        lesson = Lesson.objects.get(term="2027 Güz")
        self.assertEqual((lesson.outcomes, lesson.copied_from, list(lesson.teachers.all())), ("II.1", "2026 Güz", [self.t]))
        # İkinci kez, dönemin öbür yazılışıyla: hiçbir şey çoğalmaz, yapılan değişiklik korunur.
        a.teachers.set([self.ext])
        self.assertContains(self.open("2027–2028 Güz"), "zaten hazır")
        self.assertEqual((Course.objects.count(), Lesson.objects.count(), list(a.teachers.all())), (4, 2, [self.ext]))

    def test_draft_made_by_suggestion_is_completed(self):
        draft = Course.objects.create(term="2027 Güz", studio="I")
        Enrollment.objects.create(student=self.student, course=draft)
        self.open()
        draft.refresh_from_db()
        self.assertEqual((draft.coordinator, draft.revision, draft.groups.count(), draft.enrollments.count()), (self.coord, 1, 2, 1))

    def test_staff_list_changes_everyone_at_once(self):
        self.open()
        self.assertContains(self.client.get("/karne/"), "/donem-hocalari/")
        one, three = (Course.objects.get(term="2027 Güz", studio=s) for s in ("I", "III"))
        a, b = one.groups.order_by("code")
        url = "/donem-hocalari/?donem=2027+G%C3%BCz"
        data = {f"r{one.pk}": one.revision, f"r{three.pk}": three.revision, f"c{one.pk}": self.ext.pk, f"c{three.pk}": self.t.pk,
                f"g{a.pk}": ["", self.ref.pk], f"t{a.pk}": "Okul", f"g{b.pk}": [self.t.pk, self.ext.pk]}
        page = self.client.post(url, {**data, f"g{b.pk}": [self.ref.pk]})  # aynı hoca iki grupta
        self.assertContains(page, "iki ayrı grupta", status_code=422)
        self.client.post(url, {**data, f"g{b.pk}": [self.gone.pk]})  # kapalı hesap
        self.assertEqual(list(a.teachers.all()), [self.t])
        self.assertContains(self.client.post(url, data, follow=True), "2 stüdyo güncellendi")
        one.refresh_from_db()
        three.refresh_from_db()
        a.refresh_from_db()
        self.assertEqual((one.coordinator, three.coordinator, a.topic), (self.ext, self.t, "Okul"))
        self.assertEqual((set(a.teachers.all()), set(b.teachers.all())), ({self.ref}, {self.t, self.ext}))
        self.assertContains(self.client.post(url, data), "siz düzenlerken değişti", status_code=422)
        # Karne yetkilisi hocaları değiştirir, koordinatörü değiştiremez; öteki personel açamaz.
        self.coord.user_permissions.add(Permission.objects.get(codename="manage_karne"))
        self.client.force_login(self.coord)
        self.client.post(url, {f"r{one.pk}": one.revision, f"c{one.pk}": self.t.pk, f"g{a.pk}": [self.t.pk], f"t{a.pk}": "Okul"})
        one.refresh_from_db()
        self.assertEqual((one.coordinator, list(a.teachers.all()), b.teachers.count()), (self.ext, [self.t], 0))
        self.client.force_login(self.t)
        self.assertEqual(self.client.get(url).status_code, 403)
        # Kesinleşen stüdyo bu listeden değişmez.
        Course.objects.filter(pk=one.pk).update(published_at=timezone.now())
        self.client.force_login(self.admin)
        self.client.post(url, {f"r{one.pk}": one.revision, f"g{a.pk}": [self.ref.pk]})
        self.assertEqual(list(a.teachers.all()), [self.t])

    def test_edited_draft_is_not_overwritten(self):
        mine = {**self.crit, "note": "yeni"}
        Course.objects.create(term="2027 Güz", studio="I", criteria=mine, pass_mark=60)
        self.open()
        course = Course.objects.get(term="2027 Güz", studio="I")
        self.assertEqual((course.criteria, course.pass_mark, course.groups.count()), (mine, 60, 0))

    def test_wrong_terms_and_people(self):
        for term, source in (("2026 Güz", "2026 Güz"), ("2025 Güz", "2026 Güz"), ("yeni", "2026 Güz"), ("2027 Güz", "yok")):
            self.open(term, source)
        self.assertEqual(Course.objects.count(), 2)
        self.client.force_login(self.coord)
        self.assertEqual(self.client.post(URL, dict(act="open_term", term="2027 Güz", source="2026 Güz")).status_code, 403)

    def test_same_season_is_proposed(self):
        self.assertEqual(proposal()[1:], ("2026 Güz", "2027 Bahar"))
        Course.objects.create(term="2027 Bahar", studio="II")
        self.assertEqual(proposal()[1:], ("2026 Güz", "2027 Güz"))

    def test_closed_lesson_term_stays_closed(self):
        from .lessons import closed_key
        Setting.objects.create(key=closed_key("2027 Güz"), value="x")
        self.open()
        self.assertFalse(Lesson.objects.filter(term="2027 Güz").exists())
