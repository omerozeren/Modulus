"""Karne yazmaları aynı stüdyonun satır kilidi altında yapılır."""
import re
import secrets
from collections import Counter

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from modulus import balance, sheet
from modulus.karne_pool import EXCLUDE, norm, parse
from .models import Course, Enrollment, Student, StudioChoice, StudioGroup
from .pool import band, population, read_upload


class Conflict(ValueError):
    pass


CORRECTIONS = ("add", "move", "disable", "enable", "group", "swap_teachers")
ACTIVE_SIZE = Count("enrollments", filter=Q(enrollments__inactive=False))


def enrollment_rows(text, upload=None):
    """Numara ile birlikte varsa listedeki ad soyadı da koru."""
    if upload:
        if text.strip():
            raise ValueError("Dosya yüklemek için yapıştırdığınız listeyi silin veya dosya seçimini kaldırın.")
        grid = read_upload(upload)
    elif "|" in text and "\t" not in text:
        grid = []
        for line in text.splitlines():
            cells = line.strip().removeprefix("|").removesuffix("|").split("|")
            if not all(re.fullmatch(r":?-{3,}:?", cell.strip()) for cell in cells):
                grid.append(cells)
    else:
        # Düz listede virgül, boşluk ve sekme birlikte de kullanılabilir.
        values = text.replace(",", " ").replace(";", " ").split()
        if ("\t" not in text and ";" not in text) or all(re.fullmatch(r"[\w-]*\d[\w-]*", v) for v in values):
            return [{"number": value, "name": ""} for value in values]
        grid = sheet.parse_text(text)
    return parse(grid, "pool")


def _check_name(student, name):
    if not student.name.strip():
        raise ValueError(f"{student.number} için önce öğrenci havuzunda ad soyadı tamamlayın.")
    if name and norm(name) != norm(student.name):
        raise ValueError(f"{student.number} numaralı öğrencinin adı eşleşmiyor. "
                         f"Listede “{name}”, havuzda “{student.name}” yazıyor.")


def enrollment_students(rows, *, lock=False):
    requested = [row["number"] for row in rows]
    if not requested:
        raise ValueError("Öğrenci listesini yapıştırın veya bir dosya seçin.")
    for row in rows:
        if not row["number"]:
            raise ValueError(f'{row["line"]}. satırda öğrenci numarası eksik.')
    duplicates = [number for number, count in Counter(requested).items() if count > 1]
    if duplicates:
        raise ValueError(f"{', '.join(duplicates)} listede birden fazla kez geçiyor. Her numarayı bir kez girin.")
    query = Student.objects.select_for_update().order_by("pk") if lock else Student.objects
    students = query.in_bulk(requested, field_name="number")
    unknown = [n for n in requested if n not in students]
    if unknown:
        raise ValueError("Havuzda bulunamayan numaralar: " + ", ".join(unknown))
    for row in rows:
        _check_name(students[row["number"]], row["name"])
    return [students[number] for number in requested]


def _enroll(course, rows):
    students = enrollment_students(rows, lock=True)
    period = course.period_key
    entries = [Enrollment(student=student, course=course, period=period)
               for student in sorted(students, key=lambda s: s.pk)]
    try:
        with transaction.atomic():
            Enrollment.objects.bulk_create(entries)
    except IntegrityError as exc:
        if exc.__cause__.diag.constraint_name != "unique_student_period":
            raise
        existing = Enrollment.everything.filter(period=period, student__in=students)
        names = ", ".join(str(e.student) for e in existing.select_related("student"))
        raise ValueError(f"{names or 'Bir öğrenci'} bu dönemde zaten kayıtlı. Liste eklenmedi.") from exc
    # Elle ekleme dönem önerisinde elle seçim sayılır. Öneriler yeniden uygulanınca kaybolmaz.
    for entry in entries if not course.extra else ():
        StudioChoice.objects.update_or_create(student=entry.student, period=period, defaults={"studio": course.studio})


