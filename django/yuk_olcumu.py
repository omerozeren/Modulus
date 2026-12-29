"""MODULUS Django yük ölçümü: geçici PostgreSQL + gunicorn üzerinde eşzamanlı kullanıcılarla istek süreleri.

Kullanım:  .venv/bin/python yuk_olcumu.py [--users 50 100 250] [--workers 4] [--rounds 4]
8 stüdyo × 4 grup × 30 öğrenci (960 kayıt, 2880 görüş, yarısı kilitli) kurar. Gerçek verilere dokunmaz.
Kullanıcı karışımı: %80 öğrenci, %16 yürütücü (taslak kaydı dahil), %4 koordinatör/yönetici raporları.
"""
import argparse
import http.client
import os
import random
import secrets
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict

import django
from pgserver import get_server

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--users", type=int, nargs="+", default=[50, 100, 250])
parser.add_argument("--workers", type=int, default=4)
parser.add_argument("--rounds", type=int, default=4, help="Her kullanıcının ekran turu sayısı.")
parser.add_argument("--port", type=int, default=8090)
args = parser.parse_args()

server = get_server(tempfile.mkdtemp(prefix="modulus_yuk_pg_"), cleanup_mode="delete")
info = server.get_postmaster_info()
media = tempfile.TemporaryDirectory(prefix="modulus_yuk_files_")
os.environ.update(DJANGO_SETTINGS_MODULE="config.settings", DJANGO_SECRET_KEY=secrets.token_urlsafe(48),
                  DJANGO_DEBUG="0", PGHOST=str(info.socket_dir or info.hostname), PGPORT=str(info.port),
                  PGDATABASE="postgres", PGUSER="postgres", PGPASSWORD="", DJANGO_MEDIA_ROOT=media.name)
django.setup()

from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY, get_user_model  # noqa: E402
from django.contrib.sessions.backends.db import SessionStore  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.utils import timezone  # noqa: E402

from modulus import rules  # noqa: E402
from studios.jury import distribute, ensure_panels  # noqa: E402
from studios.models import Course, Enrollment, PrivacyNotice, Review, Student, StudioGroup  # noqa: E402

STUDIOS = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII")


def seed():
    users = get_user_model().objects
    rng = random.Random(1)
    admin = users.create_superuser("admin")
    coords, teachers, students = [], [], []
    raters = [users.create_user(f"juri{i}") for i in range(12)]
    for s in STUDIOS:
        coord = users.create_user(f"koord{s}")
        coords.append(coord)
        course = Course.objects.create(term="2026 Güz", studio=s, coordinator=coord, published_at=timezone.now())
        for code in "ABCD":
            t = users.create_user(f"hoca{s}{code}")
            teachers.append(t)
            group = StudioGroup.objects.create(course=course, code=code, capacity=30)
            group.teachers.add(t)
            for i in range(30):
                u = users.create_user(f"{s}{code}{i:02}")
                st = Student.objects.create(number=f"26{s}{code}{i:02}", name=f"Öğrenci {s}{code}{i}", user=u,
                                            must_change=False)
                Enrollment.objects.create(student=st, course=course, group=group)
                students.append(u)
        ensure_panels(course)
        course.external_raters.add(*raters)
        distribute(course)
    for r in Review.objects.exclude(role="team").select_related("jury"):
        if rng.random() < 0.5:
            lv = [rng.randint(1, 4) for _ in r.jury.criteria["labels"]]
            r.levels, r.score, r.locked = lv, rules.score(lv, r.jury.criteria["weights"]), timezone.now()
            r.save()
    from studios.privacy import version  # aydınlatma metni okunmuş sayılır; ölçüm asıl ekranları yoklar
    PrivacyNotice.objects.bulk_create([PrivacyNotice(user=u, version=version()) for u in users.all()])
    return admin, coords, teachers, students


def session_for(user):
    s = SessionStore()
    s[SESSION_KEY], s[BACKEND_SESSION_KEY] = str(user.pk), "django.contrib.auth.backends.ModelBackend"
    s[HASH_SESSION_KEY] = user.get_session_auth_hash()
    s.create()
    return s.session_key


