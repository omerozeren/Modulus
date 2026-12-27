import json
from collections import Counter, defaultdict
from pathlib import Path

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from modulus import rules
from . import guests
from .models import EXAMS, KINDS, Course, Delivery, Jury, Review, ReviewReopen, ScoreDraft, StudioGroup

TEMPLATES = json.loads(Path(rules.__file__).with_name("studios.json").read_text(encoding="utf-8"))


def criteria(course):
    return course.criteria or TEMPLATES[course.studio]


def opinions(panel):
    return {r.role: dict(levels=r.levels, score=r.score, label=r.get_role_display(), note=r.note)
            for r in panel.reviews.all() if r.locked}


def exams(panel):
    tests = [rules.vize_exam(panel.midterm1, panel.midterm1_state), rules.vize_exam(panel.midterm2, panel.midterm2_state)]
    group = panel.entry.group
    if not group:
        return tests
    entries = list(panel.guest_entries.all())
    invited = list(group.guests.all())
    for key, test in zip(("vize1", "vize2"), tests):
        records = {e.guest_id: e for e in entries if e.guest.exam == key}
        scores = [rules.score(e.levels, panel.criteria["weights"]) for e in records.values() if e.status == "puan"]
        pending = sum(g.exam == key and g.active and g.pk not in records for g in invited)
        weight = group.teacher_weight(key)
        test.update(guest_count=len(scores), pending=pending, teacher_weight=weight,
                    guest_mean=rules.r1(sum(scores) / len(scores)) if scores else None)
        if test["value"] is not None:
            if pending and weight < 100:
                test.update(value=None, code="puan_bekliyor", text="Konuk notu bekleniyor")
            elif scores:
                test["value"] = rules.r1(guests.weighted(test["value"], scores, weight))
    return tests


def result(panel):
    tests = exams(panel)
    mid = rules.vize(tests[0]["value"], tests[1]["value"])
    course = panel.entry.course
    if panel.entry.absent:
        outcome = {"status": "Devamsız", "mean": None, "final": None, "flags": [], "done": 0}
    else:
        votes = opinions(panel)
        main = [votes[key] for key in ("team", "first", "second") if key in votes]
        decision = {"final": panel.final} if panel.final is not None else None
        outcome = rules.project_result(main, decision, panel.criteria["critical"], panel.criteria["labels"],
                                       course.pass_mark, course.diff_threshold, panel.manual_flag, vize_score=mid,
                                       vize_weight=course.vize_weight, final_min=course.final_min,
                                       manual_reason=panel.manual_reason)
    # Vizenin etkisi sıfırsa girilmemiş vize, tamamlanmış bir final sonucunu engellemez.
    term_mid = 0 if course.vize_weight == 0 else mid
    outcome.update(rules.term_grade(term_mid, outcome["final"], course.vize_weight, course.final_min), vize=mid,
                   exams=tests)
    outcome["success"] = "–" if panel.entry.absent else rules.success(
        outcome["final"], outcome["grade"], outcome["below_min"], course.pass_mark)
    return outcome


TEAM, INDEPENDENT = "team", ("first", "second")


def ensure_panels(course):
    """Kesinleşmiş her kayıt için boş jüri: yürütücü değerlendirmesi ve iki bağımsız görev (Flask _create_review_slots)."""
    missing = list(course.enrollments.filter(group__isnull=False, jury__isnull=True))
    panels = Jury.objects.bulk_create([Jury(entry=e, criteria=criteria(course)) for e in missing])
    Review.objects.bulk_create([Review(jury=p, role=role) for p in panels for role in (TEAM, *INDEPENDENT)])


def staff():
    return get_user_model().objects.filter(is_active=True, student__isnull=True, is_superuser=False)


def internal_units(groups, active_only=False):
    return {t.pk: g.unit_key for g in groups for t in g.teachers.all() if t.is_active or not active_only}


def release_invalid(course):
    """Kilitsiz ve artık geçersiz bağımsız görevleri serbest bırakır: kapalı hesap, devamsız öğrenci, stüdyodan ya da havuzdan
    çıkarılan hoca, öğrencinin birimine geçmiş hoca. Kilitli görüşlere dokunulmaz."""
    internal = internal_units(course.groups.prefetch_related("teachers"))
    pool = set(course.external_raters.values_list("pk", flat=True))
    n = 0
    for r in Review.objects.filter(jury__entry__course=course, role__in=INDEPENDENT, locked__isnull=True,
                                   reviewer__isnull=False).select_related("reviewer", "jury__entry__group"):
        uid, unit = r.reviewer_id, r.jury.entry.group.unit_key
        if not (r.reviewer.is_active and not r.jury.entry.absent and ((uid in internal and internal[uid] != unit)
                                          or (uid not in internal and uid in pool))):
            r.reviewer = None
            r.save(update_fields=["reviewer"])
            n += 1
    return n