def _group(course, data):
    number = int(data.get("capacity") or 0)
    if not 1 <= number <= 5000:
        raise ValueError("Kapasite 1 ile 5000 arasında olmalı.")
    if data.get("group"):
        group = get_object_or_404(course.groups, pk=int(data["group"]))
        if number < group.enrollments.count():
            raise ValueError("Kapasite mevcut öğrenci sayısından küçük olamaz.")
    else:
        code = data.get("code", "").strip().upper()
        if not code or len(code) > 20 or course.groups.filter(code=code).exists():
            raise ValueError("En fazla 20 karakterlik farklı bir grup kodu girin.")
        group = StudioGroup(course=course, code=code)
    teachers = {int(uid) for uid in data.getlist("teachers")}
    if get_user_model().objects.filter(pk__in=teachers, is_active=True, student__isnull=True).count() != len(teachers):
        raise ValueError("Etkin yürütücü hesaplarını seçin.")
    if course.groups.exclude(pk=group.pk).filter(teachers__in=teachers).exists():
        raise ValueError("Yürütücü bu stüdyoda başka bir gruba atanmış.")
    if "topic" in data:
        group.topic = " ".join(data["topic"].split())[:120]
    group.capacity = number
    group.save()
    group.teachers.set(teachers)


def pupils(course, entries, info=None):
    """Dağıtımın kullandığı öğrenci satırları. Not dengesi, öğrencinin bütün geçmiş dönemlerinin ortalamasınadır."""
    info = info or {r["sid"]: r for r in population(course.term, finalized=True)}
    rows = []
    for e in entries:
        r = info[e.student_id]
        fails = sum(x["studio"] == course.studio and x["result"] == "fail" for x in (*r["history"], *r["extras"]))
        rows.append(dict(sid=e.student_id, number=e.student.number, group=e.group.code if e.group else "",
                         pin=e.pinned, past=r["past"], last=r["last"], failed=r["failed"], fails=fails,
                         grade=band(r["average"]), score=r["average"], gender=r["gender"], topics=r["topics"],
                         last_topics=r["last_topics"],
                         repeat=bool(fails or (not course.extra and r["status"] == "repeat" and not r["history"]))))
    return rows


def group_config(groups):
    return [dict(code=g.code, max=g.capacity, topic=g.topic, teachers=[t.pk for t in g.teachers.all()]) for g in groups]


def balance_view(course, entries, groups):
    """Komisyonun dağılımı denetlediği özet: grup ortalaması, kız/erkek sayısı ve kaçınılamayan tekrarlar."""
    names = {t.pk: t.get_full_name() or t.username for g in groups for t in g.teachers.all()}
    config = {g["code"]: g for g in group_config(groups)}
    rows = pupils(course, entries)
    for entry, r in zip(entries, rows):
        entry.average, entry.gender_label = r["score"], Student.GENDERS.get(r["gender"], "")
        group = config.get(r["group"])
        entry.teacher_clash = [names[u] for u in sorted(balance.overlap(r, group))] if group else []
        entry.topic_clash = bool(group and balance.topic_clash(r, group))
    out = []
    for g in groups:
        own = [r for r in rows if r["group"] == g.code]
        scores = [r["score"] for r in own if r["score"] is not None]
        out.append(dict(group=g, n=len(own), average=round(sum(scores) / len(scores), 1) if scores else None,
                        girls=sum(r["gender"] == "K" for r in own), boys=sum(r["gender"] == "E" for r in own),
                        repeat=sum(r["repeat"] for r in own)))
    return dict(groups=out, no_gender=sum(not r["gender"] for r in rows), no_score=sum(r["score"] is None for r in rows),
                teachers=sum(bool(e.teacher_clash) for e in entries), topics=sum(e.topic_clash for e in entries))


def _distribute(course, entries, groups):
    if not entries or not groups:
        raise ValueError("Önce öğrencileri ve grupları ekleyin.")
    rows = pupils(course, entries)
    by_code = {g.code: g for g in groups}
    balance.distribute(rows, group_config(groups), secrets.randbits(64))
    for entry, row in zip(entries, rows):
        entry.group = by_code.get(row["group"])
    Enrollment.objects.bulk_update(entries, ["group"])


