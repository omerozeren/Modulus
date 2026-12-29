"""Kalan Flask çıktıları: Karne dışa aktarımları, teslim ZIP'i, dosya yedeği, geçmiş stüdyolarım, genel bakış, sağlık.

Biçim ve içerik Flask `karne_reports`, `storage.stream_zip` ve ilgili ekranlarla aynıdır.
"""
import csv
import io
import time
from urllib.parse import quote

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.db.models import F
from django.http import Http404, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, render

from modulus import balance, karne, karne_reports, rules, service
from modulus import storage as stg
from modulus import submissions as subm
from .flaskish import course_results
from .jury import blind_pending, criteria
from .miak_views import is_general
from .models import Course, CourseFile, Delivery, KINDS, LessonFile, log
from .pool import population


def attachment(name):
    return f"attachment; filename*=UTF-8''{quote(name)}"


def safe_csv(*values):
    out = io.StringIO()
    csv.writer(out, delimiter=";").writerow(
        "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v for v in values)
    return out.getvalue().rstrip("\r\n")


def stored_path(field):
    try:
        return field.path if field.name and field.storage.exists(field.name) else None
    except (NotImplementedError, ValueError):
        return None


# ------------------------------------------------------------------ Karne
def plan_of(course):
    """Flask karne planı biçimi (aynı dönemin bütün stüdyoları): karne_reports.export bunun üzerinde çalışır."""
    courses = list(Course.objects.filter(term=course.term).prefetch_related("groups__teachers"))
    info = {r["sid"]: r for r in population(course.term)}
    rows, groups = [], {s: [] for s in Course.STUDIO_CODES}
    for c in courses:
        groups[c.studio] = [dict(code=g.code, max=g.capacity, target=g.capacity,
                                 teachers=[t.pk for t in g.teachers.all()]) for g in c.groups.order_by("code")]
        for e in c.enrollments.select_related("student", "group"):
            r = dict(info.get(e.student_id) or {"past": [], "last": [], "failed": [], "history": [], "missing": False,
                                                 "extras": [], "average": None, "grade": "", "score": None,
                                                 "status": "", "reason": ""})
            fails = sum(x["studio"] == c.studio and x["result"] == "fail" for x in (*r["history"], *r["extras"]))
            r["score"] = r["average"]  # denge raporu da dağıtım gibi bütün dönemlerin ortalamasını kullanır
            rows.append(dict(r, sid=e.student_id, number=e.student.number, name=e.student.name, studio=c.studio,
                             group=e.group.code if e.group else "", pin=e.pinned, fails=fails, off=False,
                             repeat=bool(fails or (r["status"] == "repeat" and not r["history"]))))
    published = [c.studio for c in courses if c.published_at]
    return dict(term=course.term, rows=rows, groups=groups, studios=Course.STUDIO_CODES, limits=karne.DEFAULTS.copy(), studio_limits={},
                final=False, locked=published, distributed=[c.studio for c in courses if c.enrollments.exists()],
                pending={}, ready=True)


@login_required
@permission_required("studios.manage_karne", raise_exception=True)
def karne_export(request, pk, kind):
    course = get_object_or_404(Course, pk=pk)
    if kind not in ("excel", "class", "lists", "staff", "plan", "balance"):
        raise Http404
    p = plan_of(course)
    group = request.GET.get("group", "")
    if group and not course.groups.filter(code=group).exists():
        raise Http404
    names = {u.pk: u.get_full_name() or u.username for u in get_user_model().objects.all()}
    whole = request.GET.get("tum") == "1"  # Flask "Tüm dönem" çıktıları: aynı dönemin bütün stüdyoları
    data = karne_reports.export(p, names, kind, "" if whole else course.studio, "" if whole else group)
    ext = "xlsx" if kind in ("excel", "class") else "pdf"
    return HttpResponse(data, content_type="application/octet-stream",
                        headers={"Content-Disposition": attachment(f"MODULUS_{course.term}_{kind}.{ext}")})


# ------------------------------------------------------------------ teslimler
@login_required
def deliveries_zip(request, pk):
    """Flask /studyo/<cid>/teslimler.zip: yürütücü kendi grubu, koordinatör ve genel koordinatör bütün gruplar."""
    course = get_object_or_404(Course, pk=pk, published_at__isnull=False)
    manage = request.user.is_superuser or course.coordinator_id == request.user.pk or is_general(request.user)
    rows = course.enrollments.filter(group__course=course).select_related("student", "group")
    if manage:
        if request.GET.get("grup"):
            rows = rows.filter(group_id=request.GET["grup"])
    else:
        rows = rows.filter(group__teachers=request.user)
        if not rows.exists():
            raise PermissionDenied
    kinds = [request.GET["tur"]] if request.GET.get("tur") in KINDS else list(KINDS)
    items, index = [], [safe_csv("Grup", "Numara", "Ad soyad", "Teslim", "Dosya", "Boyut", "Teslim zamanı", "SHA-256")]
    works = Delivery.objects.filter(entry__in=rows, kind__in=kinds).exclude(pdf="").select_related(
        "entry__student", "entry__group").order_by("entry__group__code", "entry__student__number", "kind")
    for w in works:
        path = stored_path(w.pdf)
        if not path:
            continue
        e = w.entry
        name = subm.download_name(course.term, course.studio, e.group.code, e.student.number, w.kind)
        arc = f"Grup {e.group.code}/{KINDS[w.kind]}/{name}"
        items.append((arc, path))
        index.append(safe_csv(e.group.code, e.student.number, e.student.name, KINDS[w.kind], arc, w.pdf.size,
                              w.uploaded.strftime("%Y-%m-%d %H:%M:%S") if w.uploaded else "", w.sha256))
    groups = {r.group.code for r in rows}
    one = len(groups) == 1 and not manage
    log(request.user, "teslim arşivi indirildi",
        f"{pk} {next(iter(groups)) if one else 'tüm gruplar'}: {len(items)} dosya")
    fname = f"Teslimler_{subm.term_slug(course.term)}_{subm.studio_tag(course.studio)}" + \
            (f"_Grup_{next(iter(groups))}" if one else "") + ".zip"
    response = StreamingHttpResponse(stg.stream_zip(items, [("Teslim_listesi.csv", "\ufeff" + "\n".join(index))]),
                                     content_type="application/zip")
    response["Content-Disposition"] = attachment(fname)
    return response


@login_required
def files_backup(request):
    """Flask /dosya-yedegi.zip: öğrenci teslimleri ve stüdyo dosyaları; veritabanı ayrı yedeklenir."""
    if not request.user.is_superuser:
        raise PermissionDenied
    rows = [safe_csv("Kaynak", "Numara", "Dönem", "Stüdyo", "Grup", "Tür", "Dosya adı", "Arşivdeki yol", "Boyut",
                     "Tarih", "SHA-256")]
    items = []
    for w in Delivery.objects.exclude(pdf="").select_related("entry__student", "entry__course", "entry__group"):
        e, path = w.entry, stored_path(w.pdf)
        arc = f"teslimler/{w.pdf.name}"
        items.append((arc, path or w.pdf.name))  # yoksa stream_zip EKSIK_DOSYALAR.txt'ye yazar
        code = e.group.code if e.group else ""
        rows.append(safe_csv("öğrenci teslimi", e.student.number, e.course.term, e.course.studio, code, KINDS[w.kind],
                             subm.download_name(e.course.term, e.course.studio, code, e.student.number, w.kind), arc,
                             w.pdf.size if path else "", w.uploaded.strftime("%Y-%m-%d %H:%M:%S") if w.uploaded else "",
                             w.sha256))
    for f in CourseFile.objects.select_related("course"):
        arc = f"dosyalar/{f.stored.name}"
        items.append((arc, stored_path(f.stored) or f.stored.name))
        rows.append(safe_csv("stüdyo dosyası", "", f.course.term, f.course.studio, f.unit, f.category, f.filename, arc,
                             f.size, f.uploaded_at.strftime("%Y-%m-%d %H:%M:%S"), ""))
    for f in LessonFile.objects.select_related("lesson", "student"):
        arc = f"dosyalar/{f.stored.name}"
        items.append((arc, stored_path(f.stored) or f.stored.name))
        rows.append(safe_csv("ders dosyası", f.student.number if f.student else "", f.lesson.term, f.lesson.code, "",
                             f.get_category_display() or "öğrenci çalışması", f.filename, arc, f.size,
                             f.uploaded_at.strftime("%Y-%m-%d %H:%M:%S"), ""))
    log(request.user, "dosya yedeği indirildi", f"{len(items)} dosya")
    note = ("MODULUS dosya yedeği. Bu arşiv öğrenci teslimlerini (teslimler/) ve MiAK / stüdyo dosyalarını "
            "(dosyalar/) içerir. Veritabanını İÇERMEZ: notlar, hesaplar ve kayıtlar için ayrıca "
            "PostgreSQL yedeği (pg_dump) alın. Geri yüklemek için iki klasörü dosya klasörüne kopyalayın.\n")
    response = StreamingHttpResponse(stg.stream_zip(items, [("BENIOKU.txt", note),
                                                            ("Dosya_listesi.csv", "\ufeff" + "\n".join(rows))]),
                                     content_type="application/zip")
    response["Content-Disposition"] = attachment(f"Modulus_dosya_yedegi_{time.strftime('%Y%m%d_%H%M')}.zip")
    return response


# ------------------------------------------------------------------ öğrenci
def student_of(request):
    student = getattr(request.user, "student", None)
    if student is None:
        raise PermissionDenied
    return student


def past_items(student):
    entries = student.enrollment_set.filter(course__closed=True, course__published_at__isnull=False,
                                            group__course_id=F("course_id")).select_related(
        "course", "group").prefetch_related("group__teachers").order_by("-course_id")
    works = {}
    for w in Delivery.objects.filter(entry__in=entries).exclude(pdf=""):
        works.setdefault(w.entry_id, {})[w.kind] = w
    return [dict(e=e, teachers=[t.get_full_name() or t.username for t in e.group.teachers.all()],
                 subs=works.get(e.pk, {}),
                 slots=[(k, label, works.get(e.pk, {}).get(k)) for k, label in KINDS.items()]) for e in entries]


@login_required
def student_past(request, pk=None):
    student = student_of(request)
    items = past_items(student)
    item = None
    if pk is not None:
        item = next((x for x in items if x["e"].pk == pk), None)
        if not item:
            raise Http404
    return render(request, "studios/student_past.html", {"student": student, "items": items, "item": item})


# ------------------------------------------------------------------ genel bakış
@login_required
def overview(request):
    """Flask /genel: stüdyoların durumu, görüş farkları, kritik eksikler ve son hakem kararları (salt izleme)."""
    if not is_general(request.user):
        raise PermissionDenied
    rows, decisions = [], []
    for c in Course.objects.select_related("coordinator").order_by("studio", "pk"):
        hidden = 0 if request.user.is_superuser else blind_pending(c, request.user)
        res = course_results(c) if c.published_at else []
        crit = criteria(c)
        s = service.summary(res, c.pass_mark)
        done = [it for it in res if it["status"] not in ("Eksik", "Devamsız")]
        spreads = [max(o["score"] for o in it["opinions"]) - min(o["score"] for o in it["opinions"]) for it in done]
        crit_low = sum(1 for it in done if any(min(o["levels"][i] for o in it["opinions"]) < 2 for i in crit["critical"]))
        rows.append({"c": c, "s": s, "hidden": hidden, "held": s["count"]["Hakemde"], "decided": s["count"]["Hakem kararı"],
                     "spread": rules.r1(sum(spreads) / len(spreads)) if spreads else None,
                     "big": sum(1 for x in spreads if c.diff_threshold and x >= c.diff_threshold),
                     "crit_low": crit_low, "unassigned": sum(it["unassigned"] for it in res)})
        if not hidden:
            decisions += [(c, it, (it["ops"].get("Moderatör") or {})) for it in res if it["decision"]]
    used = {r["c"].studio for r in rows}
    missing = [balance.title(s) for s in balance.STUDIOS if s not in used]
    return render(request, "studios/overview.html", {"rows": rows, "decisions": list(reversed(decisions[-50:])),
                                                     "missing": missing})


def health(request):
    with connection.cursor() as cur:
        cur.execute("select 1")
    return JsonResponse({"durum": "çalışıyor"})
