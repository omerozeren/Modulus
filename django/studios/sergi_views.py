"""Sergi ve bülten (Flask sergi_web.py + showcase.py veritabanı kısmı).

Saf kurallar Flask `showcase` modülündedir (künye, uyarılar, katalog PDF'i, bülten ZIP içeriği); burada yalnızca
kayıtlar o biçime çevrilir. Yetki:
  seçim            yönetici, genel koordinatör, stüdyo koordinatörü, yürütücü (kendi grubu)
  yayımlama        yönetici, genel koordinatör, sergi yetkilisi (hocaların gönderdiği projeler üzerinde)
  bülten, katalog  yönetici, genel koordinatör, sergi yetkilisi, stüdyo koordinatörü
  /sergi           giriş gerektirmez; yalnızca yayımlanmış dönemin görselleri ve künyeleri
"""
import hashlib
import io
import json
import os
import secrets
import tempfile
from urllib.parse import quote, urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Max, Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_POST

from modulus import db as dbm
from modulus import miak, pdfdoc, xlsx
from modulus import showcase as sc
from modulus import storage as stg
from .jury import criteria
from .miak_views import is_general
from .models import (Course, Delivery, Enrollment, Exhibition, ExhibitionItem, Preview, PreviewState, Showcase, log)


# ------------------------------------------------------------------ yetki
def can_publish(user):
    """Sergiyi yayımlayan ve bülteni hazırlayanlar. Sergi yetkisi not ekranlarını açmaz."""
    return user.is_active and (is_general(user) or user.has_perm("studios.manage_showcase"))


def submitted(user, eid):
    """Sergi yetkilisi yalnızca gönderilmiş projeleri ve kendi çıkardıklarını (geri alabilsin diye) açabilir."""
    return Showcase.objects.filter(Q(exhibit=True) | Q(bulletin=True) | Q(exhibit_by=user) | Q(bulletin_by=user),
                                   entry_id=eid).exists()


def manage_courses(user):
    """Yönetim ekranında görülen stüdyo-dönemler."""
    return list(Course.objects.all() if can_publish(user) else Course.objects.filter(coordinator=user))


def can_select(user, e):
    if not e:
        return False
    if is_general(user) or e.course.coordinator_id == user.pk or e.group.teachers.filter(pk=user.pk).exists():
        return True
    return can_publish(user) and submitted(user, e.pk)


def entry_of(eid):
    return Enrollment.objects.select_related("course", "group", "student").filter(pk=eid, group__isnull=False).first()


def selectable(user, eid):
    e = entry_of(eid)
    if not can_select(user, e):
        raise PermissionDenied
    return e


def manager(user):
    # Yönetici ve genel koordinatör stüdyo yokken de ekranı açar (Flask); koordinatör kendi stüdyosu varsa.
    if not can_publish(user) and not manage_courses(user):
        raise PermissionDenied


def back(request, default):
    nxt = request.POST.get("next") or ""
    return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else default)


def wants_json(request):
    return request.headers.get("X-Requested-With") == "fetch"


# ------------------------------------------------------------------ kayıtlar
def final_of(eid):
    return Delivery.objects.filter(entry_id=eid, kind="final").exclude(pdf="").first()


