"""Dönem sonu öğrenci anketleri.

Anket sorumlusu soruları yapıştırır, açar ve kapatır; yalnızca katılım sayısını görür. Cevapları yalnızca sistem
yöneticisi, anket kapandıktan sonra ve stüdyoda en az MIN_ANSWERS cevap varsa görür. Katılım ile cevap ayrı tutulur.
"""
import random
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from modulus import miak
from modulus.db import term_parts
from .jury import criteria
from .models import Course, Enrollment, Survey, SurveyAnswer, SurveyDone, log

MIN_ANSWERS = 5  # daha az cevapta kimin ne yazdığı tahmin edilebilir
MAX_QUESTIONS, MAX_TEXTS = 40, 5
SCALE = ((5, "Kesinlikle katılıyorum"), (4, "Katılıyorum"), (3, "Kararsızım"), (2, "Katılmıyorum"),
         (1, "Kesinlikle katılmıyorum"), (0, "Fikrim yok"))
SAMPLE = """Stüdyonun amacı ve beklentileri dönem başında açıktı.
Proje konusu öğrenmeme katkı sağladı.
Kritikler projemi geliştirmeme yardımcı oldu.
Değerlendirme ölçütlerini önceden biliyordum.
Stüdyo için ayrılan süre yeterliydi."""
STATES = {"draft": "Taslak", "open": "Açık", "closed": "Kapalı"}

officer = permission_required("studios.manage_surveys", raise_exception=True)


# ------------------------------------------------------------------ hazırlama
def lines(text, limit, what):
    """Word ya da Excel'den yapıştırılan metin: her satır bir soru; baştaki numara ve madde işareti atılır."""
    out = []
    for line in text.splitlines():
        line = " ".join(re.sub(r"^\s*(?:\d{1,2}\s*[.)]|[-•*–])\s*", "", line).split())
        if line and line not in out:
            out.append(line)
    if len(out) > limit:
        raise ValueError(f"En fazla {limit} {what} yazabilirsiniz.")
    if any(len(x) > 300 for x in out):
        raise ValueError("Bir soru en fazla 300 karakter olabilir. Her soruyu ayrı satıra yazın.")
    return out


def available(term):
    """Dönemin kesinleşmiş stüdyoları."""
    return Course.objects.filter(term=term, published_at__isnull=False).order_by("studio")


def terms():
    found = Course.objects.filter(published_at__isnull=False).order_by().values_list("term", flat=True).distinct()
    return sorted(found, key=lambda t: term_parts(t)["sort"], reverse=True)


def people(survey):
    return Enrollment.objects.filter(course__in=survey.courses.all(), absent=False, group__isnull=False)


def codes_of(survey, course):
    if survey.opened_at:
        return survey.codes.get(str(course.pk), [])
    return miak.course_codes(criteria(course)) if survey.outcomes else []


@login_required
@officer
@require_http_methods(["GET", "POST"])
def index(request):
    if request.method == "POST":
        source = Survey.objects.filter(pk=request.POST["source"]).first() if request.POST.get("source", "").isdecimal() else None
        term, title = request.POST.get("term", ""), " ".join(request.POST.get("title", "").split())[:150]
        if term not in terms() or not title:
            messages.error(request, "Anketin adını yazın ve dönemi seçin.")
            return redirect("surveys")
        survey = Survey.objects.create(
            title=title, term=term, intro=source.intro if source else "", outcomes=source.outcomes if source else True,
            questions=source.questions if source else SAMPLE.splitlines(), texts=source.texts if source else [])
        survey.courses.set(available(term))
        messages.success(request, "Taslak hazır. Soruları düzenleyip anketi açın.")
        return redirect("survey", pk=survey.pk)
    rows = list(Survey.objects.annotate(n=Count("done")))
    for s in rows:
        s.label = STATES[s.state]
    return render(request, "studios/surveys.html", {"rows": rows, "terms": terms()})


@login_required
@officer
@require_http_methods(["GET", "POST"])
def page(request, pk):
    survey, error = get_object_or_404(Survey, pk=pk), ""
    if request.method == "POST":
        try:
            with transaction.atomic():
                survey = Survey.objects.select_for_update().get(pk=pk)
                target = change(request, survey)
            return redirect(target)
        except ValueError as exc:
            error = str(exc)
            survey.refresh_from_db()
    chosen = set(survey.courses.values_list("pk", flat=True))
    total = dict(people(survey).order_by().values_list("course").annotate(Count("pk")))
    done = dict(survey.done.order_by().values_list("entry__course").annotate(Count("pk")))
    courses = [dict(c=c, on=c.pk in chosen, total=total.get(c.pk, 0), done=done.get(c.pk, 0),
                    codes=[miak.OUTCOMES[x]["name"] for x in codes_of(survey, c) if x in miak.OUTCOMES])
               for c in (available(survey.term) if survey.state == "draft" else survey.courses.order_by("studio"))]
    data = request.POST if error and "questions" in request.POST else {}
    return render(request, "studios/survey.html", {
        "survey": survey, "error": error, "courses": courses, "label": STATES[survey.state], "scale": SCALE,
        "questions": data.get("questions", "\n".join(survey.questions)), "texts": data.get("texts", "\n".join(survey.texts)),
        "intro": data.get("intro", survey.intro), "title": data.get("title", survey.title),
        "total": sum(x["total"] for x in courses if x["on"]), "done": sum(done.values()), "minimum": MIN_ANSWERS,
        "link": request.build_absolute_uri(reverse("survey_fill", args=[pk]))}, status=422 if error else 200)


