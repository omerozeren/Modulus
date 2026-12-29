"""Stüdyo dışındaki lisans ve lisansüstü dersler: anabilim dalları, Excel ile ders ekleme, hocanın MİAK bilgileri,
örnek çalışmalar ve öğrenci teslim bağlantısı.

Yetki: sistem yöneticisi anabilim dalını ve koordinatörünü belirler. Koordinatör kendi dalının derslerini ekler ve
hocalara atar. Dersin hocası yeterlilikleri ve dosyaları girer. MİAK işlerini yürütenler hepsini salt okur.
"""
import csv
import secrets
import time
from datetime import date
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.http import Http404, HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_http_methods

from modulus import files as fs, miak, xlsx
from modulus import storage as stg
from modulus.db import academic_key, term_parts
from modulus.service import name_tokens, slug
from .delivery import valid_pdf
from .miak_views import can_review
from .models import Course, Department, LessonFile, MiakCurriculum as Lesson, Setting, log
from .pool import label, similar, teachers

MAX_ROWS = 100
STUDENT_FILES = 5
HEADERS = ["Ders kodu", "Ders adı", "Düzey", "Tür", "Öğretim elemanları", "Yeterlilikler", "Katkı / kanıt"]
# Bölümlerin elindeki listeler olduğu gibi yüklenebilsin diye yaygın başlıklar da tanınır.
COLUMNS = {"code": ("derskodu", "kod", "kodu", "derskod"), "title": ("dersadi", "ders", "dersinadi", "adi"),
           "level": ("duzey", "duzeyi", "seviye", "program", "programduzeyi"), "kind": ("tur", "turu", "derstur", "dersturu", "zs"),
           "teacher": ("ogretimelemanlari", "ogretimelemani", "ogretimuyesi", "ogretimuyeleri", "hoca", "hocalar", "hocasi",
                       "yurutucu", "yurutuculer", "derssorumlusu", "dersinhocasi"),
           "outcomes": ("yeterlilikler", "yeterlilik"), "contribution": ("katkikanit", "katki")}


# ------------------------------------------------------------------ yetki
def manages(user, department):
    """Anabilim dalının derslerini ekleyip atayabilir."""
    return user.is_superuser or bool(department and department.head_id == user.pk)


def edits(user, lesson):
    return manages(user, lesson.department) or lesson.teachers.filter(pk=user.pk).exists()


def is_staff(user):
    return user.is_authenticated and not hasattr(user, "student")


def has_lessons(user):
    """Menüde Dersler bağlantısı gösterilecek kişiler."""
    return is_staff(user) and (can_review(user) or user.departments.exists() or user.lessons.exists())


def lesson_for(user, pk, write=False):
    lesson = get_object_or_404(Lesson.objects.select_related("department"), pk=pk)
    if not is_staff(user) or not (edits(user, lesson) or (not write and can_review(user))):
        raise PermissionDenied
    return lesson


# ------------------------------------------------------------------ dönem ve durum
def terms():
    """En yeni dönem önce."""
    found = set(Lesson.objects.values_list("term", flat=True)) | set(Course.objects.values_list("term", flat=True))
    return sorted(found, key=lambda t: term_parts(t)["sort"], reverse=True)


def clean_term(text):
    """2026 Güz ile 2026–2027 Güz aynı dönemdir: kayıtlı yazılış kullanılır."""
    text = " ".join(text.split())[:60]
    if not text or not term_parts(text)["year"] or not term_parts(text)["season"]:
        raise ValueError("Dönemi yıl ve yarıyılla yazın. Örneğin: 2026 Güz.")
    return next((t for t in terms() if academic_key(t) == academic_key(text)), text)


CLOSED = "Bu dönemin ders kayıtları kapatıldı; değiştirilemez. Gerekirse sistem yöneticisi yeniden açar."


def closed_key(term):
    return f"ders_kapali:{academic_key(term)}"[:60]


def closed_keys():
    return set(Setting.objects.filter(key__startswith="ders_kapali:").values_list("key", flat=True))


def is_closed(term):
    return Setting.objects.filter(key=closed_key(term)).exists()


def require_open(term):
    if is_closed(term):
        raise ValueError(CLOSED)


def end_key(term):
    return f"donem_sonu:{academic_key(term)}"[:60]


def end_dates():
    return dict(Setting.objects.filter(key__startswith="donem_sonu:").values_list("key", "value"))


def end_date(term, saved=None):
    """(dönem sonu, yöneticinin girdiği tarih mi). Girilmediyse güz için ocak, bahar için haziran, yaz için ağustos başı."""
    value = (end_dates() if saved is None else saved).get(end_key(term))
    if value:
        return date.fromisoformat(value), True
    parts = term_parts(term)
    month = {"Güz": 1, "Bahar": 6, "Yaz": 8}.get(parts["season"])
    return (date(parts["sort"][0] + 1, month, 1) if month and parts["year"] else None), False