@transaction.atomic
def distribute(course, dry=False, only=None):
    """Eksik bağımsız jüri görevlerini dağıtır; kilitli görevler yeniden dağıtılmaz. Tohum stüdyo kimliğidir,
    böylece ön izleme (dry) ile gerçek dağıtım aynı planı üretir."""
    point = transaction.savepoint()
    released = release_invalid(course)
    groups = list(course.groups.prefetch_related("teachers"))
    internal = internal_units(groups, active_only=True)
    every = internal_units(groups)
    external = [u.pk for u in course.external_raters.filter(is_active=True) if u.pk not in every]
    slots = list(Review.objects.filter(jury__entry__course=course, role__in=INDEPENDENT)
                 .select_related("jury__entry__group").order_by("jury__entry_id", "role"))
    load = Counter(r.reviewer_id for r in slots if r.reviewer_id)
    by_entry = defaultdict(list)
    for r in slots:
        by_entry[r.jury.entry_id].append(r)
    # Yürütücü değişse de eski puanı veren kişi aynı projenin bağımsız jürisi olamaz.
    excluded = defaultdict(set)
    for eid, uid in Review.objects.filter(jury__entry__course=course, role__in=(TEAM, "referee"),
                                           reviewer__isnull=False).values_list("jury__entry_id", "reviewer_id"):
        excluded[eid].add(uid)
    students = []
    for eid, rows in by_entry.items():
        if rows[0].jury.entry.absent or (only is not None and eid not in only):
            continue
        have = [r.reviewer_id for r in rows if r.reviewer_id]
        students.append(dict(id=eid, unit=rows[0].jury.entry.group.unit_key, have=have, need=2 - len(have), exclude=excluded[eid]))
    plan, missing = rules.plan_external(students, internal, external, load, seed=course.pk)
    assigned = 0
    for eid, picks in plan.items():
        for uid, r in zip(picks, [r for r in by_entry[eid] if not r.reviewer_id]):
            r.reviewer_id = uid
            r.save(update_fields=["reviewer"])
            load[uid] += 1
            assigned += 1
    load = Counter(r.reviewer_id for r in slots if r.reviewer_id and not r.jury.entry.absent)
    for uid in [*internal, *external]:
        load.setdefault(uid, 0)
    if dry:
        transaction.savepoint_rollback(point)
    else:
        transaction.savepoint_commit(point)
    return dict(assigned=assigned, released=released, missing=missing, load=dict(load),
                internal=internal, external=external)


def set_absent(course, entry, absent):
    """Devamsızlık: işaretlenince kilitsiz bağımsız jüri görevleri serbest kalır; kaldırılınca var olan puanlar
    korunur ve eksik görevler yeniden dağıtılır."""
    entry.absent = absent
    entry.save(update_fields=["absent"])
    ensure_panels(course)
    if absent:
        Review.objects.filter(jury__entry=entry, role__in=INDEPENDENT, locked__isnull=True).update(reviewer=None)
    else:
        distribute(course, only=[entry.pk])


def assign_referees(course):
    """Hakemde bekleyen her projeyi uygun hakemler arasında yükü dengeleyerek bir hakeme atar. Hakem öğrencinin
    biriminden olamaz, projeye görüş vermiş olamaz; koordinatör ve yöneticiler puanları gördüğü için hakem olamaz.
    Geçersizleşen kilitsiz atama kaldırılıp yeniden yapılır. Dönüş: uygun hakem bulunamayan kayıtlar."""
    mods = sorted(course.moderators.filter(is_active=True, is_superuser=False)
                  .exclude(pk=course.coordinator_id).values_list("pk", flat=True))
    units = defaultdict(set)
    for g in course.groups.prefetch_related("teachers"):
        units[g.unit_key] |= {t.pk for t in g.teachers.all()}
    load = Counter(Review.objects.filter(jury__entry__course=course, role="referee")
                   .values_list("reviewer_id", flat=True))
    none = []
    for panel in Jury.objects.filter(entry__course=course).select_related("entry__group", "entry__course").prefetch_related("reviews", "guest_entries__guest", "entry__group__guests"):
        if result(panel)["status"] != "Hakemde":
            continue
        reviews = list(panel.reviews.all())
        ref = next((r for r in reviews if r.role == "referee"), None)
        raters = {r.reviewer_id for r in reviews if r.role != "referee"}
        ok = [m for m in mods if m not in units[panel.entry.group.unit_key] and m not in raters]
        if ref and (ref.locked or ref.reviewer_id in ok):
            continue
        if ref:
            ref.delete()
            load[ref.reviewer_id] -= 1
        if not ok:
            none.append(panel.entry_id)
            continue
        pick = min(ok, key=lambda u: (load[u], u))
        Review.objects.create(jury=panel, role="referee", reviewer_id=pick)
        load[pick] += 1
    return none


