"""Stüdyo sonuçları: durum özeti, filtre ve CSV (Flask course 'degerlendirme', results_page ve export).

Koordinatör ve yönetici bütün stüdyoyu, yürütücü yalnızca kendi grubunu görür. Kör değerlendirme kuralı: bu stüdyoda
kilitlenmemiş bağımsız görevi olan kişi puanları göremez.
"""
import csv
import io
from collections import Counter
from urllib.parse import quote

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render

from .jury import blind_pending, result
from .models import Course, Jury

def rows(course, user):
    manage = user.is_superuser or course.coordinator_id == user.pk
    panels = (Jury.objects.filter(entry__course=course, entry__inactive=False)
              .select_related("entry__student", "entry__group", "entry__course").prefetch_related("reviews", "guest_entries__guest", "entry__group__guests")
              .order_by("entry__group__code", "entry__student__number"))
    from .miak_views import can_review
    if not manage and not can_review(user):  # genel koordinatör bütün grupları izler
        panels = panels.filter(entry__group__teachers=user)
    out = []
    for panel in panels:
        it = result(panel)
        team = next((r for r in panel.reviews.all() if r.role == "team" and r.locked), None)
        out.append(dict(
            panel=panel, entry=panel.entry, status=it["status"], flags=it["flags"], exams=it["exams"],
            vize=it["vize"], team=team.score if team else None, mean=it["mean"], final=it["final"],
            term=it["grade"], below_min=it["below_min"], success=it["success"]))
    return out, manage


@login_required
def page(request, pk):
    course = get_object_or_404(Course.objects.visible_to(request.user), pk=pk, published_at__isnull=False)
    blind = blind_pending(course, request.user)
    if blind:
        return render(request, "studios/results.html", {"course": course, "blind": blind}, status=403)
    items, manage = rows(course, request.user)
    if request.GET.get("csv") == "1":
        return export(course, items)
    from .sergi_views import EMPTY, states  # sergi/bülten tek tık seçimi (Flask showcase_cell)
    st = states(x["entry"].pk for x in items)
    for x in items:
        x["sc"] = st.get(x["entry"].pk, EMPTY)
    status = request.GET.get("durum", "")
    counts = Counter(x["status"] for x in items)
    return render(request, "studios/results.html", {
        "course": course, "rows": [x for x in items if not status or x["status"] == status], "manage": manage,
        "counts": sorted(counts.items()), "status": status, "total": len(items),
        "passed": sum(x["success"] == "Geçti" for x in items), "next": request.get_full_path()})


def safe(value):
    value = "" if value is None else str(value)
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value  # tablo programında formül çalışmasın


def export(course, items):
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow([str(course), f"Geçme notu {course.pass_mark:g}", f"Final barajı {course.final_min:g}"])
    w.writerow(["Numara", "Ad Soyad", "Grup", "Vize 1", "Vize 2", "Vize", "Ekip puanı", "Hakem öncesi jüri notu",
                "Final (kesin)", f"Dönem notu (vize %{course.vize_weight:g})", "Değerlendirme durumu", "Başarı durumu",
                "Uyarılar"])
    for x in items:
        e = x["entry"]
        w.writerow([e.student.number, safe(e.student.name), e.group.code,
                    *[ex["value"] if ex["value"] is not None else ("" if ex["code"] == "girilmedi" else ex["text"])
                      for ex in x["exams"]],
                    "" if x["vize"] is None else x["vize"], "" if x["team"] is None else x["team"],
                    "" if x["mean"] is None else x["mean"], "" if x["final"] is None else x["final"],
                    "" if x["term"] is None else (f"{x['term']} (final barajı altında)" if x["below_min"] else x["term"]),
                    x["status"], x["success"], safe(" | ".join(x["flags"]))])
    name = f"Modulus_{course.term}_Studyo_{course.studio}.csv".replace(" ", "_")
    response = HttpResponse("\ufeff" + out.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(name)}"
    return response