def ending(term, today=None, saved=None):
    """Dönem sonuna gelindi mi."""
    end = end_date(term, saved)[0]
    return bool(end) and (today or timezone.localdate()) >= end


def gaps(lesson):
    """Dersin MİAK dosyasında eksik olanlar. Lisansüstü dersler lisans matrisinde değildir, eksik sayılmaz."""
    if lesson.level != "lisans":
        return []
    have = {f.category for f in lesson.files.all()}
    out = [] if any(t.is_active for t in lesson.teachers.all()) else ["öğretim elemanı"]
    if not lesson.outcomes:
        out.append("yeterlilikler")
    if lesson.copied_from:
        out.append("kopyanın kontrolü")
    return out + [name for key, name in (("izlence", "izlence"), ("vize_high", "vize iyi örnek"), ("vize_pass", "vize sınırda geçer örnek"),
                                         ("final_high", "final iyi örnek"), ("final_pass", "final sınırda geçer örnek"))
                  if key not in have]


def with_state(lessons):
    out = list(lessons.select_related("department").prefetch_related("teachers", "files"))
    for x in out:
        x.gaps = gaps(x)
    return sorted(out, key=lambda x: (term_parts(x.term)["sort"], x.level, x.code))


def waiting(user):
    """Görevlerim: hocanın lisans derslerinde bekleyen işler. Yeterlilikler dönem başından, izlence ile vize ve final
    örnekleri dönem sonundan itibaren istenir. Kapatılan dönem görünmez."""
    closed, saved, out = closed_keys(), end_dates(), []
    for x in with_state(user.lessons.filter(level="lisans")):
        if closed_key(x.term) not in closed:
            x.todo = x.gaps if ending(x.term, saved=saved) else [g for g in x.gaps if g in ("yeterlilikler", "kopyanın kontrolü")]
            if x.todo:
                out.append(x)
    return out


# ------------------------------------------------------------------ Excel
def key_of(text):
    return "".join(ch for ch in slug(text) if ch.isalnum()) if text.strip() else ""


def clean_code(text):
    return " ".join(text.split()).upper()[:40]


def same_code(a, b):
    return a.replace(" ", "").upper() == b.replace(" ", "").upper()


def find_teacher(name, people):
    """(hesap, emin mi). Ad birebir aynıysa kesin; yalnızca benzeyen tek hesap varsa öneridir."""
    low, want = name.strip().lower(), sorted(name_tokens(name))
    exact = [u for u in people if low in (u.email.lower(), u.username.lower())] or \
            [u for u in people if want and sorted(name_tokens(label(u))) == want]
    if len(exact) == 1:
        return exact[0], True
    near = [u for u in people if similar(name, u)] if not exact else []
    return (near[0], False) if len(near) == 1 else (None, False)


def split_names(text):
    for mark in ("\n", ";", "/", "&", "|"):
        text = text.replace(mark, ",")
    return [" ".join(x.split()) for x in text.split(",") if x.strip()]


def read_rows(grid):
    """Tablo → düzenlenebilir satırlar. Hata satırda gösterilir; hiçbir şey kaydedilmez."""
    header, cols = None, {}
    for i, row in enumerate(grid[:10]):
        found = {}
        for j, cell in enumerate(row):
            name = next((k for k, names in COLUMNS.items() if key_of(cell) in names), None)
            if name and name not in found:
                found[name] = j
        if "code" in found and "title" in found:
            header, cols = i, found
            break
    if header is None:
        raise ValueError("Başlık satırında “Ders kodu” ve “Ders adı” bulunamadı. Şablonu indirip kullanabilirsiniz.")
    people, rows = active_teachers(), {}
    for raw in grid[header + 1:]:
        cell = {k: (raw[j].strip() if j < len(raw) else "") for k, j in cols.items()}
        if not any(cell.values()):
            continue
        code, title = clean_code(cell["code"]), " ".join(cell["title"].split())[:500]
        level = key_of(cell.get("level", ""))
        level = level and ("lisansustu" if any(x in level for x in ("ustu", "yuksek", "doktora", "phd")) else "lisans")
        kind = {"z": "Zorunlu", "s": "Seçmeli"}.get(key_of(cell.get("kind", ""))[:1], "")
        ids, notes = [], []
        for name in split_names(cell.get("teacher", "")):
            who, sure = find_teacher(name, people)
            if who:
                ids.append(who.pk)
                if not sure:
                    notes.append(f"“{name}” için {label(who)} önerildi, kontrol edin.")
            else:
                notes.append(f"“{name}” hesabı bulunamadı, listeden seçin.")
        old = rows.get(code.replace(" ", "")) if code else None
        if old and old["title"].casefold() == title.casefold():  # aynı dersin şubeleri: hocalar birleşir
            old["teachers"] += [i for i in ids if i not in old["teachers"]]
            old["notes"] += [n for n in notes if n not in old["notes"]]
            continue
        rows[code.replace(" ", "") if code and not old else f"#{len(rows)}"] = dict(
            code=code, title=title, level=level, kind=kind, teachers=ids, notes=notes,
            outcomes=cell.get("outcomes", ""), contribution=cell.get("contribution", ""))
    if not rows:
        raise ValueError("Listede ders bulunamadı.")
    if len(rows) > MAX_ROWS:
        raise ValueError(f"Bir seferde en çok {MAX_ROWS} ders eklenebilir. Listeyi bölüp yükleyin.")
    return list(rows.values())


