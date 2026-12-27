"""Değerlendirme analizi, öğrenci geçmişi ve akademik gelişim haritası (Flask analiz_web.py ve /ogrenci).

Hesaplar Flask `modulus.analysis` ve `modulus.development` fonksiyonlarıdır; veri `flaskish` ile Flask biçimine çevrilir.
Yetki (sunucuda denetlenir):
  Değerlendirme analizi   yönetici ve genel koordinatör: tümü; stüdyo koordinatörü: kendi stüdyosu; yürütücü: yok.
  Gelişim haritası        yönetici ve genel koordinatör: tümü; stüdyo koordinatörü: kendi stüdyosundaki öğrenciler;
                          yürütücü: kendi grubundaki öğrenci, o öğrencinin değerlendirmesi kesinleştikten sonra.
Kullanıcının bir öğrenci için kilitlemediği görüşü varsa o öğrencinin haritası açılmaz; bekleyen bağımsız görüşü
olan stüdyo analize alınmaz.
"""
import json
from collections import defaultdict
from statistics import mean
from urllib.parse import quote, urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from modulus import analysis as an
from modulus import charts, miak, pdfdoc, rules, xlsx
from modulus import db as dbm
from modulus import development as dev
from modulus import submissions as subm
from .flaskish import ROLE, course_results, course_row
from .jury import blind_pending, criteria
from .miak_views import can_review, mode_name, mode_of
from .models import Course, Delivery, Enrollment, Jury, Review, Setting, Student, log

LIMITS_KEY, MIN_N_KEY = "analiz_esikler", "analiz_min_n"


def name_of(user):
    return user.get_full_name() or user.username


def my_studios(user):
    return set(Course.objects.filter(coordinator=user).values_list("studio", flat=True))


def can_view(user, course):
    """Flask can_view: yönetici, stüdyonun koordinatörü (bütün dönemleri) ya da genel koordinatör."""
    return user.is_superuser or can_review(user) or course.studio in my_studios(user)


def analysis_allowed(user):
    return user.is_superuser or can_review(user) or bool(my_studios(user))


# ------------------------------------------------------------------ ayarlar (Flask an.limits / min_n / save_settings)
def setting(key):
    return Setting.objects.filter(key=key).values_list("value", flat=True).first()


def limits():
    try:
        vals = tuple(float(x) for x in setting(LIMITS_KEY).split(","))
        if len(vals) == 3:
            return vals
    except (TypeError, ValueError, AttributeError):
        pass
    return an.DEFAULT_LIMITS


def min_n():
    try:
        return max(1, int(setting(MIN_N_KEY)))
    except (TypeError, ValueError):
        return an.DEFAULT_MIN_N


def save_settings(a, b, c, n, user):
    try:
        vals = [float(str(v).replace(",", ".")) for v in (a, b, c)]
        n = int(n)
    except (TypeError, ValueError):
        raise ValueError("Sınırlar sayı olmalı.") from None
    if not (0 < vals[0] < vals[1] < vals[2] <= 100) or not 1 <= n <= 100:
        raise ValueError("Sınırlar 0 ile 100 arasında ve küçükten büyüğe olmalı; asgari proje sayısı 1–100.")
    old = (limits(), min_n())
    Setting.objects.update_or_create(key=LIMITS_KEY, defaults={"value": ",".join(f"{v:g}" for v in vals)})
    Setting.objects.update_or_create(key=MIN_N_KEY, defaults={"value": str(n)})
    log(user, "analiz renk sınırları", f"{old} → {tuple(vals)}, en az {n} proje")


# ------------------------------------------------------------------ analiz
def group_teachers(course):
    """Flask an.group_teachers: grup → [(kullanıcı, ad)] ada göre."""
    out = defaultdict(list)
    for gr in course.groups.prefetch_related("teachers"):
        for u in gr.teachers.all():
            out[gr.pk].append((u.pk, name_of(u)))
    for v in out.values():
        v.sort(key=lambda x: x[1])
    return out


