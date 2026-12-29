"""MiAK yeterlilik eşlemesi, akademik onay, program raporu ve iyileştirme notları (Flask web.py MiAK bölümü).

Hesaplar Flask `modulus.miak` fonksiyonlarıdır; veri `flaskish` uyarlayıcısıyla Flask biçimine çevrilir.
Onaycı: sistem yöneticisi, genel koordinatör ya da MİAK yetkisi verilen personel; kendi gönderdiği başvuruya karar veremez.
"""
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from modulus import evidence, miak
from .flaskish import course_results
from .jury import blind_pending, criteria
from .models import Course, ImprovementNote, MiakCurriculum, MiakHistory, Setting

GENERAL_KEY, BENCH_KEY = "genel_koordinator", "miak_benchmark"


def general_id():
    value = Setting.objects.filter(key=GENERAL_KEY).values_list("value", flat=True).first()
    return int(value) if value and value.isdecimal() else None


def is_general(user):
    """Bütün stüdyoları izleyenler: genel bakış, analiz, sergi yayını ve bütün grupların notları."""
    return user.is_active and (user.is_superuser or user.pk == general_id())


def can_review(user):
    """MİAK işleri: onay, program raporu, ziyaret dosyası. MİAK yetkisi not ekranlarını ve sergi yayınını açmaz."""
    return user.is_active and (is_general(user) or user.has_perm("studios.manage_miak"))


def pending_reviews():
    """Son işlemi "onaya gönder" olan stüdyolar."""
    latest = {}
    for h in MiakHistory.objects.select_related("course").order_by("course_id", "-id"):
        latest.setdefault(h.course_id, h)
    return [h for h in latest.values() if h.action == "submit"]


def reviewers():
    """Onay verebilecek etkin hesaplar."""
    return get_user_model().objects.filter(is_active=True).filter(
        Q(is_superuser=True) | Q(pk=general_id()) | Q(user_permissions__codename="manage_miak",
                                                      user_permissions__content_type__app_label="studios")).distinct()


def deciders(user):
    """Kişinin gönderdiği eşlemeye karar verebilecek başka kişiler."""
    return [u.get_full_name() or u.username for u in reviewers().exclude(pk=user.pk).order_by("first_name", "username")]


def can_report(user):
    return can_review(user)


def mode_of(user, course=None):
    if user.is_superuser:
        return "admin"
    if user.pk == general_id():
        return "genel"
    if not (course and course.coordinator_id == user.pk) and user.has_perm("studios.manage_miak"):
        return "miak"
    return f"coord:{course.studio}" if course else "yurutucu"


def mode_name(mode):
    if mode.startswith("coord:"):
        return f"Stüdyo {mode[6:]} koordinatörü"
    return {"admin": "Sistem yöneticisi", "genel": "Genel stüdyo koordinatörü", "miak": "MİAK yetkilisi"}.get(mode, "Yürütücü")


def benchmark():
    value = Setting.objects.filter(key=BENCH_KEY).values_list("value", flat=True).first()
    try:
        return float(value) if value else miak.DEFAULT_BENCHMARK
    except ValueError:
        return miak.DEFAULT_BENCHMARK


def last(course):
    return course.miak_history.first()


def require_draft(course):
    """Onaya gönderilmiş ya da onaylanmış dönemin ölçütleri değişmez (Flask miak_lock tetikleyicisi)."""
    miak.require_draft({"action": last(course).action} if last(course) else None)


def record(course, action, user, crit, reason=""):
    MiakHistory.objects.create(course=course, action=action, actor=user, actor_name=user.get_full_name() or user.username,
                               actor_mode=mode_of(user, course), reason=reason, criteria=crit)


def change(course, user, action, version, mapping=None, reason="", partial=False):
    """Flask miak.change: çağıran stüdyo satırını kilitlemiş olmalı."""
    prev = last(course)
    if version != (prev.pk if prev else 0):
        raise ValueError("Eşleme sizden sonra değişti. Güncel hâlini inceleyip yeniden deneyin.")
    reason = reason.strip()
    if len(reason) > 600:
        raise ValueError("Açıklama en fazla 600 karakter olabilir.")
    crit = dict(criteria(course))
    if action in ("save", "submit"):
        miak.require_draft({"action": prev.action} if prev else None)
        crit["miak"] = miak.validate_mapping(mapping, len(crit["labels"]))
        if partial:
            crit["miak_partial"] = True
        else:
            crit.pop("miak_partial", None)
        if action == "submit":
            miak.check_submission(crit)
        course.criteria = crit
        course.save(update_fields=["criteria"])
    else:
        if action not in ("withdraw", "approve", "return") or not prev or prev.action != "submit":
            raise ValueError("Bu dönem için bekleyen bir başvuru yok.")
        if crit != prev.criteria:
            raise ValueError("Ölçütler başvuruyla uyuşmuyor.")
        if action != "withdraw":
            if prev.actor_id == user.pk:
                raise ValueError("Kendi gönderdiğiniz eşleme için karar veremezsiniz.")
            if not reason:
                raise ValueError("Karar gerekçesini veya kurul karar numarasını yazın.")
            if action == "approve":
                miak.check_submission(crit)
    record(course, action, user, crit, reason)