def set_units(course, data):
    """Her gruba seçilen ortak birim numarası; bir birimde en az iki grup olur."""
    groups = list(course.groups.all())
    pick = defaultdict(list)
    for g in groups:
        if data.get(f"unit_{g.pk}"):
            pick[data[f"unit_{g.pk}"]].append(g.code)
    if any(len(codes) < 2 for codes in pick.values()):
        raise ValueError("Ortak birimde en az iki grup olmalı.")
    key = {code: "+".join(sorted(codes)) for codes in pick.values() for code in codes}
    for g in groups:
        g.unit = key.get(g.code, "")
    StudioGroup.objects.bulk_update(groups, ["unit"])


def blind_pending(course, user):
    """Koordinatör bu stüdyoda bağımsız görüş de veriyorsa, kendi görüşlerini kilitleyene kadar diğer puanları
    göremez. Dönüş: bekleyen görüş sayısı (0 = görebilir)."""
    if user.is_superuser:
        return 0
    return Review.objects.filter(jury__entry__course=course, jury__entry__absent=False, reviewer=user,
                                 role__in=INDEPENDENT, locked__isnull=True).count()


def reopen(course, data, actor):
    """Yetkili kişi kilitli görüşü gerekçeyle yeniden açar; notu kendisi değiştiremez. Eski değerler saklanır,
    görüş ilgili değerlendiriciye (ekipte grubun yürütücülerine) düzeltme için açılır."""
    reason = " ".join(data.get("reason", "").split())[:600]
    if len(reason) < 5:
        raise ValueError("Yeniden açma gerekçesini yazın.")
    review = get_object_or_404(Review.objects.select_related("jury"), jury__entry__course=course,
                               pk=data.get("review") if str(data.get("review", "")).isdecimal() else None)
    if not review.locked:
        raise ValueError("Yalnızca kilitli görüş yeniden açılabilir.")
    if review.role == "referee" or review.jury.final is not None:
        raise ValueError("Hakem kararı verilmiş projede görüş yeniden açılamaz.")
    team = review.role == TEAM
    ReviewReopen.objects.create(review=review, role=review.role, old_levels=review.levels, old_note=review.note,
                                old_score=review.score, old_panel=review.jury.panel if team else None,
                                reason=reason, opened_by=actor)
    # Hakeme atanmış ama henüz kör görüş verilmemişse atama kalkar (proje yeniden eksik durumuna düşer).
    review.jury.reviews.filter(role="referee", locked__isnull=True).delete()
    if team:
        guests.reopen_team(review.jury, actor)
    # Eski not ve gerekçe düzeltme kaydında; değerlendirici formu boş açılır (Flask'ta da yeniden girilir).
    review.levels, review.score, review.note, review.locked = [], None, "", None
    review.version += 1  # açık kalmış eski formlar kaydedilemesin
    review.save(update_fields=["levels", "score", "note", "locked", "version"])
    return "Görüş, ilgili değerlendiricinin düzeltmesi için yeniden açıldı. Eski değer ve gerekçe kaydedildi."