def _publish(course, actor, entries, groups, data):
    if data.get("confirm") != "yes":
        raise ValueError("Kesinleştirme onayını işaretleyin.")
    if not entries or not groups or any(not e.group_id for e in entries):
        raise ValueError("Kesinleştirme için bütün öğrencileri gruplara yerleştirin.")
    seen = set()
    for group in groups:
        teachers = {t.pk for t in group.teachers.all() if t.is_active}
        if not teachers or teachers & seen or len(teachers) != len(group.teachers.all()):
            raise ValueError("Her gruba etkin bir yürütücü atayın. Aynı yürütücü iki grupta olamaz.")
        seen.update(teachers)
    course.published_at = timezone.now()
    course.published_by = actor
    from .accounts import auto_issue
    from .jury import ensure_panels
    ensure_panels(course)
    return auto_issue([e.student for e in entries])


def impact(entry, *, reassign=False, keep_midterms=False):
    """Flask karne.impact: akademik kaydı olan dönem kaydı otomatik taşınmaz veya pasifleşmez."""
    from .models import GuestDraft, Jury, ReviewReopen, ScoreDraft
    blockers = []
    panel = Jury.objects.filter(entry=entry).first()
    if panel and not keep_midterms and (panel.midterm1 is not None or panel.midterm2 is not None
                                         or panel.midterm1_state or panel.midterm2_state):
        blockers.append("Vize notu veya katılım")
    if entry.absent or (panel and panel.manual_flag):
        blockers.append("Devam veya inceleme kaydı")
    if panel:
        assigned = Q(reviewer__isnull=False)
        if reassign:
            assigned &= ~Q(role__in=("first", "second"))
        tests = {"Jüri ataması veya notu": panel.reviews.filter(assigned | Q(score__isnull=False)
                                                                | Q(locked__isnull=False) | ~Q(levels=[]) | ~Q(note="")),
                 "Jüri taslağı": GuestDraft.objects.filter(jury=panel),
                 "Kişisel jüri taslağı": ScoreDraft.objects.filter(review__jury=panel),
                 "Düzeltme geçmişi": ReviewReopen.objects.filter(review__jury=panel),
                 "Konuk girişi": panel.guest_entries.all()}
        blockers += [f"{title} ({n})" for title, q in tests.items() if (n := q.count())]
        if panel.panel is not None:
            blockers.append("Ekip puanı")
        if panel.final is not None:
            blockers.append("Hakem kararı")
    return blockers


def _free(entry):
    blocked = impact(entry)
    if blocked:
        raise ValueError("Önce akademik düzeltme gerekli. " + " · ".join(blocked))


def group_suggestion(count, groups):
    if not count:
        return None
    needed = balance.recommend(count)
    sizes = Counter(balance.size_pattern(count, needed))
    return dict(students=count, count=needed, sizes=" + ".join(f"{n} × {size} kişi" for size, n in sizes.items()),
                missing=max(0, needed - len(groups)), short=max(0, count - sum(g.capacity for g in groups)),
                teachers=max(0, needed - sum(any(t.is_active for t in g.teachers.all()) for g in groups)))


def _suggest_groups(course):
    codes = set(course.groups.values_list("code", flat=True))
    missing = balance.recommend(course.enrollments.count()) - len(codes)
    if missing <= 0:
        raise ValueError("Yeni grup gerekmiyor. Mevcut grupları kontrol edin.")
    i, added = 0, []
    while len(added) < missing:
        code = chr(65 + i) if i < 26 else f"G{i+1}"
        i += 1
        if code not in codes:
            added.append(StudioGroup(course=course, code=code, capacity=12))
    StudioGroup.objects.bulk_create(added)


