"""Tekil öğrenci havuzu, OBS kayıtları ve kesinleşmiş MODULUS sonuçları (Flask karne_pool'un ORM karşılığı).

Ayrıştırma ve sınıflandırma kuralları Flask modülünden gelir. Burada yalnızca veri erişimi değişir.
"""
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import SuspiciousOperation
from django.db import connection, transaction
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils.formats import number_format
from django.views.decorators.http import require_http_methods

from modulus import rules, service, sheet, xlsx
from modulus.balance import STUDIOS
from modulus.db import academic_key, term_parts
from modulus.karne_pool import (EXCLUDE, HEADERS, OUTCOME, RESULTS, STAT_LABELS, STATUSES, norm, parse,
                                studio, valid_term)
from .models import Course, Enrollment, ObsRecord, Student

LOCK = 7310  # Havuz yazmaları Flask'taki "begin immediate" gibi sırayla yapılır.


def label(user):
    return user.get_full_name() or user.username


def teachers():
    return {u.pk: u for u in get_user_model().objects.filter(student__isnull=True, is_superuser=False)
            .order_by("first_name", "last_name", "pk")}


def similar(text, user):
    probe = service.name_tokens(text)
    theirs = [service.name_tokens(label(user)), service.name_tokens(user.username)]
    if user.email:
        theirs.append(service.name_tokens(user.email))
    return bool(probe) and any(service._similar(probe, t) for t in theirs)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def preview(rows, kind, choices=None):
    people = teachers()
    existing = {s.number.casefold(): s for s in Student.objects.only("pk", "name", "number")}
    old = {(r.student_id, r.period): r for r in ObsRecord.objects.all()}
    named, unique = defaultdict(set), defaultdict(set)
    for uid, u in people.items():
        named[norm(label(u))].add(uid)
        for key in (u.username, u.email):
            if key:
                unique[key.casefold()].add(uid)
    counts = Counter((r["number"].casefold(), academic_key(r["term"])) for r in rows)
    suggestions = {}
    out = []
    for i, src in enumerate(rows):
        r = dict(src, errors=[], warnings=[], pick=[], teachers=[], unresolved=[], period="", state="")
        out.append(r)
        num, term = r["number"].casefold(), r["term"]
        st = existing.get(num)
        r["sid"] = st.pk if st else None
        if counts[num, academic_key(term)] > 1:
            r["errors"].append("Mükerrer öğrenci ve dönem.")
        if not re.fullmatch(r"[\w-]{1,40}", num):
            r["errors"].append("Öğrenci numarasını kontrol edin.")
        if not st and kind != "pool":
            r["errors"].append("Önce öğrenci havuzuna ekleyin.")
        if kind == "pool" and not r["name"]:
            r["errors"].append("Ad soyad gerekli.")
        if len(r["name"]) > 100 or len(r["grade"]) > 16:
            r["errors"].append("Ad veya harf notu çok uzun.")
        if st:
            if r["name"] and st.name and norm(st.name) != norm(r["name"]):
                r["errors"].append("Kayıtlı ad farklı. Önce kontrol edin.")
            r["name"] = st.name or r["name"]
            r["number"] = st.number
        try:
            if term or kind != "pool":
                r["period"] = valid_term(term)
            r["studio"] = studio(r["studio"])
            if not r["studio"] and (kind != "pool" or r["grade"] or r["result"] or r["score"] or r["staff"]):
                raise ValueError("Sonuç için stüdyo gerekli.")
            r["grade"] = r["grade"].upper()
            r["outcome"] = OUTCOME.get(norm(r["result"]))
            if not r["outcome"]:
                raise ValueError("Sonuç geçti, kaldı veya bekliyor olmalı.")
            if r["score"]:
                try:
                    value = float(r["score"].replace(",", "."))
                except ValueError:
                    value = -1
                if not 0 <= value <= 100:
                    raise ValueError("Puan 0 ile 100 arasında olmalı.")
                r["score"] = value
            else:
                r["score"] = None
            if r["status"]:
                r["state"] = STAT_LABELS.get(norm(r["status"]))
                if not r["state"]:
                    raise ValueError("Öğrenci durumu tanınmadı.")
            elif not st:
                r["state"] = "active" if r["studio"] else "new"
            prev = old.get((r["sid"], r["period"]))
            if prev and r["studio"]:
                r["warnings"].append(f"Mevcut OBS kaydı · STD {prev.studio} {prev.grade} {RESULTS[prev.result]}")
                if not r["staff"]:
                    r["teachers"] = list(prev.teachers)
                    r["unresolved"] = list(prev.unresolved)
            if r["studio"] and r["outcome"] == "pending":
                r["warnings"].append("Sonuç bekleniyor. Harf notundan başarı çıkarılmaz.")
        except ValueError as e:
            r["errors"].append(str(e))
        for j, name in enumerate(r["staff"]):
            key = f"match_{i}_{j}"
            # Önce benzersiz kullanıcı adı veya e-posta.
            exact = unique[name.casefold()]
            byname = named[norm(name)]
            if len(exact) == 1 and not (byname - exact):
                uid = next(iter(exact))
            else:
                if name not in suggestions:
                    suggestions[name] = sorted(byname) or [uid for uid, u in people.items()
                                                          if u.is_active and similar(name, u)]
                candidates = suggestions[name]
                chosen = (choices or {}).get(key)
                r["pick"].append((key, name, candidates))
                if chosen == "unknown":
                    r["unresolved"].append(name)
                    continue
                if chosen and chosen.isdigit() and int(chosen) in people:
                    uid = int(chosen)
                else:
                    if choices is not None:
                        r["errors"].append(name + " için hesap seçin veya eksik olarak kaydedin.")
                    continue
            if uid not in r["teachers"]:
                r["teachers"].append(uid)
    return out


