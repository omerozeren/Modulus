"""MiAK dosyaları, örnek seçimi, ders dosyası (EK 3) ve MiAK arşivi (Flask web.py dosyalar bölümü).

Seçim ve denetim kuralları Flask `evidence.build` çekirdeğidir; burada yalnızca Django kayıtları o biçime çevrilir.
"""
import os
import secrets
import tempfile
import zipfile
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from modulus import coursepdf, evidence, files as fs, miak, rules, service
from modulus import submissions as subm
from .flaskish import course_results, course_row
from .guests import contributions
from .jury import blind_pending, criteria
from .miak_views import benchmark, can_review, history_rows, last, manages
from .models import FILE_CATEGORIES, Course, CourseFile, Delivery, MiakChoice, MiakDossier, log

MAX_MB = int(os.getenv("MODULUS_MAX_MB", "100"))


def member(user, pk):
    """Flask course_member: (stüdyo, hocanın grubu). Genel koordinatör salt izler; yükleme yetkisi yok."""
    course = get_object_or_404(Course, pk=pk)
    grp = None if user.is_superuser else course.groups.filter(teachers=user).order_by("id").first()
    if not (manages(user, course) or can_review(user) or grp):
        raise PermissionDenied
    return course, grp


def may_edit_unit(user, course, unit):
    if manages(user, course):
        return True
    return course.groups.filter(teachers=user).filter(Q(unit=unit) | Q(unit="", code=unit)).exists()


def ensure_open(course):
    if course.closed:
        raise PermissionDenied


def units(course):
    out = {}
    for gr in course.groups.order_by("id"):
        out.setdefault(gr.unit_key, []).append({"id": gr.pk, "code": gr.code, "unit": gr.unit})
    return out


def available(field, size):
    try:
        return bool(field.name) and field.storage.exists(field.name) and field.storage.size(field.name) == size
    except (OSError, ValueError, NotImplementedError):
        return False


def file_rows(course):
    rows = []
    for f in course.files.select_related("uploaded_by", "group", "entry__student"):
        ok = available(f.stored, f.size)
        e = f.entry if f.entry and not f.entry.inactive else None
        rows.append({"id": f.pk, "unit": f.unit, "group_id": f.group_id, "enrollment_id": f.entry_id,
                     "category": f.category, "exam": f.exam, "evidence_code": f.evidence_code, "title": f.title,
                     "filename": f.filename, "stored": f.stored.name, "size": f.size, "uploaded_at": f.uploaded_at,
                     "uploader": (f.uploaded_by.get_full_name() or f.uploaded_by.username) if f.uploaded_by else None,
                     "group_code": f.group.code if f.group else None, "number": e.student.number if e else None,
                     "student_name": e.student.name if e else None, "label": f"K-{e.pk:03d}" if e else None,
                     "available": ok, "path": f.stored.path if ok else None})
    return rows


def inspect(course, results):
    teslim = {(d.kind, d.entry_id): d for d in Delivery.objects.filter(entry__course=course).exclude(pdf="")}

    def teslim_record(key, e):
        d = teslim.get(key)
        if not d:
            return None
        try:
            size = d.pdf.size
        except (OSError, ValueError):
            size = 0
        ok = available(d.pdf, size) and size > 0
        return {"id": None, "source": "teslim", "eid": d.entry_id, "kind": d.kind, "exam": d.kind,
                "filename": subm.download_name(course.term, course.studio, e["group_code"], e["number"], d.kind),
                "title": "Öğrenci teslimi", "size": size, "uploaded_at": d.uploaded,
                "uploader": e["student_name"] or e["number"], "group_code": e["group_code"], "group_id": e["group_id"],
                "evidence_code": "", "available": ok, "path": d.pdf.path if ok else None, "unit": "",
                "number": e["number"], "student_name": e["student_name"]}

    choices = {(m.group_id, m.exam, m.slot): {"enrollment_id": m.entry_id, "reason": m.reason}
               for m in MiakChoice.objects.filter(group__course=course)}
    data = evidence.build(course_row(course), results, units(course), choices, file_rows(course), teslim_record)
    data["common"] = data["by"].get(("Ortak belgeler", "kaynak"), [])
    data["common_gaps"] = [f"Dönem başı · {f['filename']}" for f in data["common"] if not f["available"]]
    data["missing"].extend(data["common_gaps"])
    return data


def dossier(course, crit):
    row = MiakDossier.objects.filter(course=course).first()
    return {"description": crit.get("aim", ""), "outputs": "\n".join(crit.get("outcomes", [])),
            **(row.fields if row else {})}