def mapping_rows(crit):
    """Şablonlar için ölçüt → [(kod, ad)] (Django şablonu değişkenle sözlük okuyamaz)."""
    n = len(crit["labels"])
    maps = (list(crit.get("miak") or []) + [[]] * n)[:n]
    desc = (list(crit.get("desc") or []) + [""] * n)[:n]
    ev = (list(crit.get("evidence") or []) + [""] * n)[:n]
    return [dict(i=i, label=crit["labels"][i], weight=crit["weights"][i], desc=desc[i], evidence=ev[i],
                 codes=[(c, miak.OUTCOMES[c]["name"]) for c in maps[i] if c in miak.OUTCOMES])
            for i in range(n)]


def history_rows(course):
    return [dict(h=h, mode=mode_name(h.actor_mode), action=miak.ACTIONS[h.action], mapping=mapping_rows(h.criteria))
            for h in course.miak_history.all()]


def notes(course):
    """(bu dönemin notları, aynı stüdyonun bir önceki döneminin notları) — Flask service.improvement_notes."""
    own = {n.code: n for n in course.improvement_notes.select_related("user")}
    prev = Course.objects.filter(studio=course.studio, pk__lt=course.pk).order_by("-pk").first()
    old = {n.code: n for n in prev.improvement_notes.select_related("user")} if prev else {}
    return own, old, prev


def mapping_sources(course):
    """Aynı stüdyonun eşlemesi olan öteki dönemleri, en yeni önce."""
    return [c for c in Course.objects.filter(studio=course.studio).exclude(pk=course.pk).order_by("-pk") if miak.course_codes(criteria(c))]


def copy_mapping(course, source, user, version):
    """Eşlemeyi adı aynı olan ölçütlere taslak olarak taşır; öteki ölçütlerin eşlemesi değişmez. (taşınan, toplam)"""
    crit, old = criteria(course), criteria(source)
    found = {lab.casefold(): codes for lab, codes in zip(old["labels"], old.get("miak") or []) if codes}
    now = (list(crit.get("miak") or []) + [[]] * len(crit["labels"]))[:len(crit["labels"])]
    hits = [found.get(lab.casefold()) for lab in crit["labels"]]
    if not any(hits):
        raise ValueError(f"{source.term} döneminde adı aynı olan eşlenmiş ölçüt yok.")
    change(course, user, "save", version, mapping=[h or n for h, n in zip(hits, now)], partial=bool(crit.get("miak_partial")))
    return sum(map(bool, hits)), len(hits)


def manages(user, course):
    return user.is_superuser or course.coordinator_id == user.pk


def view_course(user, pk):
    """Stüdyoyu görebilenler: yönetici, genel koordinatör, koordinatör ve yürütücüler."""
    qs = Course.objects.all() if can_review(user) else Course.objects.visible_to(user)
    return get_object_or_404(qs, pk=pk)