def _check_teachers(course, group, old, new, swapping):
    from .models import Review, GuestDraft
    if not new:
        raise ValueError("Kesinleşmiş grupta en az bir etkin yürütücü olmalı.")
    if old == new:
        return
    reviews = Review.objects.filter(jury__entry__course=course)
    unit = [g for g in course.groups.all() if g.unit_key == group.unit_key]
    # Yeni yürütücü aynı birimde bağımsız değerlendirme veya hakemlik yapamaz.
    conflicts = reviews.filter(jury__entry__group__in=unit, reviewer__in=new - old).exclude(role="team")
    started = Q(locked__isnull=False) | Q(score__isnull=False) | ~Q(levels=[]) | ~Q(note="") | Q(drafts__isnull=False)
    if conflicts.filter(started | Q(reopens__isnull=False)).exists():
        raise ValueError("Yeni yürütücünün bu birimde başlamış bağımsız değerlendirmesi veya hakemliği var.")
    if (reviews.filter(jury__entry__group=group, role="team", locked__isnull=True).filter(started).exists()
            or GuestDraft.objects.filter(jury__entry__group=group, user__in=old - new).exists()):
        raise ValueError("Önce akademik düzeltme gerekli. Açık yürütücü veya konuk taslağını tamamlayın.")
    if not swapping:
        outgoing = reviews.filter(role__in=("first", "second"), reviewer__in=old - new, locked__isnull=True)
        if outgoing.filter(started | Q(reopens__isnull=False)).exists():
            raise ValueError("Ayrılacak yürütücünün başlamış bağımsız değerlendirmesini önce tamamlayın.")


def _correct_group(course, actor, data):
    from .models import log
    from .jury import release_invalid, assign_referees
    group = get_object_or_404(course.groups, pk=int(data.get("group") or 0))
    old = {t.pk for t in group.teachers.all()}
    swap = data["action"] == "swap_teachers"
    if swap:
        other = get_object_or_404(course.groups.exclude(pk=group.pk), pk=int(data.get("other") or 0))
        new = {t.pk for t in other.teachers.all()}
        if get_user_model().objects.filter(pk__in=old | new, is_active=True, student__isnull=True).count() != len(old | new):
            raise ValueError("Takas için her iki grupta da etkin yürütücü hesapları olmalı.")
        _check_teachers(course, other, new, old, True)
    else:
        new = {int(uid) for uid in data.getlist("teachers")}
    _check_teachers(course, group, old, new, swap)
    if swap:
        group.teachers.set(new)
        other.teachers.set(old)
    else:
        _group(course, data)
    if new != old:
        course.external_raters.remove(*(new - old))
        released = release_invalid(course)
        assign_referees(course)
        label = f"{group.code} ↔ {other.code}" if swap else group.code
        log(actor, "Yürütücü değişikliği", f"{course} · {label} · {sorted(old)} → {sorted(new)} · "
            f"{released} bağımsız görev dağıtım bekliyor")


def _correct(course, actor, action, data):
    """Kesinleşmiş stüdyoda düzeltme (Flask karne.correct ve change_group)."""
    from .jury import ensure_panels
    from .pool import set_student
    if action in ("group", "swap_teachers"):
        return _correct_group(course, actor, data)
    if action == "add":
        number = " ".join(str(data.get("number", "")).split())
        name = " ".join(str(data.get("name", "")).split())
        student = Student.objects.filter(number__iexact=number).first()
        if not student:
            set_student(None, number, name, "active", True)
            student = Student.objects.get(number=number)
        _check_name(student, name)
        row = next(r for r in population(course.term, finalized=True) if r["sid"] == student.pk)
        if not row["active"] or row["status"] in EXCLUDE - ({"complete", "skip"} if course.extra else set()):
            raise ValueError("Öğrenciyi havuzda aktifleştirin.")
        if Enrollment.everything.filter(student=student, period=course.period_key).exists():
            raise ValueError("Öğrencinin bu dönemde bir kaydı var. Mevcut kaydı düzeltin.")
        group = course.groups.filter(pk=int(data.get("group") or 0)).first()
        if not group:
            raise ValueError("Seçilen grup stüdyoya ait değil.")
        Enrollment.objects.create(student=student, course=course, group=group)
        if not course.extra:
            StudioChoice.objects.update_or_create(student=student, period=course.period_key,
                                                  defaults={"studio": course.studio})
        ensure_panels(course)
        from .accounts import auto_issue
        return auto_issue([Student.objects.select_related("user").get(pk=student.pk)])
    entry = get_object_or_404(Enrollment.everything.select_related("student"), course=course,
                              pk=int(data.get("entry") or 0))
    if action == "move" and not entry.inactive:
        group = course.groups.filter(pk=int(data.get("group") or 0)).exclude(pk=entry.group_id).first()
        if not group:
            raise ValueError("Aynı stüdyodan başka bir grup seçin.")
        # Tekil vize puanları öğrencide kalır. Birime bağlı konuk ve jüri kayıtları taşınmaz.
        from .jury import distribute
        from .models import JuryGuest, log
        reassign = data.get("reassign") == "yes"
        guests = JuryGuest.objects.filter(group_id__in=(entry.group_id, group.pk),
                                         exam__in=("vize1", "vize2"), active=True)
        blockers = impact(entry, reassign=reassign, keep_midterms=not guests.exists())
        if blockers:
            raise ValueError("Önce akademik düzeltme gerekli. " + " · ".join(blockers))
        old = entry.group
        entry.group = group
        entry.save(update_fields=["group"])
        if reassign and hasattr(entry, "jury") and entry.jury.reviews.filter(reviewer__isnull=False).exists():
            distribute(course, only=[entry.pk])
        log(actor, "Öğrencinin grubu değişti", f"{course} · kayıt {entry.pk} · {old.code} → {group.code}")
    elif action == "disable" and not entry.inactive:
        _free(entry)
        entry.inactive = True
        entry.save(update_fields=["inactive"])
        # Etki denetimi jüri kaydının boş olduğunu gösterdi; yeniden etkinleşince yeniden açılır.
        if hasattr(entry, "jury"):
            entry.jury.delete()
    elif action == "enable" and entry.inactive:
        if not entry.student.active:
            raise ValueError("Önce öğrenci hesabını etkinleştirin.")
        entry.inactive = False
        entry.save(update_fields=["inactive"])
        ensure_panels(course)
    else:
        raise ValueError("Geçersiz işlem.")


