"""Yalnız yerel deneme için geçici PostgreSQL ve örnek MODULUS hesapları."""
import argparse
import os
import secrets
import tempfile

import django
from django.core.management import call_command
from pgserver import get_server


def seed():
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission
    from django.utils import timezone
    from studios.models import Course, Student, StudioChoice, StudioGroup, Enrollment, Deadline

    users = get_user_model().objects
    password = secrets.token_urlsafe(12)
    users.create_superuser("admin", password=password)
    coordinator = users.create_user("koordinator", password=password, first_name="Derya", last_name="Örnek")
    teacher = users.create_user("yurutucu", password=password, first_name="Deniz", last_name="Örnek")
    planner = users.create_user("karne", password=password, first_name="Ekin", last_name="Örnek")
    planner.user_permissions.add(Permission.objects.get(codename="manage_karne"))
    reviewer = users.create_user("miak", password=password, first_name="Umut", last_name="Örnek")
    reviewer.user_permissions.add(Permission.objects.get(codename="manage_miak"))
    second = users.create_user("ikinci", password=password, first_name="Seda", last_name="Örnek")
    Course.objects.create(studio="I", term="2026 Bahar", closed=True, coordinator=coordinator)
    for studio in ("I", "III", "IV"):
        course = Course.objects.create(studio=studio, term="2026 Güz", coordinator=coordinator, published_at=timezone.now())
        from datetime import timedelta
        Deadline.objects.create(course=course, kind="final", due=timezone.now() + timedelta(days=3))
        for code in ("A", "B"):
            group = StudioGroup.objects.create(course=course, code=code)
            group.teachers.add(teacher if code == "A" else second)
            for i in range(1, 5):
                number = f"26-{studio}-{code}{i:02}"
                student = Student.objects.create(number=number, name=f"Örnek Öğrenci {studio}-{code}{i}")
                Enrollment.objects.create(student=student, course=course, group=group)
    draft = Course.objects.create(studio="II", term="2027 Bahar", coordinator=coordinator)
    for code, staff in (("A", teacher), ("B", second)):
        StudioGroup.objects.create(course=draft, code=code, capacity=6).teachers.add(staff)
    for student in Student.objects.filter(number__startswith="26-I-"):
        Enrollment.objects.create(student=student, course=draft)
        StudioChoice.objects.create(student=student, period=draft.enrollments.get(student=student).period, studio="II")
    student = Student.objects.get(number="26-I-A01")
    student.user = users.create_user(student.number, password=password)
    student.must_change = False  # Deneme hesabı ilk giriş ekranına düşmesin.
    student.save(update_fields=["user", "must_change"])
    from studios.jury import distribute, ensure_panels
    *pool, referee = [users.create_user(name, password=password) for name in ("juri1", "juri2", "hakem")]
    for course in Course.objects.filter(published_at__isnull=False):
        ensure_panels(course)
        course.external_raters.add(*pool)
        course.moderators.add(referee)
        distribute(course)
    print("Deneme hesapları: admin, karne, miak, koordinator, yurutucu, ikinci, 26-I-A01, juri1, juri2, hakem")
    print("Bu çalıştırmaya özel ortak parola:", password, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", help="Geçici PostgreSQL üzerinde testleri çalıştır.")
    parser.add_argument("--port", type=int, default=8072)
    args = parser.parse_args()
    server = get_server(tempfile.mkdtemp(prefix="modulus_pg_"), cleanup_mode="delete")
    info = server.get_postmaster_info()
    os.environ.update(
        DJANGO_SETTINGS_MODULE="config.settings", DJANGO_SECRET_KEY=secrets.token_urlsafe(48),
        DJANGO_DEBUG="1", PGHOST=str(info.socket_dir or info.hostname), PGPORT=str(info.port),
        PGDATABASE="postgres", PGUSER="postgres", PGPASSWORD="",
    )
    from django.conf import settings
    folder = tempfile.TemporaryDirectory(prefix="modulus_files_")
    settings.MEDIA_ROOT = folder.name
    django.setup()
    if args.test:
        call_command("test", "studios", interactive=False)
        return
    call_command("migrate", interactive=False, verbosity=0)
    seed()
    call_command("runserver", f"127.0.0.1:{args.port}", use_reloader=False)


if __name__ == "__main__":
    main()
