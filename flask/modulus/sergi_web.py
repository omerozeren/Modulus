"""v0.9 web ekranları: sergi/bülten seçimi, önizleme görselleri, yönetim ekranı, kamuya açık dijital sergi ve bülten
dışa aktarımı.

Yetki (sunucuda denetlenir):
  Sergiye / bültene gönderme   yönetici, genel koordinatör, stüdyo koordinatörü (kendi stüdyosu), yürütücü (kendi grubu)
  Sergiyi yayımlama/kaldırma   yönetici ve genel koordinatör
  Bülten dışa aktarma, katalog yönetici, genel koordinatör, stüdyo koordinatörü (kendi stüdyosu)
  /sergi                       giriş gerektirmez; yalnızca yayımlanmış dönemlerin görselleri ve künyeleri
Kamuya açık sayfa orijinal PDF'e, öğrenci numarasına, notlara ve jüri bilgilerine erişim vermez.
"""
from __future__ import annotations

import io
import json
import os
import tempfile

from flask import Response, abort, flash, g, jsonify, redirect, render_template, request, send_file, url_for
from markupsafe import Markup

from . import db as dbm
from . import miak
from . import showcase as sc
from . import storage as stg
from . import submissions as subm
from . import xlsx


def register(app, h) -> None:
    store = app.config["STORAGE"]

    def staff():
        if not g.user:
            abort(redirect(url_for("student_home") if g.get("student") else url_for("login", next=request.path)))

    def is_admin_level() -> bool:
        return h.is_sys() or h.is_genel()

    def can_select(e) -> bool:
        if not g.user or not e:
            return False
        if is_admin_level() or e["studio"] in h.my_studios():
            return True
        return g.mode == "yurutucu" and bool(g.d.execute(
            "select 1 from group_teachers where group_id=? and user_id=?", (e["group_id"], g.user["id"])).fetchone())

    def manage_courses() -> list:
        """Yönetim ekranında görülen stüdyo-dönemler."""
        if is_admin_level():
            return g.d.execute("select * from courses").fetchall()
        studios = h.my_studios()
        return [c for c in g.d.execute("select * from courses") if c["studio"] in studios]

    def manager():
        staff()
        if not (is_admin_level() or h.my_studios()):
            abort(403)

    def back(default):
        nxt = request.form.get("next") or ""
        return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else default)

    def wants_json() -> bool:
        return request.headers.get("X-Requested-With") == "fetch"

    # ------------------------------------------------------------------ seçim (tek tık)
    @app.template_global()
    def showcase_states(eids):
        return sc.states(g.d, eids)

    @app.template_global()
    def showcase_info(eid):
        return sc.preview_info(g.d, eid)

    app.jinja_env.globals["SHOWCASE_KINDS"] = sc.KINDS

    @app.post("/sergi-secimi/<int:eid>/<kind>")
    def showcase_toggle(eid, kind):
        staff()
        if kind not in sc.KINDS:
            abort(404)
        e = subm.enrollment_info(g.d, eid)
        if not can_select(e):
            abort(403)
        if e["absent"]:
            abort(409)
        on = sc.toggle(g.d, eid, kind, g.user["id"])
        g.d.commit()
        info = sc.preview_info(g.d, eid)
        label = sc.KINDS[kind][2] if on else sc.KINDS[kind][1]
        if wants_json():
            return jsonify(ok=True, on=on, label=label, preview=info["state"], eid=eid)
        flash(f"{e['number']}: {label}")
        return back(url_for("results_page", cid=e["course_id"]))

    @app.post("/sergi-secimi/<int:eid>/kapak")
    def showcase_cover(eid):
        staff()
        e = subm.enrollment_info(g.d, eid)
        if not can_select(e):
            abort(403)
        try:
            sc.set_cover(g.d, eid, request.form.get("page", type=int) or 1, g.user["id"])
            g.d.commit()
            msg, ok = "Kapak sayfası kaydedildi.", True
        except ValueError as ex:
            msg, ok = str(ex), False
        if wants_json():
            return jsonify(ok=ok, msg=msg), 200 if ok else 422
        flash(msg)
        return back(url_for("results_page", cid=e["course_id"]))

    # ------------------------------------------------------------------ önizleme üretimi (tarayıcıda, pdf.js)
    def preview_target(eid):
        staff()
        e = subm.enrollment_info(g.d, eid)
        if not can_select(e):
            abort(403)
        return e

    @app.get("/onizleme/<int:eid>/durum")
    def preview_status(eid):
        e = preview_target(eid)
        info = sc.preview_info(g.d, eid)
        r = sc.row(g.d, eid)
        return jsonify(state=info["state"], sha=info["sha"], pages=info["pages"], error=info["error"],
                       warning=info["warning"], cover=r["cover"] if r else 1, max_pages=sc.MAX_PAGES,
                       pdf=url_for("submission_file", eid=eid, kind="final") if info["sha"] else "",
                       number=e["number"], name=e["student_name"] or "")

    @app.post("/onizleme/<int:eid>/sayfa")
    def preview_upload(eid):
        preview_target(eid)
        f = request.files.get("file")
        try:
            if not f:
                raise ValueError("Görsel gelmedi.")
            data = f.read(sc.MAX_IMAGE + 1)
            w, hh = sc.save_preview(g.d, store, eid, request.form.get("sha", ""), request.form.get("page", type=int) or 0,
                                    request.form.get("size", ""), data)
        except (ValueError, stg.StorageError) as ex:
            return jsonify(ok=False, msg=str(ex)), 422
        g.d.commit()
        return jsonify(ok=True, width=w, height=hh)

    @app.post("/onizleme/<int:eid>/bitti")
    def preview_done(eid):
        preview_target(eid)
        fm = request.form
        try:
            sc.finish_preview(g.d, eid, fm.get("sha", ""), fm.get("pages", type=int) or 0, fm.get("warning", ""),
                              g.user["id"], error=fm.get("error", ""))
        except ValueError as ex:
            return jsonify(ok=False, msg=str(ex)), 422
        g.d.commit()
        return jsonify(ok=True, **sc.preview_info(g.d, eid))

    def image_response(path):
        if not path:
            abort(404)
        resp = send_file(path, mimetype="image/jpeg", conditional=True, max_age=86400)
        resp.public_cache = True
        return resp

    @app.get("/onizleme/<int:eid>/<int:page>-<size>.jpg")
    def preview_image(eid, page, size):
        preview_target(eid)
        info = sc.preview_info(g.d, eid)
        if info["state"] != "hazir" or size not in ("k", "b"):
            abort(404)
        resp = image_response(sc.preview_file(g.d, store, eid, info["sha"], page, size))
        resp.public_cache = False  # yalnızca yetkili personel: tarayıcıda saklanmasın
        return resp

    # ------------------------------------------------------------------ yönetim ekranı
    def filtered(args, kind=None):
        courses = manage_courses()
        parts = {c["id"]: dbm.term_parts(c["term"]) for c in courses}
        f = {k: args.get(k, "") for k in ("yil", "donem", "studyo", "hoca", "secim")}
        if not (f["yil"] or f["donem"]) and courses and "tum" not in args:
            open_ = [c for c in courses if not c["closed"]] or courses
            latest = max(open_, key=lambda c: parts[c["id"]]["sort"])
            f["yil"], f["donem"] = parts[latest["id"]]["year"], parts[latest["id"]]["season"]
        sel = [c for c in courses if (not f["yil"] or parts[c["id"]]["year"] == f["yil"])
               and (not f["donem"] or parts[c["id"]]["season"] == f["donem"])
               and (not f["studyo"] or c["studio"] == f["studyo"])]
        k = kind or {"sergi": "sergi", "bulten": "bulten"}.get(f["secim"])
        items = sc.selected(g.d, [c["id"] for c in sel], k)
        teachers = sorted({t for x in sc.selected(g.d, [c["id"] for c in sel]) for t in x["teachers"]})
        if f["hoca"]:
            items = [x for x in items if f["hoca"] in x["teachers"]]
        opts = {"years": sorted({p["year"] for p in parts.values() if p["year"]}, reverse=True),
                "seasons": [s for s in ("Güz", "Bahar", "Yaz") if any(p["season"] == s for p in parts.values())],
                "studios": sorted({c["studio"] for c in courses}, key=miak._roman), "teachers": teachers}
        term_keys = sorted({parts[c["id"]]["key"] for c in sel})
        return f, items, opts, term_keys, sel

    @app.route("/sergi-yonetimi", methods=["GET", "POST"])
    def showcase_admin():
        manager()
        if request.method == "POST":
            fm, act = request.form, request.form.get("act")
            try:
                if act in ("publish", "unpublish"):
                    if not is_admin_level():
                        abort(403)
                    key = fm.get("term", "")
                    if act == "publish":
                        res = sc.publish(g.d, key, g.user["id"],
                                         "İzinler ve kişisel bilgiler kontrol edildi" if fm.get("checked") else "")
                        msg = f"Sergi yayında: {res['published']} proje."
                        if res["skipped"]:
                            msg += f" Önizlemesi hazır olmadığı için yayına girmeyen: {', '.join(res['skipped'][:6])}" + \
                                   (" …" if len(res["skipped"]) > 6 else "")
                        flash(msg)
                    else:
                        sc.unpublish(g.d, key, g.user["id"])
                        flash("Sergi yayından kaldırıldı; seçki ve görseller korunuyor.")
                elif act in ("remove", "move"):
                    eid = fm.get("eid", type=int) or 0
                    e = subm.enrollment_info(g.d, eid)
                    if not e or e["course_id"] not in {c["id"] for c in manage_courses()}:
                        abort(403)
                    if act == "remove":
                        kind = fm.get("kind")
                        if kind not in sc.KINDS:
                            abort(400)
                        sc.toggle(g.d, eid, kind, g.user["id"], on=False)
                        flash(f"{e['student_name'] or e['number']} {'sergiden' if kind == 'sergi' else 'bültenden'} çıkarıldı.")
                    else:
                        sc.move(g.d, eid, -1 if fm.get("dir") == "up" else 1, [c["id"] for c in manage_courses()])
                else:
                    abort(400)
                g.d.commit()
            except ValueError as ex:
                g.d.rollback()
                flash(str(ex))
            return back(url_for("showcase_admin"))
        tab = request.args.get("tab", "sergi")
        f, items, opts, term_keys, sel = filtered(request.args)
        all_terms = {t["key"]: t for t in sc.terms(g.d)}
        args = {k: v for k, v in f.items() if v}
        elsewhere = 0
        if not items and "tum" not in request.args:
            elsewhere = len(sc.selected(g.d, [c["id"] for c in manage_courses()]))
        return render_template("sergi_admin.html", tab=tab, f=f, items=items, opts=opts, args=args, elsewhere=elsewhere,
                               terms=[all_terms[k] for k in term_keys if k in all_terms],
                               archive=sc.published_terms(g.d), STATUS=sc.STATUS,
                               problems=sc.issues(items), can_publish=is_admin_level())

    @app.get("/sergi-yonetimi/qr.<fmt>")
    def showcase_qr(fmt):
        manager()
        if not is_admin_level() or fmt not in ("png", "svg"):
            abort(403 if fmt in ("png", "svg") else 404)
        import segno
        key = request.args.get("donem", "")
        url = url_for("exhibition", _external=True, **({"donem": key} if key else {}))
        buf = io.BytesIO()
        qr = segno.make(url, error="m")
        if fmt == "png":
            qr.save(buf, kind="png", scale=12, border=4)
            mime = "image/png"
        else:
            qr.save(buf, kind="svg", scale=10, border=4, xmldecl=True)
            mime = "image/svg+xml"
        return Response(buf.getvalue(), mimetype=mime,
                        headers={"Content-Disposition": h.attachment(f"MODULUS_sergi_QR.{fmt}")})

    # ------------------------------------------------------------------ bülten dışa aktarma
    def bulletin_items():
        manager()
        f, items, _, term_keys, _ = filtered(request.args, "bulten")
        if not items:
            flash("Bu filtrede bültene gönderilmiş proje yok.")
            abort(redirect(url_for("showcase_admin", tab="bulten", **{k: v for k, v in f.items() if v})))
        term = items[0]["term"] if len({x["term_key"] for x in items}) == 1 else f"{f['yil']} {f['donem']}".strip()
        return f, items, term or "Tüm dönemler"

    def stamp_name(term):
        return sc.safe_name(term)

    @app.get("/bulten/kunyeler.xlsx")
    def bulletin_xlsx():
        f, items, term = bulletin_items()
        return Response(xlsx.make_book([("Künyeler", sc.kunye_rows(items))]),
                        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": h.attachment(f"Proje_kunyeleri_{stamp_name(term)}.xlsx")})

    @app.get("/bulten/katalog.pdf")
    def bulletin_catalog():
        f, items, term = bulletin_items()
        tmp = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
        warnings = sc.catalog(g.d, store, items, tmp, term)
        tmp.seek(0)
        dbm.log(g.d, g.user["id"], "katalog oluşturuldu", f"{term}: {len(items)} proje, {len(warnings)} uyarı")
        resp = send_file(tmp, mimetype="application/pdf", download_name=f"Donem_katalogu_{stamp_name(term)}.pdf",
                         as_attachment=True)
        resp.headers["X-Modulus-Uyari"] = str(len(warnings))
        return resp

    @app.get("/bulten/<what>.zip")
    def bulletin_zip(what):
        if what not in ("gorseller", "pdfler", "bulten"):
            abort(404)
        f, items, term = bulletin_items()
        files, texts = sc.bulletin_zip_items(g.d, store, items)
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
                sc.catalog(g.d, store, items, cat, term)
            extra.append(("Dönem kataloğu.pdf", cat.name))
            texts.insert(0, ("Tüm proje künyeleri.xlsx", xlsx.make_book([("Künyeler", sc.kunye_rows(items))])))
            for s in sorted({x["studio"] for x in items}, key=miak._roman):
                texts.append((f"Stüdyo {s}/Proje künyeleri/Stüdyo {s} künyeleri.xlsx",
                              xlsx.make_book([("Künyeler", sc.kunye_rows([x for x in items if x["studio"] == s]))])))
        if warn:
            texts.append(("UYARILAR.txt", "Eksik ya da hatalı dosyalar:\n" + "\n".join(warn) + "\n"))
        dbm.log(g.d, g.user["id"], "bülten dışa aktarıldı", f"{what}: {term}, {len(items)} proje")
        g.d.commit()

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
        return Response(gen(), mimetype="application/zip",
                        headers={"Content-Disposition": h.attachment(f"{name}_{stamp_name(term)}.zip")})

    # ------------------------------------------------------------------ kamuya açık sergi
    @app.get("/sergi")
    def exhibition():
        preview_key = request.args.get("onizleme", "")
        draft = bool(preview_key) and bool(g.user) and is_admin_level()
        if preview_key and not draft:
            abort(404)
        published = sc.published_terms(g.d)
        key = preview_key if draft else request.args.get("donem") or (published[0]["key"] if published else "")
        if not draft and key not in {t["key"] for t in published}:
            key = ""
        items = sc.public_items(g.d, key, include_draft=draft) if key else []
        term = next((t for t in sc.terms(g.d) if t["key"] == key), None)
        projects = []
        for x in items:
            if draft:
                img = lambda p, s, x=x: url_for("preview_image", eid=x["eid"], page=p, size=s)
            else:
                img = lambda p, s, x=x: url_for("exhibition_image", token=x["token"], page=p, size=s)
            projects.append({"name": x["name"], "studio": x["studio"], "studio_name": x["studio_name"],
                             "group": x["group"], "topic": x["topic"], "teachers": x["teachers"],
                             "term": f"{x['year']} {x['season']}".strip() or x["term"],
                             "cover": x["cover"], "pages": x["pages"],
                             "thumb": img(x["cover"], "k"),
                             "large": [img(p, "b") for p in range(1, x["pages"] + 1)],
                             "small": [img(p, "k") for p in range(1, x["pages"] + 1)]})
        studios = sorted({p["studio"] for p in projects}, key=miak._roman)
        resp = app.make_response(render_template(
            "sergi.html", projects=projects, studios=studios, term=term, draft=draft, published=published, key=key,
            data=Markup(json.dumps(projects, ensure_ascii=False).replace("</", "<\\/"))))
        resp.headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self'; style-src 'self'; "
                                                   "script-src 'self'; object-src 'none'; base-uri 'none'; "
                                                   "frame-ancestors 'none'; form-action 'self'")
        return resp

    @app.get("/sergi/g/<token>/<int:page>-<size>.jpg")
    def exhibition_image(token, page, size):
        it = sc.public_lookup(g.d, token)
        if not it or size not in ("k", "b") or not 1 <= page <= it["pages"]:
            abort(404)
        return image_response(sc.preview_file(g.d, store, it["eid"], it["sha256"], page, size))