def fill_known(rows, term):
    """Listede yazmayan düzey, tür ve hoca kayıtlı dersten gelir; ders kayıtlı değilse düzey lisanstır."""
    known = {x.code.replace(" ", ""): x for x in Lesson.objects.filter(term=term).prefetch_related("teachers")}
    for row in rows:
        old = known.get(row["code"].replace(" ", ""))
        row["level"] = row["level"] or (old.level if old else "lisans")
        row["kind"] = row["kind"] or (old.kind if old else "")
        if old and not row["teachers"]:
            row["teachers"] = [t.pk for t in old.teachers.all() if t.is_active]
    return rows


def posted_rows(data):
    rows = []
    for i in range(min(int(data.get("n") or 0) if (data.get("n") or "").isdecimal() else 0, MAX_ROWS)):
        row = dict(code=clean_code(data.get(f"code{i}", "")), title=" ".join(data.get(f"title{i}", "").split())[:500],
                   level=data.get(f"level{i}", ""), kind=data.get(f"kind{i}", ""), notes=[],
                   teachers=list(dict.fromkeys(int(x) for x in data.getlist(f"t{i}") if x.isdecimal())),
                   outcomes=data.get(f"outcomes{i}", ""), contribution=data.get(f"contribution{i}", ""))
        if data.get(f"skip{i}") or not (row["code"] or row["title"]):
            continue
        rows.append(row)
    return rows


def active_teachers():
    return [u for u in teachers().values() if u.is_active]


def clean_outcomes(text, contribution):
    """Yeterlilik listesi ve katkı açıklaması birlikte girilir (MiAK: her ders için 1–5 yeterlilik)."""
    codes = miak.validate_mapping([text], 1)[0]
    contribution = " ".join(contribution.split())
    if not 1 <= len(codes) <= miak.MAX_PER_COURSE:
        raise ValueError(f"1–{miak.MAX_PER_COURSE} yeterlilik seçin.")
    if not contribution:
        raise ValueError("Bu yeterliliklerin derste nasıl kazandırıldığını kısaca yazın.")
    if len(contribution) > 500:
        raise ValueError("Katkı açıklaması en fazla 500 karakter olabilir.")
    return ", ".join(codes), contribution


def check_rows(rows, department, term):
    """Her satırın hatasını satıra yazar; tek hata bile varsa hiçbir ders kaydedilmez."""
    known = {x.code.replace(" ", ""): x for x in Lesson.objects.filter(term=term).select_related("department")}
    valid, seen, bad = {u.pk for u in active_teachers()}, set(), 0
    for row in rows:
        errors, key = [], row["code"].replace(" ", "")
        if not row["code"]:
            errors.append("Ders kodu yazın.")
        elif key in seen:
            errors.append("Bu kod listede birden çok kez var.")
        seen.add(key)
        if not row["title"]:
            errors.append("Ders adı yazın.")
        if row["level"] not in Lesson.LEVELS or row["kind"] not in Lesson.KINDS:
            errors.append("Düzey ve türü seçin.")
        if not set(row["teachers"]) <= valid:
            errors.append("Öğretim elemanını listeden seçin.")
        row["old"] = known.get(key)
        if row["old"] and row["old"].department_id not in (None, department.pk):
            errors.append(f"Bu ders bu dönemde {row['old'].department} listesinde.")
        if row["outcomes"].strip() or row["contribution"].strip():
            try:
                row["outcomes"], row["contribution"] = clean_outcomes(row["outcomes"], row["contribution"])
            except ValueError as exc:
                errors.append(str(exc))
        row["errors"] = errors
        bad += bool(errors)
    return bad