@transaction.atomic
def apply_change(pk, actor, data, *, upload=None):
    if not actor.has_perm("studios.manage_karne"):
        raise PermissionDenied
    action = data.get("action")
    if action == "enroll":
        rows = enrollment_rows(data.get("numbers", ""), upload)
    course = get_object_or_404(Course.objects.select_for_update(), pk=pk)
    if course.closed or (course.published_at and action not in CORRECTIONS):
        raise ValueError("Bu stüdyonun planı değişikliğe kapalı.")
    if str(data.get("revision")) != str(course.revision):
        raise Conflict("Plan değişti. İşleminiz kaydedilmedi. Güncel listeyi kontrol edin.")
    creds = []
    if course.published_at:
        creds = _correct(course, actor, action, data) or []
    elif action == "enroll":
        _enroll(course, rows)
    elif action == "group":
        _group(course, data)
    elif action == "suggest_groups":
        _suggest_groups(course)
    elif action == "delete_group":
        group = get_object_or_404(course.groups, pk=int(data.get("group") or 0))
        if group.enrollments.exists():
            raise ValueError("Grubu kaldırmadan önce öğrencilerini başka gruplara taşıyın.")
        group.delete()
    elif action in ("remove", "place"):
        entry = get_object_or_404(course.enrollments, pk=int(data.get("entry") or 0))
        if action == "remove":
            entry.delete()
            if not course.extra:
                StudioChoice.objects.update_or_create(student_id=entry.student_id, period=entry.period,
                                                      defaults={"studio": ""})
        else:
            entry.group = course.groups.filter(pk=int(data.get("group") or 0)).first()
            if data.get("group") and not entry.group:
                raise ValueError("Grup bu stüdyoya ait değil.")
            entry.pinned = data.get("pinned") == "yes"
            if entry.pinned and not entry.group:
                raise ValueError("Sabitlemek için grup seçin.")
            entry.save()
    elif action in ("distribute", "publish"):
        entries = list(course.enrollments.select_related("student", "group"))
        groups = list(course.groups.prefetch_related("teachers"))
        if action == "distribute":
            _distribute(course, entries, groups)
        else:
            creds = _publish(course, actor, entries, groups, data)
    else:
        raise ValueError("İşlem seçin.")
    if course.groups.annotate(size=ACTIVE_SIZE).filter(size__gt=F("capacity")).exists():
        raise ValueError("Grup kapasitesi aşıldı. Başka bir grup seçin.")
    course.revision += 1
    course.save(update_fields=["revision", "published_at", "published_by"])
    return creds