def checklist(course, data, fields):
    gaps = list(data["missing"])
    h = last(course)
    if not h or h.action != "approve":
        gaps.insert(0, "MiAK eşlemesi onay bekliyor")
    gaps.extend(name for key, name in evidence.FIELDS.items() if key != "feedback" and not fields.get(key))
    return gaps


def statistics(course):
    return [{"code": g.code, "students": g.s, "teachers": g.t, "guests": g.j} for g in course.groups.order_by("id").annotate(
        s=Count("enrollments", filter=Q(enrollments__inactive=False), distinct=True),
        t=Count("teachers", distinct=True), j=Count("guests", filter=Q(guests__active=True), distinct=True))]


def name_of(user):
    return user.get_full_name() or user.username


def summary_text(course, crit, results):
    """Flask course_file_summary: ders dosyasının değerlendirme bölümü (MiAK EK 3)."""
    s = service.summary(results, course.pass_mark)
    out = [f"{course.term} · {course.title} · {crit['topic']}", "=" * 60, ""]
    if crit.get("minimum"):
        out += ["STÜDYONUN ASGARİ YETERLİLİĞİ", crit["minimum"], ""]
    out.append("DEĞERLENDİRME ÖLÇÜTLERİ (0 kanıt yok · 1 yetersiz · 2 asgari yeterli · 3 iyi · 4 üstün)")
    for i, lab in enumerate(crit["labels"]):
        codes = crit.get("miak", [[]] * len(crit["labels"]))[i]
        out.append(f"{i + 1}. {lab} · ağırlık %{crit['weights'][i]}{' · kritik' if i in crit['critical'] else ''}")
        rub = crit.get("rubric", [[]] * len(crit["labels"]))[i]
        if rub:
            out += [f"   {v} {rules.LEVEL_NAMES[v]}: {t}" for v, t in enumerate(rub)]
        elif crit["desc"][i]:
            out.append(f"   Asgari yeterlilik: {crit['desc'][i]}")
        if codes:
            out.append("   MiAK: " + ", ".join(f"{miak.label(x)} ({miak.OUTCOMES[x]['level']})" for x in codes))
        if crit.get("evidence") and crit["evidence"][i]:
            out.append(f"   Somut proje kanıtı: {crit['evidence'][i]}")
    out += ["", "DEĞERLENDİRME KURALLARI",
            "* Hesap kuralı v2: final = ekip puanı %50 + bağımsız jüri 1 %25 + bağımsız jüri 2 %25; "
            "tek ondalık, yarım yukarı yuvarlama.",
            "* Her projeye üç ana görüş: ekip puanı ve iki bağımsız jüri (öğrencinin grubunun/biriminin dışından).",
            "* Vizelerde ve finalde ekip puanı, yürütücü notu ile puan veren konukların ortalamasının ağırlıklı "
            "toplamıdır. Puan veren konuk yoksa yürütücü notu geçerlidir.",
            "* Görüşler birbirini görmeden kilitlenir. Üç ana görüş tamamlanmadan not kesinleşmez.",
            f"* Dönem notu = vize %{course.vize_weight:g} + final %{100 - course.vize_weight:g}; geçme sınırı "
            f"{course.pass_mark:g}; final barajı {course.final_min:g}.",
            "* Hakeme gider: görüşler geçme sınırının ya da final barajının iki yanındaysa"
            + (f"; görüşler arası en büyük fark {course.diff_threshold:g} puan ya da üstüyse" if course.diff_threshold else "")
            + "; koordinatör gerekçeyle incelemeye aldıysa. Hakem önce kör görüş verir, sonra gerekçeli nihai notu "
            "yazar. Hakem puanı otomatik bir formülle nota katılmaz.",
            "* Kritik ölçüte 0 ya da 1 veren görüş açıklama yazar; bu durum tek başına hakem gerektirmez.",
            "* MiAK yeterlilik oranı final notundan ayrı hesaplanır: eşlenen ölçütlerde üç ana görüşün düzey ortalaması.",
            "", "JÜRİ"]
    for gr in course.groups.order_by("id").prefetch_related("teachers", "guests"):
        names = [name_of(u) for u in gr.teachers.all()]
        gnames = [f"{x.get_exam_display()} · {x.name}" + (f" ({x.institution})" if x.institution else "")
                  for x in gr.guests.all()]
        out.append(f"Yürütücü payı · {gr.code} · 1. vize %{gr.vize1_weight} · 2. vize %{gr.vize2_weight} · "
                   f"final %{gr.final_weight} (önceden kilitlenen değerlendirmelerde kayıtlı puan geçerlidir)")
        out.append(f"Grup {gr.code}: {', '.join(names)}" + (f" · konuk jüri: {', '.join(gnames)}" if gnames else ""))
    mods = [name_of(u) for u in course.moderators.all()]
    out += [f"Hakemler: {', '.join(mods) or '–'}", "", "SONUÇ ÖZETİ",
            f"Öğrenci {s['n']} · notu kesinleşen {s['graded']} · devamsız {s['count']['Devamsız']} · "
            f"hakeme giden {s['count']['Hakemde'] + s['count']['Hakem kararı']} · "
            f"hakemin notu değiştirdiği {s['changed']}",
            f"Final ortalaması {s['avg'] if s['avg'] is not None else '–'} · dönem notuyla geçen "
            f"{s['passed']} / {s['with_term']}", ""]
    return "\n".join(out)