def collect(user, args):
    visible, hidden = [], 0
    for c in Course.objects.order_by("pk"):
        if not can_view(user, c):
            continue
        if blind_pending(c, user):
            hidden += 1
            continue
        visible.append(c)
    courses = visible
    parts = {c.pk: dbm.term_parts(c.term) for c in courses}
    years = sorted({p["year"] for p in parts.values() if p["year"]}, reverse=True)
    seasons = [s for s in ("Güz", "Bahar", "Yaz") if any(p["season"] == s for p in parts.values())]
    studios = sorted({c.studio for c in courses}, key=miak._roman)
    f = {k: args.get(k, "") for k in ("yil", "donem", "studyo", "grup", "hoca")}
    if not any(f.values()) and courses and "tum" not in args:
        open_ = [c for c in courses if not c.closed] or courses
        latest = max(open_, key=lambda c: parts[c.pk]["sort"])
        f["yil"], f["donem"] = parts[latest.pk]["year"], parts[latest.pk]["season"]
    sel = [c for c in courses
           if (not f["yil"] or parts[c.pk]["year"] == f["yil"])
           and (not f["donem"] or parts[c.pk]["season"] == f["donem"])
           and (not f["studyo"] or c.studio == f["studyo"])]
    cache, teachers_of = {}, {}

    def teachers(c):
        if c.pk not in teachers_of:
            teachers_of[c.pk] = group_teachers(c)
        return teachers_of[c.pk]

    def rows_of(c):
        if c.pk not in cache:
            cache[c.pk] = an.project_rows(None, course_row(c), course_results(c), teachers(c))
        return cache[c.pk]

    hoca = int(f["hoca"]) if f["hoca"].isdigit() else None
    keep = lambda r: (not f["grup"] or r["group"] == f["grup"]) and (hoca is None or hoca in r["team"])
    rows = [r for c in sel for r in rows_of(c) if keep(r)]
    teacher_opts, group_opts = {}, set()
    for c in sel:
        for ts in teachers(c).values():
            for uid, name in ts:
                teacher_opts[uid] = name
        group_opts |= set(c.groups.values_list("code", flat=True))
    # Dönemsel karşılaştırma: dönem filtresi uygulanmaz.
    trend_courses = [c for c in courses if not f["studyo"] or c.studio == f["studyo"]]
    trend_rows = [r for c in trend_courses for r in rows_of(c) if keep(r)] if (hoca or f["studyo"] or f["grup"]) \
        else [r for c in courses for r in rows_of(c)]
    lim, need = limits(), min_n()
    return {"f": f, "years": years, "seasons": seasons, "studios": studios, "groups": sorted(group_opts),
            "teachers": sorted(teacher_opts.items(), key=lambda x: x[1]), "hidden": hidden,
            "courses": sel, "rows": rows, "summary": an.stats(rows),
            "group_rows": an.group_table(rows, lim, need, len({r["course_id"] for r in rows}) > 1),
            "teacher_rows": an.teacher_table(rows, lim, need), "crit_rows": an.criteria_table(rows),
            "trend": an.trend(trend_rows), "trend_label": (teacher_opts.get(hoca) if hoca else
                                                           f"Stüdyo {f['studyo']}" if f["studyo"] else
                                                           "Görülebilen bütün stüdyolar"),
            "lim": lim, "need": need, "incomplete": sum(1 for r in rows if not r["comparable"]),
            "missing_ext": sum(1 for r in rows if r["missing_ext"])}


def filter_label(data):
    f = data["f"]
    parts = [f"{f['yil']} {f['donem']}".strip() or "Bütün dönemler",
             f"Stüdyo {f['studyo']}" if f["studyo"] else "bütün stüdyolar"]
    if f["grup"]:
        parts.append(f"Grup {f['grup']}")
    if f["hoca"]:
        parts.append(dict(data["teachers"]).get(int(f["hoca"]), "") if f["hoca"].isdigit() else "")
    return " · ".join(p for p in parts if p)


