"""v0.8 web ekranları: öğrenci teslimleri, dosya erişimi, yürütücü/koordinatör teslim takibi, öğrenci hesapları ve
depolama yönetimi.

Yetki her istekte sunucuda denetlenir (adres değiştirerek başka öğrencinin dosyasına ulaşılamaz):
  Öğrenci                  kendi kayıtlarının dosyaları (geçmiş dönemler dahil)
  Yürütücü                 kendi grubunun bütün teslimleri
  Bağımsız değerlendirici  kendisine atanmış projenin final ve süreç dosyası (kör: kimliksiz dosya adı)
  Hakem                    kendisine atanmış projenin final ve süreç dosyası (kör)
  Stüdyo koordinatörü      kendi stüdyosundaki bütün teslimler
  Genel koordinatör        bütün stüdyolar (görüntüleme)
  Yönetici                 bütün sistem ve depolama yönetimi
"""
from __future__ import annotations

import csv
import io
import threading
import time
from pathlib import Path

from flask import Response, abort, flash, g, jsonify, redirect, render_template, request, send_file, url_for

from . import db as dbm
from . import service, jury
from . import storage as stg
from . import submissions as subm

MB = 1024 * 1024


def register(app, h, demo: bool) -> None:
    """h: web.create_app içindeki yetki yardımcıları (is_sys, is_genel, my_studios, can_manage, course_or_404,
    login_required, attachment)."""
    store: stg.LocalStorage = app.config["STORAGE"]
    backup_state = {"running": False, "last": ""}

    def staff():
        if not g.user:
            abort(redirect(url_for("student_home") if g.get("student") else url_for("login", next=request.path)))

    # ------------------------------------------------------------------ yetki
    def access(e, kind: str) -> str | None:
        """'full', 'blind' ya da None. e: subm.enrollment_info satırı."""
        if g.get("student") and not g.user:
            return "full" if e["student_id"] == g.student["id"] else None
        if not g.user:
            return None
        if h.is_sys() or h.is_genel() or e["studio"] in h.my_studios():
            return "full"
        uid = g.user["id"]
        if g.task_key.startswith(("ext:", "grup:", "hakem:")) and g.task_key.split(":")[1] != str(e["course_id"]):
            return None
        if g.mode == "yurutucu":
            if not g.independent and g.d.execute("select 1 from group_teachers where group_id=? and user_id=?",
                           (e["group_id"], uid)).fetchone():
                return "full"
            if not g.task_key.startswith("grup:") and kind in subm.BLIND_KINDS and g.d.execute(
                    "select 1 from reviews where enrollment_id=? and user_id=? and role in ('Dış 1','Dış 2')",
                    (e["id"], uid)).fetchone():
                return "blind"
        if g.mode == "hakem" and kind in subm.BLIND_KINDS and g.d.execute(
                "select 1 from reviews r join moderators m on m.user_id=r.user_id where r.enrollment_id=? "
                "and r.user_id=? and r.role='Moderatör' and m.course_id=?", (e["id"], uid, e["course_id"])).fetchone():
            return "blind"
        return None

    @app.template_global()
    def teslim_url(eid, kind, indir=False):
        return url_for("submission_file", eid=eid, kind=kind, **({"indir": 1} if indir else {}))

    @app.template_global()
    def can_open_teslim(eid, kind) -> bool:
        """v0.9 gelişim haritası: dosya bağlantısı yalnızca kullanıcının tam erişimi olan teslimlerde gösterilir."""
        e = subm.enrollment_info(g.d, eid)
        return bool(e) and access(e, kind) == "full"

    app.config["TESLIM_ACCESS"] = access

    @app.template_global()
    def file_buttons(eid, blind=False):
        """Puanlama ekranları için: [(tür, etiket, satır ya da None)] — kör görevde yalnızca final ve süreç."""
        subs = subm.for_enrollments(g.d, [eid]).get(eid, {})
        kinds = subm.BLIND_KINDS if blind else tuple(subm.KINDS)
        return [(k, subm.KINDS[k], subs.get(k)) for k in kinds]

    app.jinja_env.globals.update(TESLIM_KINDS=subm.KINDS, show_dt=subm.show, hsize=stg.human_size)

    # ------------------------------------------------------------------ dosya
    @app.get("/teslim/<int:eid>/<kind>")
    def submission_file(eid, kind):
        if kind not in subm.KINDS:
            abort(404)
        if not g.user and not g.get("student"):
            return redirect(url_for("login", next=request.path))
        e = subm.enrollment_info(g.d, eid)
        mode = access(e, kind) if e else None
        if not mode:
            abort(404 if g.get("student") else 403)
        sub = g.d.execute("select * from submissions where enrollment_id=? and kind=?", (eid, kind)).fetchone()
        if not sub or not store.exists(sub["stored"]):
            abort(404)
        name = (subm.download_name(e["term"], e["studio"], e["group_code"], e["number"], kind) if mode == "full"
                else subm.blind_name(e["blind_code"] or "Proje", kind))
        resp = send_file(store.open_path(sub["stored"]), mimetype="application/pdf", download_name=name,
                         as_attachment=request.args.get("indir") == "1", conditional=True)
        resp.headers["X-Frame-Options"] = "SAMEORIGIN"
        resp.headers["Content-Security-Policy"] = ("default-src 'none'; frame-ancestors 'self'; "
                                                   "style-src 'unsafe-inline'; img-src 'self' data:")
        return resp

    # ------------------------------------------------------------------ öğrenci
    def student():
        if not g.get("student") or g.user:
            abort(redirect(url_for("login")))
        return g.student

    @app.get("/teslimlerim")
    def student_home():
        st = student()
        items = subm.student_enrollments(g.d, st["id"])
        active = [dict(it, slots=subm.slots(g.d, it)) for it in items if not it["e"]["closed"]]
        return render_template("student_home.html", st=st, active=active,
                               past=sum(1 for it in items if it["e"]["closed"]), max_mb=subm.max_mb(g.d))

    @app.post("/teslimlerim/<int:eid>/<kind>")
    def student_upload(eid, kind):
        st = student()
        ajax = request.headers.get("X-Requested-With") == "fetch"
        ip = request.remote_addr or ""

        def done(msg, ok, status):
            if ajax:
                return jsonify(ok=ok, msg=msg), status
            flash(msg)
            return redirect(url_for("student_home"))

        if kind not in subm.KINDS:
            abort(404)
        e = subm.enrollment_info(g.d, eid)
        if not e or e["student_id"] != st["id"]:
            abort(404)
        dl = subm.deadlines(g.d, e["course_id"]).get(kind)
        ext = subm.extensions(g.d, [eid]).get((eid, kind))
        w = subm.window(e, kind, dl, ext)
        if w["state"] != "acik":
            subm.write_log(g.d, eid=eid, kind=kind, sid=st["id"], action="reddedildi", detail=w["text"], ip=ip)
            g.d.commit()
            return done(f"{subm.KINDS[kind]} için teslim alanı açık değil: {w['text']}.", False, 409)
        limit = subm.max_mb(g.d) * MB
        if request.content_length and request.content_length > limit + MB:
            subm.write_log(g.d, eid=eid, kind=kind, sid=st["id"], action="reddedildi", detail="boyut sınırı",
                           size=request.content_length, ip=ip)
            g.d.commit()
            return done(f"Dosya {subm.max_mb(g.d)} MB sınırını aşıyor. PDF'i küçültüp tekrar deneyin.", False, 413)
        request.max_content_length = limit + MB
        up = request.files.get("file")
        if not up or not up.filename:
            return done("PDF dosyası seçmediniz.", False, 400)
        try:
            saved = store.save_pdf(up.stream, f"{e['course_id']}/{eid}", kind, limit)
        except stg.StorageError as ex:
            subm.write_log(g.d, eid=eid, kind=kind, sid=st["id"], action="reddedildi", detail=str(ex), ip=ip)
            g.d.commit()
            if ex.status == 413:
                return done(f"Dosya {subm.max_mb(g.d)} MB sınırını aşıyor. PDF'i küçültüp tekrar deneyin.", False, 413)
            return done(str(ex), False, ex.status)
        try:
            if g.d.in_transaction:
                g.d.commit()
            g.d.execute("begin immediate")
            fresh = subm.enrollment_info(g.d, eid)
            if not fresh or fresh["closed"]:
                raise stg.StorageError("Dönem kapandı; teslim kaydedilmedi.")
            late = bool(ext and dl and dl["due_at"] and stg.now() > subm.to_dt(dl["due_at"]))
            old = subm.record(g.d, fresh, kind, saved, up.filename, late)
            subm.write_log(g.d, eid=eid, kind=kind, sid=st["id"], action="değiştirildi" if old else "yüklendi",
                           detail=(up.filename or "")[:200] + (" · ek sürede" if late else ""),
                           size=saved["size"], sha=saved["sha256"], ip=ip)
            g.d.commit()
        except Exception as ex:
            g.d.rollback()
            store.delete(saved["key"])
            if isinstance(ex, stg.StorageError):
                return done(str(ex), False, 409)
            raise
        if old and old != saved["key"]:
            store.delete(old)  # eski dosya ancak yenisi kaydedildikten sonra silinir
        row = g.d.execute("select uploaded_at from submissions where enrollment_id=? and kind=?",
                          (eid, kind)).fetchone()
        return done(f"{subm.KINDS[kind]} teslim edildi · {subm.show(row['uploaded_at'])} · "
                    f"{stg.human_size(saved['size'])}", True, 200)

    @app.get("/teslimlerim/gecmis")
    def student_past():
        st = student()
        items = [it for it in subm.student_enrollments(g.d, st["id"]) if it["e"]["closed"]]
        return render_template("student_past.html", st=st, items=items, item=None)

    @app.get("/teslimlerim/gecmis/<int:eid>")
    def student_past_detail(eid):
        st = student()
        it = next((x for x in subm.student_enrollments(g.d, st["id"]) if x["e"]["id"] == eid), None)
        if not it:
            abort(404)
        return render_template("student_past.html", st=st, items=[], item=it)

    # ------------------------------------------------------------------ yürütücü / koordinatör
    def scope(cid):
        """(stüdyo, yönetebilir mi, yalnızca bu grup ya da None). Yürütücü kendi grubuyla sınırlıdır."""
        staff()
        c = h.course_or_404(cid)
        manage = h.can_manage(c)
        if manage or h.is_genel():
            gid = request.values.get("grup", type=int)
            grp = g.d.execute("select * from groups where id=? and course_id=?", (gid, cid)).fetchone() if gid else None
            return c, manage, grp, False
        if g.mode != "yurutucu":
            abort(403)
        grp = dbm.teacher_group(g.d, cid, g.user["id"])
        if not grp:
            abort(403)
        return c, False, grp, True

    def in_scope(c, grp, eid):
        e = subm.enrollment_info(g.d, eid)
        if not e or e["course_id"] != c["id"] or (grp is not None and e["group_id"] != grp["id"]):
            abort(404)
        return e

    @app.route("/studyo/<int:cid>/grubum", methods=["GET"])
    def group_page(cid):
        staff()
        if g.mode != "yurutucu" or not dbm.teacher_group(g.d, cid, g.user["id"]):
            abort(403)
        return submissions_page(cid)

    @app.route("/studyo/<int:cid>/teslimler", methods=["GET", "POST"])
    def submissions_page(cid):
        c, manage, grp, own = scope(cid)
        if request.method == "POST":
            kind = request.args.get("tur")
            here = url_for("group_page" if own else "submissions_page", cid=cid,
                           tur=kind if kind in subm.KINDS else None,
                           eksik=1 if request.args.get("eksik") == "1" else None,
                           grup=grp["id"] if grp and not own else None)
            f, act = request.form, request.form.get("act")
            try:
                if act == "deadlines":
                    if not manage:
                        abort(403)
                    n = subm.save_deadlines(g.d, c, {k: (f.get(f"open_{k}", ""), f.get(f"due_{k}", ""))
                                                     for k in subm.KINDS}, g.user["id"])
                    flash(f"Teslim tarihleri kaydedildi ({n} değişiklik). Bütün gruplar için geçerlidir." if n
                          else "Değişiklik yok.")
                elif act == "extension":
                    if not (own or manage):
                        abort(403)
                    e = in_scope(c, grp, f.get("eid", type=int))
                    subm.grant_extension(g.d, c, e["id"], f.get("kind", ""), f.get("due", ""), f.get("reason", ""),
                                         g.user["id"])
                    flash(f"{e['number']} için {subm.KINDS.get(f.get('kind', ''), '')} ek süresi kaydedildi."
                          if f.get("due") else "Ek süre kaldırıldı.")
                elif act in ("temp_one", "temp_list"):
                    if not (own or manage):
                        abort(403)
                    if act == "temp_one":
                        e = in_scope(c, grp, f.get("eid", type=int))
                        creds = [(e["student_name"] or "–", e["number"], subm.issue_temp(g.d, e["student_id"],
                                                                                         g.user["id"]))]
                    else:
                        creds = subm.issue_missing(g.d, cid, grp["id"] if grp else None, g.user["id"], only_new=False)
                    if not creds:
                        flash("İlk girişini bekleyen öğrenci yok: herkes kendi şifresini belirlemiş.")
                        return redirect(here)
                    g.d.commit()
                    return render_template("credentials.html", creds=[], student_creds=creds, back=here,
                                           title="Öğrenci geçici şifreleri")
                elif act == "absent":
                    # Dönem devamsızı: mevcut devamsızlık alanı; girilmiş notlar silinmez, geri alınabilir.
                    if not (own or manage) or c["closed"]:
                        abort(403)
                    e = in_scope(c, grp, f.get("eid", type=int))
                    val = f.get("val") == "1"
                    if service.set_absent(g.d, c, e["id"], val, g.user["id"], grp["id"] if grp else None):
                        who = f"{e['student_name'] or e['label']} ({e['number']})"
                        flash(f"{who} dönem devamsızı işaretlendi: puanlama, bekleyen görevler ve başarı hesapları "
                              "dışında. Girilmiş notlar silinmedi." if val else
                              f"{who} yeniden değerlendirmede: önceki notları geri geldi, eksik görevler yeniden atandı.")
                elif act == "remove":
                    abort(403, "Dönem kayıtlarını Karne ve Dönem Planlama bölümünden pasifleştirin.")
                else:
                    abort(400)
            except ValueError as ex:
                g.d.rollback()
                flash(str(ex))
            return redirect(here + "#" + (f.get("back") or ""))
        return render_status(c, manage, grp, own)

    def render_status(c, manage, grp, own):
        cid = c["id"]
        status = subm.course_status(g.d, c, grp["id"] if grp else None)
        kind = request.args.get("tur") if request.args.get("tur") in subm.KINDS else subm.current_kind(status["deadlines"])
        counted = [x for x in status["rows"] if not x["r"]["absent"]]
        done_n = sum(1 for x in counted if kind in x["subs"])
        rows = status["rows"]
        if request.args.get("eksik") == "1":
            rows = [x for x in rows if kind not in x["subs"] and not x["r"]["absent"]]
        groups = g.d.execute("select * from groups where course_id=? order by id", (cid,)).fetchall() if not own else []
        resume = None
        if own and not c["closed"]:
            team = jury.team_rows(g.d,c,grp["id"],g.user["id"])
            pending = [r for r in team if r["final_status"]!=jury.DONE]
            partial = next((r for r in pending if r["own_draft"] or r["guest_draft"] or r["n_entries"]),None)
            if not partial and pending and len(pending)<len(team):
                partial = pending[0]
            if partial:
                resume = url_for("final_page",cid=cid,e=partial["eid"])
            elif any(0 < sum(x["r"][key] is not None or x["r"][key+"_absent"] for x in counted) < len(counted)
                     for key in ("vize1","vize2")):
                resume = url_for("vize_page",cid=cid)
        return render_template("submissions.html", c=c, grp=grp, own=own, manage=manage, rows=rows,
                               resume=resume, counts={k:sum(k in x["subs"] for x in counted) for k in subm.KINDS},
                               dls=status["deadlines"], kind=kind, total=len(counted), done_n=done_n,
                               groups=groups, KINDS=subm.KINDS, pw_mode=subm.pw_mode(g.d),
                               windows={k: subm.window(c, k, status["deadlines"].get(k), None) for k in subm.KINDS},
                               only_missing=request.args.get("eksik") == "1",
                               teachers=subm.teachers_of(g.d, grp["id"]) if grp else [],
                               nav=h.tnav(c, grp) if own else None,
                               blind=h.blind_pending(c))

    @app.get("/studyo/<int:cid>/teslimler.zip")
    def submissions_zip(cid):
        c, manage, grp, own = scope(cid)
        kinds = [request.args["tur"]] if request.args.get("tur") in subm.KINDS else list(subm.KINDS)
        status = subm.course_status(g.d, c, grp["id"] if grp else None)
        items, index = [], [subm_csv("Grup", "Numara", "Ad soyad", "Teslim", "Dosya", "Boyut", "Teslim zamanı",
                                     "SHA-256")]
        for x in status["rows"]:
            r = x["r"]
            for k in kinds:
                s = x["subs"].get(k)
                if not s or not store.exists(s["stored"]):
                    continue
                name = subm.download_name(c["term"], c["studio"], r["group_code"], r["number"], k)
                arc = f"Grup {r['group_code']}/{subm.KINDS[k]}/{name}"
                items.append((arc, store.open_path(s["stored"])))
                index.append(subm_csv(r["group_code"], r["number"], r["student_name"], subm.KINDS[k], arc,
                                      s["size"], s["uploaded_at"], s["sha256"]))
        dbm.log(g.d, g.user["id"], "teslim arşivi indirildi",
                f"{cid} {grp['code'] if grp else 'tüm gruplar'}: {len(items)} dosya")
        g.d.commit()
        fname = f"Teslimler_{subm.term_slug(c['term'])}_{subm.studio_tag(c['studio'])}" + \
                (f"_Grup_{grp['code']}" if grp else "") + ".zip"
        gen = stg.stream_zip(items, [("Teslim_listesi.csv", "\ufeff" + "\n".join(index))])
        return Response(gen, mimetype="application/zip", headers={"Content-Disposition": h.attachment(fname)})

    def subm_csv(*values):
        out = io.StringIO()
        csv.writer(out, delimiter=";").writerow(
            "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v for v in values)
        return out.getvalue().rstrip("\r\n")

    # ------------------------------------------------------------------ yönetici
    def admin():
        staff()
        if not h.is_sys():
            abort(403)

    def storage_summary():
        t = subm.totals(g.d)
        try:
            u = store.usage()
        except OSError:
            u = {"total": 0, "used": 0, "free": 0, "root": str(store.root)}
        return {**t, **{"disk_" + k: v for k, v in u.items()}}

    @app.template_global()
    def storage_card():
        return storage_summary() if g.get("user") and h.is_sys() else None

    @app.route("/ogrenci-hesaplari", methods=["GET", "POST"])
    def student_accounts():
        admin()
        creds = []
        if request.method == "POST":
            f, act = request.form, request.form.get("act")
            try:
                if act == "settings":
                    subm.save_settings(g.d, f.get("mode", ""), f.get("max_mb", ""), g.user["id"])
                    flash("Öğrenci ve teslim ayarları kaydedildi.")
                elif act in ("toggle", "temp"):
                    st = g.d.execute("select * from students where id=?", (f.get("sid", type=int),)).fetchone()
                    if not st:
                        abort(404)
                    if act == "toggle":
                        g.d.execute("update students set active=1-active, version=version+1 where id=?", (st["id"],))
                        dbm.log(g.d, g.user["id"], "öğrenci hesabı " + ("kapatıldı" if st["active"] else "açıldı"),
                                st["number"])
                        flash(f"{st['number']} hesabı {'kapatıldı (pasif)' if st['active'] else 'yeniden açıldı'}.")
                    else:
                        creds = [(st["name"] or "–", st["number"], subm.issue_temp(g.d, st["id"], g.user["id"]))]
                        g.d.commit()
                        return render_template("credentials.html", creds=[], student_creds=creds,
                                               back=url_for("student_accounts", q=st["number"]),
                                               title="Öğrenci geçici şifresi")
                elif act == "backup_copy":
                    return start_backup()
                else:
                    abort(400)
            except ValueError as ex:
                g.d.rollback()
                flash(str(ex))
            return redirect(url_for("student_accounts", q=f.get("q", "")))
        q = request.args.get("q", "").strip()
        found = []
        if q:
            found = g.d.execute(
                "select s.*, (select count(*) from enrollments e where e.student_id=s.id) as n_enr, "
                "(select count(*) from submissions x where x.student_id=s.id) as n_sub from students s "
                "where s.number like ? or s.name like ? order by s.number limit 100", (f"%{q}%", f"%{q}%")).fetchall()
        counts = g.d.execute("select count(*) total, coalesce(sum(active),0) active, "
                             "coalesce(sum(case when must_change=0 then 1 else 0 end),0) ready from students").fetchone()
        return render_template("student_accounts.html", q=q, found=found, counts=counts, PW_MODES=subm.PW_MODES,
                               mode=subm.pw_mode(g.d), max_mb=subm.max_mb(g.d), s=storage_summary(),
                               backup_dir=app.config.get("BACKUP_DIR"), backup=backup_state,
                               env_mb=app.config["MAX_CONTENT_LENGTH"] // MB)

    def backup_items():
        """(arşivdeki ad, yol) listesi ve dosya listesi CSV'si. Yalnızca dosyalar; veritabanı ayrı yedeklenir."""
        rows = [subm_csv("Kaynak", "Numara", "Dönem", "Stüdyo", "Grup", "Tür", "Dosya adı", "Arşivdeki yol",
                         "Boyut", "Tarih", "SHA-256")]
        items = []
        for s in g.d.execute("select x.*, st.number, c.term, c.studio, gr.code from submissions x join students st "
                             "on st.id=x.student_id join courses c on c.id=x.course_id join enrollments e on "
                             "e.id=x.enrollment_id join groups gr on gr.id=e.group_id order by x.id"):
            arc = f"teslimler/{s['stored']}"
            items.append((arc, store.open_path(s["stored"])))
            rows.append(subm_csv("öğrenci teslimi", s["number"], s["term"], s["studio"], s["code"],
                                 subm.KINDS[s["kind"]], subm.download_name(s["term"], s["studio"], s["code"],
                                                                           s["number"], s["kind"]),
                                 arc, s["size"], s["uploaded_at"], s["sha256"]))
        from . import files as fs
        for f in g.d.execute("select * from files order by id"):
            arc = f"dosyalar/{f['stored']}"
            try:
                items.append((arc, fs.path_of(app.config["DATA"], f["stored"])))
            except ValueError:
                continue
            rows.append(subm_csv("MiAK / stüdyo dosyası", "", "", "", f["unit"], f["category"], f["filename"], arc,
                                 f["size"], f["uploaded_at"], ""))
        return items, "\ufeff" + "\n".join(rows)

    @app.get("/dosya-yedegi.zip")
    def files_backup():
        admin()
        items, index = backup_items()
        dbm.log(g.d, g.user["id"], "dosya yedeği indirildi", f"{len(items)} dosya")
        g.d.commit()
        note = ("MODULUS dosya yedeği. Bu arşiv öğrenci teslimlerini (teslimler/) ve MiAK / stüdyo dosyalarını "
                "(dosyalar/) içerir. Veritabanını İÇERMEZ: notlar, hesaplar ve kayıtlar için ayrıca "
                "'Veritabanı yedeği' alın. Geri yüklemek için iki klasörü veri klasörüne (teslimler klasörü "
                "farklı yapılandırıldıysa o konuma) kopyalayın.\n")
        gen = stg.stream_zip(items, [("BENIOKU.txt", note), ("Dosya_listesi.csv", index)])
        return Response(gen, mimetype="application/zip",
                        headers={"Content-Disposition": h.attachment(f"Modulus_dosya_yedegi_{time.strftime('%Y%m%d_%H%M')}.zip")})

    def start_backup():
        target = app.config.get("BACKUP_DIR")
        if not target:
            flash("Sunucuda yedek klasörü tanımlı değil (MODULUS_YEDEK ortam değişkeni ya da --yedek seçeneği).")
            return redirect(url_for("student_accounts"))
        if backup_state["running"]:
            flash("Dosya yedeği zaten çalışıyor.")
            return redirect(url_for("student_accounts"))
        items, index = backup_items()
        dbm.log(g.d, g.user["id"], "dosya yedeği başlatıldı", str(target))
        g.d.commit()
        backup_state.update(running=True, last="Çalışıyor…")

        def run():
            try:
                dst = Path(target)
                n1 = stg.copy_tree_incremental(store.root, dst / "teslimler")
                n2 = stg.copy_tree_incremental(Path(app.config["DATA"]) / "dosyalar", dst / "dosyalar")
                (dst / "Dosya_listesi.csv").write_text(index, encoding="utf-8")
                backup_state["last"] = (f"{time.strftime('%d.%m.%Y %H:%M')} · {n1[0] + n2[0]} dosya kopyalandı, "
                                        f"{n1[1] + n2[1]} değişmemiş dosya atlandı · {dst}")
            except OSError as ex:
                backup_state["last"] = f"Hata: {ex}"
            finally:
                backup_state["running"] = False
        threading.Thread(target=run, daemon=True).start()
        flash("Dosya yedeği arka planda başladı. Yalnızca yeni ve değişen dosyalar kopyalanır.")
        return redirect(url_for("student_accounts") + "#yedek")