@login_required
@require_http_methods(["GET", "POST"])
def course_page(request, pk):
    course = view_course(request.user, pk)
    mapping_only = request.GET.get("bolum") == "esleme"
    back = request.path + ("?bolum=esleme#miak" if mapping_only else "")
    manage = manages(request.user, course)
    if request.method == "POST":
        act = request.POST.get("act")
        with transaction.atomic():
            course = Course.objects.select_for_update().get(pk=pk)
            if act == "note":
                if not (manage or can_review(request.user)) or blind_pending(course, request.user):
                    raise PermissionDenied
                code, text = request.POST.get("code", ""), " ".join(request.POST.get("note", "").split())[:600]
                if code not in miak.OUTCOMES:
                    raise Http404
                if text:
                    ImprovementNote.objects.update_or_create(course=course, code=code, defaults=dict(
                        note=text, user=request.user, owner=request.POST.get("owner", "").strip()[:100],
                        due=request.POST.get("due", "")[:10], proof=request.POST.get("proof", "").strip()[:300]))
                else:
                    ImprovementNote.objects.filter(course=course, code=code).delete()
                messages.success(request, "İyileştirme notu kaydedildi; aynı stüdyonun sonraki döneminde gösterilir.")
                return redirect(back)
            if manage and act == "miak_copy":
                source = next((c for c in mapping_sources(course) if str(c.pk) == request.POST.get("source")), None)
                if source is None:
                    raise Http404
                try:
                    done, total = copy_mapping(course, source, request.user, int(request.POST.get("revision") or -1))
                except ValueError as exc:
                    transaction.set_rollback(True)
                    messages.error(request, str(exc))
                else:
                    messages.success(request, f"{source.term} eşlemesi taslak olarak kopyalandı: {done} / {total} ölçüt. "
                                              "Kontrol edip onaya gönderin.")
                return redirect(back)
            if not manage or act not in ("miak_map", "miak_submit", "miak_withdraw"):
                raise PermissionDenied
            action = {"miak_map": "save", "miak_submit": "submit", "miak_withdraw": "withdraw"}[act]
            n = len(criteria(course)["labels"])
            try:
                version = int(request.POST.get("revision") or -1)
                change(course, request.user, action, version,
                       mapping=[request.POST.getlist(f"miak{i}") for i in range(n)],
                       reason=request.POST.get("reason", ""), partial=request.POST.get("partial") == "1")
            except ValueError as exc:
                transaction.set_rollback(True)
                messages.error(request, str(exc))
                return redirect(back)
        messages.success(request, {"save": "MiAK yeterlilik eşlemesi kaydedildi. Taslak henüz onaya gönderilmedi.",
                                   "submit": "Eşleme akademik onaya gönderildi.",
                                   "withdraw": "Başvuru geri çekildi. Eşlemeyi düzenleyebilirsiniz."}[action])
        return redirect(back)
    crit = dict(criteria(course))
    crit.setdefault("miak", [[] for _ in crit["labels"]])
    prev_last = last(course)
    state = prev_last.action if prev_last else "save"
    blind = blind_pending(course, request.user)
    bench = benchmark()
    report, prior = {}, {}
    own, old, prev_course = notes(course)
    if not mapping_only and not blind and course.published_at:
        report = miak.course_report(crit, course_results(course), bench)
        if old and prev_course and last(prev_course) and last(prev_course).action == "approve" \
                and not blind_pending(prev_course, request.user):
            prior = miak.course_report(criteria(prev_course), course_results(prev_course))
    reviewer_exists = reviewers().exclude(
        pk=prev_last.actor_id if prev_last and state == "submit" else request.user.pk).exists()
    rep_rows = [dict(code=code, o=miak.OUTCOMES[code], r=r, note=own.get(code),
                     labels=[lab for i, lab in enumerate(crit["labels"]) if code in crit["miak"][i]],
                     prior=prior.get(code)) for code, r in report.items()]
    editor = [dict(i=i, label=lab, selected=crit["miak"][i],
                   areas=[(area, name, [(f"{area}.{k}", item, level) for k, (item, level) in enumerate(items, 1)])
                          for area, name, items in miak.AREAS]) for i, lab in enumerate(crit["labels"])]
    from .evidence_views import miak_summary  # döngüsel içe aktarma: evidence_views bu modülü kullanır
    msum = None
    if not mapping_only and (manage or can_review(request.user)):
        msum = miak_summary(course, request.user, course_results(course))
    return render(request, "studios/course_miak.html", {"msum": msum,
        "sources": mapping_sources(course) if mapping_only and manage else [],
        "mapping_only": mapping_only, "course": course, "crit": crit, "state": state, "state_name": miak.STATES.get(state, "Taslak"),
        "last": prev_last, "last_mode": mode_name(prev_last.actor_mode) if prev_last else "",
        "manage": manage, "frozen": state in ("submit", "approve"), "can_review": can_review(request.user),
        "codes": miak.course_codes(crit), "warn": miak.mapping_warning(crit), "bench": bench, "blind": blind,
        "rep_rows": rep_rows, "prev_notes": [(c, n, prev_course.term) for c, n in old.items()],
        "has_reviewer": reviewer_exists, "editor": editor, "limit": miak.MAX_PER_COURSE,
        "mapping": mapping_rows(crit), "history": history_rows(course), "report_link": can_report(request.user)})


def require_reviewer(user):
    if not can_review(user):
        raise PermissionDenied


@login_required
def queue(request):
    require_reviewer(request.user)
    latest = {}
    for h in MiakHistory.objects.select_related("course").order_by("course_id", "-id"):
        latest.setdefault(h.course_id, h)
    items = sorted((h for h in latest.values() if h.action in ("submit", "return", "approve")),
                   key=lambda h: (h.action != "submit", -h.pk))
    return render(request, "studios/miak_queue.html", {
        "pending": [h for h in items if h.action == "submit"], "decided": [h for h in items if h.action != "submit"],
        "deciders": deciders(request.user), "states": miak.STATES})


