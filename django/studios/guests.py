"""Grup ve sınav bazında konuk jüri üyeleri, puanları ve yürütücü ağırlıkları."""
from collections import defaultdict
from statistics import mean

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from modulus import rules
from .models import EXAMS, Course, GuestDraft, GuestEntry, Jury, JuryGuest, Review, log

VALID = {"0", "1", "2", "3", "4"}
DONE, DRAFT, WAITING = "Tamamlandı", "Taslak", "Bekliyor"


class Conflict(ValueError):
    """Kayıt, ekran açıldıktan sonra başka biri tarafından değiştirildi ya da kilitlendi."""


def exam_key(request):
    key = request.GET.get("sinav", request.POST.get("sinav", "final"))
    if key not in EXAMS or request.POST.get("sinav", key) != key:
        raise Http404
    return key


def exam_context(group, exam):
    weight = group.teacher_weight(exam)
    return dict(exam=exam, exam_label=EXAMS[exam], teacher_weight=weight, guest_weight=100 - weight,
                exams=EXAMS, suffix="" if exam == "final" else f"?sinav={exam}")


def weighted(own, scores, weight):
    """Konukların toplam payı, puan veren üye sayısından bağımsızdır."""
    if not scores or weight == 100:
        return own
    return (own * weight + mean(scores) * (100 - weight)) / 100


def contributions(course, *, blind=False):
    """Vize için onaylı puanları, final için kilitlenmiş hesap dökümünü kullan."""
    scores, diffs = defaultdict(list), defaultdict(list)

    def add(gid, value, own):
        scores[gid].append(value)
        if own is not None and not blind:
            diffs[gid].append(value - own)

    eligible = Jury.objects.filter(entry__course=course, entry__inactive=False, entry__absent=False)
    midterms = GuestEntry.objects.filter(jury__in=eligible, guest__exam__in=("vize1", "vize2"),
                                        status="puan").select_related("guest", "jury")
    for item in midterms:
        key = "midterm" + item.guest.exam[-1]
        own = rules.vize_exam(getattr(item.jury, key), getattr(item.jury, key + "_state"))["value"]
        add(item.guest_id, rules.score(item.levels, item.jury.crit(item.guest.exam)["weights"]), own)
    locked = eligible.filter(reviews__role="team", reviews__locked__isnull=False)
    for panel in locked.values_list("panel", flat=True):
        own = next((v["score"] for v in panel or [] if not v["guest"]), None)
        for row in panel or []:
            if row["guest"] and row["score"] is not None:
                add(row["guest"], row["score"], own)

    invited = course.juryguest_set.select_related("group", "invited_by").order_by("group__code", "pk")
    return [dict(guest=g, n=len(scores[g.pk]),
                 average=rules.r1(mean(scores[g.pk])) if scores[g.pk] and not blind else None,
                 diff=rules.r1(mean(diffs[g.pk])) if diffs[g.pk] else None) for g in invited]


def panel_guests(panel, exam="final"):
    """Bu öğrencinin konuk sütunları: etkin konuklar ve listeden çıkarılmış olsa da bu öğrenciye kaydı olanlar."""
    scored = [p["guest"] for p in panel.panel or [] if p["guest"]]
    return list(JuryGuest.objects.filter(Q(active=True) | Q(pk__in=scored) | Q(guestentry__jury=panel),
                                         group_id=panel.entry.group_id, exam=exam).distinct().order_by("pk"))


def entries(panel, exam="final"):
    return {e.guest_id: e for e in panel.guest_entries.filter(guest__exam=exam)}


def waiting(cols, ent):
    """Kaydı olmayan etkin konuklar (puan ya da katılmadı seçilmemiş)."""
    return [x for x in cols if x.active and x.pk not in ent]


def parse_member(form, prefix, n):
    return {"k": {str(i): form.get(f"{prefix}k{i}", "") for i in range(n) if form.get(f"{prefix}k{i}", "") in VALID},
            "note": form.get(f"{prefix}note", "").strip()[:600],
            "st": "katilmadi" if form.get(f"{prefix}st") == "katilmadi" else ""}


def check_member(m, crit, name, required=True):
    """Dönüş: (hata iletisi ya da None, hatalı alan: 'k' | 'note' | '')."""
    if m["st"] == "katilmadi":
        return None, ""
    if not m["k"]:
        return (f"{name}: puan girin ya da “Bu projeye katılmadı” seçin" if required else None), "k"
    missing = [label for i, label in enumerate(crit["labels"]) if str(i) not in m["k"]]
    if missing:
        return f"{name}: eksik ölçüt ({', '.join(missing)})", "k"
    if rules.needs_note([int(m["k"][str(i)]) for i in range(len(crit["labels"]))], crit["critical"]) and not m["note"]:
        return f"{name}: kritik ölçütte 0 veya 1 verildi, kısa gerekçe yazın", "note"
    return None, ""


