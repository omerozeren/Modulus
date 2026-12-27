from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connections
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from modulus.db import academic_key
from modulus.xlsx import make_xlsx

from .models import Course, Enrollment, ObsRecord, Review, Student, StudioGroup
from .pool import population
from .planning import apply_change, Conflict


class Fixtures:
    def setUp(self):
        users = get_user_model().objects
        self.planner = users.create_user("karne")
        self.planner.user_permissions.add(Permission.objects.get(codename="manage_karne"))
        self.teacher = users.create_user("hoca")
        self.other = users.create_user("hoca2")
        self.course = Course.objects.create(term="2026 Güz", studio="I", coordinator=self.teacher)
        self.second = Course.objects.create(term="2026–2027 Güz", studio="II")
        self.a = StudioGroup.objects.create(course=self.course, code="A", capacity=2)
        self.b = StudioGroup.objects.create(course=self.course, code="B", capacity=2)
        self.a.teachers.add(self.teacher)
        self.b.teachers.add(self.other)
        self.students = [Student.objects.create(number=f"00{i}", name=f"Deneme {i}") for i in range(5)]
        self.client.force_login(self.planner)
        self.url = reverse("plan", args=[self.course.pk])

    def post(self, action, status=302, **fields):
        self.course.refresh_from_db()
        fields.setdefault("revision", self.course.revision)
        response = self.client.post(self.url, dict(fields, action=action))
        self.assertEqual(response.status_code, status, response.content[:300])
        return response