@login_required
@require_http_methods(["GET", "POST"])
def review(request, pk):
    require_reviewer(request.user)
    course = get_object_or_404(Course, pk=pk)
    if request.method == "POST":
        action = request.POST.get("act")
        if action not in ("approve", "return"):
            raise Http404
        with transaction.atomic():
            course = Course.objects.select_for_update().get(pk=pk)
            try:
                change(course, request.user, action, int(request.POST.get("revision") or -1),
                       reason=request.POST.get("reason", ""))
            except ValueError as exc:
                transaction.set_rollback(True)
                messages.error(request, str(exc))
                return redirect("miak_queue")
        messages.success(request, "Eşleme onaylandı ve bu dönem için kilitlendi." if action == "approve"
                         else "Eşleme düzeltme için geri gönderildi.")
        return redirect("miak_queue")
    h = last(course)
    if not h or h.action not in ("submit", "approve", "return"):
        raise Http404
    crit = h.criteria
    return render(request, "studios/miak_review.html", {
        "course": course, "crit": crit, "last": h, "last_mode": mode_name(h.actor_mode),
        "action_name": miak.ACTIONS[h.action], "state_name": miak.STATES[h.action], "mapping": mapping_rows(crit),
        "codes": miak.course_codes(crit), "history": history_rows(course)})


def report_data(user, term, bench):
    """Flask miak_report_data: aynı dönem ve onay filtresi hem ekranda hem indirmede geçerli."""
    courses = list(Course.objects.order_by("pk"))
    latest = {h.course_id: h for h in MiakHistory.objects.order_by("id")}
    selected = [c for c in courses if not term or c.term == term]
    approved, improvements = [], []
    for c in selected:
        h = latest.get(c.pk)
        c.last = h
        c.state = miak.STATES.get(h.action, "Taslak") if h else "Taslak"
        if not h or h.action != "approve" or blind_pending(c, user):
            continue
        crit = criteria(c)
        row = {"id": c.pk, "term": c.term, "studio": c.studio}
        results = course_results(c)
        approved.append((row, crit, results))
        own = {n.code: n for n in c.improvement_notes.select_related("user")}
        for code, r in miak.course_report(crit, results, bench).items():
            if r["ok"] is False or code in own:
                improvements.append((c, code, miak.label(code), r, own.get(code)))
    used, mrows = miak.matrix(approved)
    from .events import report_activities
    from .lessons import report_lessons
    lessons = report_lessons(term)
    external = [r for r in lessons if r.level == "lisans"]  # bölüm matrisi lisans programınındır
    for r in external:
        if r.outcomes:
            mrows.append((f"{r.term} · {r.code} · {r.title} ({r.kind})", set(r.codes)))
    if any(r.outcomes for r in external):
        used = list(miak.OUTCOMES)
    covered = set().union(*(codes for _, codes in mrows))
    terms = sorted({c.term for c in courses} | set(MiakCurriculum.objects.values_list("term", flat=True)))
    return dict(activities=report_activities(term), graduate=[r for r in lessons if r.level != "lisans"],
                uncovered=[(c, o["name"]) for c, o in miak.OUTCOMES.items() if c not in covered] if mrows else [],
                rows=miak.program_report(approved, bench), bench=bench, term=term, terms=terms, external=external,
                used=used, mrows=mrows, selected=selected, improvements=improvements)


@login_required
@require_http_methods(["GET", "POST"])
def report(request):
    if not can_report(request.user):
        raise PermissionDenied
    if request.method == "POST":
        if not request.user.is_superuser:
            raise PermissionDenied
        try:
            b = float(request.POST.get("benchmark", ""))
            if not 1 <= b <= 100:
                raise ValueError
        except ValueError:
            messages.error(request, "Hedef oran 1–100 arasında olmalı.")
            return redirect("miak_report")
        Setting.objects.update_or_create(key=BENCH_KEY, defaults={"value": f"{b:g}"})
        messages.success(request, "Hedef oran kaydedildi.")
        return redirect("miak_report")
    data = report_data(request.user, request.GET.get("donem", ""), benchmark())
    areas = [(area, name, [r for r in data["rows"] if r["area"] == area and r["studios"]],
              [r for r in data["rows"] if r["area"] == area and not r["studios"]]) for area, name, _ in miak.AREAS]
    matrix = [(name, ["●" if c in codes else "" for c in data["used"]]) for name, codes in data["mrows"]]
    return render(request, "studios/miak_report.html", {
        **data, "measured": [(a, n, m) for a, n, m, _ in areas if m],
        "unmeasured": [(a, n, u) for a, n, _, u in areas if u], "measured_n": sum(len(m) for *_, m, _ in areas),
        "unmeasured_n": sum(len(u) for *_, u in areas), "matrix": matrix,
        "used_labels": [(c, miak.OUTCOMES[c]["name"]) for c in data["used"]], "threshold": miak.THRESHOLD,
        "can_review": can_review(request.user)})