def previous(code, term):
    """Aynı kodlu dersin, bu dönemden önceki en yeni ve yeterlilikleri girilmiş kaydı."""
    now = term_parts(term)["sort"]
    found = [x for x in Lesson.objects.exclude(outcomes="").prefetch_related("teachers")
             if same_code(x.code, code) and term_parts(x.term)["sort"] < now]
    return max(found, key=lambda x: term_parts(x.term)["sort"], default=None)


def save_rows(rows, department, term):
    new = 0
    for row in rows:
        lesson, prior = row["old"], None
        if lesson is None:
            lesson, prior = Lesson(term=term, code=row["code"]), previous(row["code"], term)
            new += 1
        lesson.title, lesson.level, lesson.kind, lesson.department = row["title"], row["level"], row["kind"], department
        if row["outcomes"]:
            lesson.outcomes, lesson.contribution, lesson.copied_from = row["outcomes"], row["contribution"], ""
        elif prior:
            lesson.outcomes, lesson.contribution, lesson.copied_from = prior.outcomes, prior.contribution, prior.term
        lesson.save()
        if row["teachers"] or row["old"]:  # kontrol ekranında ne görünüyorsa o kaydedilir
            lesson.teachers.set(row["teachers"])
        elif prior:
            lesson.teachers.set([t for t in prior.teachers.all() if t.is_active])
    return new


def copy_term(department, source, term):
    """Dönemin bütün derslerini hocaları ve yeterlilikleriyle yeni döneme taşır. Dosya ve teslim kopyalanmaz."""
    have = {x.replace(" ", "") for x in Lesson.objects.filter(term=term).values_list("code", flat=True)}
    n = 0
    for old in department.lessons.filter(term=source).prefetch_related("teachers"):
        if old.code.replace(" ", "") in have:
            continue
        new = Lesson.objects.create(term=term, code=old.code, title=old.title, kind=old.kind, level=old.level,
                                    department=department, outcomes=old.outcomes, contribution=old.contribution,
                                    copied_from=old.term if old.outcomes else "")
        new.teachers.set([t for t in old.teachers.all() if t.is_active])
        n += 1
    return n


def read_upload(upload):
    if upload.size > 10 * 1024 * 1024:
        raise ValueError("Dosya en fazla 10 MB olabilir.")
    try:
        return xlsx.read_file(upload.name, upload.read())
    except (BadZipFile, ParseError, csv.Error, RuntimeError, KeyError) as exc:
        raise ValueError("Dosya okunamadı. Excel'de yeni bir .xlsx dosyası olarak kaydedip tekrar deneyin.") from exc


def editor(request, department, term, rows, status=200):
    people = [(u.pk, label(u)) for u in active_teachers()]
    for i, row in enumerate(rows):
        row["i"] = i
        row["slots"] = (row["teachers"] + [0, 0])[:max(2, len(row["teachers"]))]
    return render(request, "studios/lessons_edit.html", {
        "department": department, "term": term, "rows": rows, "people": people, "levels": Lesson.LEVELS,
        "kinds": Lesson.KINDS, "bad": sum(bool(r.get("errors")) for r in rows),
        "noted": sum(bool(r["notes"]) for r in rows)}, status=status)


@login_required
@require_http_methods(["GET", "POST"])
def page(request):
    user = request.user
    if not is_staff(user):
        raise PermissionDenied
    if request.method == "POST" and request.POST.get("act") in ("close_term", "open_term", "term_end"):
        return switch_term(request)
    if request.method == "POST":
        department = get_object_or_404(Department, pk=request.POST.get("department") if request.POST.get("department", "").isdecimal() else 0)
        if not manages(user, department):
            raise PermissionDenied
        try:
            return post(request, department)
        except (ValueError, IntegrityError) as exc:
            messages.error(request, str(exc) if isinstance(exc, ValueError) else
                           "Aynı ders aynı anda başka biri tarafından eklendi. Listeyi yenileyip tekrar deneyin.")
            return redirect("lessons")
    every = terms()
    used = [t for t in every if Lesson.objects.filter(term=t).exists()]
    term = request.GET.get("donem", "")
    term = term if term in every else (used or every or [""])[0]
    departments = list(Department.objects.select_related("head") if can_review(user) else user.departments.all())
    for d in departments:
        d.rows = with_state(d.lessons.filter(term=term))
        d.can = manages(user, d)
        d.complete = sum(x.level == "lisans" and not x.gaps for x in d.rows)
        d.needed = sum(x.level == "lisans" for x in d.rows)
        d.sources = [t for t in used if d.lessons.filter(term=t).exists()]
    mine = with_state(user.lessons.all())
    order = {t: i for i, t in enumerate(every)}
    mine.sort(key=lambda x: (order.get(x.term, 0), x.code))
    orphans = with_state(Lesson.objects.filter(department=None, term=term)) if user.is_superuser else []
    return render(request, "studios/lessons.html", {
        "term": term, "terms": every, "closed": bool(term) and is_closed(term),
        "end": end_date(term) if term else None, "departments": departments,
        "lacking": sum(d.needed - d.complete for d in departments) + sum(bool(x.gaps) for x in orphans),
        "count": sum(len(d.rows) for d in departments) + len(orphans), "orphans": orphans, "reader": can_review(user),
        "mine": [x for x in mine if x.term == (mine[0].term if mine else "")],
        "older": [x for x in mine if x.term != mine[0].term] if mine else []})