def guest_report(course):
    for row in contributions(course):
        g = row["guest"]
        yield [g.name, g.institution, g.group.code, g.get_exam_display(),
               name_of(g.invited_by) if g.invited_by else "", row["n"],
               row["average"] if row["average"] is not None else "",
               row["diff"] if row["diff"] is not None else ""]


def ensure_visible(request, course):
    if not request.user.is_superuser and blind_pending(course, request.user):
        raise PermissionDenied


@login_required
def page(request, pk):
    course, grp = member(request.user, pk)
    if request.method == "POST":
        return upload(request, course, grp)
    my_unit = grp.unit_key if grp else None
    results = course_results(course)
    data = inspect(course, results)
    order = ([my_unit] if my_unit else []) + [u for u in data["us"] if u != my_unit]
    blind = blind_pending(course, request.user)
    crit = criteria(course)
    fields = dossier(course, crit)
    manager = manages(request.user, course) and not blind
    sub_full = manages(request.user, course) or can_review(request.user)
    report = (manages(request.user, course) or can_review(request.user)) and not blind

    def files_view(items, editable):
        return [dict(f, can=f.get("source") != "teslim" or sub_full or (grp and f["group_id"] == grp.pk),
                     human=fs.human_size(f["size"]), editable=editable) for f in items]

    blocks = []
    for u in order:
        editable = manager or u == my_unit
        secs = []
        for sec in data["sections"][u] if (not blind or u == my_unit) else []:
            slots = [dict(s, files=files_view(s["files"], editable)) for s in sec["slots"]]
            secs.append(dict(sec, slots=slots, done=sum(1 for s in sec["slots"] if not s["problem"])))
        blocks.append(dict(unit=u, name=f"Ortak birim {u}" if "+" in u else f"Grup {u}", editable=editable,
                           mine=u == my_unit, sections=secs,
                           extra=[dict(f, one=[f], exam_name=evidence.FILE_EXAMS.get(f["exam"], f["exam"]))
                                  for f in files_view(data["extra"].get(u, []), editable)] if (not blind or u == my_unit) else [],
                           cats=[(cat, FILE_CATEGORIES[cat], files_view(data["by"].get((u, cat), []), editable))
                                 for cat in ("kaynak", "surec")]))
    template = "course_start" if request.GET.get("bolum") in ("ders", "baslangic") else "files"
    return render(request, f"studios/{template}.html", {
        "common": files_view(data["common"], manager),
        "course": course, "blocks": blocks, "blind": blind, "report": report, "manager": manager,
        "gaps": checklist(course, data, fields) if report else [],
        "fields": [(k, label, fields.get(k, "")) for k, label in evidence.FIELDS.items()],
        "codes": [(c, miak.label(c)) for c in miak.course_codes(crit)], "exams": evidence.FILE_EXAMS,
        "max_mb": MAX_MB, "allowed": ", ".join(sorted(fs.ALLOWED))})