def change(request, survey):
    data, act, here = request.POST, request.POST.get("act"), reverse("survey", args=[survey.pk])
    if act in ("save", "open"):
        if survey.state != "draft":
            raise ValueError("Açılmış anket değiştirilemez. Yeni anket hazırlayabilirsiniz.")
        title = " ".join(data.get("title", "").split())[:150]
        if not title:
            raise ValueError("Anketin adını yazın.")
        survey.title, survey.intro = title, data.get("intro", "").strip()[:1000]
        survey.questions = lines(data.get("questions", ""), MAX_QUESTIONS, "puanlanan soru")
        survey.texts = lines(data.get("texts", ""), MAX_TEXTS, "yazılı soru")
        survey.outcomes = data.get("outcomes") == "1"
        picked = [c for c in available(survey.term) if str(c.pk) in data.getlist("course")]
        survey.courses.set(picked)
        if act == "open":
            if not picked or not people(survey).exists():
                raise ValueError("Öğrencisi olan en az bir stüdyo seçin.")
            survey.codes = {str(c.pk): codes_of(survey, c) for c in picked}
            empty = [str(c) for c in picked if not (survey.questions or survey.texts or survey.codes[str(c.pk)])]
            if empty:
                raise ValueError(f"Sorusu olmayan stüdyo var: {', '.join(empty)}.")
            survey.opened_at = timezone.now()
        survey.save()
        messages.success(request, "Anket açıldı. Öğrenciler panellerinde görüyor." if act == "open" else "Taslak kaydedildi.")
        return here
    if act == "close" and survey.state == "open":
        survey.closed_at = timezone.now()
        survey.save(update_fields=["closed_at"])
        # Cevaplar karışık sırayla yeniden yazılır: veritabanındaki sıra da katılım sırasını göstermez.
        rows = list(survey.answers.all())
        random.SystemRandom().shuffle(rows)
        survey.answers.all().delete()
        SurveyAnswer.objects.bulk_create([SurveyAnswer(survey=survey, course_id=r.course_id, data=r.data) for r in rows])
        messages.success(request, "Anket kapatıldı. Sonuçları sistem yöneticisi görebilir.")
        return here
    if act == "delete" and survey.state == "draft":
        survey.delete()
        messages.success(request, "Taslak silindi.")
        return reverse("surveys")
    raise ValueError("Anketin durumu değişti. Sayfayı yenileyin.")


# ------------------------------------------------------------------ öğrenci
def entry_for(survey, student):
    return people(survey).filter(student=student).select_related("course").first()


def open_for(student):
    """Öğrenci panelindeki açık anketler: [(anket, katıldı mı)]."""
    rows = Survey.objects.filter(opened_at__isnull=False, closed_at__isnull=True, courses__enrollments__student=student).distinct()
    out = []
    for s in rows:
        entry = entry_for(s, student)
        if entry:
            out.append((s, s.done.filter(entry=entry).exists()))
    return out


def read_answer(data, survey, codes):
    def level(name):
        value = data.get(name, "")
        if value not in ("0", "1", "2", "3", "4", "5"):
            raise ValueError("Puanlanan bütün soruları işaretleyin. Kararsızsanız “Fikrim yok” seçebilirsiniz.")
        return int(value) or None
    return {"outcomes": {c: level(f"o{i}") for i, c in enumerate(codes)},
            "scale": [level(f"q{i}") for i in range(len(survey.questions))],
            "texts": [data.get(f"t{i}", "").replace("\x00", "").strip()[:2000] for i in range(len(survey.texts))]}


