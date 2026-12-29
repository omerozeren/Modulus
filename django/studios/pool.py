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

from modulus import service, sheet, xlsx
from modulus.balance import EXTRA, STUDIOS, title, topics
from modulus.db import academic_key, term_parts
from modulus.karne_pool import (EXCLUDE, HEADERS, OUTCOME, RESULTS, STAT_LABELS, STATUSES, column, norm, parse,
                                studio as main_studio, valid_term)
from . import initial_history
from .models import Course, Enrollment, ObsRecord, Student, log

# Cinsiyet ve proje konusu isteğe bağlıdır; başlıksız tabloda sütun sırası bozulmasın diye sona eklenir.
HEADERS = {kind: [*cols, *(["Cinsiyet"] if kind == "pool" else ["Proje konusu"])] for kind, cols in HEADERS.items()}
IMPORT_HEADERS = {**HEADERS, "initial": initial_history.COLUMNS}
GENDERS = {"": "", "k": "K", "kiz": "K", "kadin": "K", "e": "E", "erkek": "E"}
# Yalnızca harf notu olan dönemler için yaklaşık puan (YÖK 4'lük → 100'lük dönüşümü). Puan varsa puan kullanılır.
LETTERS = {"AA": 100, "BA": 88.33, "BB": 76.66, "CB": 65, "CC": 53.33, "DC": 41.66, "DD": 30, "FD": 15, "FF": 0}
LOCK = 7310  # Havuz yazmaları Flask'taki "begin immediate" gibi sırayla yapılır.


def studio(value):
    """I–VIII ya da ek proje kodu ("Yapı Uygulama" → YU, "Restorasyon" → RES)."""
    key = norm(value)
    for code, name in EXTRA.items():
        if key and (key == code.lower() or key.startswith(norm(name))):
            return code
    return main_studio(value)


def slot(term, value):
    """Öğrenci başına dönem anahtarı; ek proje aynı dönemdeki stüdyo kaydının üzerine yazılmaz."""
    try:
        code = studio(value)
    except ValueError:
        code = ""
    return academic_key(term) + (f":{code}" if code in EXTRA else "")


def average(records):
    """Sonucu belli bütün dönemlerin ortalaması (kaldığı dönemler dahil)."""
    values = [x["score"] if x["score"] is not None else LETTERS.get(x["grade"].upper()) for x in records
              if x["result"] in ("pass", "fail")]
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 1) if values else None


def band(value):
    """Dağıtımda gruplar arasında eşitlenen ortalama aralığı."""
    if value is None:
        return ""
    return next(name for low, name in ((85, "85+"), (75, "75–84"), (65, "65–74"), (50, "50–64"), (0, "0–49"))
                if value >= low)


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
    counts = Counter((r["number"].casefold(), slot(r["term"], r["studio"])) for r in rows)
    suggestions, grades = {}, {}
    out = []
    for i, src in enumerate(rows):
        r = dict(src, errors=[], warnings=[], pick=[], teachers=[], unresolved=[], period="", state="")
        out.append(r)
        num, term = r["number"].casefold(), r["term"]
        st = existing.get(num)
        r["sid"] = st.pk if st else None
        if counts[num, slot(term, r["studio"])] > 1:
            r["errors"].append("Mükerrer öğrenci ve dönem.")
        if not re.fullmatch(r"[\w-]{1,40}", num):
            r["errors"].append("Öğrenci numarasını kontrol edin.")
        if not st and kind not in ("pool", "initial") and not (kind == "history" and r["name"]):
            r["errors"].append("Önce öğrenci havuzuna ekleyin veya ad soyad ile ilk aktarımı kullanın.")
        if kind == "initial" and not st and not r["name"]:
            r["errors"].append("Yeni öğrenci için ad soyad gerekli.")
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
            if r["studio"] in EXTRA:
                if not r["period"]:
                    raise ValueError("Yapı Uygulama ve Restorasyon kaydı için dönem gerekli.")
                r["period"] += f":{r['studio']}"
            if norm(r.get("gender", "")) not in GENDERS:
                raise ValueError("Cinsiyet Kız ya da Erkek olmalı (boş bırakılabilir).")
            r["gender"] = GENDERS[norm(r.get("gender", ""))]
            r["topic"] = " ".join(r.get("topic", "").split())[:120]
            if not r["studio"] and (kind != "pool" or r["grade"] or r["result"] or r["score"] or r["staff"]):
                raise ValueError("Sonuç için stüdyo gerekli.")
            r["grade"] = r["grade"].upper()
            if kind == "initial" and not r["result"] and r["grade"]:
                key = grades.setdefault(r["grade"], f"grade_{len(grades)}")
                r["grade_key"] = key
                if choices is not None:
                    r["result"] = choices.get(key, "")
                    if r["result"] not in RESULTS.values():
                        raise ValueError(f"{r['grade']} harf notunun sonucunu seçin.")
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
                r["previous"] = [prev.studio, prev.grade, prev.result, prev.score, prev.teachers, prev.unresolved]
                r["warnings"].append(f"Mevcut OBS kaydı · {short(prev.studio)} {prev.grade} {RESULTS[prev.result]}")
                if not r["staff"]:
                    r["teachers"] = list(prev.teachers)
                    r["unresolved"] = list(prev.unresolved)
            if r.get("calculated"):
                r["warnings"].append(f"Geçme sınırı {r['calculated']} ile hesaplandı.")
            if r["studio"] and r["outcome"] == "pending" and not r.get("grade_key"):
                r["warnings"].append("Sonuç bekleniyor. Otomatik stüdyo önerisi yapılmaz.")
            if kind == "initial" and not r["staff"] and not r["teachers"]:
                r["warnings"].append("Yürütücü eksik. Bu dönem için hoca tekrarı denetlenemez.")
        except ValueError as e:
            r["errors"].append(str(e))
        for j, name in enumerate(r["staff"]):
            key = f"match_{i}_{j}"
            # Önce benzersiz kullanıcı adı veya e-posta.
            exact = unique[name.casefold()]
            byname = named[norm(name)]
            if len(exact | byname) == 1:
                uid = next(iter(exact | byname))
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


