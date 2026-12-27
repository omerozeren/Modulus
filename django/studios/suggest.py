"""Dönem önerisi: havuz kurallarıyla önerilen stüdyoları dönemin taslak stüdyolarına uygular.

Flask karne.refresh ve karne.override karşılığı. Kesinleşmiş stüdyolar bu işlemlerle değişmez.
"""
from collections import Counter

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import connection, transaction
from django.db.models import F
from django.shortcuts import redirect, render
from django.utils.http import urlencode
from django.views.decorators.http import require_http_methods

from modulus.balance import STUDIOS
from modulus.db import academic_key, term_parts
from modulus.karne_pool import EXCLUDE, RESULTS, STATUSES, valid_term
from .models import Course, Enrollment, ObsRecord, StudioChoice
from .planning import Conflict, group_suggestion
from .pool import LOCK, fingerprint, population


def following_term(term):
    """Normal dönemler Güz → Bahar → Güz. Yaz planı elle seçilebilir."""
    parts = term_parts(term)
    start, season, _ = parts["sort"]
    if not start or season not in (0, 1, 2):
        return ""
    return f"{start + 1} " + ("Bahar" if season == 0 else "Güz")


def upcoming():
    """Son kapanış ve ilk aktarım aynı öneri ekranını besler. Taslaklar komisyon onayıyla yazılır."""
    terms = set(Course.objects.filter(closed=True, published_at__isnull=False,
                                      enrollments__inactive=False).values_list("term", flat=True))
    terms.update(ObsRecord.objects.exclude(term="").order_by().values_list("term", flat=True).distinct())
    previous = max((term for term in terms if following_term(term)), key=lambda t: term_parts(t)["sort"], default="")
    term = following_term(previous)
    if not term:
        return None
    try:
        rows, changes = compute(term, courses(academic_key(term)))
    except ValueError as exc:
        return {"term": term, "error": str(exc)}
    targets = Counter(r["target"] for r in rows if r["target"])
    return dict(previous=previous, term=term, count=sum(targets.values()), changes=len(changes),
                groups=[(code, targets[code]) for code in STUDIOS if targets[code]],
                waiting=sum(r["eligible"] and not r["target"] and not r["manual"]
                            and r["reason"] != STATUSES["complete"] for r in rows))


def courses(key):
    out = {}
    for c in Course.objects.filter(studio__in=STUDIOS).order_by("pk"):
        if academic_key(c.term) == key:
            if c.studio in out:
                raise ValueError("Aynı dönem ve stüdyoya ait birden çok kayıt var. Önce kayıtları kontrol edin.")
            out[c.studio] = c
    return out


def eligible(row):
    return row["active"] and row["status"] not in EXCLUDE


def closed(course):
    return bool(course and (course.published_at or course.closed))


def compute(term, found):
    """Her öğrenci için hedef stüdyo ve taslak stüdyolarda yapılacak değişiklikler."""
    key = academic_key(term)
    rows = population(term, finalized=True)
    choices = dict(StudioChoice.objects.filter(period=key).values_list("student_id", "studio"))
    current = {e.student_id: e for e in Enrollment.everything.filter(period=key).select_related("course")}
    changes = []
    for row in rows:
        manual = row["sid"] in choices and eligible(row)
        target = choices[row["sid"]] if manual else row["suggested"]
        entry = current.get(row["sid"])
        if not manual and entry and eligible(row) and row["history"] and row["history"][-1].get("waiting_close"):
            # Yeniden açılan eski dönem, komisyonun oluşturduğu yeni taslak kaydını düşürmesin.
            target = entry.course.studio
        if target and closed(found.get(target)) and not (entry and entry.course.studio == target):
            row["reason"], target = "Kesin listeye ayrıca ekleyin", ""
        row.update(manual=manual, target=target, eligible=eligible(row), current=entry.course.studio if entry else "",
                   fixed=closed(entry and entry.course), pinned=bool(entry and entry.pinned))
        if row["fixed"]:
            row["target"] = row["current"]
        elif row["current"] != target:
            changes.append(row)
    return rows, changes


def signature(changes):
    return fingerprint([(r["sid"], r["current"], r["target"]) for r in changes])


def lock(term):
    """Havuz yazmalarıyla aynı sıra ve dönemin bütün stüdyo kilitleri (planlama ile aynı satır kilidi)."""
    with connection.cursor() as cursor:
        cursor.execute("select pg_advisory_xact_lock(%s)", [LOCK])
    found = courses(academic_key(term))
    list(Course.objects.select_for_update().filter(pk__in=[c.pk for c in found.values()]).order_by("pk"))
    return found


