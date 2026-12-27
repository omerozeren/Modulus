"""Stüdyo ayarları (Flask ders sayfası 'Ayarlar' sekmesi): kurallar, ölçütler ve dönem kapanışı.

Puanlama başladıktan sonra (ilk kilitli görüş) kurallar ve ölçütler değişmez. Dönem, eksikler tamamlanınca kapanır;
yeniden açmak yalnızca yöneticidedir (Stüdyo yönetimi ekranı).
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from modulus import rules
from .jury import INDEPENDENT, blind_pending, criteria, result
from .models import Course, Jury, Review

LOCKED = "Puanlama başladığı için geçme sınırı, ağırlıklar, baraj, fark eşiği ve ölçütler değiştirilemez."


def scored(course):
    from .models import GuestEntry
    return (Review.objects.filter(jury__entry__course=course, locked__isnull=False).exists()
            or GuestEntry.objects.filter(jury__entry__course=course, status="puan").exists())


def close_issues(course):
    """Flask service.close_issues: dönemi kapatmayı engelleyen eksikler (devamsızlar hariç)."""
    out = []
    panels = (Jury.objects.filter(entry__course=course, entry__inactive=False, entry__absent=False)
              .select_related("entry__student", "entry__group", "entry__course").prefetch_related("reviews", "guest_entries__guest", "entry__group__guests")
              .order_by("entry__group__code", "entry__student__number"))
    for panel in panels:
        e, it = panel.entry, result(panel)
        who = f"{e.student.number} {e.student.name} (Grup {e.group.code})"
        if course.vize_weight > 0:
            for k, ex in enumerate(it["exams"], 1):
                if ex["value"] is None:
                    reason = ex["text"] if ex.get("pending") else rules.VIZE_CLOSE_REASON[ex["code"]]
                    out.append(f"{who}: {k}. vize notu eksik ({reason})")
        reviews = {r.role: r for r in panel.reviews.all()}
        unassigned = sum(1 for k in INDEPENDENT if k not in reviews or reviews[k].reviewer_id is None)
        if unassigned:
            out.append(f"{who}: {unassigned} bağımsız jüri atanmadı")
        missing = [Review.ROLES[k] for k in ("team", *INDEPENDENT) if k in reviews and not reviews[k].locked
                   and (k == "team" or reviews[k].reviewer_id)]
        if "team" not in reviews:
            missing.insert(0, Review.ROLES["team"])
        if missing:
            out.append(f"{who}: kilitlenmemiş görüş ({', '.join(missing)})")
        if it["status"] == "Hakemde":
            out.append(f"{who}: hakem kararı bekleniyor" + ("" if "referee" in reviews else " (uygun hakem atanmadı)"))
    return out


def save_rules(course, data):
    try:
        values = {k: float(data.get(k) or 0) for k in ("pass_mark", "diff_threshold", "vize_weight", "final_min")}
    except ValueError:
        values = None
    if (not values or not 0 < values["pass_mark"] < 100 or values["diff_threshold"] < 0
            or not 0 <= values["vize_weight"] <= 100 or not 0 <= values["final_min"] <= 100):
        raise ValueError("Geçme sınırı 1–99, hakeme gönderme puan farkı 0 veya üstü, vize ağırlığı ve "
                         "final barajı 0–100 olmalı.")
    for key, value in values.items():
        setattr(course, key, value)
    course.save(update_fields=list(values))
    return "Ayarlar kaydedildi."


def save_criteria(course, data):
    old = criteria(course)
    n = len(old["labels"])
    labels = [data.get(f"label{i}", "") for i in range(n)]
    rubric = [[data.get(f"rub{i}_{v}", "") for v in rules.LEVELS] for i in range(n)]
    if not all(str(data.get(f"w{i}") or "").strip().isdigit() for i in range(n)):
        raise ValueError("Ağırlıklar tam sayı olmalı.")
    crit = rules.validate_criteria({
        "topic": data.get("topic", ""), "labels": labels,
        "weights": [data.get(f"w{i}") or "0" for i in range(n)],
        "desc": old.get("desc", [""] * n), "critical": [i for i in range(n) if data.get(f"crit{i}")],
        "minimum": data.get("minimum", ""), "evidence": [data.get(f"ev{i}", "") for i in range(n)],
        "rubric": [r if any(r) else [] for r in rubric], "miak": old.get("miak")})
    # Flask gibi: düzey 2 açıklaması ölçütün asgari yeterliliğidir.
    crit["desc"] = [r[2] if r else d for r, d in zip(crit["rubric"], crit["desc"])]
    crit.update({k: old[k] for k in ("aim", "outcomes") if k in old})
    course.criteria = crit
    course.save(update_fields=["criteria"])
    # Puan yokken açık jüri kayıtları yeni ölçütleri alır; kişisel taslaklar aynı sayıda ölçütle geçerli kalır.
    Jury.objects.filter(entry__course=course).update(criteria=crit)
    return "Ölçütler kaydedildi (düzey açıklamaları ve kanıtlar dahil)."


@login_required
@require_http_methods(["GET", "POST"])
def page(request, pk):
    course = get_object_or_404(Course.objects.visible_to(request.user), pk=pk)
    manage = request.user.is_superuser or course.coordinator_id == request.user.pk
    blind = blind_pending(course, request.user)
    error = ""
    if request.method == "POST":
        if not manage:
            raise PermissionDenied
        act = request.POST.get("act")
        with transaction.atomic():
            course = Course.objects.select_for_update().get(pk=pk)
            try:
                if course.closed:
                    raise ValueError("Dönem kapalı; ayarlar değiştirilemez.")
                if act == "close":
                    if blind or not course.published_at:
                        raise PermissionDenied
                    issues = close_issues(course)
                    if issues:
                        raise ValueError(f"{len(issues)} eksik tamamlanmadan dönem kapatılamaz.")
                    course.closed = True
                    course.save(update_fields=["closed"])
                    msg = "Dönem kapatıldı. Notlar artık değiştirilemez."
                    from .suggest import following_term
                    term = following_term(course.term)
                    if term:
                        msg += f" {term} için öğrenci önerileri Karne ekranında hazır."
                elif act in ("rules", "criteria"):
                    if scored(course):
                        raise ValueError(LOCKED)
                    if act == "criteria":
                        from .miak_views import record, require_draft
                        require_draft(course)
                    msg = (save_rules if act == "rules" else save_criteria)(course, request.POST)
                    if act == "criteria":
                        record(course, "edit", request.user, course.criteria)
                else:
                    raise ValueError("Bilinmeyen işlem.")
            except ValueError as exc:
                error = str(exc)
            else:
                messages.success(request, msg)
                return redirect("course_settings", pk=pk)
        course.refresh_from_db()
    crit = criteria(course)
    n = len(crit["labels"])
    rubric = (list(crit.get("rubric") or []) + [[]] * n)[:n]
    evidence = (list(crit.get("evidence") or []) + [""] * n)[:n]
    rows = [dict(i=i, label=crit["labels"][i], weight=crit["weights"][i], critical=i in crit["critical"],
                 levels=[(v, rules.LEVEL_NAMES[v], rubric[i][v] if rubric[i] else "") for v in rules.LEVELS],
                 evidence=evidence[i]) for i in range(n)]
    locked = scored(course)
    from .miak_views import last
    frozen = bool(last(course) and last(course).action in ("submit", "approve"))
    show_issues = manage and course.published_at and not course.closed and not blind
    return render(request, "studios/settings.html", {
        "course": course, "manage": manage, "locked": locked, "crit": crit, "rows": rows, "error": error,
        "editable": manage and not locked and not course.closed and not frozen, "frozen": frozen,
        "rules_ok": manage and not locked and not course.closed, "blind": blind,
        "issues": close_issues(course) if show_issues else []}, status=422 if error else 200)