def clean_draft(raw, n):
    k = raw.get("k") or {}
    return {"k": {str(i): str(k[str(i)]) for i in range(n) if str(k.get(str(i), "")) in VALID},
            "note": str(raw.get("note", ""))[:600], "st": "katilmadi" if raw.get("st") == "katilmadi" else ""}


def save_draft(user, team, guest_id, data, n, base=None, exam="final"):
    """Kişisel taslağı yazar. Görüş kilitliyse ya da konuk kaydı ekran açıldıktan sonra değiştiyse Conflict."""
    if exam == "final" and team.locked:
        raise Conflict("Bu kayıt kilitlendi; taslağınız uygulanmadı. Güncel kaydı görmek için sayfayı yenileyin.")
    if base not in (None, ""):
        cur = GuestEntry.objects.filter(jury=team.jury, guest_id=guest_id).values_list("version", flat=True).first()
        if str(cur or 0) != str(base):
            raise Conflict("Bu konuğun kaydı siz ekranı açtıktan sonra başka bir yürütücü tarafından değiştirildi; "
                           "taslağınız onun kaydının üzerine yazılmadı. Sayfayı yenileyin.")
    data = clean_draft(data, n)
    if not data["k"] and not data["note"] and not data["st"]:
        GuestDraft.objects.filter(user=user, jury=team.jury, guest_id=guest_id).delete()
    else:
        GuestDraft.objects.update_or_create(user=user, jury=team.jury, guest_id=guest_id, defaults={"data": data})


def confirm_guests(team, crit, members, versions, actor, exam="final"):
    """"Onayla": bu öğrencinin etkin konuk kayıtlarını birlikte yazar. Hata varsa hiçbir şey yazılmaz;
    dönüş {konuk id: (ileti, alan)}. Başkası değiştirdiyse Conflict."""
    panel = team.jury
    if exam == "final" and team.locked:
        raise Conflict("Final değerlendirmesi kilitli. Konuk notları değiştirilemez.")
    cur = entries(panel, exam)
    cols = [x for x in panel_guests(panel, exam) if x.active or x.pk in cur]
    errors = {}
    for x in cols:
        m = members.get(x.pk) or {"k": {}, "note": "", "st": ""}
        if not x.active and not m["k"] and not m["st"]:
            continue  # listeden çıkarılmış konuğun eski kaydı aynen kalır
        msg, field = check_member(m, crit, x.name)
        if msg:
            errors[x.pk] = (msg, field)
    if errors:
        return errors
    changed = [x for x in cols if str(cur[x.pk].version if x.pk in cur else 0) != str(versions.get(x.pk, "0"))]
    if changed:
        raise Conflict(", ".join(x.name for x in changed) + " için kayıt, siz ekranı açtıktan sonra başka bir "
                       "yürütücü tarafından değiştirildi. Güncel kayıt gösteriliyor; kendi girişiniz taslak olarak duruyor.")
    n = len(crit["labels"])
    for x in cols:
        m = members.get(x.pk)
        if not x.active and (not m or (not m["k"] and not m["st"])):
            continue
        status = "katilmadi" if m["st"] == "katilmadi" else "puan"
        levels = [int(m["k"][str(i)]) for i in range(n)] if status == "puan" else None
        note = m["note"] if status == "puan" else ""
        old = cur.get(x.pk)
        if old is None:
            GuestEntry.objects.create(jury=panel, guest=x, status=status, levels=levels, note=note, updated_by=actor)
        elif (old.status, old.levels, old.note) != (status, levels, note):
            old.status, old.levels, old.note, old.updated_by = status, levels, note, actor
            old.version += 1
            old.save()
    GuestDraft.objects.filter(user=actor, jury=panel, guest__exam=exam).delete()
    return {}


