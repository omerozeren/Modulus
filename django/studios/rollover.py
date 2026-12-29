"""Yeni dönemi tek işlemde açma: stüdyolar, gruplar ve dersler hocalarıyla önceki dönemden gelir.

Öğrenci, not, teslim ve dosya gelmez. Hesaplar, koordinatörlükler ve yetkiler zaten döneme bağlı değildir.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import urlencode
from django.views.decorators.http import require_http_methods

from modulus.db import academic_key, term_parts
from . import lessons
from .models import Course, Department, StudioGroup, log
from .pool import label
from .suggest import following_term

RULES = ("pass_mark", "diff_threshold", "vize_weight", "final_min")


def copy_groups(source, course):
    for group in source.groups.prefetch_related("teachers"):
        new = StudioGroup.objects.create(
            course=course, code=group.code, capacity=group.capacity, topic=group.topic, unit=group.unit,
            vize1_weight=group.vize1_weight, vize2_weight=group.vize2_weight, final_weight=group.final_weight)
        new.teachers.set([t for t in group.teachers.all() if t.is_active])


def copy_settings(source, course):
    """Kurallar; aynı stüdyoysa ölçütler (MİAK eşlemesiyle), bağımsız jüri havuzu ve hakemler. Kaydı çağıran yapar."""
    for name in RULES:
        setattr(course, name, getattr(source, name))
    if source.studio == course.studio:  # başka stüdyonun ölçütleri bu stüdyonun şablonuna uymaz
        course.criteria, course.vize_criteria = source.criteria, source.vize_criteria


def copy_people(source, course):
    if source.studio == course.studio:
        course.external_raters.set(source.external_raters.filter(is_active=True))
        course.moderators.set(source.moderators.filter(is_active=True))


def terms():
    found = set(Course.objects.values_list("term", flat=True)) | set(lessons.Lesson.objects.values_list("term", flat=True))
    return sorted(found, key=lambda t: term_parts(t)["sort"], reverse=True)


def proposal():
    """(kaynak dönemler, önerilen kaynak, önerilen yeni dönem). Güz için son güz, bahar için son bahar önerilir."""
    every = terms()
    term = next(filter(None, map(following_term, every)), "")
    season = term_parts(term)["season"]
    return every, next((t for t in every if term_parts(t)["season"] == season), every[0] if every else ""), term


def open_term(source, term):
    """Var olan ve grupları kurulmuş stüdyoya, var olan derse dokunmaz; ikinci kez basmak bir şeyi çoğaltmaz."""
    if source not in terms():
        raise ValueError("Kaynak dönemi seçin.")
    term = lessons.clean_term(term)
    if term_parts(term)["sort"][:2] <= term_parts(source)["sort"][:2]:
        raise ValueError("Yeni dönem kaynak dönemden sonra olmalı.")
    key, old_key = academic_key(term), academic_key(source)
    everything = list(Course.objects.select_for_update().select_related(None).order_by("pk"))
    have = {c.studio: c for c in everything if academic_key(c.term) == key}
    opened, missing = [], []
    for old in (c for c in everything if academic_key(c.term) == old_key):
        course = have.get(old.studio)
        if course and (course.published_at or course.closed or course.criteria or course.groups.exists() or not old.groups.exists()):
            continue
        # Dönem önerisi öğrencileri gruplanmamış taslağa yazmış olabilir: o taslak tamamlanır.
        course = course or Course(term=term, studio=old.studio)
        copy_settings(old, course)
        if not course.coordinator_id and old.coordinator and old.coordinator.is_active:
            course.coordinator = old.coordinator
        course.revision += 1
        course.save()
        copy_people(old, course)
        copy_groups(old, course)
        opened.append(course)
        if not course.coordinator_id:
            missing.append(f"{course.title} koordinatörü")
        missing += [f"{course.title} {g.code} grubu yürütücüsü" for g in course.groups.filter(teachers=None)]
    n = 0
    if not lessons.is_closed(term):
        for spelling in {t for t in terms() if academic_key(t) == old_key}:
            n += sum(lessons.copy_term(d, spelling, term) for d in Department.objects.all())
    return term, opened, n, missing


# ------------------------------------------------------------------ dönemin hocaları
def staff_url(term):
    return reverse("term_staff") + "?" + urlencode({"donem": term})


def drafts(term):
    return Course.objects.filter(term=term, published_at__isnull=True, closed=False)


def save_staff(user, term, data):
    """Taslak stüdyoların koordinatör, yürütücü ve konularını birlikte kaydeder. Tek hata varsa hiçbiri yazılmaz."""
    valid, changed = {u.pk for u in lessons.active_teachers()}, []
    for course in drafts(term).select_for_update().order_by("pk"):
        if data.get(f"r{course.pk}") is None:
            continue
        if data[f"r{course.pk}"] != str(course.revision):
            raise ValueError(f"{course} siz düzenlerken değişti. Güncel listeyi kontrol edip yeniden deneyin.")
        seen, touched = set(), False
        for group in course.groups.prefetch_related("teachers"):
            ids = {int(x) for x in data.getlist(f"g{group.pk}") if x.isdecimal()}
            if not ids <= valid:
                raise ValueError(f"{course.title} {group.code} grubu için etkin bir hesap seçin.")
            if ids & seen:
                name = next(label(u) for u in lessons.active_teachers() if u.pk in ids & seen)
                raise ValueError(f"{course.title}: {name} iki ayrı grupta seçildi.")
            seen |= ids
            topic = " ".join(data.get(f"t{group.pk}", "").split())[:120]
            if topic != group.topic:
                group.topic, touched = topic, True
                group.save(update_fields=["topic"])
            if ids != {t.pk for t in group.teachers.all()}:
                group.teachers.set(ids)
                touched = True
        if user.is_superuser:
            head = data.get(f"c{course.pk}", "")
            head = int(head) if head.isdecimal() else None
            if head and head not in valid:
                raise ValueError(f"{course.title} koordinatörü için etkin bir hesap seçin.")
            if head != course.coordinator_id:
                course.coordinator_id, touched = head, True
        if touched:
            course.revision += 1
            course.save(update_fields=["coordinator", "revision"])
            changed.append(course)
    return changed


@login_required
@require_http_methods(["GET", "POST"])
def staff_page(request):
    """Dönemin bütün stüdyo hocaları tek listede: her dönem yalnızca değişenler düzeltilir."""
    user = request.user
    if not (user.has_perm("studios.manage_karne")):
        raise PermissionDenied
    every = [t for t in terms() if drafts(t).exists()]
    term = request.GET.get("donem") or (every[0] if every else "")
    if term and not Course.objects.filter(term=term).exists():
        raise Http404
    error = ""
    if request.method == "POST":
        try:
            with transaction.atomic():
                changed = save_staff(user, term, request.POST)
                if changed:
                    log(user, "Dönem hocaları", f"{term} · {', '.join(c.title for c in changed)}")
            messages.success(request, f"{len(changed)} stüdyo güncellendi." if changed else "Değişiklik yok.")
            return redirect(staff_url(term))
        except ValueError as exc:
            error = str(exc)
    rows = []
    for course in drafts(term).select_related("coordinator").order_by("studio").prefetch_related("groups__teachers"):
        groups = []
        for g in course.groups.all():
            ids = ([int(x) for x in request.POST.getlist(f"g{g.pk}") if x.isdecimal()] if error
                   else [t.pk for t in g.teachers.all() if t.is_active])
            groups.append(dict(g=g, slots=(ids + [0, 0])[:max(2, len(ids) + 1)],
                               topic=request.POST.get(f"t{g.pk}", "") if error else g.topic))
        head = request.POST.get(f"c{course.pk}", "") if error else str(course.coordinator_id or "")
        rows.append(dict(c=course, groups=groups, head=int(head) if head.isdecimal() else 0,
                         revision=request.POST.get(f"r{course.pk}", course.revision) if error and "değişti" not in error else course.revision))
    return render(request, "studios/term_staff.html", {
        "term": term, "terms": every, "rows": rows, "error": error, "people": [(u.pk, label(u)) for u in lessons.active_teachers()],
        "fixed": Course.objects.filter(term=term, published_at__isnull=False, closed=False).order_by("studio")},
        status=422 if error else 200)