def change_jury(course, data, actor):
    action = data.get("action")
    if action == "reopen":
        hidden = blind_pending(course, actor)
        if hidden:
            raise ValueError(f"Size atanan {hidden} bağımsız görüşü kilitleyene kadar bu stüdyonun puanlarını göremezsiniz.")
        return reopen(course, data, actor)
    user = staff().filter(pk=data.get("user") if str(data.get("user", "")).isdecimal() else None).first()
    teachers = set(StudioGroup.teachers.through.objects.filter(studiogroup__course=course)
                   .values_list("user_id", flat=True))
    if action == "units":
        set_units(course, data)
        release_invalid(course)
        assign_referees(course)
        return "Ortak birimler kaydedildi. Yeni birim yapısına uymayan kilitsiz görevler serbest bırakıldı."
    if action == "flag":
        reason = " ".join(data.get("reason", "").split())[:400]
        if len(reason) < 5:
            raise ValueError("Hakeme göndermek için gerekçe yazın.")
        Jury.objects.filter(entry__course=course, entry_id=data.get("entry") if str(data.get("entry", "")).isdecimal()
                            else None).update(manual_flag=True, manual_reason=reason)
        assign_referees(course)
        return "Proje hakeme gönderildi."
    if action == "distribute":
        res = distribute(course)
        short = sum(v[0] for v in res["missing"].values())
        return f"{res['assigned']} bağımsız jüri görevi dağıtıldı." + (f" {short} görev eksik kaldı." if short else "")
    if action in ("ext_add", "mod_add") and not user:
        raise ValueError("Etkin bir personel hesabı seçin.")
    if action == "ext_add":
        if user.pk in teachers:
            raise ValueError(f"{user} bu stüdyoda yürütücü; zaten dağıtıma katılıyor.")
        course.external_raters.add(user)
        return "Bağımsız jüri havuzuna eklendi. Dağıtımı ön izlemeden onaylayın."
    if action == "mod_add":
        if user.pk == course.coordinator_id:
            raise ValueError("Stüdyo koordinatörü bütün puanları gördüğü için kendi stüdyosunda hakem olamaz.")
        course.moderators.add(user)
        assign_referees(course)
        return "Hakem eklendi."
    uid = data.get("user") if str(data.get("user", "")).isdecimal() else None
    if action == "ext_remove":
        course.external_raters.remove(uid)
        release_invalid(course)
        return "Bağımsız jüri havuzundan çıkarıldı. Kilitsiz görevleri serbest bırakıldı."
    if action == "mod_remove":
        course.moderators.remove(uid)
        assign_referees(course)  # kilitsiz atamaları başka hakeme aktarır
        return "Hakem çıkarıldı. Kilitsiz atamaları başka hakeme aktarıldı."
    raise ValueError("İşlem seçin.")


def exam_summary(request, course, exam):
    """Koordinatörün sınavda hangi grubun hangi konuklarla çalıştığını izlediği salt okunur ekran."""
    blind = blind_pending(course, request.user)
    people = defaultdict(list)
    for row in guests.contributions(course, blind=blind):
        if row["guest"].exam == exam:
            people[row["guest"].group_id].append(row)
    groups = [dict(group=g, guests=people[g.pk], **guests.exam_context(g, exam))
              for g in course.groups.prefetch_related("teachers")]
    return render(request, "studios/exam_summary.html", dict(
        course=course, groups=groups, exam=exam, exam_label=EXAMS[exam], blind=blind))


