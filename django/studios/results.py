"""Stüdyo sonuçları: durum özeti, filtre ve CSV (Flask course 'degerlendirme', results_page ve export).

Koordinatör ve yönetici bütün stüdyoyu, yürütücü yalnızca kendi grubunu görür. Kör değerlendirme kuralı: bu stüdyoda
kilitlenmemiş bağımsız görevi olan kişi puanları göremez.
"""
import csv
import io
from collections import Counter
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from modulus import rules
from . import guests

from .jury import FINAL_PARTS, blind_pending, breakdown, result
from .models import EXAMS, Course, Enrollment, Jury, log

def rows(course, user):
    manage = user.is_superuser or course.coordinator_id == user.pk
    panels = (Jury.objects.filter(entry__course=course, entry__inactive=False)
              .select_related("entry__student", "entry__group", "entry__course").prefetch_related("reviews", "guest_entries__guest", "entry__group__guests")
              .order_by("entry__group__code", "entry__student__number"))
    from .miak_views import is_general
    if not manage and not is_general(user):  # genel koordinatör bütün grupları izler
        panels = panels.filter(entry__group__teachers=user)
    out = []
    for panel in panels:
        it = result(panel)
        team = next((r for r in panel.reviews.all() if r.role == "team" and r.locked), None)
        out.append(dict(
            panel=panel, entry=panel.entry, status=it["status"], flags=it["flags"], exams=it["exams"],
            vize=it["vize"], parts=breakdown(panel, it), penalty=it["penalty"], gross=it.get("gross"),
            team=team.score if team else None, mean=it["mean"], final=it["final"],
            term=it["grade"], below_min=it["below_min"], success=it["success"]))
    return out, manage


def release(course, data, actor):
    """Koordinatör bir sınavın notlarını öğrencilere açar ya da geri kapatır. Notun kendisi değişmez."""
    exam, on = data.get("exam"), data.get("on") == "1"
    if exam not in EXAMS:
        raise PermissionDenied
    course.released = [e for e in EXAMS if (on if e == exam else e in course.released)]
    course.save(update_fields=["released"])
    log(actor, "Not açıklama", f"{course} · {EXAMS[exam]} · {'açıldı' if on else 'kapatıldı'}")
    return f"{EXAMS[exam]} notları " + ("öğrencilere açıldı." if on else "öğrencilere kapatıldı.")


@login_required
@require_http_methods(["GET", "POST"])
def page(request, pk):
    course = get_object_or_404(Course.objects.visible_to(request.user), pk=pk, published_at__isnull=False)
    blind = blind_pending(course, request.user)
    if blind:
        return render(request, "studios/results.html", {"course": course, "blind": blind}, status=403)
    if request.method == "POST":
        if not (request.user.is_superuser or course.coordinator_id == request.user.pk):
            raise PermissionDenied
        with transaction.atomic():
            locked = Course.objects.select_for_update().get(pk=pk)
            messages.success(request, release(locked, request.POST, request.user))
        return redirect(request.path)
    items, manage = rows(course, request.user)
    if request.GET.get("csv") == "1":
        return export(course, items)
    from .sergi_views import EMPTY, states  # sergi/bülten tek tık seçimi (Flask showcase_cell)
    st = states(x["entry"].pk for x in items)
    for x in items:
        x["sc"] = st.get(x["entry"].pk, EMPTY)
    status = request.GET.get("durum", "")
    live = [x for x in items if not x["entry"].absent]
    ready = {"vize1": sum(x["exams"][0]["value"] is not None for x in live),
             "vize2": sum(x["exams"][1]["value"] is not None for x in live),
             "final": sum(x["final"] is not None for x in live)}
    releases = [dict(exam=e, label=label, on=e in course.released, ready=ready[e], total=len(live))
                for e, label in EXAMS.items()]
    counts = Counter(x["status"] for x in items)
    return render(request, "studios/results.html", {
        "course": course, "rows": [x for x in items if not status or x["status"] == status], "manage": manage,
        "releases": releases, "final_parts": FINAL_PARTS,
        "counts": sorted(counts.items()), "status": status, "total": len(items),
        "passed": sum(x["success"] == "Geçti" for x in items), "next": request.get_full_path()})


def safe(value):
    value = "" if value is None else str(value)
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value  # tablo programında formül çalışmasın