def parse_day(text):
    try:
        return parse_date(text)
    except ValueError:  # 31 Şubat gibi
        return None


def switch_term(request):
    """Yönetici dönem sonu tarihini girer, dönemin ders kayıtlarını kapatır ya da yeniden açar."""
    if not request.user.is_superuser:
        raise PermissionDenied
    term = request.POST.get("term", "")
    if term not in terms():
        raise Http404
    if request.POST["act"] == "term_end":
        day = parse_day(request.POST.get("end", ""))
        if day:
            Setting.objects.update_or_create(key=end_key(term), defaults={"value": day.isoformat()})
            messages.success(request, f"{term} dönem sonu {day:%d.%m.%Y} olarak kaydedildi.")
        else:
            messages.error(request, "Geçerli bir tarih seçin.")
    elif request.POST["act"] == "close_term":
        Setting.objects.update_or_create(key=closed_key(term), defaults={"value": timezone.localdate().isoformat()})
        messages.success(request, f"{term} dersleri kapatıldı. Bilgiler ve dosyalar okunur, değiştirilemez.")
    else:
        Setting.objects.filter(key=closed_key(term)).delete()
        messages.success(request, f"{term} dersleri yeniden açıldı.")
    return redirect(reverse("lessons") + "?" + urlencode_term(term))


def post(request, department):
    data, act = request.POST, request.POST.get("act")
    term = clean_term(data.get("term", ""))
    require_open(term)
    if act == "preview":
        if request.FILES.get("file"):
            return editor(request, department, term, fill_known(read_rows(read_upload(request.FILES["file"])), term))
        raise ValueError("Excel dosyası seçin.")
    if act == "blank":
        return editor(request, department, term, [dict(code="", title="", level="lisans", kind="", teachers=[], notes=[],
                                                       outcomes="", contribution="") for _ in range(5)])
    if act == "edit":
        found = list(department.lessons.filter(term=term).order_by("level", "code"))
        if len(found) > MAX_ROWS:
            raise ValueError(f"{MAX_ROWS} dersten fazlası tek listede düzenlenemez. Excel listesini bölerek yükleyin.")
        return editor(request, department, term, fill_known([dict(
            code=x.code, title=x.title, level=x.level, kind=x.kind, teachers=[], notes=[], outcomes="", contribution="") for x in found], term))
    if act == "save":
        rows = posted_rows(data)
        if not rows:
            raise ValueError("Kaydedilecek ders yok.")
        with transaction.atomic():
            Department.objects.select_for_update().get(pk=department.pk)
            bad = check_rows(rows, department, term)
            new = 0 if bad else save_rows(rows, department, term)
        if bad:
            return editor(request, department, term, rows, 422)
        messages.success(request, f"{new} ders eklendi, {len(rows) - new} ders güncellendi. "
                                  "Atanan hocalar dersi kendi ekranında görür.")
    elif act == "copy":
        with transaction.atomic():
            Department.objects.select_for_update().get(pk=department.pk)
            n = copy_term(department, data.get("source", ""), term)
        messages.success(request, f"{n} ders hocaları ve yeterlilikleriyle {term} dönemine kopyalandı." if n
                         else "Kopyalanacak yeni ders yok; hepsi bu dönemde var.")
    else:
        raise Http404
    return redirect(reverse("lessons") + "?" + urlencode_term(term))


def urlencode_term(term):
    from urllib.parse import urlencode
    return urlencode({"donem": term})