def set_student(sid, number, name, status, enabled):
    if status not in STATUSES or not name.strip() or len(name) > 100:
        raise ValueError("Adı ve öğrenci durumunu kontrol edin.")
    if not sid:
        if not re.fullmatch(r"[\w-]{1,40}", number):
            raise ValueError("Geçerli öğrenci numarası girin.")
        if Student.objects.filter(number__iexact=number).exists():
            raise ValueError("Bu numara kayıtlı. Öğrenci satırından düzenleyin.")
        student = Student(number=number)
    else:
        student = Student.objects.select_related("user").filter(pk=sid).first()
        if not student:
            raise ValueError("Öğrenci bulunamadı.")
    student.name, student.status, student.active = name, status, enabled
    student.save()
    # Flask'ta pasif öğrenci giriş yapamaz. Django'da bunu giriş hesabı taşır.
    if student.user_id and student.user.is_active != enabled:
        student.user.is_active = enabled
        student.user.save(update_fields=["is_active"])
    return student.pk


def apply_import(records):
    if not records or any(r["errors"] for r in records):
        raise ValueError("İşaretli satırları düzeltin. Hiçbir kayıt değişmedi.")
    for r in records:
        student, _ = Student.objects.get_or_create(number=r["number"], defaults={"name": r["name"]})
        if r["name"] and not student.name:
            student.name = r["name"]
        if r["state"]:
            student.status = r["state"]
        student.save(update_fields=["name", "status"])
        if r["studio"]:
            ObsRecord.objects.update_or_create(student=student, period=r["period"], defaults=dict(
                term=r["term"], studio=r["studio"], grade=r["grade"], result=r["outcome"], score=r["score"],
                teachers=r["teachers"], unresolved=r["unresolved"]))