def clear_guest(team, guest_id, version, actor, exam="final"):
    """Yanlışlıkla başlatılan konuk girişini temizler (onaylanmış kaydı ve kullanıcının taslağını)."""
    if exam == "final" and team.locked:
        raise Conflict("Final değerlendirmesi kilitli. Konuk notları değiştirilemez.")
    cur = GuestEntry.objects.filter(jury=team.jury, guest_id=guest_id).first()
    if cur and str(cur.version) != str(version):
        raise Conflict("Bu konuğun kaydı siz ekranı açtıktan sonra değiştirildi; temizlenmedi. Güncel kaydı kontrol edin.")
    GuestEntry.objects.filter(jury=team.jury, guest_id=guest_id).delete()
    GuestDraft.objects.filter(user=actor, jury=team.jury, guest_id=guest_id).delete()


def lock_team(team, own, note, seen):
    """Final değerlendirmesini yürütücü ekip notu ve onaylanmış konuk notlarıyla birlikte kilitlemeye hazırlar.
    seen: ekranda gösterilen konuk kayıt sürümleri; değiştiyse Conflict. Görüşü kaydetmez."""
    panel = team.jury
    cols = panel_guests(panel)
    ent = entries(panel)
    pending = waiting(cols, ent)
    if pending:
        raise ValueError("Konuk kaydı bekleniyor: " + ", ".join(x.name for x in pending) + ". Konuk jüri "
                         "ekranında bu öğrenci için puanını girin ya da “Bu projeye katılmadı” seçin; sonra kilitleyin.")
    if seen is not None and {str(k): str(e.version) for k, e in ent.items()} != {str(k): str(v) for k, v in seen.items()}:
        raise Conflict("Konuk notları siz ekranı açtıktan sonra değişti. Güncel değerler gösteriliyor; "
                       "kontrol edip yeniden kilitleyin. Kendi seçimleriniz korundu.")
    weights = panel.criteria["weights"]
    members = [(0, own)] + sorted((gid, e.levels) for gid, e in ent.items() if e.status == "puan")
    scores = [rules.score(levels, weights) for _, levels in members]
    names = {x.pk: x.name for x in cols}
    notes = ([note] if note else []) + [f"Konuk {names.get(gid, gid)}: {e.note}"
                                        for gid, e in ent.items() if e.status == "puan" and e.note]
    weight = panel.entry.group.final_weight
    team.levels = [weighted(v, [levels[i] for _, levels in members[1:]], weight) for i, v in enumerate(own)]
    team.score = weighted(scores[0], scores[1:], weight)
    team.note = " | ".join(notes)[:1200]
    panel.panel = [dict(guest=gid, levels=levels, score=s) for (gid, levels), s in zip(members, scores)]
    panel.panel[0]["weight"] = weight if len(members) > 1 else 100
    for row in panel.panel[1:]:
        row["weight"] = (100 - weight) / (len(members) - 1)
    panel.save(update_fields=["panel"])
    GuestDraft.objects.filter(jury=panel, guest__exam="final").delete()
    return len(members)


def reopen_team(panel, actor):
    """Konuk jüri ekranı kilitli değerlerle açılsın: kaydı olmayan dökümdeki konuk kilitli puanıyla yazılır; o
    sırada etkin olup puan vermemiş konuk "katılmadı" sayılmıştı."""
    have = set(panel.guest_entries.values_list("guest_id", flat=True))
    for row in panel.panel or []:
        if row["guest"] and row["guest"] not in have:
            GuestEntry.objects.create(jury=panel, guest_id=row["guest"], status="puan", levels=row["levels"],
                                      updated_by=actor)
            have.add(row["guest"])
    for gid in JuryGuest.objects.filter(group_id=panel.entry.group_id, exam="final", active=True).values_list("pk", flat=True):
        if gid not in have:
            GuestEntry.objects.create(jury=panel, guest_id=gid, status="katilmadi", updated_by=actor)


# ------------------------------------------------------------------ ekranlar
def own_group(request, pk):
    course = get_object_or_404(Course.objects.filter(published_at__isnull=False, groups__teachers=request.user)
                               .distinct(), pk=pk)
    if request.method == "POST":
        course = get_object_or_404(Course.objects.select_for_update(), pk=pk, published_at__isnull=False)
        if course.closed:
            raise PermissionDenied
    return course, get_object_or_404(course.groups, teachers=request.user)