def short(code):
    return title(code) if code in EXTRA else f"STD {code}"


def set_student(sid, number, name, status, enabled, gender=None):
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
    if gender is not None:
        if gender not in ("", *Student.GENDERS):
            raise ValueError("Cinsiyet seçimini kontrol edin.")
        student.gender = gender
    student.save()
    # Flask'ta pasif öğrenci giriş yapamaz. Django'da bunu giriş hesabı taşır.
    if student.user_id and student.user.is_active != enabled:
        student.user.is_active = enabled
        student.user.save(update_fields=["is_active"])
    return student.pk


def apply_import(records):
    if not records or any(r["errors"] for r in records):
        raise ValueError("İşaretli satırları düzeltin. Hiçbir kayıt değişmedi.")
    students = Student.objects.in_bulk([r["number"] for r in records], field_name="number")
    missing = {r["number"]: r["name"] for r in records if r["number"] not in students}
    added = Student.objects.bulk_create([Student(number=n, name=name) for n, name in missing.items()])
    students.update({s.number: s for s in added})
    updates, previous = {}, []
    for r in records:
        student = students[r["number"]]
        if r["name"] and not student.name:
            student.name = r["name"]
        if r["state"]:
            student.status = r["state"]
        if r.get("gender"):
            student.gender = r["gender"]
        updates[student.pk] = student
        if r["studio"]:
            previous.append(ObsRecord(student=student, period=r["period"], term=r["term"], studio=r["studio"],
                                      grade=r["grade"], result=r["outcome"], score=r["score"], topic=r["topic"],
                                      teachers=r["teachers"], unresolved=r["unresolved"]))
    Student.objects.bulk_update(list(updates.values()), ["name", "status", "gender"], batch_size=400)
    ObsRecord.objects.bulk_create(previous, update_conflicts=True, unique_fields=["student", "period"],
                                  update_fields=["term", "studio", "grade", "result", "score", "topic", "teachers", "unresolved"])