@login_required
def template(request):
    """Boş şablon. İkinci sayfada örnek, üçüncüde hesaplardaki adlar: adlar oradan kopyalanınca eşleşme kesindir."""
    if not is_staff(request.user) or not (request.user.is_superuser or request.user.departments.exists()):
        raise PermissionDenied
    data = xlsx.make_book([
        ("Dersler", [HEADERS]),
        ("Örnek", [HEADERS, ["MIM201", "Yapı Bilgisi", "Lisans", "Zorunlu", "Ayşe Yılmaz, Can Demir", "", ""],
                   ["MIM530", "Koruma Kuramları", "Lisansüstü", "Seçmeli", "Ayşe Yılmaz", "", ""],
                   ["", "", "", "", "", "Son iki sütun isteğe bağlıdır; boş bırakılırsa dersin hocası doldurur.", ""]]),
        ("Öğretim elemanları", [["Ad soyad"], *([label(u)] for u in active_teachers())])], text_cols={0}, formatted=True)
    response = HttpResponse(data, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = 'attachment; filename="Dersler.xlsx"'
    return response


# ------------------------------------------------------------------ tek ders
class Due(forms.Form):
    due = forms.DateTimeField()


def add_file(lesson, upload, category, user, title="", student=None):
    ext = fs.ext_of(upload.name)
    row = LessonFile(lesson=lesson, category=category, student=student, title=" ".join(title.split())[:120],
                     filename=fs.clean_name(upload.name), size=upload.size, uploaded_by=user)
    row.stored.save(f"{lesson.pk}_{secrets.token_hex(16)}.{ext}", upload, save=False)
    row.save()
    return row


def drop_file(row):
    name = row.stored.name
    row.delete()
    transaction.on_commit(lambda: default_storage.delete(name))


@login_required
@require_http_methods(["GET", "POST"])
def lesson_page(request, pk):
    lesson = lesson_for(request.user, pk, write=request.method == "POST")
    closed = is_closed(lesson.term)
    manager = manages(request.user, lesson.department) and not closed
    error, typed = "", None
    if request.method == "POST":
        try:
            with transaction.atomic():
                lesson = Lesson.objects.select_for_update(of=("self",)).select_related("department").get(pk=pk)
                require_open(lesson.term)
                target = lesson_change(request, lesson, manager)
            return redirect(target or request.path)
        except ValueError as exc:
            error = str(exc)
            if request.POST.get("act") == "matrix":
                typed = (request.POST.getlist("code"), request.POST.get("contribution", ""))
        lesson.refresh_from_db()
    files = list(lesson.files.select_related("student", "uploaded_by"))
    editable = edits(request.user, lesson) and not closed
    sources = []
    if editable:
        own = set(request.user.lessons.values_list("pk", flat=True))
        sources = [x for x in Lesson.objects.exclude(outcomes="").exclude(pk=pk)
                   if same_code(x.code, lesson.code) or x.pk in own]
        sources.sort(key=lambda x: (not same_code(x.code, lesson.code), [-v for v in term_parts(x.term)["sort"][:2]], x.code))
    lesson.gaps = gaps(lesson)
    return render(request, "studios/lesson.html", {
        "lesson": lesson, "closed": closed, "error": error, "editable": editable, "manager": manager, "limit": miak.MAX_PER_COURSE,
        "areas": [(area, name, [(f"{area}.{k}", item, level) for k, (item, level) in enumerate(items, 1)])
                  for area, name, items in miak.AREAS],
        "selected": typed[0] if typed else lesson.codes, "contribution": typed[1] if typed else lesson.contribution,
        "chosen": [(c, miak.OUTCOMES[c]["name"]) for c in lesson.codes if c in miak.OUTCOMES],
        "groups": [(key, name, [f for f in files if f.category == key]) for key, name in LessonFile.CATEGORIES.items()],
        "inbox": [f for f in files if f.student_id or not f.category], "samples": [(k, LessonFile.CATEGORIES[k]) for k in LessonFile.SAMPLES],
        "sources": sources, "open": is_open(lesson), "link": request.build_absolute_uri(reverse("lesson_submit", args=[lesson.token]))
        if lesson.token else "", "people": [(u.pk, label(u)) for u in active_teachers()] if manager else [],
        "slots": ([t.pk for t in lesson.teachers.all()] + [0, 0])[:max(2, lesson.teachers.count() + 1)],
        "all_departments": Department.objects.all() if request.user.is_superuser else [],
        "levels": Lesson.LEVELS, "kinds": Lesson.KINDS}, status=422 if error else 200)


def lesson_change(request, lesson, manager):
    data, act = request.POST, request.POST.get("act")
    if act == "matrix":
        lesson.outcomes, lesson.contribution = clean_outcomes(",".join(data.getlist("code")), data.get("contribution", ""))
        lesson.copied_from = ""
        lesson.save(update_fields=["outcomes", "contribution", "copied_from"])
        messages.success(request, "Yeterlilikler kaydedildi. Ders gelecek dönem yeniden açıldığında kendiliğinden gelir.")
    elif act == "take":
        source = get_object_or_404(Lesson.objects.exclude(outcomes=""), pk=data.get("source") if data.get("source", "").isdecimal() else 0)
        if not (same_code(source.code, lesson.code) or source.teachers.filter(pk=request.user.pk).exists()):
            raise PermissionDenied
        lesson.outcomes, lesson.contribution = source.outcomes, source.contribution
        lesson.copied_from = f"{source.code} · {source.term}"
        lesson.save(update_fields=["outcomes", "contribution", "copied_from"])
        messages.success(request, "Yeterlilikler kopyalandı. Kontrol edip kaydedin.")
    elif act == "upload":
        from .evidence_views import MAX_MB
        category, uploads = data.get("category", ""), [u for u in request.FILES.getlist("file") if u.name]
        if category not in LessonFile.CATEGORIES:
            raise Http404
        if not uploads:
            raise ValueError("Dosya seçin.")
        for up in uploads:  # önce hepsi denetlenir: yarım yükleme kalmaz
            if fs.ext_of(up.name) not in fs.ALLOWED:
                raise ValueError(f"{up.name}: bu dosya türü kabul edilmiyor. İzin verilenler: {', '.join(sorted(fs.ALLOWED))}.")
            if not up.size or up.size > MAX_MB * 1024 * 1024:
                raise ValueError(f"{up.name}: dosya boş ya da {MAX_MB} MB'tan büyük.")
        for up in uploads:
            add_file(lesson, up, category, request.user, data.get("title", ""))
        messages.success(request, f"{len(uploads)} dosya yüklendi.")
        return request.path + "#dosyalar"
    elif act in ("rate", "drop"):
        row = get_object_or_404(lesson.files, pk=data.get("file") if data.get("file", "").isdecimal() else 0)
        if act == "drop":
            drop_file(row)
            messages.success(request, "Dosya silindi.")
        else:
            if (row.category and not row.student_id) or data.get("category", "") not in ("", *LessonFile.SAMPLES):
                raise Http404
            row.category = data["category"]
            row.save(update_fields=["category"])
            messages.success(request, "Seçim kaydedildi.")
        return request.path + ("#teslimler" if row.student_id or act == "rate" else "#dosyalar")
    elif act == "open":
        form = Due(data)
        if not form.is_valid() or form.cleaned_data["due"] <= timezone.now():
            raise ValueError("Teslim için ileri bir tarih ve saat seçin.")
        lesson.due, lesson.token = form.cleaned_data["due"], lesson.token or secrets.token_hex(16)
        lesson.save(update_fields=["due", "token"])
        messages.success(request, "Öğrenci teslimi açıldı. Bağlantıyı öğrencilerinize gönderin.")
        return request.path + "#teslimler"
    elif act == "close":
        lesson.due = timezone.now()
        lesson.save(update_fields=["due"])
        messages.success(request, "Öğrenci teslimi kapatıldı. Yüklenen dosyalar duruyor.")
        return request.path + "#teslimler"
    elif act == "info" and manager:
        ids = [int(x) for x in data.getlist("t0") if x.isdecimal()]
        title = " ".join(data.get("title", "").split())[:500]
        if not title or data.get("level") not in Lesson.LEVELS or data.get("kind") not in Lesson.KINDS \
                or not set(ids) <= {u.pk for u in active_teachers()} | set(lesson.teachers.values_list("pk", flat=True)):
            raise ValueError("Ders adı, düzey, tür ve öğretim elemanını kontrol edin.")
        lesson.title, lesson.level, lesson.kind = title, data["level"], data["kind"]
        if request.user.is_superuser and data.get("department", "").isdecimal():
            lesson.department = get_object_or_404(Department, pk=data["department"])
        lesson.save()
        lesson.teachers.set(ids)
        messages.success(request, "Ders bilgileri kaydedildi.")
    elif act == "delete" and manager:
        if lesson.files.exists():
            raise ValueError("Bu derste dosya var. Önce dosyaları silin.")
        log(request.user, "ders silindi", f"{lesson.term} {lesson}")
        term = lesson.term
        lesson.delete()
        messages.success(request, "Ders silindi.")
        return reverse("lessons") + "?" + urlencode_term(term)
    else:
        raise PermissionDenied


# ------------------------------------------------------------------ öğrenci teslimi
def is_open(lesson):
    return bool(lesson.token and lesson.due and timezone.now() < lesson.due and not is_closed(lesson.term))


def student_lessons(student):
    """Öğrenci panelinde: daha önce dosya yüklediği dersler."""
    return Lesson.objects.filter(files__student=student).exclude(token="").annotate(n=Count("files")).order_by("-pk")


@login_required
@require_http_methods(["GET", "POST"])
def submit(request, token):
    lesson = get_object_or_404(Lesson, token=token)
    student = getattr(request.user, "student", None)
    if student is None:
        return render(request, "studios/message.html", {
            "title": str(lesson), "text": "Bu bağlantı öğrenci teslimi içindir. Öğrenciler kendi numarası ve şifresiyle girer."})
    error = ""
    if request.method == "POST":
        with transaction.atomic():
            lesson = Lesson.objects.select_for_update().get(pk=lesson.pk)
            own = lesson.files.filter(student=student)
            if not is_open(lesson):
                error = "Bu dersin teslimi kapalı."
            elif request.POST.get("act") == "drop":
                row = get_object_or_404(own, pk=request.POST.get("file") if request.POST.get("file", "").isdecimal() else 0)
                if row.category:
                    error = "Dersin hocası bu çalışmayı seçti; artık silinemez."
                else:
                    drop_file(row)
                    messages.success(request, "Dosya silindi.")
            elif own.count() >= STUDENT_FILES:
                error = f"En fazla {STUDENT_FILES} dosya yükleyebilirsiniz. Önce birini silin."
            elif not valid_pdf(request.FILES.get("pdf")):
                error = "En fazla 100 MB boyutunda geçerli bir PDF seçin."
            else:
                exam = {"vize": "Vize · ", "final": "Final · "}.get(request.POST.get("exam"), "")
                add_file(lesson, request.FILES["pdf"], "", request.user, exam + request.POST.get("title", ""), student)
                messages.success(request, "Çalışmanız yüklendi.")
        if not error:
            return redirect(request.path)
    return render(request, "studios/lesson_submit.html", {
        "lesson": lesson, "files": lesson.files.filter(student=student), "open": is_open(lesson), "error": error,
        "limit": STUDENT_FILES}, status=422 if error else 200)


@login_required
@xframe_options_sameorigin
def file_get(request, fid):
    from .evidence_views import send_file
    row = get_object_or_404(LessonFile.objects.select_related("lesson__department", "student"), pk=fid)
    if not (row.student_id and row.student.user_id == request.user.pk):
        lesson_for(request.user, row.lesson_id)
    return send_file(request, row)


# ------------------------------------------------------------------ MİAK çıktıları
def report_lessons(term=""):
    return with_state(Lesson.objects.filter(**({"term": term} if term else {})))


@login_required
def archive(request):
    """Bölümün MİAK dosyası: program raporu, ders dosyaları ve etkinlikler tek arşivde. Öğrenci adı yazılmaz."""
    from .events import report_activities
    from .exports import attachment, safe_csv, stored_path
    from .miak_views import report_text
    if not can_review(request.user):
        raise PermissionDenied
    term, items = request.GET.get("donem", ""), []
    rows = [safe_csv("Dönem", "Kod", "Ders", "Anabilim dalı", "Düzey", "Tür", "Öğretim elemanları", "Yeterlilikler", "Katkı / kanıt",
                     "Eksik")]
    for x in report_lessons(term):
        rows.append(safe_csv(x.term, x.code, x.title, x.department.name if x.department else "", x.get_level_display(), x.kind,
                             ", ".join(label(t) for t in x.teachers.all()), x.outcomes, x.contribution, ", ".join(x.gaps)))
        folder = "Dersler/" + "/".join(fs.clean_name(p) for p in (x.term, x.department.name if x.department else "Diğer", str(x)))
        for key, name in LessonFile.CATEGORIES.items():
            for n, f in enumerate((f for f in x.files.all() if f.category == key), 1):
                path = f"{folder}/{name} {n}.{fs.ext_of(f.filename)}"
                items.append((path, stored_path(f.stored) or f.stored.name))
    events = [safe_csv("Tarih", "Tür", "Etkinlik", "Yer", "Bağlantı")]
    events += [safe_csv(a.date.strftime("%d.%m.%Y"), a.get_kind_display(), a.title, a.place, a.url) for a in report_activities(term)]
    text = lambda lines: "\ufeff" + "\n".join(lines)
    log(request.user, "bölüm MİAK dosyası indirildi", f"{term or 'tüm dönemler'} · {len(items)} dosya")
    readme = ("Bölüm MİAK dosyası" + (f" · {term}" if term else "") + "\n\nYeterlilik_raporu.csv: stüdyo sonuçları ve ders–yeterlilik "
              "matrisi\nDersler.csv ve Dersler/: stüdyo dışındaki dersler ve örnek çalışmalar\nEtkinlikler.csv: rapora alınan "
              "etkinlikler\n\nStüdyoların ders dosyaları her stüdyonun MiAK ekranından ayrıca indirilir.\n")
    response = StreamingHttpResponse(stg.stream_zip(items, [
        ("BENIOKU.txt", readme), ("Yeterlilik_raporu.csv", report_text(request.user, term)), ("Dersler.csv", text(rows)),
        ("Etkinlikler.csv", text(events))]), content_type="application/zip")
    response["Content-Disposition"] = attachment(f"MiAK_bolum_dosyasi_{time.strftime('%Y%m%d')}.zip")
    return response