@login_required
@require_http_methods(["GET", "POST"])
def fill(request, pk):
    survey = get_object_or_404(Survey, pk=pk, opened_at__isnull=False)
    student = getattr(request.user, "student", None)
    if student is None:
        return render(request, "studios/message.html", {
            "title": survey.title, "text": "Bu bağlantı öğrenciler içindir. Öğrenciler kendi numarası ve şifresiyle girer."})
    entry = entry_for(survey, student)
    if entry is None:
        raise Http404
    codes, error = codes_of(survey, entry.course), ""
    if request.method == "POST":
        try:
            answer = read_answer(request.POST, survey, codes)
            with transaction.atomic():
                if Survey.objects.select_for_update().get(pk=pk).state != "open":
                    raise ValueError("Bu anket kapandı.")
                if not SurveyDone.objects.get_or_create(survey=survey, entry=entry)[1]:
                    raise ValueError("Bu ankete zaten katıldınız.")
                SurveyAnswer.objects.create(survey=survey, course=entry.course, data=answer)
            messages.success(request, "Teşekkürler, cevaplarınız adsız olarak kaydedildi.")
            return redirect("home")
        except ValueError as exc:
            error = str(exc)
    done = survey.done.filter(entry=entry).exists()
    if survey.state != "open" or done:
        return render(request, "studios/message.html", {
            "title": survey.title, "text": "Bu ankete katıldınız. Teşekkürler." if done else "Bu anket kapandı."})

    def row(name, text):
        return dict(name=name, text=text, value=request.POST.get(name, ""))
    return render(request, "studios/survey_fill.html", {
        "survey": survey, "course": entry.course, "error": error, "scale": [(str(n), t) for n, t in SCALE],
        "outcomes": [row(f"o{i}", miak.OUTCOMES[c]["name"]) for i, c in enumerate(codes)],
        "questions": [row(f"q{i}", q) for i, q in enumerate(survey.questions)],
        "texts": [row(f"t{i}", q) for i, q in enumerate(survey.texts)]}, status=422 if error else 200)


# ------------------------------------------------------------------ sonuç
def summary(values):
    """Ortalama ve olumlu (4–5) oranı; "Fikrim yok" sayılmaz."""
    values = [v for v in values if v]
    if not values:
        return None
    return dict(n=len(values), mean=round(sum(values) / len(values), 1), good=round(100 * sum(v >= 4 for v in values) / len(values)))


def report(survey):
    """Az cevaplı stüdyo hem kendi sütununda hem toplamda gizlidir; farktan geri hesaplanamaz."""
    by, total = {}, dict(people(survey).order_by().values_list("course").annotate(Count("pk")))
    for a in survey.answers.all():
        by.setdefault(a.course_id, []).append(a.data)
    courses = list(survey.courses.order_by("studio"))
    shown = [c for c in courses if len(by.get(c.pk, [])) >= MIN_ANSWERS]

    def line(text, get):
        cells = [[get(d) for d in by[c.pk]] for c in shown]
        return dict(text=text, cells=[summary(x) for x in cells], all=summary([v for x in cells for v in x]))
    used = {c for s in shown for c in survey.codes.get(str(s.pk), [])}
    return dict(
        courses=shown, hidden=[(c, len(by.get(c.pk, []))) for c in courses if c not in shown],
        counts=[(c, len(by[c.pk]), total.get(c.pk, 0)) for c in shown],
        outcomes=[line(f"{c} {o['name']}", lambda d, c=c: d["outcomes"].get(c)) for c, o in miak.OUTCOMES.items() if c in used],
        questions=[line(q, lambda d, i=i: d["scale"][i]) for i, q in enumerate(survey.questions)],
        texts=[dict(text=q, groups=[(c, [d["texts"][i] for d in by[c.pk] if d["texts"][i]]) for c in shown])
               for i, q in enumerate(survey.texts)])


@login_required
def results(request, pk):
    if not request.user.is_superuser:
        raise PermissionDenied
    survey = get_object_or_404(Survey, pk=pk)
    if survey.state != "closed":
        messages.error(request, "Sonuçlar anket kapanınca açılır.")
        return redirect("survey", pk=pk)
    data = report(survey)
    if request.GET.get("csv") == "1":
        return export(request, survey, data)
    return render(request, "studios/survey_results.html", {"survey": survey, "minimum": MIN_ANSWERS, **data})


def export(request, survey, data):
    from .exports import attachment, safe_csv
    number = lambda x, k: str(x[k]).replace(".", ",") if x else ""
    out = [safe_csv("Soru", *(f"{c.title} {k}" for c in data["courses"] for k in ("ortalama", "olumlu %")), "Toplam ortalama", "Toplam olumlu %")]
    for r in data["outcomes"] + data["questions"]:
        out.append(safe_csv(r["text"], *(number(x, k) for x in (*r["cells"], r["all"]) for k in ("mean", "good"))))
    for t in data["texts"]:
        out += ["", safe_csv(t["text"])]
        out += [safe_csv(c.title, " ".join(x.split())) for c, rows in t["groups"] for x in rows]
    log(request.user, "anket sonucu indirildi", str(survey))
    response = HttpResponse("\ufeff" + "\n".join(out), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = attachment(f"Anket_{survey.term}.csv")
    return response
