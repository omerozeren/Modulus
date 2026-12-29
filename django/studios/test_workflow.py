import io
import tempfile
import zipfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .jury import ensure_panels
from .models import Course, Enrollment, Student, StudioChoice
from .test_planning import Fixtures


class StudioWorkflow(Fixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.admin = get_user_model().objects.create_user("admin", is_superuser=True)
        self.management = reverse("studios_admin")

    def delete(self, **kwargs):
        data = dict(act="delete", cid=self.course.pk, confirm="yes", revision=self.course.revision)
        return self.client.post(self.management, {**data, **kwargs}, follow=True)

    def test_admin_deletes_only_confirmed_current_plan(self):
        self.post("enroll", numbers="000")
        self.course.refresh_from_db()
        self.assertEqual(self.delete().status_code, 403)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.management), "Stüdyoyu sil")
        self.assertContains(self.delete(confirm=""), "silmeyi onaylayın")
        self.assertContains(self.delete(revision=self.course.revision - 1), "silmeyi onaylayın")
        self.assertTrue(self.course.enrollments.exists())
        self.assertContains(self.delete(), "silindi")
        self.assertFalse(Course.objects.filter(pk=self.course.pk).exists())
        self.assertFalse(StudioChoice.objects.filter(student=self.students[0]).exists())
        self.assertEqual(Student.objects.count(), 5)
        self.assertTrue(get_user_model().objects.filter(pk=self.teacher.pk).exists())
        self.assertTrue(Course.objects.filter(pk=self.second.pk).exists())

    def published(self):
        self.course.published_at = timezone.now()
        self.course.save()
        e = Enrollment.objects.create(course=self.course, group=self.a, student=self.students[0])
        ensure_panels(self.course)
        self.client.force_login(self.admin)
        return e

    def test_bulk_removal_includes_midterm_grades_and_deliveries(self):
        from .models import Delivery, GuestEntry, JuryGuest
        e = self.published()
        e.jury.midterm1 = 0
        e.jury.save()
        g = JuryGuest.objects.create(course=self.course, group=self.a, exam="vize1", name="Deneme")
        GuestEntry.objects.create(guest=g, jury=e.jury, levels=[3] * 7, status="puan")
        self.course.closed = True
        self.course.save()
        with tempfile.TemporaryDirectory() as folder, self.settings(MEDIA_ROOT=folder):
            upload = SimpleUploadedFile("vize.pdf", b"test")
            d = Delivery.objects.create(entry=e, kind="vize1", pdf=upload)
            with self.captureOnCommitCallbacks(execute=True):
                page = self.delete(act="delete_selected", selected=[f"{self.course.pk}:0", f"{self.second.pk}:0"])
                self.assertContains(page, "2 stüdyo silindi")
                self.assertTrue(d.pdf.storage.exists(d.pdf.name))
            self.assertFalse(d.pdf.storage.exists(d.pdf.name))
        self.assertFalse(Course.objects.exists())
        self.assertFalse(GuestEntry.objects.exists())
        self.assertTrue(Student.objects.filter(pk=e.student_id).exists())

    def test_zero_scores_and_scored_drafts_can_be_deleted(self):
        from .models import GuestDraft, GuestEntry, JuryGuest, ScoreDraft
        e = self.published()
        team = e.jury.reviews.get(role="team")
        team.levels = [3] * 7
        team.save()
        ScoreDraft.objects.create(review=team, user=self.teacher, data={"k": {"0": "4"}})
        g = JuryGuest.objects.create(course=self.course, group=self.a, name="Deneme")
        GuestDraft.objects.create(user=self.teacher, jury=e.jury, guest=g, data={"k": {"0": "3"}})
        GuestEntry.objects.create(guest=g, jury=e.jury, levels=[0] * 7, status="puan")
        e.jury.reviews.filter(role="first").update(score=0, locked=timezone.now(), levels=[0] * 7)
        self.assertContains(self.client.get(self.management), "Final notu yok")
        self.assertContains(self.delete(), "silindi")
        self.assertFalse(Course.objects.filter(pk=self.course.pk).exists())
        self.assertFalse(ScoreDraft.objects.exists())
        self.assertFalse(GuestDraft.objects.exists())

    def test_positive_confirmed_final_needs_second_confirmation(self):
        from .models import GuestEntry, JuryGuest
        e = self.published()
        g = JuryGuest.objects.create(course=self.course, group=self.a, name="Deneme")
        vote = GuestEntry.objects.create(guest=g, jury=e.jury, levels=[0, 0, 0, 0, 0, 0, 1], status="puan")
        self.assertContains(self.delete(), "Hiçbir stüdyo silinmedi")
        vote.delete()
        team = e.jury.reviews.get(role="team")
        team.score, team.locked = 75, timezone.now()
        team.save()
        self.assertContains(self.delete(), "Hiçbir stüdyo silinmedi")
        self.assertContains(self.delete(act="delete_selected", selected=[f"{self.second.pk}:0", f"{self.course.pk}:0"]),
                            "Hiçbir stüdyo silinmedi")
        self.assertEqual(Course.objects.count(), 2)
        team.score = None
        team.save()
        e.jury.final = 1
        e.jury.save()
        self.assertContains(self.delete(), "Hiçbir stüdyo silinmedi")
        e.jury.final = 0
        e.jury.save()
        self.assertContains(self.delete(), "silindi")
        self.assertFalse(Course.objects.filter(pk=self.course.pk).exists())

    def test_graded_studio_with_all_records_is_deleted(self):
        from .models import AuditLog, GuestEntry, JuryGuest, Review, Survey, SurveyAnswer, SurveyDone
        e = self.published()
        g = JuryGuest.objects.create(course=self.course, group=self.a, name="Deneme")
        GuestEntry.objects.create(guest=g, jury=e.jury, levels=[3] * 7, status="puan")
        e.jury.reviews.update(score=75, levels=[3] * 7, locked=timezone.now())
        e.jury.final = 75
        e.jury.save()
        survey = Survey.objects.create(title="Dönem sonu", term=self.course.term)
        survey.courses.add(self.course, self.second)
        SurveyDone.objects.create(survey=survey, entry=e)
        SurveyAnswer.objects.create(survey=survey, course=self.course, data={})
        kept = SurveyAnswer.objects.create(survey=survey, course=self.second, data={})
        self.assertContains(self.client.get(self.management), "Bu stüdyoda onaylı final notu var")
        self.assertContains(self.delete(act="delete_selected", selected=[f"{self.course.pk}:0"], confirm_final="yes"),
                            "silindi")
        self.assertEqual(list(Course.objects.all()), [self.second])
        self.assertFalse(Review.objects.exists() or SurveyDone.objects.exists())
        self.assertEqual(list(SurveyAnswer.objects.all()), [kept])
        self.assertTrue(Student.objects.filter(pk=e.student_id).exists())
        self.assertTrue(AuditLog.objects.filter(detail__contains="onaylı final notu vardı").exists())

    def test_recommend_from_preview_then_create_only_missing_groups(self):
        numbers = [str(i) for i in range(100, 125)]
        Student.objects.bulk_create([Student(number=n, name="Test " + n) for n in numbers])
        page = self.post("preview_enroll", 200, numbers=",".join(numbers))
        self.assertContains(page, "25 öğrenci için 3 grup")
        self.assertContains(page, "1 × 9 kişi + 2 × 8 kişi")
        self.assertFalse(self.course.enrollments.exists())
        self.post("enroll", numbers=",".join(numbers))
        self.assertContains(self.client.get(self.url), "25 öğrenci için 3 grup")
        self.post("suggest_groups")
        self.assertEqual(list(self.course.groups.values_list("code", "capacity")), [("A", 2), ("B", 2), ("C", 12)])
        self.assertEqual(list(self.a.teachers.all()), [self.teacher])
        self.post("suggest_groups", 422)

    def test_dossier_and_common_file_before_distribution(self):
        self.client.force_login(self.admin)
        key = [self.course.pk]
        page = self.client.get(reverse("course_settings", args=key))
        self.assertContains(page, "MİAK eşleştirmeleri")
        self.assertContains(page, "Dönem başı dosyaları")
        files = reverse("course_files", args=key)
        self.assertContains(self.client.get(files + "?bolum=ders"), "Ders dosyası · EK 3")
        self.assertRedirects(self.client.post(reverse("save_dossier", args=key) + "?bolum=ders",
                                              {"plan": "Birinci hafta"}), files + "?bolum=ders")
        self.assertContains(self.client.get(files + "?bolum=ders"), "Birinci hafta")
        with tempfile.TemporaryDirectory() as folder, self.settings(MEDIA_ROOT=folder):
            pdf = SimpleUploadedFile("takvim.pdf", b"%PDF-1.4\nbody\n%%EOF")
            page = self.client.post(files, dict(unit="Ortak belgeler", category="kaynak", file=pdf), follow=True)
            self.assertContains(page, "takvim.pdf")
            miak = reverse("course_miak", args=key)
            self.assertContains(self.client.get(miak + "?bolum=esleme"), "Eşlemeyi düzenle ve onaya gönder")
            self.assertContains(self.client.get(miak), "1/1 dosya erişilebilir")
            response = self.client.get(reverse("miak_zip", args=key))
            with zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content))) as archive:
                self.assertTrue(any(n.startswith("Belgeler/") and n.endswith("takvim.pdf") for n in archive.namelist()))
                self.assertIn("Sınav", archive.read("Konuk_juri.csv").decode())
            self.course.files.get().stored.delete(save=False)
            self.assertContains(self.client.get(miak), "Dönem başı · takvim.pdf")
            self.client.force_login(self.other)
            self.assertContains(self.client.get(files + "?bolum=baslangic"), "takvim.pdf")
            self.assertEqual(self.client.post(files, dict(unit="Ortak belgeler", category="kaynak")).status_code, 403)