def histories(before="", *, finalized=False, studios=STUDIOS):
    """Her dönemi tek kez say. OBS başarı kaydı aynı dönem için önceliklidir."""
    from .jury import criteria, result
    history = defaultdict(dict)
    limit = term_parts(before)["sort"][:2] if before else None
    for c in Course.objects.filter(published_at__isnull=False, studio__in=studios).order_by("pk"):
        if limit and term_parts(c.term)["sort"][:2] >= limit:
            continue
        entries = (Enrollment.objects.filter(course=c, group__isnull=False).select_related("course", "jury")
                   .prefetch_related("jury__reviews", "jury__guest_entries__guest", "group__guests", "group__teachers")
                   .order_by("pk"))
        for e in entries:
            waiting_close = finalized and not c.closed
            it = result(e.jury) if not waiting_close and hasattr(e, "jury") else None
            outcome = "pending"
            if it and it["grade"] is not None and it["status"] in ("Tamam", "Hakem kararı"):
                outcome = "pass" if it["success"] == "Geçti" else "fail"
            history[e.student_id][c.period_key] = dict(
                topic=e.group.topic or criteria(c).get("topic", ""),
                studio=c.studio, term=c.term, result=outcome, grade="", source="MODULUS", waiting_close=waiting_close,
                score=it["grade"] if outcome != "pending" else None,
                teachers=sorted(t.pk for t in e.group.teachers.all()), unresolved=[])
    for r in ObsRecord.objects.filter(studio__in=studios).order_by("period", "pk"):
        if limit and r.term and term_parts(r.term)["sort"][:2] >= limit:
            continue
        records = history[r.student_id]
        local = records.get(r.period)
        ids, score, topic = list(r.teachers), r.score, r.topic
        if local and local["studio"] == r.studio:
            ids = sorted(set(ids) | set(local["teachers"]))
            topic = topic or local["topic"]
            if score is None and r.result == local["result"]:
                score = local["score"]
        records[r.period] = dict(period=r.period, term=r.term, studio=r.studio, grade=r.grade, result=r.result,
                                 score=score, topic=topic, teachers=ids, unresolved=list(r.unresolved), source="OBS")
    ordered = {}
    for sid, records in history.items():
        # Dönemsiz ilk yükleme yalnızca başlangıç bilgisidir. Aynı denemeyi iki kez sayma.
        first = records.get("")
        if first and any(k and x["studio"] == first["studio"] for k, x in records.items()):
            del records[""]
        ordered[sid] = sorted(records.values(), key=lambda r: term_parts(r["term"])["sort"])
    return ordered


def population(before="", *, finalized=False):
    histories_by_id = histories(before, finalized=finalized)
    extras_by_id = histories(before, finalized=finalized, studios=tuple(EXTRA))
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
        elif prev.get("waiting_close"):
            reason = "Dönem kapanışı bekleniyor"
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
        extras = extras_by_id.get(s.pk, [])  # ilerlemeyi etkilemez; ortalama, hoca ve konu tekrarında sayılır
        every = sorted([*h, *extras], key=lambda x: term_parts(x["term"])["sort"])
        recent = academic_key(every[-1]["term"]) if every else ""
        last_topics = {t for x in every if academic_key(x["term"]) == recent for t in topics(x["topic"])}
        past = [u for x in every for u in x["teachers"]]
        failed = [u for x in every if x["result"] == "fail" for u in x["teachers"]]
        missing = (not h or any(not x["teachers"] or x["unresolved"] for x in h) or
                   not set(STUDIOS[:STUDIOS.index(prev["studio"])]).issubset({x["studio"] for x in h}))
        rows.append(dict(sid=s.pk, number=s.number, name=s.name, active=s.active,
                         status=status, studio=dest, suggested=dest, reason=reason, group="", pin=False, manual=False,
                         grade=prev.get("grade", "") if outcome in ("pass", "fail") else "",
                         score=prev.get("score") if outcome in ("pass", "fail") else None,
                         past=past, last=prev.get("teachers", []), failed=failed, missing=bool(missing),
                         average=average(every), gender=s.gender, extras=extras, last_topics=last_topics,
                         topics={t for x in every for t in topics(x["topic"])},
                         repeat=outcome == "fail" or (status == "repeat" and not h), history=h,
                         fails=sum(x["result"] == "fail" and x["studio"] == dest for x in h)))
    return rows


def review_context(review, kind, rows, people):
    matches = {}
    for r in review:
        for key, name, options in r["pick"]:
            matches.setdefault(name, (key, options))
        r["matched"] = [label(people[uid]) for uid in r["teachers"] if uid in people]
    grades = {r["grade_key"]: r["grade"] for r in review if r.get("grade_key")}
    return dict(review=review, kind=kind, raw=json.dumps(rows, ensure_ascii=False, separators=(",", ":")), grades=grades,
                new_students=len({r["number"] for r in review if not r["sid"]}),
                student_count=len({r["number"] for r in review}),
                staff_options=[(uid, label(u), u.username) for uid, u in people.items()],
                errors=sum(bool(r["errors"]) for r in review),
                matches=[(key, name, [(uid, f"{label(people[uid])} · {people[uid].username}") for uid in options])
                         for name, (key, options) in matches.items()])


def read_upload(upload):
    if upload.size > 10 * 1024 * 1024:
        raise ValueError("Dosya en fazla 10 MB olabilir.")
    try:
        return xlsx.read_file(upload.name, upload.read())
    except (BadZipFile, ParseError, csv.Error, RuntimeError) as exc:
        raise ValueError("Dosya okunamadı. Excel'de yeni bir .xlsx veya .csv dosyası olarak kaydedip tekrar deneyin.") from exc


