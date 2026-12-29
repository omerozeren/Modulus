from collections import Counter

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import Count, F
from django.views.decorators.http import require_http_methods
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from .planning import ACTIVE_SIZE, apply_change, balance_view, Conflict, enrollment_rows, enrollment_students, group_suggestion

from .models import Course


@login_required
def home(request):
    student = getattr(request.user, "student", None)
    if student is not None:
        from .lessons import student_lessons
        from .surveys import open_for
        entries = student.enrollment_set.filter(
            course__published_at__isnull=False, course__closed=False, group__course_id=F("course_id"),
        ).select_related("course", "group").prefetch_related("group__teachers")
        return render(request, "studios/student.html", {"student": student, "entries": entries,
                                                               "lessons": student_lessons(student), "surveys": open_for(student)})
    archive = request.GET.get("arsiv") == "1"
    visible = Course.objects.visible_to(request.user)
    if not request.user.is_superuser and not visible.exists():
        for perm, page in (("studios.manage_karne", "plans"), ("studios.manage_miak", "miak_queue"),
                           ("studios.manage_events", "activities"), ("studios.manage_showcase", "showcase_admin"),
                           ("studios.manage_surveys", "surveys")):
            if request.user.has_perm(perm):
                return redirect(page)
        if request.user.departments.exists() or request.user.lessons.exists():
            return redirect("lessons")
    courses = list(visible.filter(closed=archive).select_related("coordinator"))
    if not archive:
        for c in courses:
            c.card = card(c, request.user)
    setup = request.user.is_superuser and not courses and not Course.objects.exists()
    return render(request, "studios/home.html", {"courses": courses, "archive": archive, "setup": setup})


def next_step(course, entries, groups, pending, staffed):
    """Flask karne_web.progress: stüdyonun sıradaki tek işi (başlık, açıklama, bölüm, düğme, tamam mı)."""
    if course.published_at:
        return ("Stüdyo kesinleşti", "Sonradan gelen öğrenciyi veya grup değişikliğini bu ekrandan yapabilirsiniz.",
                "", "", True)
    if not entries:
        return ("Bu stüdyoda öğrenci yok", "Havuzdan öğrenci ekleyin ya da dönem önerisini uygulayın.",
                "ogrenciler", "Öğrencilere git", False)
    if not groups:
        return ("Grupları planlayın", "Önerilen grupları ekleyip yürütücüleri belirleyin.", "gruplar",
                "Gruplara git", False)
    if sum(g.capacity for g in groups) < len(entries):
        return ("Grup kapasitesi yetersiz", "Önerilen dağılımı inceleyip grup veya kontenjan ekleyin.",
                "gruplar", "Grup önerisini gör", False)
    if pending:
        return (f"{pending} öğrenci gruba yerleşmedi", "Yürütücüler henüz belli değilse grupları boş bırakıp "
                "şimdi dağıtabilir, yürütücüleri sonra seçebilirsiniz. Sığmıyorsa kapasiteyi artırın.",
                "dagitim", "Dağıtıma geç", False)
    if not staffed:
        return ("Yürütücüsüz grup var", "Kesinleştirmeden önce her gruba en az bir yürütücü seçin.", "gruplar",
                "Yürütücüleri seç", False)
    return ("Dağılım hazır", "Gruplardaki dengeyi kontrol edin, sonra stüdyoyu kesinleştirin.", "kesin",
            "Kesinleştirmeye geç", False)


def card(course, user):
    """Flask ana sayfa kartları: koordinatöre durum sayıları, yürütücüye kendi grubu ve bağımsız görevleri."""
    from .jury import INDEPENDENT, blind_pending, result
    from .models import Jury, Review
    out = {"manage": user.is_superuser or course.coordinator_id == user.pk}
    if not course.published_at:
        return out
    panels = (Jury.objects.filter(entry__course=course, entry__inactive=False)
              .select_related("entry__course").prefetch_related("reviews", "guest_entries__guest", "entry__group__guests"))
    if out["manage"] and not blind_pending(course, user):
        counts = Counter(result(p)["status"] for p in panels)
        out["counts"] = dict(done=counts["Tamam"] + counts["Hakem kararı"], referee=counts["Hakemde"],
                             missing=counts["Eksik"], n=sum(counts.values()))
    team = Review.objects.filter(role="team", jury__entry__course=course, jury__entry__inactive=False,
                                 jury__entry__absent=False, jury__entry__group__teachers=user)
    if team.exists():
        out["team"] = (team.filter(locked__isnull=False).count(), team.count())
    ext = Review.objects.filter(role__in=INDEPENDENT, reviewer=user, jury__entry__course=course,
                                jury__entry__inactive=False, jury__entry__absent=False)
    if ext.exists():
        out["ext"] = (ext.filter(locked__isnull=False).count(), ext.count())
    return out