def apply(term, found, changes):
    pinned = [r["number"] for r in changes if r["pinned"]]
    if pinned:
        raise ValueError(pinned[0] + " için önce sabitlemeyi kaldırın.")
    key, touched, new = academic_key(term), set(), []
    Enrollment.objects.filter(period=key, student_id__in=[r["sid"] for r in changes if r["current"]],
                              course__published_at__isnull=True, course__closed=False).delete()
    for r in changes:
        if r["current"]:
            touched.add(found[r["current"]].pk)
        if r["target"]:
            if r["target"] not in found:
                found[r["target"]] = Course.objects.create(term=term, studio=r["target"])
            touched.add(found[r["target"]].pk)
            new.append(Enrollment(student_id=r["sid"], course=found[r["target"]], period=key))
    Enrollment.objects.bulk_create(new)
    Course.objects.filter(pk__in=touched).update(revision=F("revision") + 1)


def choose(term, found, sid, desired):
    rows, changes = compute(term, found)
    row = next((r for r in rows if r["sid"] == sid), None)
    if not row:
        raise ValueError("Öğrenci havuzda bulunamadı.")
    if not eligible(row):
        raise ValueError("Önce öğrencinin havuz durumunu güncelleyin.")
    if desired not in (*STUDIOS, "-", "auto"):
        raise ValueError("Stüdyo seçin.")
    if row["fixed"]:
        raise ValueError("Kesinleşen stüdyo bu işlemle değiştirilemez.")
    if row["pinned"]:
        raise ValueError("Stüdyo değiştirmeden önce sabitlemeyi kaldırın.")
    key = academic_key(term)
    if desired in STUDIOS and closed(found.get(desired)):
        raise ValueError("Bu stüdyonun listesi kesinleşti. Değişikliği Karne planından yapın.")
    if desired == "auto":
        StudioChoice.objects.filter(student_id=sid, period=key).delete()
    else:
        StudioChoice.objects.update_or_create(student_id=sid, period=key,
                                              defaults={"studio": "" if desired == "-" else desired})
    rows, changes = compute(term, found)
    apply(term, found, [r for r in changes if r["sid"] == sid])
    return row


@login_required
@permission_required("studios.manage_karne", raise_exception=True)
@require_http_methods(["GET", "POST"])
def page(request):
    term = " ".join(request.GET.get("donem", "").split())
    try:
        valid_term(term)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("plans")
    error, status = "", 200
    if request.method == "POST":
        try:
            with transaction.atomic():
                found = lock(term)
                if request.POST.get("act") == "apply":
                    rows, changes = compute(term, found)
                    if request.POST.get("source") != signature(changes):
                        raise Conflict("Havuz veya planlar değişti. Güncel değişiklik listesini kontrol edin.")
                    apply(term, found, changes)
                    text = f"{len(changes)} öğrencinin stüdyosu güncellendi."
                else:
                    sid = request.POST.get("sid", "")
                    row = choose(term, found, int(sid) if sid.isdigit() else 0, request.POST.get("desired", ""))
                    text = f"{row['number']} için stüdyo seçimi kaydedildi."
        except ValueError as exc:
            error, status = str(exc), 409 if isinstance(exc, Conflict) else 422
        else:
            messages.success(request, text)
            return redirect(request.path + "?" + urlencode({"donem": term}))
    try:
        found = courses(academic_key(term))
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("plans")
    rows, changes = compute(term, found)
    transitions = Counter()
    totals = {s: dict(studio=s, target=0, current=0, course=found.get(s)) for s in STUDIOS}
    for r in rows:
        r["status_label"] = STATUSES[r["status"]]
        last = r["history"][-1] if r["history"] else None
        r["last_text"] = last and f"STD {last['studio']} · {last['term'] or 'dönemsiz'} · {RESULTS[last['result']]}"
        if last and r["target"] and not r["manual"] and not r["fixed"]:
            transitions[(last["studio"], r["target"])] += 1
        if r["target"]:
            totals[r["target"]]["target"] += 1
        if r["current"]:
            totals[r["current"]]["current"] += 1
    for item in totals.values():
        item["suggestion"] = group_suggestion(item["target"], [])
    return render(request, "studios/suggest.html", {
        "transitions": [(a, b, n) for (a, b), n in transitions.items()],
        "term": term, "rows": rows, "changes": changes, "source": signature(changes), "error": error,
        "totals": [t for t in totals.values() if t["target"] or t["current"] or t["course"]], "studios": STUDIOS,
    }, status=status)