def resolve_teacher(name, selected):
    if not name or not selected.isdecimal() or int(selected) not in teachers():
        raise ValueError("Geçmişteki yürütücü için bir hesap seçin.")
    records = list(ObsRecord.objects.select_for_update().filter(unresolved__contains=[name]))
    if not records:
        raise ValueError("Bu ad daha önce eşleştirildi. Listeyi kontrol edin.")
    for record in records:
        record.teachers = list(dict.fromkeys([*record.teachers, int(selected)]))
        record.unresolved = [other for other in record.unresolved if other != name]
    ObsRecord.objects.bulk_update(records, ["teachers", "unresolved"], batch_size=400)
    return len(records)


def _post(request, context):
    f, session = request.POST, request.session
    act = f.get("act")
    if act == "resolve_teacher":
        uid = f.get("teacher", "")
        count = resolve_teacher(f.get("name", ""), uid)
        log(request.user, "Geçmiş yürütücü eşleştirmesi", f"Hesap {uid} · {count} dönem kaydı")
        messages.success(request, f"{count} dönem kaydı yürütücü hesabıyla eşleştirildi.")
        return redirect("pool")
    if act == "student":
        sid = f.get("sid", "")
        set_student(int(sid) if sid.isdigit() else None, sheet.clean(f.get("number")), sheet.clean(f.get("name")),
                    f.get("status"), bool(f.get("active")), f.get("gender"))
        messages.success(request, "Öğrenci bilgileri kaydedildi.")
        return redirect("pool")
    kind = f.get("kind")
    if act not in ("preview", "import") or kind not in IMPORT_HEADERS:
        raise ValueError("Aktarım türünü seçin.")
    if act == "preview":
        upload = request.FILES.get("file")
        text = f.get("text", "")
        if upload and text.strip():
            raise ValueError("Tek kaynak seçin. Dosya yükleyecekseniz yapıştırılan metni temizleyin.")
        grid = read_upload(upload) if upload else sheet.parse_text(text)
        if kind == "initial":
            rows = initial_history.parse_initial(grid, f.get("threshold", ""))
        elif kind == "history" and grid and any(column(c) in ("name", "first") for c in grid[0]):
            rows = initial_history.parse_initial(grid)
        else:
            rows = parse(grid, kind, IMPORT_HEADERS[kind])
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
    choices.update({r["grade_key"]: f.get(r["grade_key"], "") for r in review if r.get("grade_key")})
    reviewed = preview(rows, kind, choices)
    if any(r["errors"] for r in reviewed):
        context.update(review_context(reviewed, kind, rows, teachers()), status=422)
        return None
    apply_import(reviewed)
    log(request.user, "Karne aktarımı", f"{kind} · {len(reviewed)} satır")
    session.pop("karne_payload", None)
    session.pop("karne_preview", None)
    messages.success(request, f"{len(rows)} kayıt aktarıldı.")
    return redirect("plans" if kind == "initial" else "pool")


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
    rows = population(finalized=True)
    for row in rows:
        for record in (*row["history"], *row["extras"]):
            record["short"] = short(record["studio"])
            record["names"] = [label(people[uid]) for uid in record["teachers"] if uid in people]
            record["outcome"] = RESULTS[record["result"]]
        row["records"], row["extras_n"] = [*row["history"], *row["extras"]], len(row["extras"])
        last = row["history"][-1] if row["history"] else None
        row["last_text"] = last and " · ".join(x for x in (
            "STD " + last["studio"], last["term"], RESULTS[last["result"]], last["grade"],
            number_format(last["score"], 1) if last["score"] is not None else "", last["source"]) if x)
        row["status_label"] = STATUSES[row["status"]]
        row["staff"] = ", ".join(label(people[u]) for u in dict.fromkeys(row["last"]) if u in people)
    unresolved = Counter(name for names in ObsRecord.objects.exclude(unresolved=[]).values_list("unresolved", flat=True)
                         for name in set(names))
    context.update(rows=rows, statuses=STATUSES, headers=HEADERS, genders=Student.GENDERS.items(), unresolved=sorted(unresolved.items()),
                   staff_accounts=[(uid, label(u), u.username) for uid, u in people.items()] if unresolved else [],
                   initial=request.GET.get("ilk") == "1" or request.POST.get("kind") == "initial")
    return render(request, "studios/pool.html", context, status=context.pop("status", 200))


@login_required
@permission_required("studios.manage_karne", raise_exception=True)
def template(request, kind):
    if kind not in IMPORT_HEADERS:
        raise Http404
    data = (initial_history.workbook() if kind == "initial" else
            xlsx.make_book([("Aktarım", [HEADERS[kind]])], text_cols={0}, formatted=True))
    response = HttpResponse(data, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="Karne_{kind}.xlsx"'
    return response