class Planning(Fixtures, TestCase):
    def test_enroll_excel_paste_uses_numbers_and_preserves_pool_names(self):
        Student.objects.filter(pk=self.students[0].pk).update(name="Ayşe Can Yılmaz")
        Student.objects.filter(pk=self.students[1].pk).update(name="Can Yılmaz")
        Student.objects.filter(pk=self.students[2].pk).update(name="Ada Can")
        text = "000\tAYŞE CAN YILMAZ\r\n001\tCan Yılmaz\r\n\r\n002\tAda Can\r\n"
        page = self.post("preview_enroll", 200, numbers=text)
        self.assertContains(page, "<td>000</td><td>Ayşe Can Yılmaz</td>")
        self.assertContains(page, "3 öğrenciyi stüdyoya ekle")
        self.assertFalse(Enrollment.objects.exists())
        self.post("enroll", numbers=text)
        self.assertCountEqual(self.course.enrollments.values_list("student__number", flat=True),
                              ["000", "001", "002"])
        self.students[0].refresh_from_db()
        self.assertEqual(self.students[0].name, "Ayşe Can Yılmaz")

    def test_preview_fills_names_and_rechecks_on_save(self):
        page = self.post("preview_enroll", 200, numbers="000,001")
        self.assertContains(page, "<td>001</td><td>Deneme 1</td>")
        Student.objects.filter(pk=self.students[1].pk).update(name="Başka Öğrenci")
        for action in ("preview_enroll", "enroll"):
            page = self.post(action, 422, numbers="000\tDeneme 0\n001\tDeneme 1")
            self.assertContains(page, "001 numaralı öğrencinin adı eşleşmiyor", status_code=422)
            self.assertContains(page, "Başka Öğrenci", status_code=422)
        self.assertFalse(Enrollment.objects.exists())

    def test_missing_pool_name_blocks_enrollment(self):
        Student.objects.filter(pk=self.students[1].pk).update(name=" ")
        self.post("preview_enroll", 422, numbers="000 001")
        self.post("enroll", 422, numbers="000 001")
        self.assertFalse(Enrollment.objects.exists())

    def test_enroll_table_keeps_first_student_and_skips_divider(self):
        self.post("enroll", numbers="| 000 | Deneme 0 |\n| --- | ------- |\n| 001 | Deneme 1 |")
        self.assertCountEqual(self.course.enrollments.values_list("student__number", flat=True), ["000", "001"])

    def test_enroll_excel_and_csv_files(self):
        page = self.client.get(self.url)
        self.assertContains(page, 'enctype="multipart/form-data"')
        self.assertContains(page, 'type="file" name="file"')
        book = make_xlsx([["Ad soyad", "Öğrenci no"], ["Deneme 0", "000"], ["Deneme 1", "001"]])
        preview = self.post("preview_enroll", 200, file=SimpleUploadedFile("liste.xlsx", book))
        self.assertContains(preview, "<td>000</td><td>Deneme 0</td>")
        self.post("enroll", numbers="000\tDeneme 0\n001\tDeneme 1")
        self.post("enroll", file=SimpleUploadedFile("liste.csv", b"002;Deneme 2\n003;Deneme 3"))
        self.assertCountEqual(self.course.enrollments.values_list("student__number", flat=True),
                              ["000", "001", "002", "003"])

    def test_enroll_duplicate_shows_number_and_keeps_paste_for_correction(self):
        self.post("enroll", numbers="004")
        text = "Öğrenci numarası\tAd soyad\n000\tAda Can\n001\tEce Can\n000\tAda Can"
        page = self.post("enroll", 422, numbers=text)
        self.assertContains(page, "000 listede birden fazla kez geçiyor", status_code=422)
        self.assertContains(page, 'id="ogrenciler" open', status_code=422)
        self.assertContains(page, text, status_code=422)
        self.assertEqual(Enrollment.objects.count(), 1)

    def test_enroll_bad_sources_never_add_partial_list(self):
        self.post("enroll", 422, numbers="  ,  ")
        self.post("enroll", 422, numbers="000\tAda Can\n\tEce Can")
        self.post("enroll", 422, numbers="000", file=SimpleUploadedFile("liste.csv", b"001"))
        self.post("enroll", 422, file=SimpleUploadedFile("liste.xlsx", b"broken"))
        page = self.post("enroll", 422, file=SimpleUploadedFile("liste.csv", b"000;Ada Can\n999;Ece Can"))
        self.assertContains(page, "Havuzda bulunamayan numaralar: 999", status_code=422)
        self.assertFalse(Enrollment.objects.exists())

    def test_enroll_numbers_only(self):
        self.post("enroll", numbers="000, 001\n002\t003 004")
        self.assertEqual(self.course.enrollments.count(), 5)

    def test_draft_private_then_published_and_locked(self):
        self.post("enroll", numbers="000 001 002 003")
        self.post("distribute")
        self.assertEqual(self.a.enrollments.count(), 2)
        self.assertEqual(self.b.enrollments.count(), 2)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {"action": "publish"}).status_code, 403)
        detail = reverse("course", args=[self.course.pk])
        self.assertNotContains(self.client.get(detail), "Deneme")
        self.client.force_login(self.planner)
        self.post("publish", 422)
        self.post("publish", confirm="yes")
        self.assertEqual(Review.objects.filter(jury__entry__course=self.course).count(), 12)  # 4 öğrenci × 3 görev
        self.post("distribute", 422)
        self.post("enroll", 422, numbers="004")
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(detail), "Deneme", count=4)

    def test_equivalent_terms_reject_duplicate_and_rollback_batch(self):
        self.post("enroll", numbers="000")
        self.url = reverse("plan", args=[self.second.pk])
        page = self.post("enroll", 422, numbers="001 000", revision=0)
        self.assertContains(page, "000 · Deneme 0 bu dönemde zaten kayıtlı", status_code=422)
        self.assertEqual(Enrollment.objects.count(), 1)

    def test_capacity_pin_and_wrong_group(self):
        self.post("enroll", numbers="000 001 002 003 004")
        self.post("distribute")
        self.post("publish", 422, confirm="yes")
        unplaced = Enrollment.objects.get(group=None)
        self.post("place", 422, entry=unplaced.pk, group=self.a.pk)
        foreign = StudioGroup.objects.create(course=self.second, code="C")
        self.post("place", 422, entry=unplaced.pk, group=foreign.pk)
        self.post("remove", entry=unplaced.pk)
        entry = self.a.enrollments.first()
        self.post("place", entry=entry.pk, group=self.a.pk, pinned="yes")
        self.post("distribute")
        entry.refresh_from_db()
        self.assertTrue(entry.pinned)
        self.assertEqual(entry.group, self.a)

    def test_group_setup_staff_and_stale_form(self):
        self.post("enroll", numbers="000 001")
        self.post("group", 409, revision=0, code="C", capacity=2)
        self.post("group", group=self.b.pk, capacity=2)
        self.post("distribute")
        self.post("publish", 422, confirm="yes")
        self.post("group", group=self.b.pk, capacity=2, teachers=[self.other.pk])
        self.post("publish", confirm="yes")
        self.assertFalse(self.course.groups.filter(code="C").exists())

    def test_planner_lands_on_plans_and_can_remove_only_empty_groups(self):
        self.assertRedirects(self.client.get("/"), reverse("plans"))
        self.post("group", code="C", capacity="2")
        extra = self.course.groups.get(code="C")
        self.post("delete_group", group=extra.pk)
        self.assertFalse(self.course.groups.filter(code="C").exists())
        self.post("enroll", numbers="000")
        self.post("place", entry=Enrollment.objects.get().pk, group=self.a.pk)
        self.post("delete_group", 422, group=self.a.pk)
        self.assertTrue(self.course.groups.filter(pk=self.a.pk).exists())

    def test_distribution_avoids_previous_teacher(self):
        from django.utils import timezone
        prior = Course.objects.create(term="2026 Bahar", studio="I", published_at=timezone.now())
        group = StudioGroup.objects.create(course=prior, code="A")
        group.teachers.add(self.teacher)
        Enrollment.objects.create(course=prior, group=group, student=self.students[0])
        self.assertEqual(next(r for r in population(self.course.term) if r["number"] == "000")["past"],
                         [self.teacher.pk])
        self.post("enroll", numbers="000 001")
        for _ in range(4):  # Rastgele tohum: kaçınma şansa bağlı olmamalı.
            self.post("distribute")
            self.assertEqual(self.course.enrollments.get(student=self.students[0]).group_id, self.b.pk)

    def test_distribution_uses_obs_failure_and_repeat(self):
        ObsRecord.objects.create(student=self.students[2], period=academic_key("2025–2026 Bahar"),
                                 term="2025–2026 Bahar", studio="I", grade="FF", result="fail",
                                 teachers=[self.other.pk])
        row = next(r for r in population(self.course.term) if r["number"] == "002")
        self.assertEqual((row["failed"], row["last"], row["suggested"]), ([self.other.pk], [self.other.pk], "I"))
        self.post("enroll", numbers="002 003")
        for _ in range(4):
            self.post("distribute")
            self.assertEqual(self.course.enrollments.get(student=self.students[2]).group_id, self.a.pk)

    def test_admin_change_preserves_concurrent_revision(self):
        from django.contrib.admin import site
        from .admin import CourseAdmin
        stale = Course.objects.get(pk=self.course.pk)
        self.post("enroll", numbers="000")
        stale.coordinator = self.other
        CourseAdmin(Course, site).save_model(None, stale, None, True)
        self.course.refresh_from_db()
        self.assertEqual(self.course.revision, 1)
        self.assertEqual(self.course.coordinator, self.other)

    def test_drafts_listed_before_published_courses(self):
        from django.utils import timezone
        self.course.published_at = timezone.now()
        self.course.save()
        page = self.client.get(reverse("plans"))
        self.assertEqual([c.pk for c in page.context["courses"]], [self.second.pk, self.course.pk])

    def test_closed_and_invalid_input(self):
        self.post("enroll", 422, numbers="000 999")
        self.assertFalse(Enrollment.objects.exists())
        self.post("group", 422, code="C", capacity=0)
        self.course.closed = True
        self.course.save()
        self.post("enroll", 422, numbers="000")


class ConcurrentPlanning(Fixtures, TransactionTestCase):
    def race(self, second, number):
        barrier = Barrier(2)

        def save(pk, student):
            try:
                barrier.wait(timeout=5)
                apply_change(pk, self.planner, {"action": "enroll", "revision": "0", "numbers": student})
                return "ok"
            except Conflict:
                return "conflict"
            except ValueError:
                return "invalid"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(save, self.course.pk, "000")
            other = pool.submit(save, second.pk, number)
        return [first.result(), other.result()]

    def test_same_studio(self):
        self.assertCountEqual(self.race(self.course, "001"), ["ok", "conflict"])
        self.assertEqual(Enrollment.objects.count(), 1)

    def test_distinct_studios(self):
        self.assertEqual(self.race(self.second, "001"), ["ok", "ok"])
        self.assertEqual(Enrollment.objects.count(), 2)

    def test_same_student_across_studios(self):
        self.assertCountEqual(self.race(self.second, "000"), ["ok", "invalid"])
        self.assertEqual(Enrollment.objects.count(), 1)