def histories(before=""):
    """Her dönemi tek kez say. OBS başarı kaydı aynı dönem için önceliklidir."""
    from .jury import result
    history = defaultdict(dict)
    limit = term_parts(before)["sort"][:2] if before else None
    for c in Course.objects.filter(published_at__isnull=False, studio__in=STUDIOS).order_by("pk"):
        if limit and term_parts(c.term)["sort"][:2] >= limit:
            continue
        # Flask course_results gibi: gruplu her kayıt sayılır; jüri sonucu yoksa "bekliyor".
        entries = Enrollment.objects.filter(course=c, group__isnull=False).select_related("jury__entry__course").prefetch_related(
            "jury__reviews", "group__teachers").order_by("pk")
        for e in entries:
            it = result(e.jury) if hasattr(e, "jury") else None
            outcome = "pending"
            if it and it["grade"] is not None and it["status"] in ("Tamam", "Hakem kararı"):
                passed = rules.success(it["final"], it["grade"], it["below_min"], 50) == "Geçti"
                outcome = "pass" if passed else "fail"
            history[e.student_id][academic_key(c.term)] = dict(
                studio=c.studio, term=c.term, result=outcome, grade="", source="MODULUS",
                score=it["grade"] if outcome != "pending" else None,
                teachers=sorted(t.pk for t in e.group.teachers.all()), unresolved=[])
    for r in ObsRecord.objects.order_by("period", "pk"):
        if limit and r.term and term_parts(r.term)["sort"][:2] >= limit:
            continue
        records = history[r.student_id]
        local = records.get(r.period)
        ids, score = list(r.teachers), r.score
        if local and local["studio"] == r.studio:
            ids = sorted(set(ids) | set(local["teachers"]))
            if score is None and r.result == local["result"]:
                score = local["score"]
        records[r.period] = dict(period=r.period, term=r.term, studio=r.studio, grade=r.grade, result=r.result,
                                 score=score, teachers=ids, unresolved=list(r.unresolved), source="OBS")
    ordered = {}
    for sid, records in history.items():
        # Dönemsiz ilk yükleme yalnızca başlangıç bilgisidir. Aynı denemeyi iki kez sayma.
        first = records.get("")
        if first and any(k and x["studio"] == first["studio"] for k, x in records.items()):
            del records[""]
        ordered[sid] = sorted(records.values(), key=lambda r: term_parts(r["term"])["sort"])
    return ordered


def population(before=""):
    histories_by_id = histories(before)
    rows = []
    for s in Student.objects.order_by("number"):
        h = histories_by_id.get(s.pk, [])
        prev = h[-1] if h else {}
        status, outcome = s.status, prev.get("result")
        dest, reason = "", ""
        if not s.active:
            reason = "Pasif hesap"
        elif status in EXCLUDE:
            reason = STATUSES[status]
        elif status == "pending" or outcome == "pending":
            reason = "İnceleme bekliyor"
        elif outcome in ("pass", "fail"):
            i = STUDIOS.index(prev["studio"]) + (outcome == "pass")
            if i < 8:
                dest = STUDIOS[i]
            else:
                reason = STATUSES["complete"]
        elif status == "new":
            dest = "I"
        else:
            reason = "İnceleme bekliyor"
        past = [u for x in h for u in x["teachers"]]
        failed = [u for x in h if x["result"] == "fail" for u in x["teachers"]]
        missing = (not h or any(not x["teachers"] or x["unresolved"] for x in h) or
                   not set(STUDIOS[:STUDIOS.index(prev["studio"])]).issubset({x["studio"] for x in h}))
        rows.append(dict(sid=s.pk, number=s.number, name=s.name, active=s.active,
                         status=status, studio=dest, suggested=dest, reason=reason, group="", pin=False, manual=False,
                         grade=prev.get("grade", "") if outcome in ("pass", "fail") else "",
                         score=prev.get("score") if outcome in ("pass", "fail") else None,
                         past=past, last=prev.get("teachers", []), failed=failed, missing=bool(missing),
                         repeat=outcome == "fail" or (status == "repeat" and not h), history=h,
                         fails=sum(x["result"] == "fail" and x["studio"] == dest for x in h)))
    return rows


def review_context(review, kind, rows, people):
    matches = {}
    for r in review:
        for key, name, options in r["pick"]:
            matches.setdefault(name, (key, options))
    return dict(review=review, kind=kind, raw=json.dumps(rows, ensure_ascii=False),
                errors=sum(bool(r["errors"]) for r in review),
                matches=[(key, name, [(uid, label(people[uid])) for uid in options])
                         for name, (key, options) in matches.items()])