def upload(request, course, grp):
    ensure_open(course)
    f = request.POST
    unit, cat = f.get("unit", ""), f.get("category", "")
    common = unit == "Ortak belgeler" and cat == "kaynak" and manages(request.user, course)
    if not common and (cat not in FILE_CATEGORIES or unit not in units(course) or not may_edit_unit(request.user, course, unit)):
        raise PermissionDenied
    entry, exam, code = None, "final", ""
    if cat == "miak":
        exam, code = f.get("exam", "final"), f.get("code", "")
        if exam not in evidence.FILE_EXAMS or (code and code not in miak.course_codes(criteria(course))):
            raise Http404
        if blind_pending(course, request.user) and (not grp or grp.unit_key != unit):
            raise PermissionDenied
        entry = course.enrollments.select_related("group").filter(pk=f.get("eid") or 0).first()
        if not entry or not entry.group or entry.group.unit_key != unit:
            raise PermissionDenied
    target = reverse("course_files", args=[course.pk]) + (f"#{exam}-{entry.group_id}" if entry else f"#{cat}")
    if common or (cat == "kaynak" and request.GET.get("bolum") == "baslangic"):
        target = reverse("course_files", args=[course.pk]) + "?bolum=baslangic"
    uploads = [u for u in request.FILES.getlist("file") if u.name]
    if not uploads:
        messages.error(request, "Dosya seçmediniz.")
        return redirect(target)
    n = 0
    for up in uploads:
        ext = fs.ext_of(up.name)
        if ext not in fs.ALLOWED:
            messages.error(request, f"{up.name}: '.{ext or '?'}' türü kabul edilmiyor. İzin verilenler: "
                           + ", ".join(sorted(fs.ALLOWED)))
            continue
        if not up.size or up.size > MAX_MB * 1024 * 1024:
            messages.error(request, f"{up.name}: " + ("Dosya boş." if not up.size else f"En çok {MAX_MB} MB."))
            continue
        name = fs.clean_name(up.name)
        row = CourseFile(course=course, unit=unit, group=grp if grp and grp.unit_key == unit else None, entry=entry,
                         category=cat, title=f.get("title", "").strip()[:120], filename=name, size=up.size,
                         uploaded_by=request.user, exam=exam, evidence_code=code)
        row.stored.save(f"{course.pk}_{secrets.token_hex(16)}.{ext}", up, save=False)
        row.save()
        log(request.user, "dosya yüklendi", f"{course.pk} {unit} {cat} {exam if entry else ''} "
                                            f"{entry.pk if entry else ''}: {name}")
        n += 1
    if n:
        messages.success(request, f"{n} dosya yüklendi.")
    return redirect(target)


@login_required
@require_POST
def save_dossier(request, pk):
    course = get_object_or_404(Course, pk=pk)
    if not manages(request.user, course):
        raise PermissionDenied
    ensure_open(course)
    ensure_visible(request, course)
    fields = {k: request.POST.get(k, "").strip() for k in evidence.FIELDS}
    if any(len(v) > 5000 for v in fields.values()):
        raise PermissionDenied
    MiakDossier.objects.update_or_create(course=course, defaults={"fields": fields})
    log(request.user, "Ders dosyası güncellendi", str(pk))
    messages.success(request, "Ders dosyası kaydedildi.")
    dest = "?bolum=ders" if request.GET.get("bolum") == "ders" else "#ders-dosyasi"
    return redirect(reverse("course_files", args=[pk]) + dest)


@login_required
@require_POST
@transaction.atomic
def sample_choice(request, pk):
    course = get_object_or_404(Course.objects.select_for_update(of=("self",)), pk=pk)
    course, grp = member(request.user, pk)
    ensure_open(course)
    f = request.POST
    gr = course.groups.filter(pk=f.get("gid") or 0).first()
    exam, slot = f.get("exam"), f.get("slot")
    if not gr or not may_edit_unit(request.user, course, gr.unit_key) or (
            blind_pending(course, request.user) and (not grp or grp.unit_key != gr.unit_key)):
        raise PermissionDenied
    if exam not in evidence.EXAMS or slot not in evidence.SLOTS:
        raise Http404
    target = reverse("course_files", args=[pk]) + f"#{exam}-{gr.pk}"
    if f.get("act") == "auto":
        MiakChoice.objects.filter(group=gr, exam=exam, slot=slot).delete()
    else:
        reason = f.get("reason", "").strip()
        eid = int(f.get("eid") or 0) if (f.get("eid") or "0").isdecimal() else 0
        rows = [x for x in course_results(course) if x["e"]["group_id"] == gr.pk]
        chosen = next((x for x in evidence.candidates(rows, exam) if x["e"]["id"] == eid), None)
        if not chosen:
            raise PermissionDenied
        if not reason or len(reason) > 300:
            messages.error(request, "Seçiminiz için kısa bir gerekçe yazın.")
            return redirect(target)
        if slot == "pass" and chosen["score"] is not None and chosen["score"] < course.pass_mark:
            messages.error(request, "Geçme sınırı altındaki çalışma sınırda geçer olarak seçilemez.")
            return redirect(target)
        MiakChoice.objects.update_or_create(group=gr, exam=exam, slot=slot,
                                            defaults={"entry_id": eid, "reason": reason})
    log(request.user, "MiAK örnek seçimi", f"{pk} {gr.pk} {exam} {slot} " + (f.get("eid") or "otomatik"))
    messages.success(request, "Örnek seçimi güncellendi.")
    return redirect(target)


def file_for(request, fid):
    row = get_object_or_404(CourseFile.objects.select_related("course"), pk=fid)
    course, grp = member(request.user, row.course_id)
    if row.category == "miak" and blind_pending(course, request.user) and (not grp or grp.unit_key != row.unit):
        raise PermissionDenied
    return row, course