def require_analysis(user):
    if not analysis_allowed(user):
        raise PermissionDenied


def attachment(response, name):
    response["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(name)}"
    return response


@login_required
@require_http_methods(["GET", "POST"])
def analysis_page(request):
    require_analysis(request.user)
    if request.method == "POST":
        if not request.user.is_superuser:
            raise PermissionDenied
        p = request.POST
        try:
            save_settings(p.get("a"), p.get("b"), p.get("c"), p.get("n"), request.user)
            messages.success(request, "Renk sınırları kaydedildi.")
        except ValueError as exc:
            messages.error(request, str(exc))
        query = request.GET.urlencode()
        return redirect(reverse("analysis") + (f"?{query}" if query else ""))
    data = collect(request.user, request.GET)
    bars = charts.diverging([{"label": r["label"] + (" (ortak)" if r["joint"] else ""), "value": r["diff"],
                              "color": r["color"], "note": f"Yetersiz veri ({r['n']} proje)"}
                             for r in data["group_rows"]], "Grup başına ortalama fark (ekip − bağımsız)")
    tr = data["trend"]
    trend_chart = ref_chart = None
    if tr:
        vals = [v for t in tr for v in (t["diff"], t["abs"]) if v is not None]
        top = max([abs(v) for v in vals] + [10])
        top = (int(top / 5) + 1) * 5
        trend_chart = charts.lines([t["term"] for t in tr], [
            {"name": "Ortalama fark", "values": [t["diff"] for t in tr]},
            {"name": "Ortalama mutlak fark", "values": [t["abs"] for t in tr], "dash": True}],
            "Dönemlere göre değerlendirme farkı", -top, top, 5 if top <= 20 else 10, zero=True)
        ref_chart = charts.lines([t["term"] for t in tr], [
            {"name": "Hakeme yönlendirme (%)", "values": [t["referred_pct"] for t in tr]}],
            "Dönemlere göre hakeme yönlendirme oranı", 0, 100, 25)
    query = urlencode({k: v for k, v in data["f"].items() if v})
    return render(request, "studios/analysis.html", {
        "d": data, "bars": bars, "trend_chart": trend_chart, "ref_chart": ref_chart, "query": query,
        "label": filter_label(data), "lim": [f"{x:g}" for x in data["lim"]]})


@login_required
def analysis_xlsx(request):
    require_analysis(request.user)
    data = collect(request.user, request.GET)
    sheets = an.export_rows(data["group_rows"], data["teacher_rows"], data["crit_rows"], data["summary"],
                            data["trend"], data["lim"], data["need"])
    sheets[0][1].insert(1, ["Kapsam", filter_label(data)])
    return attachment(HttpResponse(xlsx.make_book(sheets), content_type="application/vnd.openxmlformats-"
                                   "officedocument.spreadsheetml.sheet"), "Degerlendirme_analizi.xlsx")


@login_required
def analysis_pdf(request):
    require_analysis(request.user)
    data = collect(request.user, request.GET)
    return attachment(HttpResponse(analysis_report(data, filter_label(data)), content_type="application/pdf"),
                      "Degerlendirme_analizi.pdf")


def analysis_report(data, label):
    """Flask analysis_report ile aynı sayfa düzeni."""
    W, H = pdfdoc.A4_LANDSCAPE
    doc = pdfdoc.Doc(pdfdoc.A4_LANDSCAPE, title="Değerlendirme analizi")
    n1 = lambda v, s=False: "—" if v is None else (f"{v:+.1f}" if s else f"{v:.1f}").replace(".", ",")
    fills = {"yesil": "#DDEFE3", "sari": "#FFF1C2", "turuncu": "#FBDCC4", "kirmizi": "#F5CFCA", "yetersiz": "#ECEAE4"}

    def page():
        p = doc.page()
        p.rect(0, H - 40, W, 40, fill="#16181D")
        p.text(36, H - 26, "MODULUS · Değerlendirme tutarlılığı analizi", 12, True, "#F4F2EC")
        p.text(W - 36, H - 26, label, 9, False, "#F4F2EC", align="right")
        p.text(36, 20, "Renkler inceleme kolaylığı içindir; öğretim elemanı başarısı ya da performans sıralaması "
                       "değildir. Analiz notları değiştirmez.", 7.5, False, "#5B5F68")
        p.text(W - 36, 20, str(len(doc.pages)), 8, False, "#5B5F68", align="right")
        return p

    p = page()
    s = data["summary"]
    y = H - 70
    cards = [("Karşılaştırılabilir proje", str(s["n"])), ("Ortalama işaretli fark", n1(s["diff"], True)),
             ("Ortalama mutlak fark", n1(s["abs"])),
             (f"{an.LARGE_DIFF:g} puandan fazla fark", f"{s['large']} · %{n1(s['large_pct'])}"),
             ("Bağımsız jüriler arası fark", n1(s["ext_gap"])),
             ("Hakeme yönlendirilen", f"{s['referred']} · %{n1(s['referred_pct'])}")]
    cw = (W - 72 - 50) / 6
    for i, (lab, val) in enumerate(cards):
        x = 36 + i * (cw + 10)
        p.rect(x, y - 50, cw, 50, stroke="#D5D1C6")
        p.text(x + 8, y - 16, pdfdoc.fit(lab, cw - 16, 7.5), 7.5, False, "#5B5F68")
        p.text(x + 8, y - 40, val, 16, True)
    y -= 74
    p.text(36, y, "Grup bazlı karşılaştırma (aynı projelerde ekip puanı − bağımsız jüri ortalaması)", 11, True)
    rows = [[g_["label"], g_["teachers"] + (" (ortak)" if g_["joint"] else ""), g_["n"], n1(g_["physical"]),
             n1(g_["ext"]), n1(g_["diff"], True) if g_["color"] != "yetersiz" else "Yetersiz veri",
             n1(g_["abs"])] for g_ in data["group_rows"]]
    colors = [g_["color"] for g_ in data["group_rows"]]
    p, y = pdfdoc.table(doc, p, 36, y - 8, [("Grup", 90, "left"), ("Yürütücü", 250, "left"),
                                           ("Proje", 50, "right"), ("Ekip puanı", 90, "right"),
                                           ("Bağımsız jüri", 90, "right"), ("Ortalama fark", 100, "right"),
                                           ("Mutlak fark", 100, "right")], rows, size=8.5,
                        fills=lambda ri, ci: fills[colors[ri]] if ci == 5 else None, new_page=page)
    y -= 24
    if y < 160:
        p, y = page(), H - 70
    p.text(36, y, "Bireysel yürütücü analizi (yürütücünün kendi notu − bağımsız jüri ortalaması)", 11, True)
    rows = [[t["label"], "Ortak değerlendirme" if t["joint"] else "Bireysel", n1(t["own"]), n1(t["ext"]),
             n1(t["own_diff"], True) if t["color"] != "yetersiz" else "Yetersiz veri", t["n"]]
            for t in data["teacher_rows"]]
    colors2 = [t["color"] for t in data["teacher_rows"]]
    p, y = pdfdoc.table(doc, p, 36, y - 8, [("Yürütücü / ekip", 250, "left"), ("Tür", 130, "left"),
                                           ("Kendi değerlendirmesi", 110, "right"),
                                           ("Bağımsız jüri", 100, "right"), ("Fark", 90, "right"),
                                           ("Proje", 60, "right")], rows, size=8.5,
                        fills=lambda ri, ci: fills[colors2[ri]] if ci == 4 else None, new_page=page)
    for c in data["crit_rows"]:
        p = page()
        p.text(36, H - 70, f"Ölçüt bazında karşılaştırma · {c['term']} · Stüdyo {c['studio']} ({c['n']} proje, 0–4)",
               11, True)
        rows = [[x["label"], n1(x["physical"]), n1(x["ext"]), n1(x["diff"], True)] for x in c["criteria"]]
        pdfdoc.table(doc, p, 36, H - 80, [("Ölçüt", 260, "left"), ("Ekip puanı", 120, "right"),
                                         ("Bağımsız jüri", 120, "right"), ("Fark", 100, "right")], rows, size=9)
    if data["trend"]:
        p = page()
        p.text(36, H - 70, f"Dönemsel karşılaştırma · {data['trend_label']}", 11, True)
        rows = [[t["term"], n1(t["diff"], True), n1(t["abs"]), "—" if t["referred_pct"] is None else
                 f"%{n1(t['referred_pct'])}", t["n"]] for t in data["trend"]]
        pdfdoc.table(doc, p, 36, H - 80, [("Dönem", 200, "left"), ("Ortalama fark", 120, "right"),
                                         ("Mutlak fark", 120, "right"), ("Hakeme yönlendirme", 130, "right"),
                                         ("Karşılaştırılan proje", 140, "right")], rows, size=9)
    return doc.bytes()


# ------------------------------------------------------------------ öğrenci geçmişi ve gelişim
def panels_for(entries):
    return (Jury.objects.filter(entry__in=entries)
            .select_related("entry__student", "entry__group", "entry__course")
            .prefetch_related("guest_entries__guest", "entry__group__guests", "reviews__reviewer", "entry__course__juryguest_set").order_by("entry_id"))


def student_history(student):
    """Flask service.student_history: etkin kayıtlar, stüdyo sırasıyla; her biri Flask course_results biçiminde.
    shortcut: jüri kaydı olmayan (kesinleşmemiş dağıtım) kayıt gösterilmez; Flask "Eksik" satırı gösterir."""
    entries = Enrollment.objects.filter(student=student).select_related("course").order_by("course_id")
    items = {}
    for panel in panels_for(entries):
        items[panel.entry_id] = course_results(panel.entry.course, [panel])[0]
    hist = []
    for e in entries:
        item = items.get(e.pk)
        if not item:
            continue
        crit = criteria(e.course)
        done = [o for o in item["opinions"] if o["levels"]]
        per = [round(mean(o["levels"][i] for o in done), 1) if done else None for i in range(len(crit["labels"]))]
        hist.append({"course": course_row(e.course), "obj": e.course, "item": item, "labels": crit["labels"],
                     "per": per})
    return hist


def pending_for_student(user, student):
    """Kullanıcının bu öğrenci için kilitlemediği görüş/karar sayısı (yürütücü ekip, bağımsız jüri, hakem)."""
    base = Review.objects.filter(jury__entry__student=student, jury__entry__inactive=False)
    open_ = base.filter(jury__entry__absent=False, locked__isnull=True).filter(
        Q(role__in=("first", "second"), reviewer=user) | Q(role="team", jury__entry__group__teachers=user))
    return open_.distinct().count() + base.filter(role="referee", reviewer=user, jury__final__isnull=True).count()


def dev_access(user, student):
    """(görebilir mi, ayrıntılı görüşler, açıklama, görünür stüdyolar: None hepsi)."""
    if user.is_superuser:
        return True, True, "", None
    if pending_for_student(user, student):
        return False, False, ("Bu öğrenci için kilitlemediğiniz bir değerlendirmeniz var. Ön yargı oluşmaması için "
                              "gelişim haritası değerlendirmeniz kesinleşince açılır."), None
    if can_review(user):
        return True, True, "", None
    entries = Enrollment.objects.filter(student=student)
    mine = my_studios(user)
    if mine and entries.filter(course__studio__in=mine).exists():
        return True, True, "", mine
    taught = list(entries.filter(group__teachers=user).distinct())
    if not taught:
        return False, False, "", None
    items = {p.entry_id: course_results(p.entry.course, [p])[0] for p in panels_for(taught)}
    for e in taught:
        if not e.absent and (e.pk not in items or items[e.pk]["final"] is None):
            return False, False, "Gelişim haritası, öğrencinin bu dönemki değerlendirmesi kesinleştikten sonra açılır.", None
    return True, False, "", None


def lvl(v):
    """Flask fmt_level."""
    if v is None:
        return "–"
    return f"{v:g}" if float(v).is_integer() else f"{v:.2f}".rstrip("0")


def dev_build(user, student, detail, visible, hist=None):
    hist = student_history(student) if hist is None else hist
    approved = {}
    for h in hist:
        last = h["obj"].miak_history.first()
        approved[h["obj"].pk] = bool(last and last.action == "approve")
    subs = defaultdict(dict)
    for d in Delivery.objects.filter(entry__student=student).exclude(pdf=""):
        subs[d.entry_id][d.kind] = d
    st = {"id": student.pk, "number": student.number, "name": student.name}
    return dev.assemble(st, hist, approved, subs, detail, visible)


def dev_context(user, data, args):
    code = args.get("y") or (data["codes"][0] if data["codes"] else "")
    chart = None
    if code in data["codes"]:
        xs, vs = dev.series(data, code)
        if xs:
            chart = charts.lines(xs, [{"name": miak.label(code), "values": vs}], f"{miak.label(code)} gelişimi",
                                 0, 4, 1, fmt=lambda v: f"{v:g}".replace(".", ","))
    managed = {c.pk for c in Course.objects.filter(coordinator=user)}
    taught = set(Enrollment.objects.filter(student_id=data["student"]["id"], group__teachers=user)
                 .values_list("pk", flat=True))
    see_all = user.is_superuser or can_review(user)
    rows = []
    for r in data["rows"]:
        cells = []
        for cell in r["cells"]:
            shown = [(a["entry"]["eid"], f"{a['entry']['term']} · STD {a['entry']['studio']}"
                      + (" · Not kesinleşmedi" if a["value"] is None else ""), dev.fmt(a["value"]))
                     for a in cell["attempts"]] if cell["attempts"] and cell["value"] is not None else []
            cells.append({"band": cell["band"], "why": cell["why"], "shown": shown})
        rows.append({"label": r["label"], "cells": cells})
    entries = []
    for en in data["entries"]:
        can = see_all or en["course"]["id"] in managed or en["eid"] in taught
        links = [(lab, reverse("download", args=[en["eid"], k]) if can else None)
                 for k, lab in subm.KINDS.items() if k in en["subs"]]
        detail_rows = []
        if en["per"]:
            for i, lab in enumerate(en["labels"]):
                detail_rows.append({"label": lab, "codes": ", ".join(c for c, idx in en["mapped"].items() if i in idx),
                                    "ops": [lvl(lv[i]) if lv else "—" for _, lv in en["ops"]],
                                    "per": dev.fmt(en["per"][i])})
        entries.append(dict(en, links=links, detail_rows=detail_rows,
                            outcome_text=" · ".join(f"{c} = {dev.fmt(v)}" for c, v in en["outcomes"].items()),
                            chip=en["status"] if en["status"] in ("Tamam", "Hakemde", "Eksik") else "karar",
                            repeat=en["studio"] in data["repeated"]))
    return {"dv": data, "dv_code": code, "dv_chart": chart, "dv_rows": rows, "dv_entries": entries,
            "dv_codes": [(c, miak.label(c)) for c in data["codes"]], "bands": dev.BANDS,
            "below": [(b["entry"]["term"], b["entry"]["studio"], b["label"], dev.fmt(b["value"])) for b in data["below"]],
            "threshold": miak.THRESHOLD}


def dev_data(request, number):
    student = get_object_or_404(Student, number=number)
    ok, detail, msg, visible = dev_access(request.user, student)
    if not ok:
        if msg:
            return None, msg
        raise PermissionDenied
    return dev_build(request.user, student, detail, visible), ""


def closed_page(request, msg):
    return render(request, "studios/message.html", {"title": "Gelişim haritası kapalı", "text": msg}, status=403)


def staff_only(user):
    if hasattr(user, "student"):
        raise PermissionDenied


@login_required
def development_page(request, number):
    staff_only(request.user)
    data, msg = dev_data(request, number)
    if data is None:
        return closed_page(request, msg)
    return render(request, "studios/gelisim.html", dev_context(request.user, data, request.GET))


@login_required
def development_pdf(request, number):
    staff_only(request.user)
    data, msg = dev_data(request, number)
    if data is None:
        return closed_page(request, msg)
    viewer = f"{name_of(request.user)} · {mode_name(mode_of(request.user))}"
    log(request.user, "gelişim raporu indirildi", number)
    return attachment(HttpResponse(dev.pdf_report(data, viewer), content_type="application/pdf"),
                      f"Akademik_gelisim_{number}.pdf")


@login_required
def student_page(request):
    """Flask /ogrenci: öğrencinin bütün stüdyolardaki görüşleri, notları, MiAK karnesi ve gelişim haritası."""
    staff_only(request.user)
    no = request.GET.get("no", "").strip()
    student = Student.objects.filter(number=no).first() if no else None
    ctx = {"no": no, "st": student, "hits": None, "threshold": miak.THRESHOLD}
    if no and not student:
        ctx["hits"] = list(Student.objects.filter(Q(number__icontains=no) | Q(name__icontains=no))[:20])
        return render(request, "studios/student_history.html", ctx)
    if not student:
        return render(request, "studios/student_history.html", ctx)
    full = student_history(student)
    hist = [h for h in full if can_view(request.user, h["obj"]) and not blind_pending(h["obj"], request.user)]
    if len(full) - len(hist):
        messages.info(request, f"Yetkiniz dışındaki {len(full) - len(hist)} stüdyo kaydı gösterilmiyor.")
    ok, detail, msg, visible = dev_access(request.user, student)
    ctx["count"] = len(hist)
    if not ok and msg:
        ctx["blocked"] = msg
        return render(request, "studios/student_history.html", ctx)
    if ok:
        ctx.update(dev_context(request.user, dev_build(request.user, student, detail, visible, full), request.GET))
    else:
        ctx["dev_blocked"] = "Bu öğrencinin gelişim haritasını görme yetkiniz yok."
    card = defaultdict(list)
    for h in hist:
        last = h["obj"].miak_history.first()
        if last and last.action == "approve":
            for code, level in miak.student_outcomes(criteria(h["obj"]), h["item"]).items():
                card[code].append((h["obj"], lvl(level), level >= miak.THRESHOLD))
    names = {v: k for k, v in ROLE.items()}
    sections = []
    for h in hist:
        it = h["item"]
        ops = []
        for k in ("Ekip", "Dış 1", "Dış 2", "Moderatör"):
            r = it["ops"].get(k)
            if r and r["locked_at"]:
                ops.append({"role": Review.ROLES[names[k]], "levels": [lvl(v) for v in json.loads(r["levels"])],
                            "score": "–" if r["score"] is None else rules.r1(r["score"]),
                            "panel": [f"{m['name']} {'–' if m['score'] is None else rules.r1(m['score'])}"
                                      for m in it["panel"]] if k == "Ekip" and len(it["panel"]) > 1 else []})
        sections.append({"h": h, "it": it, "ops": ops, "per": ["–" if v is None else v for v in h["per"]]})
    ctx.update({"card": [(miak.label(c), card[c]) for c in miak.OUTCOMES if c in card], "sections": sections})
    return render(request, "studios/student_history.html", ctx)