def read_upload(upload):
    if upload.size > 10 * 1024 * 1024:
        raise ValueError("Dosya en fazla 10 MB olabilir.")
    try:
        return xlsx.read_file(upload.name, upload.read())
    except (BadZipFile, ParseError, csv.Error, RuntimeError) as exc:
        raise ValueError("Dosya okunamadı. Excel'de yeni bir .xlsx veya .csv dosyası olarak kaydedip tekrar deneyin.") from exc


def _post(request, context):
    f, session = request.POST, request.session
    act = f.get("act")
    if act == "student":
        sid = f.get("sid", "")
        set_student(int(sid) if sid.isdigit() else None, sheet.clean(f.get("number")), sheet.clean(f.get("name")),
                    f.get("status"), bool(f.get("active")))
        messages.success(request, "Öğrenci bilgileri kaydedildi.")
        return redirect("pool")
    kind = f.get("kind")
    if act not in ("preview", "import") or kind not in HEADERS:
        raise ValueError("Aktarım türünü seçin.")
    if act == "preview":
        upload = request.FILES.get("file")
        grid = read_upload(upload) if upload else sheet.parse_text(f.get("text", ""))
        rows = parse(grid, kind)
        review = preview(rows, kind)
        session["karne_payload"] = fingerprint([kind, rows])
        session["karne_preview"] = fingerprint([kind, rows, review])
        context.update(review_context(review, kind, rows, teachers()))
        return None
    try:
        rows = json.loads(f.get("data") or "[]")
    except ValueError:
        rows = None
    if not isinstance(rows, list) or not rows or len(rows) > 5000 or any(not isinstance(r, dict) for r in rows):
        raise SuspiciousOperation("Geçersiz aktarım verisi.")
    if session.get("karne_payload") != fingerprint([kind, rows]):
        raise ValueError("Önizleme değişti. Listeyi yeniden kontrol edin.")
    review = preview(rows, kind)
    if session.get("karne_preview") != fingerprint([kind, rows, review]):
        raise ValueError("Önizleme veya kayıtlar değişti. Listeyi yeniden kontrol edin.")
    pending = {}
    for r in review:
        for key, name, _ in r["pick"]:
            pending.setdefault(name, key)
    choices = {key: f.get(pending[name], "") for r in review for key, name, _ in r["pick"]}
    reviewed = preview(rows, kind, choices)
    if any(r["errors"] for r in reviewed):
        context.update(review_context(reviewed, kind, rows, teachers()), status=422)
        return None
    apply_import(reviewed)
    session.pop("karne_payload", None)
    session.pop("karne_preview", None)
    messages.success(request, f"{len(rows)} kayıt aktarıldı.")
    return redirect("pool")


@login_required
@permission_required("studios.manage_karne", raise_exception=True)
@require_http_methods(["GET", "POST"])
def page(request):
    context = {}
    if request.method == "POST":
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("select pg_advisory_xact_lock(%s)", [LOCK])
                response = _post(request, context)
            if response:
                return response
        except ValueError as exc:
            context.update(error=str(exc), status=422)
    people = teachers()
    rows = population()
    for row in rows:
        last = row["history"][-1] if row["history"] else None
        row["last_text"] = last and " · ".join(x for x in (
            "STD " + last["studio"], last["term"], RESULTS[last["result"]], last["grade"],
            number_format(last["score"], 1) if last["score"] is not None else "", last["source"]) if x)
        row["status_label"] = STATUSES[row["status"]]
        row["staff"] = ", ".join(label(people[u]) for u in dict.fromkeys(row["last"]) if u in people)
    context.update(rows=rows, statuses=STATUSES, headers=HEADERS)
    return render(request, "studios/pool.html", context, status=context.pop("status", 200))


@login_required
@permission_required("studios.manage_karne", raise_exception=True)
def template(request, kind):
    if kind not in HEADERS:
        raise Http404
    data = xlsx.make_book([("Aktarım", [HEADERS[kind]])], text_cols={0}, formatted=True)
    response = HttpResponse(data, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="Karne_{kind}.xlsx"'
    return response
