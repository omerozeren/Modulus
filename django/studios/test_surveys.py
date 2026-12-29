from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.utils import timezone

from .jury import TEMPLATES
from .models import AuditLog, Course, Enrollment, MiakHistory, Setting, Student, StudioGroup, Survey, SurveyAnswer, SurveyDone


class Base(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_superuser("yonetici", password="x")
        self.officer, self.coord, self.genel = (users.create_user(n) for n in ("anketci", "koord", "genel"))
        self.officer.user_permissions.add(Permission.objects.get(codename="manage_surveys"))
        Setting.objects.create(key="genel_koordinator", value=str(self.genel.pk))

    def course(self, studio, n, term="2026 Güz"):
        course = Course.objects.create(term=term, studio=studio, coordinator=self.coord, published_at=timezone.now())
        group = StudioGroup.objects.create(course=course, code="A", capacity=20)
        students = []
        for i in range(n):
            number = f"{studio}{term[:4]}{i}"
            user = get_user_model().objects.create_user(number)
            student = Student.objects.create(number=number, name=f"Öğrenci {number}", user=user, must_change=False)
            Enrollment.objects.create(student=student, course=course, group=group)
            students.append(user)
        return course, students

    def go(self, user, url, status=200, data=None):
        self.client.force_login(user)
        page = self.client.get(url) if data is None else self.client.post(url, data)
        self.assertEqual(page.status_code, status, url)
        return page


class SurveyTests(Base):
    def draft(self, **data):
        self.go(self.officer, "/anketler/", 302, {"title": "Dönem sonu", "term": "2026 Güz"})
        survey = Survey.objects.first()
        self.url = f"/anketler/{survey.pk}/"
        self.form = {"act": "open", "title": "Dönem sonu", "questions": "1. Kritikler yararlıydı.\n\n2) Süre yeterliydi.",
                     "texts": "• Neyi değiştirirdiniz?", "outcomes": "1",
                     "course": list(survey.courses.values_list("pk", flat=True)), **data}
        return survey

    def answer(self, survey, user, level="4", text="", status=302, **data):
        n = len(next(iter(survey.codes.values())))
        return self.go(user, f"/anket/{survey.pk}/", status, {
            **{f"o{i}": level for i in range(n)}, "q0": level, "q1": "0", "t0": text, **data})

    def test_whole_flow_is_anonymous(self):
        one, first = self.course("I", 6)
        two, second = self.course("II", 4)
        survey = self.draft()
        self.go(first[0], f"/anket/{survey.pk}/", 404)  # taslak görünmez
        self.go(self.officer, self.url, 302, self.form)
        survey.refresh_from_db()
        self.assertEqual(survey.questions, ["Kritikler yararlıydı.", "Süre yeterliydi."])
        self.assertEqual(survey.texts, ["Neyi değiştirirdiniz?"])
        self.assertEqual(set(survey.codes), {str(one.pk), str(two.pk)})
        self.assertTrue(survey.codes[str(one.pk)])
        self.assertContains(self.go(first[0], "/"), "Ankete katıl")
        self.go(first[0], f"/anket/{survey.pk}/")
        self.answer(survey, first[0], status=422, q0="")  # boş soru
        self.assertFalse(SurveyDone.objects.exists())
        before = AuditLog.objects.count()
        for i, u in enumerate(first):
            self.answer(survey, u, "5" if i else "1", f"yorum {i}")
        for u in second:
            self.go(u, f"/anket/{survey.pk}/", 302, {**{f"o{i}": "1" for i in range(len(survey.codes[str(two.pk)]))},
                                                     "q0": "1", "q1": "1", "t0": "gizli kalmalı"})
        self.assertEqual(AuditLog.objects.count(), before)  # cevabın saati kaydedilmez
        self.assertContains(self.go(first[0], f"/anket/{survey.pk}/"), "Bu ankete katıldınız")
        self.answer(survey, first[0], status=200)
        self.assertEqual(SurveyAnswer.objects.count(), 10)
        self.assertContains(self.go(first[0], "/"), "Katıldınız")
        # Cevap kaydında kişiye ya da saate giden alan yok.
        self.assertEqual({f.name for f in SurveyAnswer._meta.get_fields()}, {"id", "survey", "course", "data"})
        self.assertEqual({f.name for f in SurveyDone._meta.get_fields()}, {"id", "survey", "entry"})
        # Açıkken yönetici de göremez; sorumlu hiçbir zaman göremez.
        self.go(self.admin, self.url + "sonuc/", 302)
        old = set(SurveyAnswer.objects.values_list("pk", flat=True))
        self.go(self.officer, self.url, 302, {"act": "close"})
        self.assertEqual(SurveyAnswer.objects.count(), 10)
        self.assertFalse(old & set(SurveyAnswer.objects.values_list("pk", flat=True)))
        for user in (self.officer, self.coord, self.genel, first[0]):
            self.go(user, self.url + "sonuc/", 403)
        page = self.go(self.admin, self.url + "sonuc/")
        self.assertEqual([c for c, _, _ in page.context["counts"]], [one])
        self.assertEqual(page.context["hidden"], [(two, 4)])
        q0, q1 = page.context["questions"]
        self.assertEqual((q0["all"]["mean"], q0["all"]["good"], q0["all"]["n"]), (4.3, 83, 6))  # gizli stüdyo toplama girmez
        self.assertIsNone(q1["all"])
        self.assertContains(page, "yorum 3")
        self.assertNotContains(page, "gizli kalmalı")
        self.assertNotContains(page, "Öğrenci I")
        csv = self.go(self.admin, self.url + "sonuc/?csv=1").content.decode()
        self.assertIn("Kritikler yararlıydı.;4,3;83;4,3;83", csv)
        self.assertNotIn("gizli kalmalı", csv)
        self.answer(survey, second[0], status=200)
        self.assertEqual(SurveyAnswer.objects.count(), 10)

    def test_only_officers_prepare(self):
        self.course("I", 1)
        survey = self.draft()
        for user in (self.coord, self.genel, Student.objects.first().user):
            self.go(user, "/anketler/", 403)
            self.go(user, self.url, 403, self.form)
        self.assertRedirects(self.go(self.officer, "/", 302), "/anketler/")
        self.assertContains(self.go(self.officer, self.url, 422, {**self.form, "course": []}), "en az bir stüdyo", status_code=422)
        self.go(self.officer, self.url, 422, {**self.form, "questions": "x" * 301})
        self.go(self.officer, self.url, 422, {**self.form, "questions": "", "texts": "", "outcomes": ""})
        survey.refresh_from_db()
        self.assertEqual(survey.state, "draft")
        self.go(self.officer, self.url, 302, self.form)
        self.go(self.officer, self.url, 422, {**self.form, "act": "save"})  # açılan anket değişmez
        self.go(self.officer, self.url, 422, {"act": "delete"})
        self.go(self.officer, "/anketler/", 302, {"title": "Yeni", "term": "2026 Güz", "source": survey.pk})
        self.assertEqual(Survey.objects.first().questions, ["Kritikler yararlıydı.", "Süre yeterliydi."])

    def test_absent_and_other_students_are_left_out(self):
        course, users = self.course("I", 2)
        _, others = self.course("II", 1)
        Enrollment.objects.filter(student__user=users[1]).update(absent=True)
        survey = self.draft(course=[course.pk])
        self.go(self.officer, self.url, 302, self.form)
        self.go(users[0], f"/anket/{survey.pk}/")
        self.go(users[1], f"/anket/{survey.pk}/", 404)
        self.go(others[0], f"/anket/{survey.pk}/", 404)
        self.assertNotContains(self.go(others[0], "/"), "Ankete katıl")


class MappingCopyTests(Base):
    def test_coordinator_copies_old_mapping(self):
        old, _ = self.course("I", 0, "2025 Güz")
        new, _ = self.course("I", 0)
        crit = TEMPLATES["I"]
        n = len(crit["labels"])
        old.criteria = {**crit, "miak": [["IV.1"]] + [[]] * (n - 1)}
        new.criteria = {**crit, "miak": [[] for _ in range(n)]}
        old.save()
        new.save()
        url = f"/studyo/{new.pk}/miak/?bolum=esleme"
        self.assertContains(self.go(self.coord, url), "Eski dönemden kopyala")
        data = {"act": "miak_copy", "source": old.pk, "revision": 0}
        self.go(self.genel, url, 403, data)
        self.go(self.coord, url, 302, data)
        new.refresh_from_db()
        self.assertEqual(new.criteria["miak"][0], ["IV.1"])
        self.assertEqual(MiakHistory.objects.get().action, "save")
        self.go(self.coord, url, 302, data)  # eski sürümle ikinci istek yazılmaz
        self.assertEqual(MiakHistory.objects.count(), 1)
        MiakHistory.objects.create(course=new, action="submit", actor=self.coord, criteria=new.criteria)
        self.go(self.coord, url, 302, {**data, "revision": MiakHistory.objects.first().pk})
        self.assertEqual(MiakHistory.objects.count(), 2)  # onaydaki eşleme değişmez
        other, _ = self.course("II", 0, "2025 Güz")
        self.go(self.coord, url, 404, {**data, "source": other.pk})