def team_rows(group, user, exam="final"):
    """Grubun değerlendirmedeki öğrencileri (dönem devamsızları hariç) ve konuk kaydı durumları."""
    panels = list(Jury.objects.filter(entry__group=group, entry__absent=False, entry__inactive=False).select_related("entry__student")
                  .prefetch_related("reviews", "guest_entries__guest").order_by("entry__student__number"))
    active = list(JuryGuest.objects.filter(group=group, exam=exam, active=True).values_list("pk", flat=True))
    mine = set(GuestDraft.objects.filter(user=user, jury__in=panels, guest__exam=exam).values_list("jury_id", flat=True))
    rows = []
    for p in panels:
        team = next(r for r in p.reviews.all() if r.role == "team")
        have = {e.guest_id for e in p.guest_entries.all() if e.guest.exam == exam}
        pending = [] if exam == "final" and team.locked else [g for g in active if g not in have]
        status = DONE if not pending else (DRAFT if p.pk in mine or have else WAITING)
        rows.append(dict(panel=p, team=team, waiting=pending, guest_status=status))
    return rows


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def guest_list(request, pk):
    course, group = own_group(request, pk)
    exam = exam_key(request)
    context = exam_context(group, exam)
    members = group.guests.filter(exam=exam)
    frozen = exam == "final" and Review.objects.filter(
        jury__entry__group=group, role="team", locked__isnull=False).exists()
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add":
            name = " ".join(request.POST.get("name", "").split())[:100]
            institution = " ".join(request.POST.get("institution", "").split())[:150]
            if len(name) < 3:
                messages.error(request, "Konuk jüri üyesinin adını ve soyadını yazın.")
            elif members.filter(name__iexact=name, active=True).exists():
                messages.error(request, f"{name} bu sınavın konuk jürisinde zaten var.")
            else:
                JuryGuest.objects.create(course=course, group=group, exam=exam, name=name,
                                         institution=institution, invited_by=request.user)
                messages.success(request, f"{name} · {EXAMS[exam]} konuk jürisine eklendi.")
        elif action == "toggle":
            guest = get_object_or_404(members, pk=request.POST.get("guest") if
                                      request.POST.get("guest", "").isdecimal() else None)
            if not guest.active and members.filter(name__iexact=guest.name, active=True).exists():
                messages.error(request, "Bu isimle etkin bir konuk var.")
            else:
                guest.active = not guest.active
                guest.save(update_fields=["active"])
        elif action == "weight":
            raw = request.POST.get("weight", "")
            if frozen:
                messages.error(request, "Final notu kilitlendiği için bu grubun final ağırlığı değiştirilemez.")
            elif not raw.isdecimal() or len(raw) > 3 or int(raw) > 100:
                messages.error(request, "Yürütücü payını 0 ile 100 arasında tam sayı olarak girin.")
            elif request.POST.get("previous", str(context["teacher_weight"])) != str(context["teacher_weight"]):
                messages.error(request, "Pay başka bir yürütücü tarafından değiştirildi. Güncel oranı kontrol edin.")
            else:
                field = f"{exam}_weight"
                setattr(group, field, int(raw))
                group.save(update_fields=[field])
                log(request.user, "Yürütücü payı değişti",
                    f"{group} · {EXAMS[exam]} · %{context['teacher_weight']} → %{int(raw)}")
                messages.success(request, f"{EXAMS[exam]} · Yürütücü %{int(raw)}, konuklar %{100-int(raw)}.")
        else:
            messages.error(request, "İşlem seçin.")
        return redirect(request.path + context["suffix"])
    rows = team_rows(group, request.user, exam)
    guests = members.annotate(n_scores=Count("guestentry", filter=Q(guestentry__status="puan"))).order_by("pk")
    return render(request, "studios/guests.html", dict(course=course, group=group, guests=guests, rows=rows,
                  active=[x for x in guests if x.active], frozen=frozen, **context))