@login_required
@require_POST
def file_delete(request, fid):
    row, course = file_for(request, fid)
    ensure_open(course)
    if not may_edit_unit(request.user, course, row.unit):
        raise PermissionDenied
    row.stored.delete(save=False)
    row.delete()
    log(request.user, "dosya silindi", f"{course.pk} {row.unit}: {row.filename}")
    messages.success(request, "Dosya silindi.")
    return redirect("course_files", pk=course.pk)


@login_required
def file_get(request, fid):
    return send_file(request, file_for(request, fid)[0])


def send_file(request, row):
    """Yetkisi denetlenmiş dosya: güvenli türler tarayıcıda açılır, diğerleri iner."""
    if not available(row.stored, row.size):
        raise Http404
    ext = fs.ext_of(row.filename)
    inline = ext in fs.INLINE and request.GET.get("indir") != "1"
    response = FileResponse(row.stored.open(), as_attachment=not inline, filename=row.filename,
                            content_type=fs.INLINE.get(ext, "application/octet-stream"))
    response["Content-Security-Policy"] = ("default-src 'none'; img-src 'self'; media-src 'self'; "
                                           "style-src 'unsafe-inline'")
    return response


def viewed(request, pk):
    """Flask viewed_course + ensure_not_blind: yönetici, koordinatör ya da genel koordinatör."""
    course = get_object_or_404(Course, pk=pk)
    if not (manages(request.user, course) or can_review(request.user)):
        raise PermissionDenied
    ensure_visible(request, course)
    return course


def dossier_pdf_text(course, crit, results, data, fields, gaps, summary):
    return evidence.dossier_text(None, course_row(course), crit, data, fields, gaps, summary, stats=statistics(course))