@login_required
def report_csv(request):
    if not can_report(request.user):
        raise PermissionDenied
    term = request.GET.get("donem", "")
    name = f"MiAK_yeterlilik_raporu{'_' + term if term else ''}.csv".replace(" ", "_")
    response = HttpResponse(report_text(request.user, term), content_type="text/csv; charset=utf-8")
    from urllib.parse import quote
    response["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(name)}"
    return response


def report_text(user, term):
    """Program raporunun CSV metni: tek başına ve bölüm dosyasının içinde indirilir."""
    bench = benchmark()
    data = report_data(user, term, bench)
    lines = [f"MiAK yeterlilik raporu{' · ' + term if term else ' · tüm dönemler'} · hedef: öğrencilerin "
             f"%{bench:g}'i düzey {miak.THRESHOLD} ve üstü", "",
             "Kod;Alan;Yeterlilik;Düzey;Stüdyolar;Proje;Ortalama düzey;Düzey 2+ oranı %;Hedef;Tekil öğrenci"]
    for r in data["rows"]:
        lines.append(";".join(str(x) for x in [
            r["code"], r["area_name"], r["name"], r["level"], ", ".join(r["studios"]), r["n"],
            "" if r["mean"] is None else r["mean"], "" if r["pct"] is None else r["pct"],
            "veri yok" if r["ok"] is None else ("sağlandı" if r["ok"] else "altında"), r["unique"]]))
    used, mrows = data["used"], data["mrows"]
    lines += ["", "Ders–yeterlilik matrisi (EK 2)", "Ders;" + ";".join(miak.label(c) for c in used)]
    lines += [miak.csv_row(name, *("X" if c in codes else "" for c in used)) for name, codes in mrows]
    lines += ["", "Diğer dersler", miak.csv_row(*evidence.COLUMNS)]
    lines.extend(miak.csv_row(r.term, r.code, r.title, r.kind, r.outcomes, r.contribution) for r in data["external"])
    lines += ["", "Eşleme durumu", "Dönem;Stüdyo;Durum;Son işlemi yapan;Tarih (UTC);Açıklama"]
    for c in data["selected"]:
        h = c.last
        lines.append(miak.csv_row(c.term, c.studio, c.state, h.actor_name if h else "",
                                  h.at.strftime("%Y-%m-%d %H:%M:%S") if h else "", h.reason if h else ""))
    lines += ["", "İyileştirme raporu",
              "Dönem;Stüdyo;Yeterlilik;Düzey 2+ oranı %;İyileştirme notu;Sorumlu;Hedef tarih;Uygulama kanıtı"]
    for c, code, label, r, note in data["improvements"]:
        lines.append(miak.csv_row(c.term, c.studio, label, r["pct"], note.note if note else "Not bekleniyor",
                                  *([note.owner, note.due, note.proof] if note else [""] * 3)))
    lines += ["", "Etkinlikler", "Tarih;Tür;Etkinlik;Yer;Bağlantı"]
    lines += [miak.csv_row(a.date.strftime("%d.%m.%Y"), a.get_kind_display(), a.title, a.place, a.url) for a in data["activities"]]
    return "\ufeff" + "\n".join(lines)



def roles(request):
    """Şablon bağlamı: menüde MiAK onay ve rapor bağlantıları."""
    user = getattr(request, "user", None)
    staff = bool(user and user.is_authenticated)
    reader = staff and (is_general(user) or Course.objects.filter(coordinator=user).exists())
    from .events import can_manage as can_events
    from .lessons import has_lessons
    student = staff and hasattr(user, "student")
    # Sergi ve bülten: stüdyo koordinatörleri kendi stüdyolarını, sergi yetkilileri hepsini görür.
    return {"lesson_user": staff and has_lessons(user),
            "activity_manager": staff and not student and can_events(user),
            "miak_reviewer": staff and can_review(user), "general_reader": staff and is_general(user), "analysis_reader": reader, "sergi_manager": reader or (staff and user.has_perm("studios.manage_showcase"))}