def guest_columns(team, user, crit, posted=None, bad=None, exam="final"):
    panel = team.jury
    cols, ent = panel_guests(panel, exam), entries(panel, exam)
    mine = {d.guest_id: d.data for d in GuestDraft.objects.filter(user=user, jury=panel, guest__exam=exam)}
    locked = {row["guest"]: row for row in panel.panel or []}
    out = []
    for x in cols:
        if posted is not None and x.pk in posted:
            values, source = posted[x.pk], "Onaylanmadı"
        elif x.pk in mine and not (exam == "final" and team.locked):
            values, source = mine[x.pk], "Taslak (sizin)"
        elif x.pk in ent:
            e = ent[x.pk]
            values = {"k": {str(i): str(v) for i, v in enumerate(e.levels or [])}, "note": e.note,
                      "st": "katilmadi" if e.status == "katilmadi" else ""}
            source = "Onaylı kayıt"
        elif x.pk in locked:
            values = {"k": {str(i): str(v) for i, v in enumerate(locked[x.pk]["levels"])}, "note": "", "st": ""}
            source = "Onaylı kayıt"
        else:
            values, source = {"k": {}, "note": "", "st": ""}, "Girilmedi"
        problem = (bad or {}).get(x.pk, ("", ""))
        score = ent[x.pk].levels and rules.score(ent[x.pk].levels, crit["weights"]) if x.pk in ent else None
        out.append(dict(guest=x, version=ent[x.pk].version if x.pk in ent else 0, values=values, source=source,
                        error=problem[0], field=problem[1], score=score,
                        cells=[values["k"].get(str(i), "") for i in range(len(crit["labels"]))]))
    return out


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def guest_form(request, pk, entry):
    course, group = own_group(request, pk)
    exam = exam_key(request)
    context = exam_context(group, exam)
    suffix = context["suffix"]
    rows = team_rows(group, request.user, exam)
    index = next((i for i, r in enumerate(rows) if r["panel"].entry_id == entry), None)
    if index is None:
        raise Http404
    team = rows[index]["team"]
    crit = team.jury.crit(exam)
    n = len(crit["labels"])
    posted, bad, status = None, None, 200
    if request.method == "POST":
        if course.closed:
            raise PermissionDenied
        f, action = request.POST, request.POST.get("action", "confirm")
        with transaction.atomic():
            cols = panel_guests(team.jury, exam)
            members = {x.pk: parse_member(f, f"g{x.pk}_", n) for x in cols if f"g{x.pk}_v" in f}
            allowed_versions = {f"g{gid}_v" for gid in members}
            if any(k.startswith("g") and k.endswith("_v") and k not in allowed_versions for k in f):
                raise Http404
            try:
                if action.startswith("clear:"):
                    gid = int(action[6:]) if action[6:].isdecimal() else 0
                    if gid not in {x.pk for x in cols}:
                        raise Http404
                    clear_guest(team, gid, f.get(f"g{gid}_v", "0"), request.user, exam)
                    messages.success(request, "Konuk girişi temizlendi.")
                    return redirect(request.path + suffix)
                if action == "draft":
                    for gid, m in members.items():
                        save_draft(request.user, team, gid, m, n, f.get(f"g{gid}_v"), exam)
                    messages.success(request, "Taslak kaydedildi (yalnızca sizin hesabınızda görünür).")
                    return redirect(request.path + suffix)
                if action not in ("confirm", "confirm_final"):
                    raise ValueError
                with transaction.atomic():
                    errors = confirm_guests(team, crit, members, {gid: f.get(f"g{gid}_v", "0") for gid in members},
                                            request.user, exam)
            except Conflict as exc:
                for gid, m in members.items():  # kendi girişiniz kaybolmasın: kişisel taslak olarak kalır
                    try:
                        save_draft(request.user, team, gid, m, n, exam=exam)
                    except Conflict:
                        pass
                messages.error(request, str(exc))
                status = 409
            except ValueError:
                messages.error(request, "İşlem seçin.")
                status = 422
            else:
                if errors:
                    messages.error(request, "Onaylanmadı; diğer seçimleriniz korundu. "
                                   + " · ".join(m for m, _ in errors.values()) + ".")
                    posted, bad, status = members, errors, 422
                else:
                    messages.success(request, f"{EXAMS[exam]} konuk jüri kaydı onaylandı.")
                    if action == "confirm_final":
                        if exam != "final":
                            return redirect(reverse("vize_form", args=[pk, entry]) + suffix)
                        return redirect("jury_vote", entry)
                    nxt = rows[index + 1] if index + 1 < len(rows) else None
                    target = (reverse("guest_form", args=[pk, nxt["panel"].entry_id]) if nxt
                              else reverse("guests", args=[pk]))
                    return redirect(target + suffix)
    team.jury.refresh_from_db()
    rows = team_rows(group, request.user, exam) if status != 200 else rows
    columns = guest_columns(team, request.user, crit, posted, bad, exam)
    grid = [dict(label=label, weight=crit["weights"][i], critical=i in crit["critical"], index=i, cells=[(c, c["cells"][i]) for c in columns])
            for i, label in enumerate(crit["labels"])]
    return render(request, "studios/guest_form.html", dict(
        course=course, group=group, team=team, entry=team.jury.entry, crit=crit, grid=grid,
        levels=[(str(k), v) for k, v in rules.LEVEL_NAMES.items()],
        columns=columns, locked=bool((exam == "final" and team.locked) or course.closed), **context,
        prev=rows[index - 1]["panel"].entry_id if index else None,
        remaining=sum(r["guest_status"] != DONE for r in rows)), status=status)