def plans(admin, coords, teachers, students, n):
    """Her sanal kullanıcı için (çerez, [(yöntem, yol, gövde, etiket)])."""
    rng = random.Random(n)
    team = {}
    for r in Review.objects.filter(role="team").select_related("jury__entry__group").prefetch_related(
            "jury__entry__group__teachers"):
        for t in r.jury.entry.group.teachers.all():
            team.setdefault(t.pk, []).append(r.jury.entry_id)
    courses = list(Course.objects.values_list("pk", flat=True))
    entries = {e.student.user_id: e.pk for e in Enrollment.objects.select_related("student")}
    out = []
    for i in range(n):
        kind = "student" if i % 25 < 20 else "teacher" if i % 25 < 24 else "manager"
        if kind == "student":
            u = rng.choice(students)
            eid = entries[u.pk]
            steps = [("GET", "/", None, "öğrenci paneli"), ("GET", f"/teslim/{eid}/final/", None, "teslim ekranı"),
                     ("GET", "/teslimlerim/gecmis/", None, "geçmiş stüdyolar")]
        elif kind == "teacher":
            u = rng.choice(teachers)
            eid = rng.choice(team[u.pk])
            cid = Enrollment.objects.get(pk=eid).course_id
            steps = [("GET", "/", None, "stüdyolar"), ("GET", "/juri/", None, "görevlerim"),
                     ("GET", f"/juri/{eid}/", None, "puanlama"),
                     ("POST", f"/juri/{eid}/taslak/", "data=%7B%22k%22%3A%7B%220%22%3A3%7D%2C%22note%22%3A%22x%22%7D",
                      "taslak kaydı"),
                     ("GET", f"/studyo/{cid}/sonuclar/", None, "sonuçlar")]
        else:
            u = admin if i % 50 == 24 else rng.choice(coords)
            cid = rng.choice(courses) if u == admin else Course.objects.get(coordinator=u).pk
            steps = [("GET", f"/studyo/{cid}/sonuclar/", None, "sonuçlar"), ("GET", f"/studyo/{cid}/miak/", None, "MİAK"),
                     ("GET", f"/studyo/{cid}/dosyalar/", None, "dosyalar"), ("GET", "/analiz/", None, "analiz")]
        out.append((session_for(u), steps))
    return out


def run(level, plan):
    times, errors, lock = defaultdict(list), defaultdict(int), threading.Lock()
    start = threading.Barrier(len(plan) + 1)
    csrf = secrets.token_hex(16)

    def worker(cookie, steps):
        conn = http.client.HTTPConnection("127.0.0.1", args.port, timeout=120)
        headers = {"Cookie": f"sessionid={cookie}; csrftoken={csrf}", "X-CSRFToken": csrf}
        start.wait()
        for _ in range(args.rounds):
            for method, path, body, label in steps:
                h = dict(headers, **({"Content-Type": "application/x-www-form-urlencoded"} if body else {}))
                t0 = time.perf_counter()
                try:
                    conn.request(method, path, body=body, headers=h)
                    resp = conn.getresponse()
                    resp.read()
                    # Bekleyen bağımsız görevi olan yürütücüye sonuçlar kör kural gereği 403 döner (beklenen).
                    ok = resp.status == 200 or (resp.status == 403 and label == "sonuçlar")
                except (OSError, http.client.HTTPException):
                    conn.close()
                    conn = http.client.HTTPConnection("127.0.0.1", args.port, timeout=120)
                    ok = False
                dt = time.perf_counter() - t0
                with lock:
                    times[label].append(dt)
                    if not ok:
                        errors[label] += 1
        conn.close()

    threads = [threading.Thread(target=worker, args=p) for p in plan]
    for t in threads:
        t.start()
    t0 = time.perf_counter()
    start.wait()
    for t in threads:
        t.join()
    wall = time.perf_counter() - t0
    total = sum(len(v) for v in times.values())
    print(f"\n{level} eşzamanlı kullanıcı · {total} istek · {wall:.1f} sn · {total / wall:.0f} istek/sn · "
          f"hata {sum(errors.values())}")
    print(f"  {'ekran':<18}{'istek':>7}{'p50 ms':>9}{'p95 ms':>9}{'en çok ms':>11}{'hata':>6}")
    for label, v in sorted(times.items()):
        v = sorted(v)
        p95 = v[min(len(v) - 1, int(len(v) * 0.95))]
        print(f"  {label:<18}{len(v):>7}{statistics.median(v) * 1000:>9.0f}{p95 * 1000:>9.0f}{v[-1] * 1000:>11.0f}"
              f"{errors[label]:>6}")


def main():
    call_command("migrate", interactive=False, verbosity=0)
    t0 = time.perf_counter()
    people = seed()
    print(f"Veri: {Course.objects.count()} stüdyo, {Enrollment.objects.count()} kayıt, {Review.objects.count()} görüş "
          f"(kurulum {time.perf_counter() - t0:.0f} sn) · gunicorn {args.workers} işçi")
    gun = subprocess.Popen([sys.executable, "-m", "gunicorn", "config.wsgi", "--bind", f"127.0.0.1:{args.port}",
                            "--workers", str(args.workers), "--timeout", "120", "--log-level", "warning"],
                           env=os.environ.copy())
    try:
        for _ in range(100):
            try:
                c = http.client.HTTPConnection("127.0.0.1", args.port, timeout=2)
                c.request("GET", "/saglik")
                if c.getresponse().status == 200:
                    break
            except OSError:
                time.sleep(0.2)
        for level in args.users:
            run(level, plans(*people, level))
    finally:
        gun.terminate()
        gun.wait()


if __name__ == "__main__":
    main()