@login_required
def course(request, pk):
    selected = get_object_or_404(Course.objects.visible_to(request.user), pk=pk)
    groups = selected.groups.all() if selected.published_at else selected.groups.none()
    from .miak_views import can_review
    if not request.user.is_superuser and selected.coordinator_id != request.user.pk and not can_review(request.user):
        groups = groups.filter(teachers=request.user)
    return render(request, "studios/course.html", {
        "course": selected, "groups": groups.prefetch_related("teachers", "enrollments__student"),
        "teaches": bool(selected.published_at) and selected.groups.filter(teachers=request.user).exists(),
    })


@login_required
@permission_required("studios.manage_karne", raise_exception=True)
def plans(request):
    courses = Course.objects.filter(closed=False).annotate(total=Count("enrollments")).order_by(
        F("published_at").desc(nulls_first=True), "-term", "id")
    terms = list(dict.fromkeys(c.term for c in courses))
    for c in courses:
        groups = list(c.groups.prefetch_related("teachers"))
        entries = list(c.enrollments.only("group_id"))
        c.suggestion = group_suggestion(len(entries), groups)
        c.next = next_step(c, entries, groups, sum(not e.group_id for e in entries),
                           bool(groups) and all(g.teachers.all() for g in groups))
    from .suggest import upcoming
    return render(request, "studios/plans.html", {"courses": courses, "terms": terms, "drafting": any(not c.published_at for c in courses), "upcoming": upcoming()})


@login_required
@permission_required("studios.manage_karne", raise_exception=True)
@require_http_methods(["GET", "POST"])
def plan(request, pk):
    error, status = "", 200
    previewing = request.POST.get("action") == "preview_enroll"
    if request.method == "POST" and not previewing:
        try:
            creds = apply_change(pk, request.user, request.POST, upload=request.FILES.get("file"))
        except ValueError as exc:
            error = str(exc)
            status = 409 if isinstance(exc, Conflict) else 422
        else:
            if creds:
                from .accounts import credentials
                return credentials(request, creds, reverse("plan", args=[pk]))
            messages.success(request, "Değişiklikler kaydedildi.")
            return redirect("plan", pk=pk)
    selected = get_object_or_404(Course, pk=pk)
    groups = list(selected.groups.annotate(size=ACTIVE_SIZE).prefetch_related("teachers"))
    entries = list(selected.enrollments.select_related("student", "group"))
    pending = sum(not e.group_id for e in entries)
    locked = bool(selected.published_at or selected.closed)
    preview = []
    if previewing and not locked:
        try:
            rows = enrollment_rows(request.POST.get("numbers", ""), request.FILES.get("file"))
            preview = enrollment_students(rows)
        except ValueError as exc:
            error, status = str(exc), 422
    total = len({e.student_id for e in entries} | {s.pk for s in preview})
    correcting = bool(selected.published_at and not selected.closed)
    if correcting:
        assigned = set(selected.enrollments.filter(jury__reviews__role__in=("first", "second"),
                                                   jury__reviews__reviewer__isnull=False).values_list("pk", flat=True))
        for entry in entries:
            entry.has_assignment = entry.pk in assigned
    staffed = bool(groups) and all(g.teachers.all() for g in groups)
    steps = [("ogrenciler", "Öğrenciler", bool(entries)), ("gruplar", "Yürütücüler", staffed),
             ("dagitim", "Dağıtım", bool(entries) and not pending), ("kesin", "Kesinleştirme", bool(selected.published_at))]
    summary = balance_view(selected, entries, groups) if entries and groups and not selected.closed else None
    return render(request, "studios/plan.html", {"balance": summary, "steps": steps, "next": next_step(selected, entries, groups, pending, staffed),
        "course": selected, "groups": groups, "entries": entries, "pending": pending,
        "capacity": sum(g.capacity for g in groups), "locked": locked, "error": error, "correcting": correcting,
        "suggestion": group_suggestion(len(entries), groups),
        "preview": preview, "previewing": previewing,
        "proposed": group_suggestion(total, groups) if preview else None,
        "inactive": selected.enrollments(manager="everything").filter(inactive=True).select_related("student", "group"),
        "staff": get_user_model().objects.filter(is_active=True, student__isnull=True).order_by("first_name", "username"),
        "ready": entries and not pending and all(g.teachers.all() for g in groups),
    }, status=status)