@login_required
@require_http_methods(["GET", "POST"])
def manage(request, pk):
    courses = Course.objects.visible_to(request.user).filter(published_at__isnull=False)
    if not request.user.is_superuser:
        courses = courses.filter(coordinator=request.user)
    course = get_object_or_404(courses, pk=pk)
    if "sinav" in request.GET:
        if request.method != "GET":
            raise PermissionDenied
        return exam_summary(request, course, guests.exam_key(request))
    error = ""
    if request.method == "POST":
        if course.closed:
            raise PermissionDenied
        try:
            with transaction.atomic():
                course = Course.objects.select_for_update().get(pk=pk)
                ensure_panels(course)
                messages.success(request, change_jury(course, request.POST, request.user))
            return redirect(request.path)
        except ValueError as exc:
            error = str(exc)
    with transaction.atomic():
        course = Course.objects.select_for_update().get(pk=pk)
        ensure_panels(course)
        preview = None if course.closed else distribute(course, dry=True)
    groups = list(course.groups.prefetch_related("teachers"))
    units = sorted({g.unit for g in groups if g.unit})
    for g in groups:
        g.choice = units.index(g.unit) + 1 if g.unit else 0
    roles = (TEAM, *INDEPENDENT, "referee")
    panels = (Jury.objects.filter(entry__course=course).select_related("entry__student", "entry__group", "entry__course")
              .prefetch_related("guest_entries__guest", "entry__group__guests", "reviews__reviewer").order_by("entry__group__code", "entry__student__number"))
    rows = []
    for p in panels:
        by_role = {r.role: r for r in p.reviews.all()}
        rows.append(dict(panel=p, outcome=result(p), cells=[(k, by_role.get(k)) for k in roles],
                         reopenable=[r for k, r in by_role.items() if k != "referee" and r.locked]
                         if p.final is None else []))
    blind = blind_pending(course, request.user)
    # Konuk jüri katkısı (MiAK 1.7.1 g): kim, hangi grup, kaç proje, aynı projelerde yürütücüyle farkı.
    guest_rows = guests.contributions(course, blind=blind)
    names = {u.pk: str(u.get_full_name() or u.username) for u in get_user_model().objects.filter(
        pk__in=list(preview["load"]) if preview else [])}
    load = [(names[uid], preview["internal"].get(uid), n)
            for uid, n in sorted(preview["load"].items(), key=lambda x: -x[1])] if preview else []
    return render(request, "studios/jury_manage.html", dict(
        course=course, groups=groups, choices=range(1, len(groups) // 2 + 1), rows=rows,
        preview=preview, load=load, error=error, pool=course.external_raters.order_by("username"),
        mods=course.moderators.order_by("username"), people=staff().order_by("first_name", "username"),
        roles=[Review.ROLES[k] for k in roles], blind=blind, guest_rows=guest_rows,
        reopens=[] if blind else ReviewReopen.objects.filter(review__jury__entry__course=course).select_related(
            "review__jury__entry__student", "opened_by", "relocked_by")), status=422 if error else 200)


def available(review):
    return review.role != "referee" or result(review.jury)["status"] in ("Hakemde", "Hakem kararı")


def active(user):
    mine = (Q(role=TEAM, jury__entry__group__teachers=user) | Q(role__in=INDEPENDENT, reviewer=user)
            | Q(role="referee", reviewer=user, jury__entry__course__moderators=user))
    return Review.objects.filter(mine, jury__entry__course__closed=False, jury__entry__absent=False,
                                 jury__entry__course__published_at__isnull=False).distinct().select_related(
        "jury__entry__course", "jury__entry__student")


@login_required
def tasks(request):
    for course in request.user.moderated_courses.filter(closed=False, published_at__isnull=False):
        with transaction.atomic():  # kapanan hesap ya da listeden çıkan hakemin kilitsiz işi aktarılır
            assign_referees(Course.objects.select_for_update().get(pk=course.pk))
    rows = active(request.user).prefetch_related("jury__reviews", "jury__guest_entries__guest",
                                                 "jury__entry__group__guests")
    groups, independent, referees = {}, [], []
    for r in rows:
        if r.role != TEAM:
            if available(r):
                (referees if r.role == "referee" else independent).append(r)
            continue
        e = r.jury.entry
        item = groups.setdefault(e.group_id, dict(course=e.course, group=e.group, total=0, vize1=0, vize2=0, final=0))
        item["total"] += 1
        for key, test in zip(("vize1", "vize2"), exams(r.jury)):
            item[key] += test["value"] is not None or test["state"] in (1, 2)
        item["final"] += bool(r.locked)
    return render(request, "studios/tasks.html", dict(groups=groups.values(), independent=independent, referees=referees))


@login_required
def team_finals(request, pk):
    course, group = guests.own_group(request, pk)
    return render(request, "studios/finals.html", dict(course=course, group=group,
                                                       rows=guests.team_rows(group, request.user)))


def assigned(request, pk):
    review = get_object_or_404(active(request.user), jury__entry_id=pk)
    if not available(review):
        raise Http404
    return review


def documents(panel):
    if panel.documents is not None:
        return panel.documents
    works = Delivery.objects.filter(entry_id=panel.entry_id, kind__in=["final", "surec"]).exclude(pdf="")
    return {w.kind: {"name": w.pdf.name, "version": w.version, "label": KINDS[w.kind]} for w in works}


def versions(files):
    return "-".join(str(files.get(k, {}).get("version", 0)) for k in ("final", "surec"))


@login_required
def document(request, pk, kind):
    review = assigned(request, pk)
    file = documents(review.jury).get(kind)
    if not file:
        raise Http404
    response = FileResponse(default_storage.open(file["name"]), as_attachment=True, filename=f"K-{pk:03}-{kind}.pdf")
    response["Cache-Control"] = "private, no-store"
    return response


class Decision(forms.Form):
    final = forms.DecimalField(min_value=0, max_value=100, decimal_places=1)
    reason = forms.CharField(min_length=5, max_length=3000)


def save_vote(review, data, user):
    panel = review.jury
    action = data.get("action")
    if action == "decide":
        if panel.final is not None:
            return "Karar zaten kaydedildi.", 409
        form = Decision(data)
        if review.role != "referee" or not review.locked or not form.is_valid():
            return "Önce görüşünüzü kilitleyin. 0–100 arası not ve en az beş karakterlik gerekçe girin.", 422
        panel.final = float(form.cleaned_data["final"])
        panel.reason = form.cleaned_data["reason"]
        panel.save(update_fields=["final", "reason"])
        return "", 200
    if action == "confirm":  # score.js kilit onayı (Flask act=confirm)
        action = "lock"
    if review.locked or str(review.version) != data.get("version"):
        return "Görüş değişti veya kilitlendi. Güncel kaydı kontrol edin.", 409
    raw = [data.get(f"k{i}", "") for i in range(len(panel.criteria["labels"]))]
    if action not in ("draft", "lock") or any(v not in ("", "0", "1", "2", "3", "4") for v in raw):
        return "Ölçütler için 0–4 arasında düzey seçin.", 422
    review.levels = [int(v) if v else None for v in raw]
    review.note = data.get("note", "").strip()[:3000]
    if action == "lock":
        if None in review.levels:
            return "Tüm ölçütleri değerlendirin.", 422
        if rules.needs_note(review.levels, panel.criteria["critical"]) and not review.note:
            return "Kritik ölçütte 0 veya 1 verdiğiniz için gerekçe yazın.", 422
    files = documents(panel)
    if data.get("files", "0-0") != versions(files):
        return "Teslim sürümü değişti. Dosyaları yeniden kontrol edin.", 409
    if action == "lock":
        if review.role == TEAM:
            try:
                seen = json.loads(data["seen"]) if data.get("seen") else None
            except ValueError:
                seen = []
            if seen is not None and not isinstance(seen, dict):
                return "Konuk kayıtlarını yeniden kontrol edin.", 409
            try:
                if data.get("weight", str(panel.entry.group.final_weight)) != str(panel.entry.group.final_weight):
                    return "Yürütücü payı değişti. Yeni oranı kontrol edip tekrar kilitleyin.", 409
                guests.lock_team(review, review.levels, review.note, seen)
            except ValueError as exc:  # bekleyen konuk ya da ekran açıldıktan sonra değişen konuk kaydı
                return str(exc), 409
        else:
            review.score = rules.score(review.levels, panel.criteria["weights"])
        review.locked = timezone.now()
        review.reviewer = user
    if panel.documents is None:
        panel.documents = files
        panel.save(update_fields=["documents"])
    review.version += 1
    review.save()
    # Kaydedilen taslak ya da kilit kişisel otomatik taslağın yerini alır; kilitte herkesinki silinir.
    (review.drafts.all() if review.locked else review.drafts.filter(user=user)).delete()
    if review.locked:  # yeniden açılmış görüş kilitlenince yeni değerler düzeltme kaydına yazılır
        ReviewReopen.objects.filter(review=review, relocked_at__isnull=True).update(
            new_levels=review.levels, new_score=review.score,
            relocked_by=user, relocked_at=review.locked)
    return "", 200


@login_required
@require_http_methods(["POST"])
@transaction.atomic
def autosave(request, pk):
    """score.js otomatik kaydı: kişisel taslak. Kilitli görüşte 409; görüşün kendisi ve sürümü değişmez."""
    get_object_or_404(Course.objects.select_for_update(of=("self",)), enrollments__pk=pk)
    review = assigned(request, pk)
    if review.locked:
        return JsonResponse({"ok": False, "msg": "Bu kayıt kilitlendi; taslağınız uygulanmadı. Güncel kaydı görmek "
                                                 "için sayfayı yenileyin."}, status=409)
    try:
        raw = json.loads(request.POST.get("data") or "{}")
    except ValueError:
        raw = None
    if not isinstance(raw, dict):
        return JsonResponse({"ok": False, "msg": "Taslak okunamadı."}, status=400)
    data = guests.clean_draft(raw, len(review.jury.criteria["labels"]))
    if not data["k"] and not data["note"]:
        review.drafts.filter(user=request.user).delete()
    else:
        ScoreDraft.objects.update_or_create(user=request.user, review=review, defaults={"data": data})
    return JsonResponse({"ok": True})


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def evaluate(request, pk):
    if request.method == "POST":
        # Stüdyo satırı: hakem ataması ve dağıtım aynı stüdyonun görevlerini sırayla değiştirir.
        course = get_object_or_404(Course.objects.select_for_update(of=("self",)), enrollments__pk=pk)
    review = assigned(request, pk)
    error, status = "", 200
    if request.method == "POST":
        error, status = save_vote(review, request.POST, request.user)
        if not error:
            if review.locked:
                assign_referees(course)
            return redirect(request.path)
        review.refresh_from_db(fields=["locked", "reviewer", "score"])  # reddedilen kilit ekranda kilitli görünmesin
        review.jury.refresh_from_db(fields=["panel"])
    panel = review.jury
    crit = panel.criteria
    team = {}
    if review.role == TEAM:
        cols, ent = guests.panel_guests(panel), guests.entries(panel)
        pending = [] if review.locked else guests.waiting(cols, ent)
        if pending and request.method == "GET" and request.GET.get("ekip") != "1":
            # Bekleyen konuk kaydı varsa önce konuk formu açılır; onaylanınca aynı öğrencinin yürütücü formu gelir.
            return redirect("guest_form", panel.entry.course_id, pk)
        scored = [x for x in cols if x.pk in ent and ent[x.pk].status == "puan"]
        names = {x.pk: x.name for x in cols}
        team = dict(weight=panel.entry.group.final_weight, guest_weight=100-panel.entry.group.final_weight,
                    waiting=pending, scored=[dict(name=x.name, levels=ent[x.pk].levels,
                                                  score=rules.score(ent[x.pk].levels, crit["weights"])) for x in scored],
                    absent=[x.name for x in cols if x.pk in ent and ent[x.pk].status == "katilmadi"],
                    seen=json.dumps({str(k): str(e.version) for k, e in ent.items()}),
                    panel=[dict(row, name="Yürütücü" if not row["guest"] else names.get(row["guest"], "Konuk"))
                           for row in panel.panel or []] if review.locked else [])
    draft = None if review.locked else review.drafts.filter(user=request.user).first()
    own = ([draft.data["k"].get(str(i)) for i in range(len(crit["labels"]))] if draft and not error
           else [None if v is None else str(v) for v in (review.levels or [])])
    fields = [dict(label=label, weight=crit["weights"][i], critical=i in crit["critical"],
                   value=own[i] if i < len(own) and not review.locked else None, rubric=crit["rubric"][i],
                   guests=[g["levels"][i] for g in team.get("scored", [])],
                   members=[row["levels"][i] for row in team.get("panel", [])])
              for i, label in enumerate(crit["labels"])]
    reveal = review.role == "referee" and review.locked
    files = documents(panel)
    entry = panel.entry
    return render(request, "studios/vote.html", dict(review=review, fields=fields, error=error, versions=versions(files),
                  draft=draft, note=draft.data["note"] if draft and not error else review.note,
                  kind="final" if review.role == TEAM else "ext",
                  who=entry.student.name if review.role == TEAM else f"K-{entry.pk:03d}",
                  number=entry.student.number if review.role == TEAM else "",
                  levels=rules.LEVEL_NAMES, files=files, votes=opinions(panel) if reveal else {},
                  outcome=result(panel) if reveal else None, team=team,
                  reopened=None if review.locked else review.reopens.filter(relocked_at__isnull=True).first()),
                  status=status)


def _norm(raw):
    raw = (raw or "").strip().replace(",", ".")
    if raw == "":
        return None
    value = float(raw)
    if not 0 <= value <= 100:
        raise ValueError
    return round(value, 1)


def save_vize(panels, f, exam=None):
    """Yalnızca kullanıcının değiştirdiği alanlar yazılır. Ekran açıldıktan sonra aynı alanı başka bir hoca
    değiştirdiyse üzerine yazılmaz; puan ile katılmadı/mazeretli birlikteyse hiçbiri yazılmaz."""
    saved = saved_m = 0
    errors, conflicts, clashes, values, orig, marks = [], [], [], {}, {}, {}
    for panel in panels:
        if panel.entry.absent:
            continue
        for k in ("1", "2"):
            if exam and exam != f"vize{k}":
                continue
            key, mkey = f"v{k}_{panel.entry_id}", f"m{k}_{panel.entry_id}"
            cur, cur_m = getattr(panel, f"midterm{k}"), getattr(panel, f"midterm{k}_state") or 0
            has_state = f"p{mkey}" in f
            if key not in f and not has_state:
                continue
            try:
                before = _norm(f.get(f"o{key}")) if key in f else cur
                new_v = _norm(f.get(key)) if key in f else cur
                bm = int(f.get(f"o{mkey}", cur_m)) if has_state else cur_m
                new_m = int(f.get(mkey, 0)) if has_state else cur_m
                if bm not in rules.VIZE_STATES or new_m not in rules.VIZE_STATES:
                    raise ValueError
            except ValueError:
                errors.append(f.get(key, ""))
                values[key], orig[key] = f.get(key, ""), f.get(f"o{key}", "")
                marks[key] = "Puanı (0–100) ve sınav durumunu kontrol edin."
                continue
            if new_v is not None and new_m == 4:
                new_m = 0
            if (new_v, new_m) in ((before, bm), (cur, cur_m)):
                continue
            if (before, bm) != (cur, cur_m):
                conflicts.append(panel.entry_id)
                current = rules.vize_exam(cur, cur_m)
                marks[key] = (f"Başka bir hoca {'boş' if cur is None else f'{cur:g}'} olarak kaydetti"
                              f" · {current['text']}. Puanı ve durumu birlikte kontrol edin.")
                if new_v != before:  # değiştirilmemiş eski boş alan yeni notu silmesin
                    values[key] = f.get(key, "")
                continue
            if rules.vize_exam(new_v, new_m)["code"] == "celiskili":
                clashes.append(panel.entry_id)
                values[key] = f.get(key, "" if cur is None else f"{cur:g}")
                orig[key] = "" if cur is None else f"{cur:g}"
                marks[key] = (f"{new_v:g} puan ile “{rules.VIZE_STATES[new_m]}” birlikte kaydedilemez. Puanı "
                              "silin ya da durumu “Katıldı” / “Telafiye katıldı” yapın. Kayıt değiştirilmedi.")
                continue
            setattr(panel, f"midterm{k}", new_v)
            setattr(panel, f"midterm{k}_state", new_m)
            panel.save(update_fields=[f"midterm{k}", f"midterm{k}_state"])
            saved += new_v != cur
            saved_m += new_m != cur_m
    notes = []
    if saved:
        notes.append(f"{saved} vize notu kaydedildi.")
    if saved_m:
        notes.append(f"{saved_m} vize katılım işareti kaydedildi (sınav durumu).")
    if errors:
        notes.append("0–100 arasında olmayan değerler kaydedilmedi: " + ", ".join(errors[:5]))
    if conflicts:
        notes.append(f"{len(conflicts)} alanı siz ekranı açtıktan sonra başka bir hoca değiştirmiş; üzerine yazılmadı. "
                     "Güncel değer alanın altında. Kendi değerinizi korumak istiyorsanız tekrar kaydedin.")
    if clashes:
        notes.append(f"{len(clashes)} sınavda puan ile “katılmadı/mazeretli” birlikte seçildi; bu alanlar kaydedilmedi. "
                     "Önceki kayıt korunuyor.")
    return notes, bool(errors or conflicts or clashes), values, orig, marks


def vize_rows(panels, values, orig, marks, closed, exam=None):
    files = {(d.entry_id, d.kind) for d in Delivery.objects.filter(
        entry__in=[p.entry_id for p in panels], kind__in=["vize1", "vize2"]).exclude(pdf="")}
    rows = []
    for panel in panels:
        cells = []
        for k, test in zip("12", exams(panel)):
            key, cur = f"v{k}_{panel.entry_id}", getattr(panel, f"midterm{k}")
            shown = "" if cur is None else f"{cur:g}"
            state = getattr(panel, f"midterm{k}_state") or 0
            cells.append(dict(n=k, key=key, mkey=f"m{k}_{panel.entry_id}", value=values.get(key, shown),
                              orig=orig.get(key, shown), state=state, mark=marks.get(key, ""), exam=test,
                              selected=4 if state == 0 and values.get(key, shown) else state,
                              file=f"vize{k}" if (panel.entry_id, f"vize{k}") in files else "",
                              hint=test["code"] in ("katilmadi", "mazeretli", "telafi_bekliyor", "puan_bekliyor")))
        tests = [c["exam"] for c in cells]
        mid = rules.vize(tests[0]["value"], tests[1]["value"])
        waiting = any(t["code"] != "girilmedi" for t in tests)
        if exam:
            cells = [c for c in cells if "vize" + c["n"] == exam]
        rows.append(dict(panel=panel, cells=cells, vize=mid, waiting=waiting, off=closed or panel.entry.absent,
                         clash=any(t["code"] == "celiskili" for t in tests)))
    return rows


@login_required
@require_http_methods(["GET", "POST"])
def vize(request, pk):
    course = get_object_or_404(Course.objects.filter(published_at__isnull=False, groups__teachers=request.user)
                               .distinct(), pk=pk)
    exam = request.GET.get("sinav")
    if exam not in (None, "vize1", "vize2"):
        raise Http404
    values, orig, marks, status = {}, {}, {}, 200
    with transaction.atomic():
        course = Course.objects.select_for_update().get(pk=pk)
        group = get_object_or_404(course.groups, teachers=request.user)
        if request.method == "POST" and course.closed:
            raise PermissionDenied
        ensure_panels(course)
        panels = list(Jury.objects.select_for_update(of=("self",)).filter(entry__group=group)
                      .select_related("entry__student", "entry__group").prefetch_related("guest_entries__guest", "entry__group__guests")
                      .order_by("entry__student__number"))
        if request.method == "POST":
            notes, failed, values, orig, marks = save_vize(panels, request.POST, exam)
            for note in notes:
                messages.info(request, note)
            if not failed:
                return redirect(request.get_full_path())
            status = 409
    absent = sum(p.entry.absent for p in panels)
    return render(request, "studios/vize.html", dict(
        course=course, group=group, rows=vize_rows(panels, values, orig, marks, course.closed, exam), states=rules.VIZE_STATES,
        **(guests.exam_context(group, exam) if exam else {}),
        active=len(panels) - absent, absent=absent), status=status)