def export(course, items):
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow([str(course), f"Geçme notu {course.pass_mark:g}", f"Final barajı {course.final_min:g}"])
    w.writerow(["Numara", "Ad Soyad", "Grup", "Vize 1", "Vize 2", "Vize", "Yürütücü ekip (%50)", "Bağımsız 1 (%25)",
                "Bağımsız 2 (%25)", "Final kesintisi", "Hakem öncesi jüri notu",
                "Final (kesin)", f"Dönem notu (vize %{course.vize_weight:g})", "Değerlendirme durumu", "Başarı durumu",
                "Uyarılar"])
    for x in items:
        e = x["entry"]
        w.writerow([e.student.number, safe(e.student.name), e.group.code,
                    *[ex["value"] if ex["value"] is not None else ("" if ex["code"] == "girilmedi" else ex["text"])
                      for ex in x["exams"]],
                    "" if x["vize"] is None else x["vize"], "" if x["team"] is None else x["team"],
                    *["" if p["score"] is None else p["score"] for p in x["parts"][1:]], x["penalty"] or "",
                    "" if x["mean"] is None else x["mean"], "" if x["final"] is None else x["final"],
                    "" if x["term"] is None else (f"{x['term']} (final barajı altında)" if x["below_min"] else x["term"]),
                    x["status"], x["success"], safe(" | ".join(x["flags"]))])
    name = f"Modulus_{course.term}_Studyo_{course.studio}.csv".replace(" ", "_")
    response = HttpResponse("\ufeff" + out.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(name)}"
    return response


# ------------------------------------------------------------------ öğrencinin gördüğü sonuç
def _comments(panel, exam):
    """Açıklamalar yazanın adı, rolü ve sırası olmadan döner. Hakem gerekçesi kurul içidir, gösterilmez."""
    scored = [e for e in panel.guest_entries.all() if e.guest.exam == exam and e.status == "puan"]
    notes = [e.note for e in scored]
    if exam == "final":
        for r in panel.reviews.all():
            if not r.locked or r.role == "referee":
                continue
            text = r.note
            if r.role == "team":  # kilitlenen ekip notu, konuk açıklamalarını adlarıyla birlikte taşır
                cuts = [text.find(f"Konuk {g.name}: ") for g in panel.entry.group.guests.all()]
                text = text[:min([c for c in cuts if c >= 0], default=len(text))].rstrip(" |")
            notes.append(text)
    else:
        notes.append(getattr(panel, f"midterm{exam[-1]}_note"))
    return sorted({n.strip() for n in notes if n and n.strip()}, key=str.casefold)


def _levels(panel, exam):
    """Ölçüt başına birleşik düzey (0–4); kimin hangi düzeyi verdiği ayrıştırılamaz."""
    if exam == "final":
        by = {r.role: r.levels for r in panel.reviews.all() if r.locked}
        if any(role not in by for role, _, _ in FINAL_PARTS):
            return []
        return [sum(by[role][i] * weight for role, _, weight in FINAL_PARTS) / 100
                for i in range(len(panel.criteria["labels"]))]
    own = getattr(panel, f"midterm{exam[-1]}_levels")
    if not own:
        return []
    others = [e.levels for e in panel.guest_entries.all() if e.guest.exam == exam and e.status == "puan"]
    weight = panel.entry.group.teacher_weight(exam)
    return [guests.weighted(v, [x[i] for x in others], weight) for i, v in enumerate(own)]


def student_view(panel):
    """Yalnızca açıklanan sınavlar. Hoca adı, tek tek puanlar ve hakem süreci öğrenciye verilmez."""
    it, released = result(panel), panel.entry.course.released
    values = dict(zip(("vize1", "vize2"), it["exams"]))
    values["final"] = dict(value=it["final"], penalty=it["penalty"], text="Değerlendirme sürüyor")
    out, table = [], {}
    for exam, label in EXAMS.items():
        if exam not in released:
            continue
        test = values[exam]
        shown = test["value"] is not None
        out.append(dict(exam=exam, label=label, value=test["value"], comments=_comments(panel, exam) if shown else [],
                        text=test["text"] if test.get("code") in ("katilmadi", "mazeretli") else "Değerlendirme sürüyor",
                        penalty=panel.penalties.get(exam) if shown else None))
        if shown:
            for name, level in zip(panel.crit(exam)["labels"], _levels(panel, exam)):
                table.setdefault(name, {})[exam] = level
    levels = [dict(label=name, cells=[dict(level=row.get(x["exam"]), pct=round(row[x["exam"]] * 25) if x["exam"] in row
                                           else 0) for x in out]) for name, row in table.items()]
    term = it["grade"] if set(EXAMS) <= set(released) else None
    return dict(exams=out, levels=levels, term=term, absent=panel.entry.absent, below_min=it["below_min"])


@login_required
def student_results(request, pk):
    entry = get_object_or_404(Enrollment.objects.select_related("course", "group", "student").filter(
        student__user=request.user, course__published_at__isnull=False, group__course_id=F("course_id")), pk=pk)
    panel = Jury.objects.filter(entry=entry).select_related("entry__course", "entry__group").prefetch_related(
        "reviews", "guest_entries__guest", "entry__group__guests").first()
    view = student_view(panel) if panel else dict(exams=[], levels=[], term=None, absent=entry.absent)
    return render(request, "studios/student_results.html", {
        "entry": entry, "course": entry.course, "scale": rules.LEVEL_NAMES, **view})
