import tempfile
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TransactionTestCase
from django.utils import timezone

from .models import Course, Enrollment, Student, StudioGroup, Deadline


class DeliveryTests(TransactionTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(self.settings(MEDIA_ROOT=folder.name))
        users = get_user_model().objects
        self.teacher = users.create_user("teacher")
        self.coord = users.create_user("coord")
        self.course = Course.objects.create(studio="I", term="2026 Güz", coordinator=self.coord,
                                            published_at=timezone.now())
        self.entries = []
        for code in ("Ada", "Ece"):
            group = StudioGroup.objects.create(course=self.course, code=code)
            student = Student.objects.create(name=code, number=code, user=users.create_user(code), must_change=False)
            self.entries.append(Enrollment.objects.create(student=student, course=self.course, group=group))
        self.entry, self.other = self.entries
        self.entry.group.teachers.add(self.teacher)
        self.url = f"/teslim/{self.entry.pk}/final/"
        self.staff = f"/studyo/{self.course.pk}/teslim/final/"
        self.slot = Deadline.objects.create(course=self.course, kind="final", due=timezone.now()+timedelta(days=1))
        self.client.force_login(self.entry.student.user)

    def upload(self, version=0, data=b"%PDF-1.4\nbody\n%%EOF"):
        return self.client.post(self.url, {"version": version, "pdf": SimpleUploadedFile("work.pdf", data)})

    def test_upload_replace_and_scope(self):
        self.assertContains(self.client.get(self.url), "PDF yükle")
        self.assertEqual(self.upload(data=b"invalid").status_code, 422)
        self.assertEqual(self.upload().status_code, 302)
        self.assertEqual(self.upload().status_code, 409)
        new = b"%PDF-1.7\nnew\n%%EOF"
        xhr = {"version": 1, "pdf": SimpleUploadedFile("work.pdf", b"bad")}
        self.assertEqual(self.client.post(self.url, xhr, headers={"X-Requested-With": "fetch"}).json()["ok"], False)
        xhr["pdf"] = SimpleUploadedFile("work.pdf", new)
        self.assertEqual(self.client.post(self.url, xhr, headers={"X-Requested-With": "fetch"}).json(),
                         {"ok": True, "msg": "Teslim kaydedildi."})
        download = self.url+"indir/"
        self.assertEqual(b"".join(self.client.get(download).streaming_content), new)
        self.client.force_login(self.other.student.user)
        self.assertEqual(self.client.get(download).status_code, 404)
        self.assertEqual(self.upload().status_code, 404)
        self.client.force_login(self.teacher)
        response = self.client.get(download)
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(self.client.get(self.staff), "Ece")
        self.assertNotContains(self.client.get(self.staff+"?eksik=1"), "Ada")
        self.client.force_login(self.coord)
        self.assertContains(self.client.get(self.staff+"?eksik=1"), "Ece")

    def test_time_and_extension(self):
        self.slot.due = timezone.now()-timedelta(days=1)
        self.slot.save()
        self.assertEqual(self.upload().status_code, 422)
        self.client.force_login(self.teacher)
        due = timezone.localtime()+timedelta(days=2)
        data = {"due": due.strftime("%Y-%m-%dT%H:%M"), "action":"schedule"}
        self.assertEqual(self.client.post(self.staff, data).status_code, 403)
        data.update(action="extend", entry=self.entry.pk, reason="Sağlık")
        self.assertEqual(self.client.post(self.staff, data).status_code, 302)
        self.client.force_login(self.entry.student.user)
        self.assertEqual(self.upload().status_code, 302)
        self.course.closed = True
        self.course.save()
        self.assertEqual(self.upload(1).status_code, 404)

    def test_parallel_uploads(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import connections

        start = Barrier(3, timeout=10)

        def submit(entry):
            try:
                client = Client()
                client.force_login(entry.student.user)
                start.wait()
                response = client.post(f"/teslim/{entry.pk}/final/", {
                    "version": "0", "pdf": SimpleUploadedFile("work.pdf", b"%PDF-1.4\nbody\n%%EOF"),
                })
                return response.status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(3) as pool:
            codes = list(pool.map(submit, [self.entry, self.entry, self.other]))
        self.assertEqual(sorted(codes[:2]), [302, 409])
        self.assertEqual(codes[2], 302)

    def test_schedule_and_scope(self):
        self.client.force_login(self.teacher)
        data = {"action": "extend", "entry": self.other.pk, "reason": "Sağlık", "due": "2035-12-01T10:00"}
        self.assertEqual(self.client.post(self.staff, data).status_code, 404)
        self.client.force_login(self.coord)
        future = timezone.localtime() + timedelta(days=5)
        data = {"action": "schedule", "opens": future.strftime("%Y-%m-%dT%H:%M"),
                "due": (future + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")}
        self.assertEqual(self.client.post(self.staff, data).status_code, 302)
        self.client.force_login(self.entry.student.user)
        self.assertContains(self.client.get(self.url), "Henüz açılmadı")
        self.assertEqual(self.upload().status_code, 422)
