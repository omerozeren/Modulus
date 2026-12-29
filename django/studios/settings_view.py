"""Stüdyo ayarları (Flask ders sayfası 'Ayarlar' sekmesi): kurallar, ölçütler ve dönem kapanışı.

Puanlama başladıktan sonra (ilk kilitli görüş) kurallar ve ölçütler değişmez. Dönem, eksikler tamamlanınca kapanır;
yeniden açmak yalnızca yöneticidedir (Stüdyo yönetimi ekranı).
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from modulus import rules
from .jury import INDEPENDENT, blind_pending, criteria, result
from .models import EXAMS, Course, GuestDraft, GuestEntry, Jury, Review, ScoreDraft

LOCKED = "Puanlama başladığı için geçme sınırı, ağırlıklar, baraj ve fark eşiği değiştirilemez."
MAX_CRITERIA = 10


def exam_scored(course, exam):
    """Bu sınavda ölçütle puan verildi mi? Verildiyse yalnızca o sınavın ölçütleri kilitlenir."""
    if GuestEntry.objects.filter(jury__entry__course=course, guest__exam=exam, status="puan").exists():
        return True
    if exam == "final":
        return Review.objects.filter(jury__entry__course=course, locked__isnull=False).exists()
    return Jury.objects.filter(**{"entry__course": course, f"midterm{exam[-1]}_levels__isnull": False}).exists()


def exam_criteria(course, exam):
    return (course.vize_criteria.get(exam) if exam != "final" else None) or criteria(course)


def scored(course):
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


def read_criteria(old, data):
    """Formdaki satırlar. Eski satır MİAK eşlemesini ve açıklamasını korur; eklenen satır boş eşlemeyle gelir."""
    n = len(old["labels"])
    index = [i for i in range(30) if f"label{i}" in data]
    if not all(str(data.get(f"w{i}") or "").strip().isdigit() for i in index):
        raise ValueError("Ağırlıklar tam sayı olmalı.")
    rubric = [[data.get(f"rub{i}_{v}", "") for v in rules.LEVELS] for i in index]
    kept = lambda key, empty: [(list(old.get(key) or []) + [empty] * n)[i] if i < n else empty for i in index]
    crit = rules.validate_criteria({
        "topic": data.get("topic", ""), "labels": [data[f"label{i}"] for i in index],
        "weights": [data[f"w{i}"] for i in index], "desc": kept("desc", ""),
        "critical": [pos for pos, i in enumerate(index) if data.get(f"crit{i}")],
        "minimum": data.get("minimum", ""), "evidence": [data.get(f"ev{i}", "") for i in index],
        "rubric": [r if any(r) else [] for r in rubric], "miak": kept("miak", [])})
    # Flask gibi: düzey 2 açıklaması ölçütün asgari yeterliliğidir.
    crit["desc"] = [r[2] if r else d for r, d in zip(crit["rubric"], crit["desc"])]
    crit.update({k: old[k] for k in ("aim", "outcomes", "miak_partial") if k in old})
    return crit


def set_vize(course, exam, crit):
    """Vizenin ölçütlerini stüdyoya ve açık kayıtlara yazar; None finalle ortak ölçütlere döner."""
    course.vize_criteria = {k: v for k, v in course.vize_criteria.items() if k != exam}
    if crit:
        course.vize_criteria[exam] = crit
    course.save(update_fields=["vize_criteria"])
    Jury.objects.filter(entry__course=course).update(vize_criteria=course.vize_criteria)


def save_criteria(course, data, exam="final"):
    old = exam_criteria(course, exam)
    crit = read_criteria(old, data)
    if exam != "final":
        crit["miak"] = [[] for _ in crit["labels"]]  # MİAK ölçümü yalnızca finalden yapılır
        set_vize(course, exam, crit)
    else:
        # Final ölçütüyle puanlanmış vize, verildiği ölçütleri kendi kopyasında korur.
        for vize in ("vize1", "vize2"):
            if vize not in course.vize_criteria and exam_scored(course, vize):
                set_vize(course, vize, dict(old, miak=[[] for _ in old["labels"]]))
        course.criteria = crit
        course.save(update_fields=["criteria"])
        Jury.objects.filter(entry__course=course).update(criteria=crit)
    if crit["labels"] != old["labels"]:  # taslaklar ölçüt sırasına bağlıdır
        shared = [exam] if exam != "final" else ["final", *(v for v in ("vize1", "vize2") if v not in course.vize_criteria)]
        GuestDraft.objects.filter(jury__entry__course=course, guest__exam__in=shared).delete()
        if exam == "final":
            ScoreDraft.objects.filter(review__jury__entry__course=course).delete()
            Review.objects.filter(jury__entry__course=course, locked__isnull=True).update(levels=[])
    return f"{EXAMS[exam]} ölçütleri kaydedildi."


@login_required
@require_http_methods(["GET", "POST"])
def page(request, pk):
    course = get_object_or_404(Course.objects.visible_to(request.user), pk=pk)
    manage = request.user.is_superuser or course.coordinator_id == request.user.pk
    blind = blind_pending(course, request.user)
    exam = request.POST.get("sinav") or request.GET.get("sinav") or "final"
    if exam not in EXAMS:
        raise Http404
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
                    if len(course.released) < len(EXAMS):
                        msg += " Öğrencilere açılmamış notlar var; Sonuçlar ekranından açabilirsiniz."
                    from .suggest import following_term
                    term = following_term(course.term)
                    if term:
                        msg += f" {term} için öğrenci önerileri Karne ekranında hazır."
                elif act == "rules":
                    if scored(course):
                        raise ValueError(LOCKED)
                    msg = save_rules(course, request.POST)
                elif act in ("criteria", "criteria_same"):
                    if exam_scored(course, exam):
                        raise ValueError(f"{EXAMS[exam]} puanlaması başladığı için bu sınavın ölçütleri değiştirilemez.")
                    if act == "criteria_same":
                        if exam == "final":
                            raise ValueError("Bilinmeyen işlem.")
                        set_vize(course, exam, None)
                        GuestDraft.objects.filter(jury__entry__course=course, guest__exam=exam).delete()
                        msg = f"{EXAMS[exam]} final ölçütlerini kullanacak."
                    elif exam == "final":
                        from .miak_views import record, require_draft
                        require_draft(course)
                        msg = save_criteria(course, request.POST)
                        record(course, "edit", request.user, course.criteria)
                    else:
                        msg = save_criteria(course, request.POST, exam)
                else:
                    raise ValueError("Bilinmeyen işlem.")
            except ValueError as exc:
                error = str(exc)
            else:
                messages.success(request, msg)
                return redirect(request.path + (f"?sinav={exam}#olcut" if act in ("criteria", "criteria_same") else ""))
        course.refresh_from_db()
    crit = exam_criteria(course, exam)
    n = len(crit["labels"])
    rubric = (list(crit.get("rubric") or []) + [[]] * n)[:n]
    evidence = (list(crit.get("evidence") or []) + [""] * n)[:n]
    rows = [dict(i=i, label=crit["labels"][i], weight=crit["weights"][i], critical=i in crit["critical"],
                 levels=[(v, rules.LEVEL_NAMES[v], rubric[i][v] if rubric[i] else "") for v in rules.LEVELS],
                 evidence=evidence[i]) for i in range(n)]
    if error and request.POST.get("act") == "criteria":  # hatalı form, kullanıcının yazdıklarıyla geri gelir
        crit = dict(crit, topic=request.POST.get("topic", ""), minimum=request.POST.get("minimum", ""))
        rows = [dict(i=i, label=request.POST[f"label{i}"], weight=request.POST.get(f"w{i}", ""),
                     critical=bool(request.POST.get(f"crit{i}")), evidence=request.POST.get(f"ev{i}", ""),
                     levels=[(v, rules.LEVEL_NAMES[v], request.POST.get(f"rub{i}_{v}", "")) for v in rules.LEVELS])
                for i in range(30) if f"label{i}" in request.POST]
    locked, crit_locked = scored(course), exam_scored(course, exam)
    from .miak_views import last
    state = last(course).action if last(course) else ""
    frozen = exam == "final" and state in ("submit", "approve")
    checklist = None
    if manage:
        from .evidence_views import start_status
        checklist = start_status(course, state)
    show_issues = manage and course.published_at and not course.closed and not blind
    return render(request, "studios/settings.html", {
        "course": course, "manage": manage, "locked": locked, "crit": crit, "rows": rows, "error": error,
        "editable": manage and not crit_locked and not course.closed and not frozen, "crit_locked": crit_locked,
        "exam": exam, "exams": EXAMS, "own": exam in course.vize_criteria, "checklist": checklist,
        "blank_levels": [(v, rules.LEVEL_NAMES[v]) for v in rules.LEVELS], "max_criteria": MAX_CRITERIA, "frozen": frozen,
        "rules_ok": manage and not locked and not course.closed, "blind": blind,
        "issues": close_issues(course) if show_issues else []}, status=422 if error else 200)