@login_required
def course_pdf(request, pk):
    course = viewed(request, pk)
    crit, results = criteria(course), course_results(course)
    data = inspect(course, results)
    fields = dossier(course, crit)
    gaps = checklist(course, data, fields)
    text = dossier_pdf_text(course, crit, results, data, fields, gaps, summary_text(course, crit, results))
    return HttpResponse(coursepdf.render(text), content_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="EK3_Studyo_{course.studio}_{pk}.pdf"'})


def csv_text(lines):
    return "\ufeff" + "\n".join(lines)


@login_required
def miak_zip(request, pk):
    course = viewed(request, pk)
    crit = dict(criteria(course))
    results = course_results(course)
    h = last(course)
    status_line = "MiAK eşlemesi · " + (miak.STATES[h.action] if h else "Taslak")
    if not h or h.action != "approve":
        status_line += " · Ön izleme, program raporuna dahil edilmedi."
    data = inspect(course, results)
    fields = dossier(course, crit)
    missing = checklist(course, data, fields)
    buf = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        evidence.append_archive(z, None, data, crit, missing)
        mat = ["Ölçüt;Ağırlık;Kritik;" + ";".join(f"Düzey {i}" for i in rules.LEVELS)]
        counts = service.level_counts(results, len(crit["labels"]))
        for i, lab in enumerate(crit["labels"]):
            mat.append(";".join(str(x) for x in [lab, crit["weights"][i], "Evet" if i in crit["critical"] else "Hayır",
                                                 *counts[i]]))
        z.writestr("Olcut_duzey_matrisi.csv", csv_text(mat))
        bench = benchmark()
        crit.setdefault("miak", [[] for _ in crit["labels"]])
        rep = miak.course_report(crit, results, bench)
        yl = [status_line, f"Hedef: öğrencilerin %{bench:g}'i düzey {miak.THRESHOLD} (asgari yeterli) ve üstü", "",
              "Kod;Yeterlilik;Düzey;Eşlenen ölçütler;Öğrenci;Ortalama düzey;Düzey 2+ oranı %;Hedef"]
        for code in miak.course_codes(crit):
            o, r_ = miak.OUTCOMES[code], rep[code]
            labs = ", ".join(lab for lab, codes in zip(crit["labels"], crit["miak"]) if code in codes)
            yl.append(";".join(str(x) for x in [code, o["name"], o["level"], labs, r_["n"],
                                                "" if r_["mean"] is None else r_["mean"],
                                                "" if r_["pct"] is None else r_["pct"],
                                                "veri yok" if r_["ok"] is None else ("sağlandı" if r_["ok"] else "altında")]))
        z.writestr("MiAK_yeterlilik_raporu.csv", csv_text(yl))
        decisions = ["İşlem;Tarih (UTC);Ad soyad;Rol;Açıklama;Ölçüt;Yeterlilikler"]
        for row in reversed(history_rows(course)):
            hh = row["h"]
            for m in row["mapping"]:
                decisions.append(miak.csv_row(row["action"], hh.at.strftime("%Y-%m-%d %H:%M:%S"), hh.actor_name,
                                              row["mode"], hh.reason, m["label"], ", ".join(c for c, _ in m["codes"])))
        z.writestr("MiAK_karar_gecmisi.csv", csv_text(decisions))
        own = {n.code: n for n in course.improvement_notes.select_related("user")}
        improvements = [status_line, "Yeterlilik;Düzey 2+ oranı %;Hedef %;İyileştirme notu;Yazan;Tarih (UTC);Sorumlu;"
                        "Hedef tarih;Uygulama kanıtı"]
        for code, r in rep.items():
            note = own.get(code)
            if r["ok"] is False or note:
                improvements.append(miak.csv_row(
                    miak.label(code), r["pct"], bench, note.note if note else "Not bekleniyor",
                    name_of(note.user) if note and note.user else "",
                    note.at.strftime("%Y-%m-%d %H:%M:%S") if note else "",
                    *([note.owner, note.due, note.proof] if note else [""] * 3)))
        z.writestr("MiAK_iyilestirme.csv", csv_text(improvements))
        gl = ["Konuk jüri üyesi;Kurum / unvan;Grup;Sınav;Davet eden yürütücü;Not verdiği proje;Ortalama puan;"
              "Yürütücü notuna göre fark"]
        gl += [miak.csv_row(*row) for row in guest_report(course)]
        z.writestr("Konuk_juri.csv", csv_text(gl))
        summary = summary_text(course, crit, results)
        z.writestr("Ders_dosyasi_ozeti.txt", status_line + "\n" + summary)
        z.writestr("EK3_Ders_dosyasi.pdf", coursepdf.render(
            dossier_pdf_text(course, crit, results, data, fields, missing, summary)))
        info = [f"{course.term} · {course.title} · {crit['topic']}", status_line, *README]
        info += (["Eksik dosyalar:"] + missing) if missing else ["Gerekli örnek dosyaları tamam."]
        if data["waiting"]:
            info += ["Henüz örnek beklenmeyen alanlar:"] + data["waiting"]
        z.writestr("BENIOKU.txt", "\n".join(info))
    log(request.user, "MiAK arşivi indirildi", str(pk))
    buf.seek(0)
    name = f"MiAK_{course.term}_Studyo_{course.studio}.zip".replace(" ", "_")
    response = FileResponse(buf, content_type="application/zip")
    response["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(name)}"
    return response


README = [
    "Her şube ve sınav ayrı değerlendirilir. İyi en yüksek, Orta ortanca, Sınırda geçer "
    "ise geçme sınırını sağlayan en düşük nottur. Hoca seçimleri gerekçesiyle kaydedilir.",
    "Orta isteğe bağlıdır. Aynı çalışma birden fazla düzeye karşılık gelebilir; dosya bir kez, ilk "
    "düzeyin klasörüne konur, diğer düzeyde AYNI_OGRENCI.txt bulunur.",
    "Öğrencilerin MODULUS'a yüklediği PDF'ler seçilen örneklere kendiliğinden eklenir. Süreç dosyaları "
    "finalde seçilen öğrencilerden gelir. Örneği ya da dosyası eksik düzeyde EKSIK.txt nedenini yazar.",
    "* Grup X/1. Vize, 2. Vize, Final, Süreç dosyaları/İyi, Orta, Sınırda geçer: örnek dosyalar",
    "* Seçki dışı dosyalar: önceki sürümlerde elle yüklenip güncel seçkide olmayan dosyalar",
    "* Belgeler: stüdyo kaynakları ve süreç belgeleri",
    "* MiAK_sinav_kanitlari.csv: 1. vize, 2. vize, final ve süreç örnekleri ile dosya yolları",
    "* MiAK_ornek_projeler.csv: final örnekleri ve ölçüt ortalamaları",
    "* EK3_Ders_dosyasi.pdf: ders bilgileri, istatistikler ve eksik listesi",
    "* Olcut_duzey_matrisi.csv: her ölçütte 0–4 düzeylerinin dağılımı",
    "* MiAK_yeterlilik_raporu.csv: ölçütlerin MiAK yeterliliklerine eşlemesi ve sağlanma oranları",
    "* MiAK_karar_gecmisi.csv: dönem boyunca kaydedilen eşlemeler, işlemler ve karar gerekçeleri",
    "* MiAK_iyilestirme.csv: hedef altındaki yeterlilikler ve iyileştirme notları",
    "* Konuk_juri.csv: sınava ve gruba göre konuk üyeler ve verdikleri notlar",
    "* Ders_dosyasi_ozeti.txt: ölçütler, değerlendirme kuralları ve jüri yapısı", ""]


def start_status(course, state):
    """Dönem başı işlerinin durumu: (başlık, açıklama, tamam mı, adres)."""
    files_url = reverse("course_files", args=[course.pk])
    fields = dossier(course, criteria(course))
    empty = [name for key, name in evidence.FIELDS.items() if key != "feedback" and not fields.get(key)]
    uploaded = course.files.exists()
    return [
        ("Notlandırma kurallarını ve ölçütleri gözden geçirin", "Vize ve final ölçütleri, ağırlıklar, geçme sınırı",
         bool(course.criteria), "#ayar"),
        ("Ölçütleri MİAK yeterlilikleriyle eşleştirin ve onaya gönderin", miak.STATES.get(state, "Taslak"),
         state == "approve", reverse("course_miak", args=[course.pk]) + "?bolum=esleme#miak"),
        ("Stüdyo programını, proje föyünü ve kaynakları yükleyin", "Dosya var" if uploaded else "Henüz dosya yok",
         uploaded, files_url + "?bolum=baslangic"),
        ("Ders dosyasını tamamlayın", f"{len(empty)} alan boş" if empty else "Tamam", not empty,
         files_url + "?bolum=ders")]


def miak_summary(course, user, results):
    """Flask miak_summary + miak_steps: MİAK sekmesinin dört maddelik kontrol listesi ve bölüm ayrıntısı."""
    blind = blind_pending(course, user)
    if blind:
        return {"blocked": f"Size atanmış {blind} bağımsız jüri görevi kilitlenmeden notlar ve MİAK arşivi açılmaz "
                           "(kör değerlendirme).", "parts": [], "steps": []}
    data = inspect(course, results)
    fields = dossier(course, criteria(course))
    files_url = reverse("course_files", args=[course.pk])
    parts = []
    miss = [name for key, name in evidence.FIELDS.items() if key != "feedback" and not fields.get(key)]
    parts.append({"label": "Ders dosyası", "ok": not miss, "text": "tamam" if not miss else "eksik: " + ", ".join(miss),
                  "link": files_url + "?bolum=ders", "wait": [], "gaps": []})
    start_url = files_url + "?bolum=baslangic"
    common_gaps = [(name, start_url) for name in data["common_gaps"]]
    common_count = len(data["common"])
    if common_count:
        parts.append({"label": "Dönem başı dosyaları", "ok": not common_gaps, "link": start_url,
                      "text": f"{common_count - len(common_gaps)}/{common_count} dosya erişilebilir",
                      "gaps": common_gaps, "wait": []})
    res_gaps = [(f"Grup {unit} · {FILE_CATEGORIES[cat]}", f"{files_url}#u-{unit}")
                for unit in data["us"] for cat in ("kaynak", "surec")
                if not any(f["available"] for f in data["by"].get((unit, cat), []))]
    n_res = 2 * len(data["us"])
    parts.append({"label": "Grup kaynakları", "ok": not res_gaps, "text": f"{n_res - len(res_gaps)}/{n_res} yüklendi",
                  "gaps": res_gaps, "wait": [],
                  "hint": "Yürütücü yükler: stüdyo programı, okuma listesi, ara jüri ve süreç notları"})
    st = last(course)
    mapping_url = reverse("course_miak", args=[course.pk]) + "?bolum=esleme#miak"
    parts.append({"label": "Yeterlilik eşlemesi", "ok": bool(st and st.action == "approve"),
                  "text": miak.STATES[st.action] if st else "Taslak", "link": mapping_url, "wait": [], "gaps": []})
    for exam, title in list(evidence.EXAMS.items()) + [("surec", evidence.FILE_EXAMS["surec"])]:
        ready = need = 0
        gaps, wait = [], []
        for secs in data["sections"].values():
            for sec in secs:
                if sec["exam"] != exam or not sec["active"]:
                    continue
                for sl in evidence.required_slots(sec):
                    msg = f"Grup {sec['group']['code']} · {sl['label']} · {sl['problem']}"
                    if sl["problem"] in evidence.WAITING:
                        wait.append(msg)
                        continue
                    need += 1
                    if sl["problem"]:
                        gaps.append((msg, f"{files_url}#{exam}-{sec['group']['id']}"))
                    else:
                        ready += 1
        parts.append({"label": title, "ok": need > 0 and ready == need, "ready": ready, "need": need, "sample": True,
                      "text": f"{ready}/{need} geçerli örnek hazır" if need else "örnek beklenmiyor",
                      "gaps": gaps, "wait": wait, "link": files_url + "#miak"})
    by = {x["label"]: x for x in parts}
    samples = [x for x in parts if x.get("sample")]
    ready, need = sum(x["ready"] for x in samples), sum(x["need"] for x in samples)
    res, dos = by["Grup kaynakları"], by["Ders dosyası"]
    action = st.action if st else "save"
    mapping = {"submit": "Onay bekliyor · MİAK yetkilisi karar verecek",
               "return": "Düzeltme istendi · açıklamayı okuyup yeniden gönderin", "approve": "Onaylandı"}.get(
        action, "Taslak · kontrol edip onaya gönderin")
    steps = [
        {"title": "Yeterlilik eşlemesi (dönem başı)", "ok": action == "approve", "state": mapping,
         "link": None if action == "submit" else mapping_url, "button": "Eşlemeyi aç", "review": action == "submit",
         "gaps": [], "wait": []},
        {"title": "Ders dosyası", "ok": dos["ok"],
         "state": "Dolduruldu" if dos["ok"] else dos["text"].replace("eksik:", "Eksik alan:"),
         "link": dos["link"], "button": "Ders dosyasını doldur", "gaps": [], "wait": []},
        {"title": "Örnek projeler ve grup kaynakları", "ok": not common_gaps and res["ok"] and all(x["ok"] or not x["need"] for x in samples),
         "state": (f"Örnek projeler {ready}/{need} hazır" if need else "Örnek projeler notlar girilince seçilir")
                  + f" · grup kaynakları {res['text']}",
         "link": files_url, "button": "Eksikleri tamamla",
         "gaps": common_gaps + res["gaps"] + [g for x in samples for g in x["gaps"]], "wait": [w for x in samples for w in x["wait"]]}]
    done = all(x["ok"] for x in steps)
    steps.append({"title": "MİAK arşivini indir", "ok": done, "download": True, "gaps": [], "wait": [],
                  "state": "Her şey hazır; son hâlini indirin." if done else
                           "İstediğiniz an ön izleme olarak indirebilirsiniz; eksikler tamamlanınca son hâlini alın."})
    for x in parts:
        x["chip"] = "Tamam" if x["ok"] else ("Taslak" if x.get("sample") and not x["need"] else "Eksik")
    return {"blocked": None, "parts": parts, "steps": steps, "done": sum(x["ok"] for x in steps)}


@login_required
def visit(request):
    """Flask /miak/ziyaret: onaylı stüdyoların ölçüt–kanıt eşleşmesi ve seçilen sınav örnekleri."""
    if not can_review(request.user):
        raise PermissionDenied
    term, code = request.GET.get("donem", ""), request.GET.get("kod", "")
    if code and code not in miak.OUTCOMES:
        raise Http404
    approved = [c for c in Course.objects.order_by("-pk") if last(c) and last(c).action == "approve"]
    plans = []
    for c in approved:
        crit = criteria(c)
        if (term and c.term != term) or (code and code not in miak.course_codes(crit)) or blind_pending(c, request.user):
            continue
        data = inspect(c, course_results(c))
        fields = dossier(c, crit)
        n = len(crit["labels"])
        maps = (list(crit.get("miak") or []) + [[]] * n)[:n]
        ev = [(crit.get("evidence") or [""] * n)[i] or crit["desc"][i] for i in range(n)]
        picks = []
        for sec, slots in evidence.sample_records(data):
            pick = slots[0]["pick"]
            notes = [x["reason"] for x in slots if x["reason"]]
            if sec["exam"] == "final":
                notes += [op["note"] for op in pick["item"]["ops"].values() if op["locked_at"] and op["note"]]
                if pick["item"]["decision"]:
                    notes.append(pick["item"]["decision"]["reason"])
            picks.append(dict(sec=sec, levels=" / ".join(x["label"] for x in slots), score=pick["score"], notes=notes,
                              files=[f for f in slots[0]["files"]
                                     if not code or not f["evidence_code"] or f["evidence_code"] == code]))
        plans.append(dict(c=c, crit=crit, fields=fields, gaps=checklist(c, data, fields),
                          stats=[evidence.census_line(r) for r in statistics(c)], picks=picks,
                          rows=[(crit["labels"][i], ", ".join(maps[i]), ev[i]) for i in range(n)
                                if maps[i] and (not code or code in maps[i])],
                          docs=[(unit, FILE_CATEGORIES[cat], [f for f in rows if f["available"]])
                                for (unit, cat), rows in data["by"].items() if rows]))
    from .lessons import report_lessons
    lessons = [x for x in report_lessons(term) if x.outcomes and (not code or code in x.codes)]
    for x in lessons:
        x.shown = [f for f in x.files.all() if f.category]
    return render(request, "studios/visit.html", {
        "lessons": lessons, "plans": plans, "code": code, "code_label": miak.label(code) if code else "", "term": term,
        "terms": sorted({c.term for c in approved} | {x.term for x in report_lessons() if x.outcomes}), "outcomes": [(k, miak.label(k)) for k in miak.OUTCOMES]})
