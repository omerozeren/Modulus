from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.utils import timezone

from .jury import active, ensure_panels
from .models import Course, Enrollment, Jury, Student, StudioGroup
from .pool import population


class CorrectionTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.planner = users.create_user("karne")
        self.planner.user_permissions.add(Permission.objects.get(codename="manage_karne"))
        self.teacher, self.other, self.spare = (users.create_user(n) for n in ("hoca", "hoca2", "hoca3"))
        self.course = Course.objects.create(term="2026 Güz", studio="I", published_at=timezone.now())
        self.a = StudioGroup.objects.create(course=self.course, code="A", capacity=2)
        self.b = StudioGroup.objects.create(course=self.course, code="B", capacity=2)
        self.a.teachers.add(self.teacher)
        self.b.teachers.add(self.other)
        self.students = [Student.objects.create(number=f"00{i}", name=f"Deneme {i}") for i in range(4)]
        self.entries = [Enrollment.objects.create(course=self.course, group=self.a, student=s) for s in self.students[:2]]
        ensure_panels(self.course)
        self.client.force_login(self.planner)
        self.url = f"/karne/{self.course.pk}/"

    def post(self, action, status=302, **fields):
        self.course.refresh_from_db()
        fields.setdefault("revision", self.course.revision)
        response = self.client.post(self.url, dict(fields, action=action))
        self.assertEqual(response.status_code, status, response.content[-500:])
        return response

    def test_move_only_without_academic_records(self):
        self.post("move", entry=self.entries[0].pk, group=self.b.pk)
        self.entries[0].refresh_from_db()
        self.assertEqual(self.entries[0].group, self.b)
        self.entries[1].jury.reviews.filter(role="first").update(reviewer=self.spare)
        page = self.post("move", 422, entry=self.entries[1].pk, group=self.b.pk)
        self.assertContains(page, "Jüri ataması veya notu (1)", status_code=422)

    def test_disable_hides_entry_and_enable_restores_panel(self):
        entry = self.entries[0]
        self.post("disable", entry=entry.pk)
        self.assertFalse(Jury.objects.filter(entry_id=entry.pk).exists())
        self.assertEqual(list(self.course.enrollments.all()), [self.entries[1]])
        self.assertEqual(active(self.teacher).filter(jury__entry_id=entry.pk).count(), 0)
        self.assertContains(self.client.get(self.url), "Pasif kayıtlar")
        # Pasif kayıt geçmişte sayılmaz (Flask active_enrollments).
        self.assertEqual(next(r for r in population("2027 Bahar") if r["sid"] == entry.student_id)["history"], [])
        self.post("enable", entry=entry.pk)
        self.assertTrue(Jury.objects.filter(entry_id=entry.pk).exists())
        self.assertEqual(active(self.teacher).filter(jury__entry_id=entry.pk).count(), 1)

    def test_add_to_published_studio(self):
        self.post("add", number="002", group=self.b.pk)
        added = Enrollment.objects.get(student=self.students[2])
        self.assertEqual((added.group, Jury.objects.filter(entry=added).exists()), (self.b, True))
        self.assertContains(self.post("add", 422, number="002", group=self.b.pk), "bu dönemde bir kaydı var",
                            status_code=422)
        self.assertContains(self.post("add", 422, number="003", group=self.a.pk), "kapasitesi aşıldı",
                            status_code=422)
        Student.objects.filter(number="003").update(status="frozen")
        self.assertContains(self.post("add", 422, number="003", group=self.b.pk), "havuzda aktifleştirin",
                            status_code=422)
        self.post("add", number="900", name="Yeni Öğrenci", group=self.b.pk)
        self.assertEqual(Enrollment.objects.get(student__number="900").group, self.b)

    def test_group_teacher_change_checks_impact(self):
        self.course.external_raters.add(self.spare)
        data = dict(group=self.a.pk, capacity=2, teachers=[self.teacher.pk, self.spare.pk])
        self.assertContains(self.post("group", 422, **dict(data, capacity=1)), "Kapasite", status_code=422)
        self.entries[0].jury.reviews.filter(role="team").update(levels=[3] * 7)
        self.assertContains(self.post("group", 422, **data), "Önce akademik düzeltme", status_code=422)
        self.entries[0].jury.reviews.filter(role="team").update(levels=[])
        self.post("group", **data)
        self.assertEqual(set(self.a.teachers.all()), {self.teacher, self.spare})
        self.assertFalse(self.course.external_raters.filter(pk=self.spare.pk).exists())
        self.assertContains(self.post("group", 422, group=self.a.pk, capacity=2), "en az bir", status_code=422)

    def test_draft_actions_stay_closed_and_stale_form_rejected(self):
        self.assertContains(self.post("enroll", 422, numbers="003"), "değişikliğe kapalı", status_code=422)
        self.post("move", 409, entry=self.entries[0].pk, group=self.b.pk, revision=self.course.revision - 1)