def sha_of(delivery):
    """Teslimin özeti; eski kayıtta dosyadan bir kez hesaplanıp saklanır."""
    if delivery and not delivery.sha256:
        h = hashlib.sha256()
        try:
            with delivery.pdf.open("rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(chunk)
        except (OSError, ValueError):
            return ""
        delivery.sha256 = h.hexdigest()
        Delivery.objects.filter(pk=delivery.pk).update(sha256=delivery.sha256)
    return delivery.sha256 if delivery else ""


def ensure(eid):
    return Showcase.objects.get_or_create(entry_id=eid, defaults={"token": secrets.token_urlsafe(12)})[0]


def preview_info(eid):
    """Önizleme durumu: 'yok' (final PDF yok), 'gerekli', 'hazir', 'hata' (Flask showcase.preview_info)."""
    sha = sha_of(final_of(eid))
    if not sha:
        return {"state": "yok", "pages": 0, "sha": "", "error": "", "warning": ""}
    st = PreviewState.objects.filter(entry_id=eid).first()
    if st and st.sha256 == sha:
        return {"state": st.status, "pages": st.pages, "sha": sha, "error": st.error, "warning": st.warning}
    return {"state": "gerekli", "pages": 0, "sha": sha, "error": "", "warning": ""}


# Seçilmemiş proje için şablonun okuduğu boş durum.
EMPTY = {"exhibit": False, "bulletin": False, "cover": 1, "pages": 0, "pstate": "yok", "pages_list": range(0),
         "p_warning": "", "p_error": ""}


def states(eids):
    """Flask showcase.states: seçim, önizleme ve final özeti; şablon için hazır `pstate`."""
    eids = list(eids)
    rows = {s.entry_id: s for s in Showcase.objects.filter(entry_id__in=eids)}
    prev = {p.entry_id: p for p in PreviewState.objects.filter(entry_id__in=eids)}
    finals = {d.entry_id: d for d in Delivery.objects.filter(entry_id__in=rows, kind="final").exclude(pdf="")}
    out = {}
    for eid, s in rows.items():
        p, f_sha = prev.get(eid), sha_of(finals.get(eid))
        p_sha = p.sha256 if p else None
        pstate = "yok" if not f_sha else (p.status if p_sha == f_sha else "gerekli")
        out[eid] = {"exhibit": s.exhibit, "bulletin": s.bulletin, "cover": s.cover, "f_sha": f_sha, "p_sha": p_sha,
                    "pages": p.pages if p else 0, "p_status": p.status if p else None, "p_error": p.error if p else "",
                    "p_warning": p.warning if p else "", "pstate": pstate, "pages_list": range(1, (p.pages if p else 0) + 1)}
    return out


def teacher_names(group):
    return sorted(u.get_full_name() or u.username for u in group.teachers.all())


def selected(course_ids, kind=None):
    """Flask showcase.selected: seçilmiş projeler (künye + durum). kind: 'sergi', 'bulten' ya da None."""
    cond = {"sergi": Q(exhibit=True), "bulten": Q(bulletin=True), None: Q(exhibit=True) | Q(bulletin=True)}[kind]
    rows = list(Showcase.objects.filter(cond, entry__course_id__in=list(course_ids), entry__inactive=False,
                                        entry__group__isnull=False)
                .select_related("entry__student", "entry__course", "entry__group")
                .prefetch_related("entry__group__teachers"))
    st = states(r.entry_id for r in rows)
    out = []
    for r in rows:
        e, c = r.entry, r.entry.course
        parts = dbm.term_parts(c.term)
        s = st.get(r.entry_id, {})
        fresh = bool(s.get("f_sha")) and s.get("p_sha") == s.get("f_sha")
        out.append({"eid": r.entry_id, "token": r.token, "name": e.student.name or e.student.number,
                    "number": e.student.number, "term": c.term, "term_key": parts["key"], "year": parts["year"],
                    "season": parts["season"], "sort": parts["sort"], "studio": c.studio,
                    "studio_name": sc.studio_name(c.studio), "group": e.group.code, "group_id": e.group_id,
                    "course_id": c.pk, "topic": criteria(c).get("topic", ""), "teachers": teacher_names(e.group),
                    "exhibit": r.exhibit, "bulletin": r.bulletin, "cover": r.cover, "order": r.bulletin_order,
                    "has_final": bool(s.get("f_sha")), "final_sha": s.get("f_sha") or "",
                    "preview": ("yok" if not s.get("f_sha") else s.get("p_status") if fresh else "gerekli"),
                    "pages": (s.get("pages") or 0) if fresh else 0, "warning": (s.get("p_warning") or "") if fresh else "",
                    "error": (s.get("p_error") or "") if fresh else "", "sc": s})
    out.sort(key=lambda x: (x["sort"], miak._roman(x["studio"]), x["order"] if kind == "bulten" else 0,
                            x["group"], x["name"]))
    return out


def toggle(e, kind, user, on=None):
    """Seçimi açar/kapatır (on=None: tersine çevir). Dönüş: yeni durum."""
    col = sc.KINDS[kind][0]
    r = ensure(e.pk)
    new = (not getattr(r, col)) if on is None else bool(on)
    if new == getattr(r, col):
        return new
    setattr(r, col, new)
    setattr(r, f"{col}_by", user)
    setattr(r, f"{col}_at", timezone.now())
    if col == "bulletin" and new:
        r.bulletin_order = (Showcase.objects.aggregate(m=Max("bulletin_order"))["m"] or 0) + 1
    r.save()
    if col == "exhibit" and not new:
        # Yayımlanmış sergiden de hemen çıkar: seçimden çıkarılan proje yayında kalmaz.
        ExhibitionItem.objects.filter(entry_id=e.pk).delete()
    log(user, f"{'sergi' if col == 'exhibit' else 'bülten'} seçimi",
        f"{e.course.term} · Stüdyo {e.course.studio} · {e.student.number}: {'eklendi' if new else 'çıkarıldı'}")
    return new


def preview_path(eid, sha, page, size):
    p = Preview.objects.filter(entry_id=eid, sha256=sha, page=page, size=size).first()
    if not p or not default_storage.exists(p.stored):
        return None
    return default_storage.path(p.stored)


def courses_of_term(term_key):
    return [c.pk for c in Course.objects.only("pk", "term") if dbm.term_key(c.term) == term_key]


def terms():
    """Bütün dönemler (yeniden eskiye) ve sergi durumları."""
    seen = {}
    for term in Course.objects.values_list("term", flat=True):
        p = dbm.term_parts(term)
        seen.setdefault(p["key"], {"key": p["key"], "term": term, "sort": p["sort"], "year": p["year"],
                                   "season": p["season"]})
    ex = {r.term_key: r for r in Exhibition.objects.all()}
    for k, t in seen.items():
        r = ex.get(k)
        t["status"] = r.status if r else "taslak"
        t["published_at"] = r.published_at if r else None
        t["items"] = ExhibitionItem.objects.filter(term_key=k).count()
    return sorted(seen.values(), key=lambda t: t["sort"], reverse=True)


def published_terms():
    out = [{"key": r.term_key, "term": r.term, "sort": dbm.term_parts(r.term)["sort"], "published_at": r.published_at}
           for r in Exhibition.objects.filter(status="yayinda")]
    return sorted(out, key=lambda t: t["sort"], reverse=True)


def publish(term_key, user, confirmation):
    if not confirmation.strip():
        raise ValueError("Yayımlamadan önce izin ve kişisel bilgi kontrolünü onaylayın.")
    cids = courses_of_term(term_key)
    if not cids:
        raise ValueError("Bu dönem bulunamadı.")
    items = selected(cids, "sergi")
    ready = [x for x in items if x["preview"] == "hazir" and x["pages"]]
    skipped = [x for x in items if x not in ready]
    if not ready:
        raise ValueError("Yayımlanabilecek proje yok: seçili projelerin önizlemeleri hazır değil.")
    term = Course.objects.get(pk=cids[0]).term
    now = timezone.now()
    ExhibitionItem.objects.filter(term_key=term_key).delete()
    ExhibitionItem.objects.bulk_create(ExhibitionItem(term_key=term_key, entry_id=x["eid"], position=pos,
                                                      cover=min(x["cover"], x["pages"]), sha256=x["final_sha"],
                                                      pages=x["pages"]) for pos, x in enumerate(ready, 1))
    old = Exhibition.objects.filter(term_key=term_key).first()
    Exhibition.objects.update_or_create(term_key=term_key, defaults=dict(
        term=term, status="yayinda", published_at=now, published_by=user, updated_at=now,
        confirmation=confirmation.strip()[:300]))
    log(user, "sergi güncellendi" if old and old.status == "yayinda" else "sergi yayımlandı",
        f"{term}: {len(ready)} proje; yayına girmeyen {len(skipped)}")
    return {"published": len(ready), "skipped": [f"{x['name']} (Stüdyo {x['studio']})" for x in skipped]}


def unpublish(term_key, user):
    r = Exhibition.objects.filter(term_key=term_key).first()
    if not r or r.status != "yayinda":
        raise ValueError("Bu dönemin sergisi yayında değil.")
    r.status, r.updated_at = "kaldirildi", timezone.now()
    r.save()
    log(user, "sergi yayından kaldırıldı", r.term)


def move(eid, delta, course_ids):
    """Bülten sırası: aynı dönem ve stüdyodaki komşusuyla yer değiştirir."""
    items = selected(course_ids, "bulten")
    me = next((x for x in items if x["eid"] == eid), None)
    if not me:
        return
    peers = [x for x in items if x["term_key"] == me["term_key"] and x["studio"] == me["studio"]]
    for i, x in enumerate(peers, 1):
        x["order"] = i
    j = peers.index(me) + delta
    if 0 <= j < len(peers):
        peers[j]["order"], me["order"] = me["order"], peers[j]["order"]
    for x in peers:
        Showcase.objects.filter(entry_id=x["eid"]).update(bulletin_order=x["order"])


def public_items(term_key, include_draft=False):
    """Kamuya açık künyeler (öğrenci numarası, not ve jüri bilgisi yok). include_draft: yönetim önizlemesi."""
    if include_draft:
        items = [x for x in selected(courses_of_term(term_key), "sergi") if x["preview"] == "hazir"]
        snap = {x["eid"]: {"cover": min(x["cover"], x["pages"]), "sha": x["final_sha"], "pages": x["pages"]}
                for x in items}
    else:
        snap = {r.entry_id: {"cover": r.cover, "sha": r.sha256, "pages": r.pages, "pos": r.position}
                for r in ExhibitionItem.objects.filter(term_key=term_key)}
        items = [x for x in selected(courses_of_term(term_key), "sergi") if x["eid"] in snap]
    out = []
    for x in items:
        s = snap[x["eid"]]
        out.append({"token": x["token"], "name": x["name"], "studio": x["studio"], "studio_name": x["studio_name"],
                    "group": x["group"], "topic": x["topic"], "teachers": x["teachers"], "year": x["year"],
                    "season": x["season"], "term": x["term"], "pages": s["pages"], "cover": s["cover"],
                    "sha": s["sha"], "eid": x["eid"], "pos": s.get("pos", 0)})
    out.sort(key=lambda x: (miak._roman(x["studio"]), x["pos"], x["group"], x["name"]))
    return out


# ------------------------------------------------------------------ seçim (tek tık)
@login_required
@require_POST
@transaction.atomic
def toggle_view(request, eid, kind):
    if kind not in sc.KINDS:
        raise Http404
    e = selectable(request.user, eid)
    if e.absent:
        return HttpResponse(status=409)
    on = toggle(e, kind, request.user)
    info = preview_info(eid)
    label = sc.KINDS[kind][2] if on else sc.KINDS[kind][1]
    if wants_json(request):
        return JsonResponse({"ok": True, "on": on, "label": label, "preview": info["state"], "eid": eid})
    messages.success(request, f"{e.student.number}: {label}")
    return back(request, reverse("results", args=[e.course_id]))


@login_required
@require_POST
@transaction.atomic
def cover_view(request, eid):
    e = selectable(request.user, eid)
    try:
        raw = request.POST.get("page") or ""
        page = int(raw) if raw.isdecimal() else 1
        st = PreviewState.objects.filter(entry_id=eid).first()
        pages = st.pages if st and st.status == "hazir" else 1
        if not 1 <= page <= max(1, pages):
            raise ValueError("Bu sayfa PDF'te yok.")
        ensure(eid)
        Showcase.objects.filter(entry_id=eid).update(cover=page)
        ExhibitionItem.objects.filter(entry_id=eid).update(cover=page)
        log(request.user, "kapak sayfası", f"kayıt {eid}: sayfa {page}")
        msg, ok = "Kapak sayfası kaydedildi.", True
    except ValueError as ex:
        msg, ok = str(ex), False
    if wants_json(request):
        return JsonResponse({"ok": ok, "msg": msg}, status=200 if ok else 422)
    (messages.success if ok else messages.error)(request, msg)
    return back(request, reverse("results", args=[e.course_id]))


# ------------------------------------------------------------------ önizleme üretimi (tarayıcıda, pdf.js)
@login_required
def preview_status(request, eid):
    e = selectable(request.user, eid)
    info = preview_info(eid)
    r = Showcase.objects.filter(entry_id=eid).first()
    return JsonResponse({"state": info["state"], "sha": info["sha"], "pages": info["pages"], "error": info["error"],
                         "warning": info["warning"], "cover": r.cover if r else 1, "max_pages": sc.MAX_PAGES,
                         "pdf": reverse("download", args=[eid, "final"]) if info["sha"] else "",
                         "number": e.student.number, "name": e.student.name or ""})


@login_required
@require_POST
def preview_upload(request, eid):
    e = selectable(request.user, eid)
    f = request.FILES.get("file")
    try:
        if not f:
            raise ValueError("Görsel gelmedi.")
        data = f.read(sc.MAX_IMAGE + 1)
        sha, size = request.POST.get("sha", ""), request.POST.get("size", "")
        page = int(request.POST.get("page") or 0) if (request.POST.get("page") or "0").isdecimal() else 0
        if sha_of(final_of(eid)) != sha or not sha:
            raise ValueError("Final PDF değişmiş; önizleme yeniden başlatılmalı.")
        if size not in ("k", "b") or not 1 <= page <= sc.MAX_PAGES:
            raise ValueError("Geçersiz sayfa.")
        if len(data) > sc.MAX_IMAGE:
            raise ValueError("Görsel çok büyük.")
        w, h, _ = pdfdoc.jpeg_info(data[:262144])
        if max(w, h) > (1000 if size == "k" else 4200):
            raise ValueError("Görsel çözünürlüğü sınırı aşıyor.")
    except ValueError as ex:
        return JsonResponse({"ok": False, "msg": str(ex)}, status=422)
    key = sc.preview_key(e.course_id, eid, sha, page, size)
    if default_storage.exists(key):
        default_storage.delete(key)
    stored = default_storage.save(key, ContentFile(data))
    Preview.objects.update_or_create(entry_id=eid, sha256=sha, page=page, size=size, defaults=dict(
        stored=stored, width=w, height=h, bytes=len(data)))
    return JsonResponse({"ok": True, "width": w, "height": h})


@login_required
@require_POST
@transaction.atomic
def preview_done(request, eid):
    selectable(request.user, eid)
    fm = request.POST
    sha, error = fm.get("sha", ""), fm.get("error", "")
    pages = int(fm.get("pages") or 0) if (fm.get("pages") or "0").isdecimal() else 0
    if not sha or sha_of(final_of(eid)) != sha:
        return JsonResponse({"ok": False, "msg": "Final PDF değişmiş; önizleme yeniden başlatılmalı."}, status=422)
    if not error:
        have = set(Preview.objects.filter(entry_id=eid, sha256=sha).values_list("page", "size"))
        need = {(p, s) for p in range(1, pages + 1) for s in ("k", "b")}
        if not pages or not need <= have:
            return JsonResponse({"ok": False, "msg": "Önizleme görselleri eksik."}, status=422)
    PreviewState.objects.update_or_create(entry_id=eid, defaults=dict(
        sha256=sha, pages=pages if not error else 0, status="hata" if error else "hazir", error=error[:300],
        warning=fm.get("warning", "")[:500], by=request.user))
    Showcase.objects.filter(entry_id=eid, cover__gt=max(1, pages)).update(cover=1)
    return JsonResponse({"ok": True, **preview_info(eid)})


def image_response(path, public):
    if not path:
        raise Http404
    response = FileResponse(open(path, "rb"), content_type="image/jpeg")
    # Personel görselleri tarayıcıda saklanmasın; kamuya açık sergi görselleri bir gün önbellekte kalabilir.
    response["Cache-Control"] = "public, max-age=86400" if public else "private, no-store"
    return response


@login_required
def preview_image(request, eid, page, size):
    selectable(request.user, eid)
    info = preview_info(eid)
    if info["state"] != "hazir" or size not in ("k", "b"):
        raise Http404
    return image_response(preview_path(eid, info["sha"], page, size), public=False)


# ------------------------------------------------------------------ yönetim ekranı
def filtered(user, args, kind=None):
    courses = manage_courses(user)
    parts = {c.pk: dbm.term_parts(c.term) for c in courses}
    f = {k: args.get(k, "") for k in ("yil", "donem", "studyo", "hoca", "secim")}
    if not (f["yil"] or f["donem"]) and courses and "tum" not in args:
        open_ = [c for c in courses if not c.closed] or courses
        latest = max(open_, key=lambda c: parts[c.pk]["sort"])
        f["yil"], f["donem"] = parts[latest.pk]["year"], parts[latest.pk]["season"]
    sel = [c for c in courses if (not f["yil"] or parts[c.pk]["year"] == f["yil"])
           and (not f["donem"] or parts[c.pk]["season"] == f["donem"])
           and (not f["studyo"] or c.studio == f["studyo"])]
    k = kind or {"sergi": "sergi", "bulten": "bulten"}.get(f["secim"])
    every = selected([c.pk for c in sel])
    items = [x for x in every if k is None or x[sc.KINDS[k][0]]]
    teachers = sorted({t for x in every for t in x["teachers"]})
    if f["hoca"]:
        items = [x for x in items if f["hoca"] in x["teachers"]]
    opts = {"years": sorted({p["year"] for p in parts.values() if p["year"]}, reverse=True),
            "seasons": [s for s in ("Güz", "Bahar", "Yaz") if any(p["season"] == s for p in parts.values())],
            "studios": sorted({c.studio for c in courses}, key=miak._roman), "teachers": teachers}
    term_keys = sorted({parts[c.pk]["key"] for c in sel})
    return f, items, opts, term_keys, sel


@login_required
def admin(request):
    manager(request.user)
    if request.method == "POST":
        fm, act = request.POST, request.POST.get("act")
        try:
            with transaction.atomic():
                if act in ("publish", "unpublish"):
                    if not can_publish(request.user):
                        raise PermissionDenied
                    key = fm.get("term", "")
                    if act == "publish":
                        res = publish(key, request.user,
                                      "İzinler ve kişisel bilgiler kontrol edildi" if fm.get("checked") else "")
                        msg = f"Sergi yayında: {res['published']} proje."
                        if res["skipped"]:
                            msg += (f" Önizlemesi hazır olmadığı için yayına girmeyen: {', '.join(res['skipped'][:6])}"
                                    + (" …" if len(res["skipped"]) > 6 else ""))
                        messages.success(request, msg)
                    else:
                        unpublish(key, request.user)
                        messages.success(request, "Sergi yayından kaldırıldı; seçki ve görseller korunuyor.")
                elif act in ("remove", "move"):
                    eid = int(fm.get("eid") or 0) if (fm.get("eid") or "0").isdecimal() else 0
                    e = entry_of(eid)
                    cids = [c.pk for c in manage_courses(request.user)]
                    if not e or e.course_id not in cids:
                        raise PermissionDenied
                    if act == "remove":
                        kind = fm.get("kind")
                        if kind not in sc.KINDS:
                            raise Http404
                        toggle(e, kind, request.user, on=False)
                        messages.success(request, f"{e.student.name or e.student.number} "
                                                  f"{'sergiden' if kind == 'sergi' else 'bültenden'} çıkarıldı.")
                    else:
                        move(eid, -1 if fm.get("dir") == "up" else 1, cids)
                else:
                    raise Http404
        except ValueError as ex:
            messages.error(request, str(ex))
        return back(request, reverse("showcase_admin"))
    tab = request.GET.get("tab", "sergi")
    f, items, opts, term_keys, sel = filtered(request.user, request.GET)
    all_terms = {t["key"]: t for t in terms()}
    args = {k: v for k, v in f.items() if v}
    elsewhere = 0
    if not items and "tum" not in request.GET:
        elsewhere = len(selected([c.pk for c in manage_courses(request.user)]))
    term_rows = [all_terms[k] for k in term_keys if k in all_terms]
    for t in term_rows:
        t["link"] = request.build_absolute_uri(reverse("exhibition") + "?" + urlencode({"donem": t["key"]}))
        t["q"] = urlencode({"donem": t["key"]})
    return render(request, "studios/sergi_admin.html", {
        "tab": tab, "f": f, "opts": opts, "q": urlencode(args), "elsewhere": elsewhere, "terms": term_rows,
        "exhibit": [x for x in items if x["exhibit"]], "bulletin": [x for x in items if x["bulletin"]],
        "archive": published_terms(), "status_names": sc.STATUS, "problems": sc.issues(items),
        "can_publish": can_publish(request.user), "next": request.get_full_path()})


@login_required
def qr(request, fmt):
    manager(request.user)
    if fmt not in ("png", "svg"):
        raise Http404
    if not can_publish(request.user):
        raise PermissionDenied
    import segno
    key = request.GET.get("donem", "")
    url = request.build_absolute_uri(reverse("exhibition") + (f"?{urlencode({'donem': key})}" if key else ""))
    buf = io.BytesIO()
    code = segno.make(url, error="m")
    if fmt == "png":
        code.save(buf, kind="png", scale=12, border=4)
    else:
        code.save(buf, kind="svg", scale=10, border=4, xmldecl=True)
    return attachment(HttpResponse(buf.getvalue(), content_type="image/png" if fmt == "png" else "image/svg+xml"),
                      f"MODULUS_sergi_QR.{fmt}")


def attachment(response, name):
    response["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(name)}"
    return response


# ------------------------------------------------------------------ bülten dışa aktarma
def bulletin_items(request):
    manager(request.user)
    f, items, _, _, _ = filtered(request.user, request.GET, "bulten")
    if not items:
        return f, None, ""
    term = items[0]["term"] if len({x["term_key"] for x in items}) == 1 else f"{f['yil']} {f['donem']}".strip()
    return f, items, term or "Tüm dönemler"


def empty_bulletin(request, f):
    messages.error(request, "Bu filtrede bültene gönderilmiş proje yok.")
    return redirect(reverse("showcase_admin") + "?" + urlencode({"tab": "bulten", **{k: v for k, v in f.items() if v}}))


def big_image(x, page):
    return preview_path(x["eid"], x["final_sha"], page, "b")


def final_path(x):
    d = final_of(x["eid"])
    return d.pdf.path if d else None


@login_required
def bulletin_xlsx(request):
    f, items, term = bulletin_items(request)
    if not items:
        return empty_bulletin(request, f)
    return attachment(HttpResponse(xlsx.make_book([("Künyeler", sc.kunye_rows(items))]),
                                   content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                      f"Proje_kunyeleri_{sc.safe_name(term)}.xlsx")


@login_required
def bulletin_catalog(request):
    f, items, term = bulletin_items(request)
    if not items:
        return empty_bulletin(request, f)
    tmp = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
    warnings = sc.catalog(None, None, items, tmp, term, image=big_image)
    tmp.seek(0)
    log(request.user, "katalog oluşturuldu", f"{term}: {len(items)} proje, {len(warnings)} uyarı")
    response = FileResponse(tmp, content_type="application/pdf", as_attachment=True,
                            filename=f"Donem_katalogu_{sc.safe_name(term)}.pdf")
    response["X-Modulus-Uyari"] = str(len(warnings))
    return response


@login_required
def bulletin_zip(request, what):
    if what not in ("gorseller", "pdfler", "bulten"):
        raise Http404
    f, items, term = bulletin_items(request)
    if not items:
        return empty_bulletin(request, f)
    files, texts = sc.bulletin_zip_items(None, None, items, final_path=final_path, image=big_image)
    warn = sc.issues(items)
    if what == "gorseller":
        files = [(n.replace("/Pafta görselleri/", "/"), p) for n, p in files if "/Pafta görselleri/" in n]
        texts = []
    elif what == "pdfler":
        files = [(n.replace("/PDF dosyaları/", "/"), p) for n, p in files if "/PDF dosyaları/" in n]
        texts = []
    extra = []
    if what == "bulten":
        # Katalog geçici dosyaya üretilir, ZIP'e akıtılır; diskte kalıcı kopya bırakılmaz.
        cat = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
        with cat:
            sc.catalog(None, None, items, cat, term, image=big_image)
        extra.append(("Dönem kataloğu.pdf", cat.name))
        texts.insert(0, ("Tüm proje künyeleri.xlsx", xlsx.make_book([("Künyeler", sc.kunye_rows(items))])))
        for s in sorted({x["studio"] for x in items}, key=miak._roman):
            texts.append((f"Stüdyo {s}/Proje künyeleri/Stüdyo {s} künyeleri.xlsx",
                          xlsx.make_book([("Künyeler", sc.kunye_rows([x for x in items if x["studio"] == s]))])))
    if warn:
        texts.append(("UYARILAR.txt", "Eksik ya da hatalı dosyalar:\n" + "\n".join(warn) + "\n"))
    log(request.user, "bülten dışa aktarıldı", f"{what}: {term}, {len(items)} proje")

    def gen():
        try:
            yield from stg.stream_zip(files + extra, texts)
        finally:
            for _, p in extra:
                try:
                    os.unlink(p)
                except OSError:
                    pass
    name = {"gorseller": "Pafta_gorselleri", "pdfler": "PDF_dosyalari", "bulten": "Bulten"}[what]
    return attachment(StreamingHttpResponse(gen(), content_type="application/zip"), f"{name}_{sc.safe_name(term)}.zip")


# ------------------------------------------------------------------ kamuya açık sergi
def exhibition(request):
    preview_key = request.GET.get("onizleme", "")
    draft = bool(preview_key) and request.user.is_authenticated and can_publish(request.user)
    if preview_key and not draft:
        raise Http404
    published = published_terms()
    key = preview_key if draft else request.GET.get("donem") or (published[0]["key"] if published else "")
    if not draft and key not in {t["key"] for t in published}:
        key = ""
    items = public_items(key, include_draft=draft) if key else []
    term = next((t for t in terms() if t["key"] == key), None)
    projects = []
    for x in items:
        if draft:
            img = lambda p, s, x=x: reverse("preview_image", args=[x["eid"], p, s])
        else:
            img = lambda p, s, x=x: reverse("exhibition_image", args=[x["token"], p, s])
        projects.append({"name": x["name"], "studio": x["studio"], "studio_name": x["studio_name"],
                         "group": x["group"], "topic": x["topic"], "teachers": x["teachers"],
                         "term": f"{x['year']} {x['season']}".strip() or x["term"],
                         "cover": x["cover"], "pages": x["pages"], "thumb": img(x["cover"], "k"),
                         "large": [img(p, "b") for p in range(1, x["pages"] + 1)],
                         "small": [img(p, "k") for p in range(1, x["pages"] + 1)]})
    for p in projects:
        p["cover_large"] = p["large"][p["cover"] - 1] if p["large"] else p["thumb"]
    studios = sorted({p["studio"] for p in projects}, key=miak._roman)
    response = render(request, "studios/sergi.html", {
        "projects": projects, "studios": studios, "term": term, "draft": draft, "published": published, "key": key,
        "data": mark_safe(json.dumps(projects, ensure_ascii=False).replace("</", "<\\/"))})
    response["Content-Security-Policy"] = ("default-src 'self'; img-src 'self'; style-src 'self'; script-src 'self'; "
                                           "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
                                           "form-action 'self'")
    return response


def exhibition_image(request, token, page, size):
    """Kamuya açık görsel: yalnızca yayındaki bir sergide yer alan proje."""
    s = Showcase.objects.filter(token=token).first()
    item = s and ExhibitionItem.objects.filter(
        entry_id=s.entry_id, term_key__in=Exhibition.objects.filter(status="yayinda").values("term_key")).first()
    if not item or size not in ("k", "b") or not 1 <= page <= item.pages:
        raise Http404
    return image_response(preview_path(item.entry_id, item.sha256, page, size), public=True)

