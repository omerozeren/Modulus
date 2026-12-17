"""Web arayüzü (Flask)."""
from __future__ import annotations

import csv
import io
import json
import os
import secrets
import sqlite3
import tempfile
import time
import zipfile
from functools import wraps
from pathlib import Path

from flask import (Flask, Response, abort, flash, g, redirect, render_template, request,
                   send_file, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from . import db as dbm
from . import files as fs
from . import miak, rules, service

BASE = Path(__file__).resolve().parent.parent


ROLE_LABEL = {"Ekip": "Fiziksel jüri", "Dış 1": "Dış 1", "Dış 2": "Dış 2", "Moderatör": "Hakem"}


def fmt_level(v) -> str:
    """Düzey gösterimi: tam sayıysa 3, fiziksel jüri ortalamasıysa 2.67."""
    if v is None:
        return "–"
    return f"{v:g}" if float(v).is_integer() else f"{v:.2f}".rstrip("0")


def attachment(name: str) -> str:
    """İndirme başlığı. RFC 5987: Türkçe karakterli ve '–' içeren dönem adları için yüzde kodlaması gerekir."""
    from urllib.parse import quote
    return f"attachment; filename*=UTF-8''{quote(name)}"
MIAK_ORDER = {lv: str(i) for i, lv in enumerate(service.MIAK_LEVELS, 1)}
STUDIOS = json.loads((Path(__file__).with_name("studios.json")).read_text(encoding="utf-8"))
STUDIO_KEYS = list(STUDIOS)


def create_app(data_dir: Path, demo: bool = False) -> Flask:
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "modulus.db"
    dbm.init(db_path)
    key_file = data_dir / "secret.key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32))
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass
    app = Flask(__name__, template_folder=str(BASE / "templates"), static_folder=str(BASE / "static"))
    if os.getenv("MODULUS_PROXY") == "1":
        # HTTPS ters vekil (nginx/Apache) arkasında gerçek istemci adresi ve şema için.
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app.config.update(SECRET_KEY=key_file.read_text().strip(),
                      MAX_CONTENT_LENGTH=int(os.getenv("MODULUS_MAX_MB", "100")) * 1024 * 1024,
                      SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SECURE=os.getenv("MODULUS_HTTPS") == "1",
                      PERMANENT_SESSION_LIFETIME=60 * 60 * 8, DEMO=demo, DB=db_path)
    app.jinja_env.filters["fromjson"] = json.loads
    app.jinja_env.filters["lvl"] = fmt_level
    app.config["DATA"] = data_dir
    try:
        (data_dir / "KURULUM_KODU.txt").unlink()  # eski sürümlerden kalan kurulum kodu dosyası
    except OSError:
        pass
    attempts: dict[str, list[float]] = {}

    @app.before_request
    def before():
        g.d = dbm.connect(db_path)
        g.user = None
        uid = session.get("uid")
        if uid:
            u = g.d.execute("select * from users where id=? and active=1", (uid,)).fetchone()
            if u and u["version"] == session.get("ver"):
                g.user = u
            else:
                session.clear()
        session.setdefault("csrf", secrets.token_urlsafe(24))
        if request.method == "POST" and request.form.get("csrf") != session["csrf"]:
            abort(400, "Oturum süresi doldu. Sayfayı yenileyip tekrar deneyin.")

    @app.teardown_request
    def teardown(exc):
        d = g.pop("d", None)
        if d is not None:
            if exc is None:
                d.commit()
            d.close()

    @app.after_request
    def headers(r):
        r.headers.update({"X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
                          "Referrer-Policy": "same-origin", "Cache-Control": "no-store"})
        return r

    @app.context_processor
    def ctx():
        u = g.get("user")
        return {"user": u, "demo": demo, "csrf": session.get("csrf"), "LEVEL_NAMES": rules.LEVEL_NAMES,
                "ROLE_LABEL": ROLE_LABEL, "is_sys": bool(u and u["role"] == "admin"),
                "my_studios": sorted(my_studios(), key=miak._roman) if u else []}

    def coord_map() -> dict[int, list[str]]:
        """Kullanıcı → koordinatörü olduğu stüdyolar (deneme kipi giriş listesi için)."""
        out: dict[int, list[str]] = {}
        for s, u in sorted(service.coordinators(g.d).items(), key=lambda x: miak._roman(x[0])):
            out.setdefault(u["id"], []).append(s)
        return out

    def is_sys() -> bool:
        """Sistem yöneticisi: ilk kurulumda oluşturulan hesap; bütün yetkiler onda."""
        return bool(g.user and g.user["role"] == "admin")

    def my_studios() -> set[str]:
        """Kullanıcının yönettiği stüdyolar. Sistem yöneticisi hepsini yönetir."""
        if not g.get("user"):
            return set()
        if is_sys():
            return set(STUDIO_KEYS) | {r[0] for r in g.d.execute("select distinct studio from courses")}
        if "studios" not in g:
            g.studios = service.coordinated_studios(g.d, g.user["id"])
        return g.studios

    def can_manage(c) -> bool:
        return is_sys() or c["studio"] in my_studios()

    def managed_course(cid):
        """Sistem yöneticisi ya da stüdyonun koordinatörü değilse 403."""
        c = course_or_404(cid)
        if not can_manage(c):
            abort(403)
        return c

    def staff_required(f):
        """Sistem yöneticisi ya da en az bir stüdyonun koordinatörü."""
        @wraps(f)
        def w(*a, **k):
            if not g.user:
                return redirect(url_for("login", next=request.path))
            if not (is_sys() or my_studios()):
                abort(403)
            return f(*a, **k)
        return w

    def blind_pending(c) -> int:
        """Koordinatör aynı zamanda bu stüdyoda bağımsız görüş veriyorsa, kendi görüşlerini kilitleyene kadar
        diğer puanları göremez. Dönüş: bekleyen görüş sayısı (0 = görebilir)."""
        if is_sys():
            return 0
        return service.pending_own_reviews(g.d, c["id"], g.user["id"])

    def ensure_not_blind(c):
        n = blind_pending(c)
        if n:
            flash(f"Size atanan {n} bağımsız görüşü kilitleyene kadar bu stüdyonun puanlarını göremezsiniz.")
            abort(redirect(url_for("course", cid=c["id"])))

    def login_required(role=None):
        def deco(f):
            @wraps(f)
            def w(*a, **k):
                if not g.user:
                    return redirect(url_for("login", next=request.path))
                if role and g.user["role"] != role:
                    abort(403)
                return f(*a, **k)
            return w
        return deco

    def course_or_404(cid):
        c = g.d.execute("select * from courses where id=?", (cid,)).fetchone()
        if not c:
            abort(404)
        return c

    def ensure_open(c):
        if c["closed"]:
            flash("Bu dönem kapatıldı; değişiklik yapılamaz.")
            abort(redirect(request.referrer or url_for("home")))

    def benchmark() -> float:
        r = g.d.execute("select value from meta where key='miak_benchmark'").fetchone()
        return float(r[0]) if r else miak.DEFAULT_BENCHMARK

    def all_course_data():
        out = []
        for c in g.d.execute("select * from courses order by created_at, id"):
            out.append((c, dbm.criteria(c), service.course_results(g.d, c)))
        return out

    @app.get("/saglik")
    def health():
        g.d.execute("select 1").fetchone()
        return {"durum": "çalışıyor"}

    # ------------------------------------------------------------------ giriş
    @app.route("/ilk-kurulum", methods=["GET", "POST"])
    def first_run():
        if g.d.execute("select 1 from users where role='admin'").fetchone():
            return redirect(url_for("login"))
        if request.method == "POST":
            f = request.form
            name, username, pw = f.get("name", "").strip(), f.get("username", "").strip().lower(), f.get("password", "")
            if not name or not username or len(pw) < 12 or pw != f.get("again"):
                flash("Ad, kullanıcı adı ve en az 12 karakterlik aynı parolayı iki kez yazın.")
            else:
                # Yalnızca hiç sistem yöneticisi yoksa: aynı anda iki kişi denerse ilk gelen olur.
                n = g.d.execute("insert into users(username,name,role,pw_hash) select ?,?,'admin',? "
                                "where not exists(select 1 from users where role='admin')",
                                (username, name, generate_password_hash(pw, method=service.HASH))).rowcount
                if not n:
                    return redirect(url_for("login"))
                dbm.log(g.d, None, "sistem yöneticisi oluşturuldu", username)
                flash("Sistem yöneticisi hesabı oluşturuldu. Giriş yapıp stüdyo koordinatörlerini tanımlayın.")
                return redirect(url_for("login"))
        return render_template("first.html")

    @app.route("/giris", methods=["GET", "POST"])
    def login():
        if not g.d.execute("select 1 from users where role='admin'").fetchone():
            return redirect(url_for("first_run"))
        users = g.d.execute("select id,name,role from users where active=1 order by role, name").fetchall() if demo else []
        if request.method == "POST":
            f = request.form
            key = request.remote_addr or "?"
            now = time.time()
            attempts[key] = [t for t in attempts.get(key, []) if now - t < 300]
            if len(attempts[key]) >= 10:
                flash("Çok sayıda hatalı deneme. Beş dakika sonra tekrar deneyin.")
                return render_template("login.html", users=users, coord_of=coord_map())
            if demo:
                u = g.d.execute("select * from users where id=? and active=1", (f.get("uid"),)).fetchone()
                ok = u is not None
            else:
                u = g.d.execute("select * from users where username=? and active=1",
                                (f.get("username", "").strip().lower(),)).fetchone()
                ok = bool(u and u["pw_hash"] and check_password_hash(u["pw_hash"], f.get("password", "")))
            if not ok:
                attempts[key].append(now)
                flash("Kullanıcı adı veya parola hatalı.")
            else:
                session.clear()
                session.permanent = True
                session.update(uid=u["id"], ver=u["version"], csrf=secrets.token_urlsafe(24))
                nxt = request.args.get("next", "")
                return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("home"))
        return render_template("login.html", users=users, coord_of=coord_map())

    @app.post("/cikis")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.route("/parola", methods=["GET", "POST"])
    @login_required()
    def change_password():
        if request.method == "POST":
            f = request.form
            if not demo and not check_password_hash(g.user["pw_hash"] or "", f.get("old", "")):
                flash("Mevcut parola hatalı.")
            elif len(f.get("new", "")) < 10 or f.get("new") != f.get("again"):
                flash("Yeni parola en az 10 karakter olmalı ve iki kez aynı yazılmalı.")
            else:
                g.d.execute("update users set pw_hash=?, version=version+1 where id=?",
                            (generate_password_hash(f["new"], method=service.HASH), g.user["id"]))
                session["ver"] = g.user["version"] + 1
                flash("Parolanız değişti.")
                return redirect(url_for("home"))
        return render_template("password.html")

    # ------------------------------------------------------------------ ana sayfa
    @app.route("/")
    @login_required()
    def home():
        if g.user["role"] == "admin":
            courses = g.d.execute("select * from courses order by created_at desc, id desc").fetchall()
            cards = []
            for c in courses:
                s = service.summary(service.course_results(g.d, c), c["pass_mark"])
                cards.append((c, s))
            return render_template("admin_home.html", cards=cards, coords=service.coordinators(g.d))
        uid = g.user["id"]
        coord_cards = []
        if my_studios():
            marks = ",".join("?" * len(my_studios()))
            for c in g.d.execute(f"select * from courses where studio in ({marks}) order by created_at desc, id desc",
                                 tuple(my_studios())):
                s = service.summary(service.course_results(g.d, c), c["pass_mark"]) if not blind_pending(c) else None
                coord_cards.append((c, s))
        rows = g.d.execute(
            "select distinct c.* from courses c left join groups gr on gr.course_id=c.id "
            "left join group_teachers gt on gt.group_id=gr.id left join moderators m on m.course_id=c.id "
            "where gt.user_id=? or m.user_id=? order by c.created_at desc, c.id desc", (uid, uid)).fetchall()
        cards = []
        for c in rows:
            grp = dbm.teacher_group(g.d, c["id"], uid)
            todo = 0
            if grp:
                todo = g.d.execute(
                    "select count(*) from reviews r join enrollments e on e.id=r.enrollment_id "
                    "where e.course_id=? and e.absent=0 and r.locked_at is null and "
                    "((r.role='Ekip' and e.group_id=?) or (r.role in ('Dış 1','Dış 2') and r.user_id=?))",
                    (c["id"], grp["id"], uid)).fetchone()[0]
            is_mod = g.d.execute("select 1 from moderators where course_id=? and user_id=?",
                                 (c["id"], uid)).fetchone() is not None
            cards.append({"c": c, "group": grp, "todo": todo, "is_mod": is_mod})
        return render_template("teacher_home.html", cards=cards, coord_cards=coord_cards)

    # ------------------------------------------------------------------ yeni stüdyo
    @app.route("/yeni", methods=["GET", "POST"])
    @staff_required
    def new_course():
        f = request.form
        allowed = {k: v for k, v in STUDIOS.items() if k in my_studios()}
        if request.method == "POST":
            if f.get("studio", "") not in allowed:
                abort(403)  # koordinatör yalnızca kendi stüdyosunu kurar
            n = int(f.get("n", 7))
            crit = {"topic": f.get("topic", ""), "labels": [f.get(f"label{i}", "") for i in range(n)],
                    "weights": [f.get(f"w{i}", "0") or "0" for i in range(n)],
                    "desc": [f.get(f"desc{i}", "") for i in range(n)],
                    "critical": [i for i in range(n) if f.get(f"crit{i}")]}
            tpl = STUDIOS.get(f.get("studio", ""))
            if tpl and [s.strip() for s in crit["labels"]] == tpl["labels"]:
                crit["miak"] = tpl.get("miak")  # şablon ölçütleri değişmediyse önerilen MiAK eşlemesi gelir
            try:
                cid, creds = service.create_course(
                    g.d, term=f.get("term", ""), studio=f.get("studio", "III"), crit=crit,
                    pass_mark=float(f.get("pass_mark") or 50), diff_threshold=float(f.get("diff") or 0),
                    people=f.get("people", ""), students=f.get("students", ""), actor=g.user["id"],
                    submission_url=f.get("submission_url", ""), demo=demo)
            except (ValueError, KeyError) as ex:
                g.d.rollback()
                flash(str(ex))
                return render_template("new_course.html", studios=allowed, form=f)
            if creds:
                return render_template("credentials.html", creds=creds, cid=cid)
            flash("Stüdyo oluşturuldu.")
            return redirect(url_for("course", cid=cid))
        return render_template("new_course.html", studios=allowed, form={})

    # ------------------------------------------------------------------ koordinatör
    @app.route("/studyo/<int:cid>")
    @login_required()
    def course(cid):
        c = managed_course(cid)
        results = service.course_results(g.d, c)
        crit = dbm.criteria(c)
        rep = rules.rater_report(service.rater_rows(results))
        names = dict(g.d.execute("select id,name from users"))
        groups = g.d.execute("select * from groups where course_id=? order by id", (cid,)).fetchall()
        teachers = {gr["id"]: [names[r[0]] for r in g.d.execute(
            "select user_id from group_teachers where group_id=?", (gr["id"],))] for gr in groups}
        mods = g.d.execute("select u.* from moderators m join users u on u.id=m.user_id where course_id=?",
                           (cid,)).fetchall()
        coord = service.coordinators(g.d).get(c["studio"])
        all_users = [u for u in g.d.execute("select * from users where role='teacher' and active=1 order by name")
                     if not coord or u["id"] != coord["id"]]  # koordinatör kendi stüdyosunda hakem olamaz
        no_mod = {it["e"]["id"] for it in results if it["status"] == "Hakemde"
                  and "Moderatör" not in it["ops"] and not service.eligible_moderators(g.d, cid, it)}
        flt = request.args.get("durum", "")
        shown = [r for r in results if not flt or r["status"] == flt]
        crit.setdefault("miak", [[] for _ in crit["labels"]])
        return render_template("course.html", c=c, crit=crit, results=shown, all_results=results,
                               miak=miak, miak_rep=miak.course_report(crit, results, benchmark()),
                               miak_warn=miak.mapping_warning(crit), bench=benchmark(),
                               guest_rows=service.guest_report(g.d, c, results), coord=coord,
                               blind=blind_pending(c),
                               s=service.summary(results, c["pass_mark"]), rep=rep, names=names,
                               groups=groups, teachers=teachers, mods=mods, all_users=all_users,
                               locked=dbm.course_has_scores(g.d, cid), flt=flt,
                               rater_list=sorted(rep["raters"].items(), key=lambda kv: -kv[1]["dev"]),
                               no_mod=no_mod,
                               units_text="\n".join(k.replace("+", ",") for k in service.units(g.d, cid) if "+" in k))

    @app.post("/studyo/<int:cid>/islem")
    @login_required()
    def course_action(cid):
        c = managed_course(cid)
        f, act = request.form, request.form.get("act")
        if act == "reopen":
            if not is_sys():
                abort(403)  # kapanmış dönemi yalnızca sistem yöneticisi yeniden açar
            g.d.execute("update courses set closed=0 where id=?", (cid,))
            dbm.log(g.d, g.user["id"], "dönem yeniden açıldı", str(cid))
            flash("Dönem yeniden açıldı.")
            return redirect(url_for("course", cid=cid))
        if act == "miak_map":
            # Eşleme notları değiştirmez; bu yüzden puanlama başladıktan ve dönem kapandıktan sonra da düzenlenebilir.
            crit = dbm.criteria(c)
            try:
                crit["miak"] = miak.validate_mapping([f.getlist(f"miak{i}") for i in range(len(crit["labels"]))],
                                                     len(crit["labels"]))
            except ValueError as ex:
                flash(str(ex))
                return redirect(url_for("course", cid=cid) + "#miak")
            g.d.execute("update courses set criteria=? where id=?", (json.dumps(crit, ensure_ascii=False), cid))
            dbm.log(g.d, g.user["id"], "MiAK eşlemesi", f"{cid}: " + ", ".join(miak.course_codes(crit)))
            flash("MiAK yeterlilik eşlemesi kaydedildi.")
            warn = miak.mapping_warning(crit)
            if warn:
                flash(warn)
            return redirect(url_for("course", cid=cid) + "#miak")
        ensure_open(c)
        if act == "close":
            g.d.execute("update courses set closed=1 where id=?", (cid,))
            dbm.log(g.d, g.user["id"], "dönem kapatıldı", str(cid))
            flash("Dönem kapatıldı. Notlar artık değiştirilemez.")
        elif act == "add_student":
            try:
                service.add_student(g.d, c, f.get("number", "").strip(), f.get("name", "").strip(),
                                    f.get("group", ""), g.user["id"], f.get("url", "").strip())
                flash("Öğrenci eklendi ve görüşleri atandı.")
            except ValueError as ex:
                g.d.rollback()
                flash(str(ex))
        elif act == "units":
            try:
                service.set_units(g.d, cid, f.get("units", ""), g.user["id"])
                flash("Ortak yürüyen gruplar kaydedildi.")
            except ValueError as ex:
                g.d.rollback()
                flash(str(ex))
        elif act == "mod_add":
            uid = int(f["user_id"])
            coord = service.coordinators(g.d).get(c["studio"])
            if coord and coord["id"] == uid:
                flash("Stüdyo koordinatörü bütün puanları gördüğü için kendi stüdyosunda hakem olamaz.")
            elif not g.d.execute("select 1 from users where id=? and role='teacher' and active=1", (uid,)).fetchone():
                abort(400)
            else:
                g.d.execute("insert or ignore into moderators values(?,?)", (cid, uid))
                dbm.log(g.d, g.user["id"], "hakem eklendi", f"{cid}:{uid}")
        elif act == "mod_remove":
            g.d.execute("delete from moderators where course_id=? and user_id=?", (cid, int(f["user_id"])))
        elif act == "link":
            try:
                url = rules.safe_url(f.get("url", ""))
            except ValueError as ex:
                flash(str(ex))
                return redirect(url_for("course", cid=cid))
            g.d.execute("update enrollments set project_url=? where id=? and course_id=?", (url, int(f["eid"]), cid))
        elif act == "flag":
            g.d.execute("update enrollments set manual_flag=1 where id=? and course_id=?", (int(f["eid"]), cid))
            dbm.log(g.d, g.user["id"], "incelemeye alındı", f["eid"])
        elif act == "absent":
            val = 1 if f.get("value") == "1" else 0
            g.d.execute("update enrollments set absent=? where id=? and course_id=?", (val, int(f["eid"]), cid))
            dbm.log(g.d, g.user["id"], "devam durumu", f"{f['eid']}={val}")
        elif act == "settings":
            try:
                pm, dt = float(f["pass_mark"]), float(f.get("diff") or 0)
                vw, fm = float(f.get("vize_weight") or 40), float(f.get("final_min") or 0)
                if not 0 < pm < 100 or dt < 0 or not 0 <= vw <= 100 or not 0 <= fm <= 100:
                    raise ValueError
            except ValueError:
                flash("Geçme notu 1–99, fark eşiği 0 veya üstü, vize ağırlığı ve final barajı 0–100 olmalı.")
                return redirect(url_for("course", cid=cid))
            try:
                url = rules.safe_url(f.get("submission_url", ""))
            except ValueError as ex:
                flash(str(ex))
                return redirect(url_for("course", cid=cid))
            g.d.execute("update courses set pass_mark=?, diff_threshold=?, submission_url=?, vize_weight=?, "
                        "final_min=? where id=?", (pm, dt, url, vw, fm, cid))
            dbm.log(g.d, g.user["id"], "ayar değişti", f"geçme={pm} fark={dt} vize%={vw} baraj={fm}")
            flash("Ayarlar kaydedildi.")
        elif act == "criteria":
            if dbm.course_has_scores(g.d, cid):
                flash("Puanlama başladığı için ölçütler değiştirilemez.")
                return redirect(url_for("course", cid=cid))
            n = len(dbm.criteria(c)["labels"])
            try:
                crit = rules.validate_criteria({
                    "topic": f.get("topic", ""), "labels": [f.get(f"label{i}", "") for i in range(n)],
                    "weights": [f.get(f"w{i}", "0") for i in range(n)],
                    "desc": [f.get(f"desc{i}", "") for i in range(n)],
                    "critical": [i for i in range(n) if f.get(f"crit{i}")],
                    "miak": dbm.criteria(c).get("miak")})
            except ValueError as ex:
                flash(str(ex))
                return redirect(url_for("course", cid=cid))
            g.d.execute("update courses set criteria=? where id=?", (json.dumps(crit, ensure_ascii=False), cid))
            flash("Ölçütler kaydedildi.")
        else:
            abort(400)
        return redirect(url_for("course", cid=cid) + "#" + f.get("back", ""))

    @app.get("/studyo/<int:cid>/csv")
    @login_required()
    def export(cid):
        c = managed_course(cid)
        ensure_not_blind(c)
        crit = dbm.criteria(c)
        results = service.course_results(g.d, c)
        s = io.StringIO()
        w = csv.writer(s, delimiter=";")

        def safe(v):
            v = "" if v is None else str(v)
            return "'" + v if v[:1] in ("=", "+", "-", "@") else v

        w.writerow([f"{c['term']} · Stüdyo {c['studio']}", safe(crit["topic"]), f"Geçme notu {c['pass_mark']:g}"])
        w.writerow(["Numara", "Ad Soyad", "Grup", "Etiket", "Vize 1", "Vize 2", "Vize", "Fiziksel jüri", "Dış 1",
                    "Dış 2", "Ortalama", "Hakem", "Final (jüri notu)", f"Dönem notu (vize %{c['vize_weight']:g})",
                    "Durum", "Uyarılar", "Hakem gerekçesi", "Fiziksel jüri dökümü"])
        for it in results:
            e, ops, dec = it["e"], it["ops"], it["decision"]
            mod = ops.get("Moderatör")
            guest_txt = " | ".join(f"{p['name']}: {p['score']:g}" for p in it["panel"])
            w.writerow([e["number"], safe(e["student_name"]), e["group_code"], e["label"],
                        "" if e["vize1"] is None else e["vize1"], "" if e["vize2"] is None else e["vize2"],
                        "" if it["vize"] is None else it["vize"],
                        *[ops[k]["score"] if ops[k]["locked_at"] else "" for k in ("Ekip", "Dış 1", "Dış 2")],
                        it["mean"] if it["mean"] is not None else "",
                        mod["score"] if mod and mod["locked_at"] else "",
                        it["final"] if it["final"] is not None else "",
                        ("" if it["term"] is None else it["term"]) if not it["below_min"] else f"{it['term']} (final barajı altında)",
                        it["status"], safe(" | ".join(it["flags"])), safe(dec["reason"] if dec else ""),
                        safe(guest_txt)])
        w.writerow([])
        w.writerow(["Ölçüt", "Ağırlık", "Kritik", *[f"Düzey {i}" for i in rules.LEVELS]])
        counts = service.level_counts(results, len(crit["labels"]))
        for i, lab in enumerate(crit["labels"]):
            w.writerow([safe(lab), crit["weights"][i], "Evet" if i in crit["critical"] else "Hayır", *counts[i]])
        name = f"Modulus_{c['term']}_Studyo_{c['studio']}.csv".replace(" ", "_")
        return Response("\ufeff" + s.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": attachment(name)})

    @app.route("/ogrenci")
    @staff_required
    def student():
        no = request.args.get("no", "").strip()
        st, hist = service.student_history(g.d, no) if no else (None, [])
        # Koordinatör yalnızca kendi stüdyolarını, kendi görüşlerini kilitledikten sonra görür.
        hidden = sum(1 for h in hist if not can_manage(h["course"]) or blind_pending(h["course"]))
        hist = [h for h in hist if can_manage(h["course"]) and not blind_pending(h["course"])]
        if hidden:
            flash(f"Yetkiniz dışındaki {hidden} stüdyo kaydı gösterilmiyor.")
        if no and not st:
            hits = g.d.execute("select * from students where number like ? or name like ? limit 20",
                               (f"%{no}%", f"%{no}%")).fetchall()
            return render_template("student.html", no=no, st=None, hist=[], hits=hits)
        return render_template("student.html", no=no, st=st, hist=hist, hits=[])

    @app.route("/hesaplar", methods=["GET", "POST"])
    @login_required("admin")
    def accounts():
        new = None
        if request.method == "POST":
            uid = int(request.form["user_id"])
            u = g.d.execute("select * from users where id=? and role='teacher'", (uid,)).fetchone()
            if not u:
                abort(404)
            if request.form.get("act") == "reset":
                pw = service.new_password()
                g.d.execute("update users set pw_hash=?, version=version+1 where id=?",
                            (generate_password_hash(pw, method=service.HASH), uid))
                dbm.log(g.d, g.user["id"], "parola yenilendi", u["username"])
                new = (u["name"], u["username"], pw)
            elif request.form.get("act") == "toggle":
                g.d.execute("update users set active=1-active, version=version+1 where id=?", (uid,))
        users = g.d.execute("select * from users where role='teacher' order by name").fetchall()
        coord_of: dict[int, list[str]] = {}
        for studio, u in service.coordinators(g.d).items():
            coord_of.setdefault(u["id"], []).append(studio)
        return render_template("accounts.html", users=users, new=new, coord_of=coord_of)

    @app.route("/koordinatorler", methods=["GET", "POST"])
    @login_required("admin")
    def coordinators_page():
        """Sistem yöneticisi her stüdyoya (I–VIII) bir koordinatör atar."""
        studios = list(STUDIO_KEYS) + sorted({r[0] for r in g.d.execute("select distinct studio from courses")}
                                             - set(STUDIO_KEYS), key=miak._roman)
        creds = []
        if request.method == "POST":
            f = request.form
            for s in studios:
                choice, new_name = f.get(f"u_{s}", ""), " ".join(f.get(f"new_{s}", "").split())
                if new_name:
                    uid, pw = service.ensure_teacher(g.d, new_name, demo)
                    if pw:
                        username = g.d.execute("select username from users where id=?", (uid,)).fetchone()[0]
                        creds.append((new_name, username, pw))
                elif choice:
                    uid = int(choice)
                    if not g.d.execute("select 1 from users where id=? and role='teacher' and active=1",
                                       (uid,)).fetchone():
                        abort(400)
                else:
                    uid = None
                old = g.d.execute("select user_id from studio_coordinators where studio=?", (s,)).fetchone()
                if (old[0] if old else None) == uid:
                    continue
                if uid is None:
                    g.d.execute("delete from studio_coordinators where studio=?", (s,))
                else:
                    g.d.execute("insert or replace into studio_coordinators values(?,?)", (s, uid))
                dbm.log(g.d, g.user["id"], "koordinatör atandı", f"Stüdyo {s}: {uid or '—'}")
            if creds:
                return render_template("credentials.html", creds=creds, back=url_for("coordinators_page"),
                                       title="Koordinatör hesapları",
                                       intro="Yeni hesaplar oluşturuldu. Parolalar yalnızca bir kez gösterilir.")
            flash("Stüdyo koordinatörleri kaydedildi.")
            return redirect(url_for("coordinators_page"))
        teachers = g.d.execute("select * from users where role='teacher' and active=1 order by name").fetchall()
        return render_template("coordinators.html", studios=studios, current=service.coordinators(g.d),
                               teachers=teachers, topics={k: v["topic"] for k, v in STUDIOS.items()})

    @app.get("/yedek")
    @login_required("admin")
    def backup():
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        dst = sqlite3.connect(tmp.name)
        g.d.backup(dst)
        dst.close()
        data = Path(tmp.name).read_bytes()
        os.unlink(tmp.name)
        dbm.log(g.d, g.user["id"], "yedek indirildi")
        stamp = time.strftime("%Y%m%d_%H%M")
        return send_file(io.BytesIO(data), as_attachment=True, download_name=f"Modulus_yedek_{stamp}.db",
                         mimetype="application/octet-stream")

    @app.get("/kayitlar")
    @login_required("admin")
    def audit():
        rows = g.d.execute("select a.*, u.name from audit a left join users u on u.id=a.user_id "
                           "order by a.id desc limit 500").fetchall()
        return render_template("audit.html", rows=rows)

    # ------------------------------------------------------------------ MiAK yeterlilik raporu
    @app.route("/miak", methods=["GET", "POST"])
    @login_required("admin")
    def miak_report():
        if request.method == "POST":
            try:
                b = float(request.form.get("benchmark", "").replace(",", "."))
                if not 0 < b <= 100:
                    raise ValueError
            except ValueError:
                flash("Hedef oran 1–100 arasında olmalı.")
                return redirect(url_for("miak_report"))
            g.d.execute("insert or replace into meta values('miak_benchmark', ?)", (str(b),))
            dbm.log(g.d, g.user["id"], "MiAK hedef oranı", f"%{b:g}")
            flash("Hedef oran kaydedildi.")
            return redirect(url_for("miak_report"))
        data = all_course_data()
        terms = sorted({c["term"] for c, _, _ in data})
        term = request.args.get("donem", "")
        chosen = [x for x in data if not term or x[0]["term"] == term]
        used, mrows = miak.matrix(data)
        return render_template("miak.html", rows=miak.program_report(chosen, benchmark()), bench=benchmark(),
                               terms=terms, term=term, used=used, mrows=mrows, miak=miak,
                               unmapped=[c for c, crit, _ in data if not miak.course_codes(crit)])

    @app.get("/miak.csv")
    @login_required("admin")
    def miak_csv():
        data = all_course_data()
        term = request.args.get("donem", "")
        chosen = [x for x in data if not term or x[0]["term"] == term]
        bench = benchmark()
        lines = [f"MiAK yeterlilik raporu{' · ' + term if term else ' · tüm dönemler'} · hedef: öğrencilerin "
                 f"%{bench:g}'i düzey {miak.THRESHOLD} ve üstü", "",
                 "Kod;Alan;Yeterlilik;Düzey;Stüdyolar;Öğrenci;Ortalama düzey;Düzey 2+ oranı %;Hedef"]
        for r in miak.program_report(chosen, bench):
            lines.append(";".join(str(x) for x in [
                r["code"], r["area_name"], r["name"], r["level"], ", ".join(r["studios"]), r["n"],
                "" if r["mean"] is None else r["mean"], "" if r["pct"] is None else r["pct"],
                "veri yok" if r["ok"] is None else ("sağlandı" if r["ok"] else "altında")]))
        used, mrows = miak.matrix(data)
        lines += ["", "Ders–yeterlilik matrisi (EK 2)", "Ders;" + ";".join(miak.label(c) for c in used)]
        lines += [name + ";" + ";".join("X" if c in codes else "" for c in used) for name, codes in mrows]
        name = f"MiAK_yeterlilik_raporu{'_' + term if term else ''}.csv".replace(" ", "_")
        return Response("\ufeff" + "\n".join(lines), mimetype="text/csv",
                        headers={"Content-Disposition": attachment(name)})

    # ------------------------------------------------------------------ hoca
    def teacher_course(cid):
        c = course_or_404(cid)
        grp = dbm.teacher_group(g.d, cid, g.user["id"])
        return c, grp

    @app.route("/studyo/<int:cid>/puanla")
    @login_required("teacher")
    def score_page(cid):
        c, grp = teacher_course(cid)
        if not grp:
            abort(403)
        crit = dbm.criteria(c)
        rows = g.d.execute(
            "select r.*, e.label, e.absent, e.group_id, e.project_url, s.number, s.name as student_name, gr.code as group_code "
            "from reviews r join enrollments e on e.id=r.enrollment_id join students s on s.id=e.student_id "
            "join groups gr on gr.id=e.group_id where e.course_id=? and "
            "((r.role='Ekip' and e.group_id=?) or (r.role in ('Dış 1','Dış 2') and r.user_id=?)) "
            "order by r.role!='Ekip', r.locked_at is not null, e.id", (cid, grp["id"], g.user["id"])).fetchall()
        team = [r for r in rows if r["role"] == "Ekip"]
        ext = [r for r in rows if r["role"] != "Ekip"]
        mine = [it for it in service.course_results(g.d, c) if it["e"]["group_id"] == grp["id"]]
        guests = service.guests(g.d, cid, grp["id"])
        return render_template("score.html", c=c, crit=crit, grp=grp, team=team, ext=ext, mine=mine,
                               guests=guests, active_guests=[x for x in guests if x["active"]],
                               panels=service.panel_for_course(g.d, cid),
                               levels=lambda r: json.loads(r["levels"]) if r["levels"] else None)

    @app.post("/studyo/<int:cid>/puanla/<int:rid>")
    @login_required("teacher")
    def score_submit(cid, rid):
        c, grp = teacher_course(cid)
        if not grp:
            abort(403)
        ensure_open(c)
        crit = dbm.criteria(c)
        r = g.d.execute("select r.*, e.group_id, e.absent, e.course_id from reviews r "
                        "join enrollments e on e.id=r.enrollment_id where r.id=?", (rid,)).fetchone()
        if not r or r["course_id"] != cid or r["role"] == "Moderatör":
            abort(404)
        mine = (r["role"] == "Ekip" and r["group_id"] == grp["id"]) or r["user_id"] == g.user["id"]
        if not mine:
            abort(403)
        if r["locked_at"]:
            flash("Bu görüş zaten kilitli.")
            return redirect(url_for("score_page", cid=cid))
        if r["absent"]:
            flash("Devamsız işaretli öğrenci puanlanamaz.")
            return redirect(url_for("score_page", cid=cid))
        back = url_for("score_page", cid=cid) + f"#r{rid}"
        n_crit = len(crit["labels"])
        try:
            levels = [int(request.form[f"k{i}"]) for i in range(n_crit)]
            sc = rules.score(levels, crit["weights"])
        except (KeyError, ValueError):
            flash("Bütün ölçütleri işaretleyin" + (" (yürütücü notu zorunludur)." if r["role"] == "Ekip" else "."))
            return redirect(back)
        guest_levels: dict[int, list[int]] = {}
        if r["role"] == "Ekip":
            # Fiziksel jüri: konuk jüri üyelerinin notlarını yürütücü ayrı ayrı girer. Boş bırakılan konuk
            # o öğrenciyi değerlendirmemiş sayılır; yarım bırakılan konuk hata verir.
            for x in service.guests(g.d, cid, grp["id"], active_only=True):
                raw = [request.form.get(f"g{x['id']}_k{i}", "") for i in range(n_crit)]
                if not any(raw):
                    continue
                try:
                    lv = [int(v) for v in raw]
                    rules.score(lv, crit["weights"])
                except ValueError:
                    flash(f"{x['name']} için bütün ölçütleri işaretleyin ya da hepsini boş bırakın.")
                    return redirect(back)
                guest_levels[x["id"]] = lv
        note = request.form.get("note", "").strip()[:600]
        if any(rules.needs_note(lv, crit["critical"]) for lv in [levels, *guest_levels.values()]) and not note:
            flash("Kritik bir ölçütte 0 veya 1 verildi. Kısa gerekçe yazın.")
            return redirect(back)
        if r["role"] == "Ekip":
            try:
                sc = service.lock_panel(g.d, rid, crit, levels, guest_levels, note, g.user["id"])
            except ValueError as ex:
                flash(str(ex))
                return redirect(back)
            detail = f"{rid}: {sc} (yürütücü + {len(guest_levels)} konuk)"
            msg = (f"Fiziksel jüri notu kilitlendi: {sc:g} puan "
                   f"(yürütücü ve {len(guest_levels)} konuk jüri üyesinin ortalaması)." if guest_levels
                   else f"Fiziksel jüri notu kilitlendi: {sc:g} puan.")
        else:
            if not g.d.execute("update reviews set levels=?, score=?, note=?, user_id=?, locked_at=current_timestamp "
                               "where id=? and locked_at is null",
                               (json.dumps(levels), sc, note, g.user["id"], rid)).rowcount:
                return redirect(back)
            detail, msg = f"{rid}: {sc}", f"Görüş kilitlendi: {sc:g} puan."
        dbm.log(g.d, g.user["id"], "görüş kilitlendi", detail)
        flash(msg)
        return redirect(back)

    @app.post("/studyo/<int:cid>/devam")
    @login_required("teacher")
    def attendance(cid):
        c, grp = teacher_course(cid)
        if not grp:
            abort(403)
        ensure_open(c)
        eid, val = int(request.form["eid"]), 1 if request.form.get("value") == "1" else 0
        n = g.d.execute("update enrollments set absent=? where id=? and course_id=? and group_id=?",
                        (val, eid, cid, grp["id"])).rowcount
        if n:
            dbm.log(g.d, g.user["id"], "devam durumu", f"{eid}={val}")
        return redirect(url_for("score_page", cid=cid) + "#devam")

    @app.get("/studyo/<int:cid>/vize")
    @login_required("teacher")
    def vize_page(cid):
        c, grp = teacher_course(cid)
        if not grp:
            abort(403)
        mine = [it for it in service.course_results(g.d, c) if it["e"]["group_id"] == grp["id"]]
        return render_template("vize.html", c=c, grp=grp, mine=mine)

    @app.post("/studyo/<int:cid>/vize")
    @login_required("teacher")
    def vize(cid):
        c, grp = teacher_course(cid)
        if not grp:
            abort(403)
        ensure_open(c)
        rows = g.d.execute("select id, vize1, vize2 from enrollments where course_id=? and group_id=?",
                           (cid, grp["id"])).fetchall()
        changes, errors = [], []
        for e in rows:
            vals = []
            for k in ("1", "2"):
                raw = request.form.get(f"v{k}_{e['id']}", "").strip().replace(",", ".")
                if raw == "":
                    vals.append(None)
                    continue
                try:
                    v = round(float(raw), 1)
                    if not 0 <= v <= 100:
                        raise ValueError
                    vals.append(v)
                except ValueError:
                    errors.append(raw)
                    vals.append(e[f"vize{k}"])
            if (vals[0], vals[1]) != (e["vize1"], e["vize2"]):
                changes.append((vals[0], vals[1], e["id"]))
        if errors:
            flash("0–100 arasında olmayan değerler kaydedilmedi: " + ", ".join(errors[:5]))
        g.d.executemany("update enrollments set vize1=?, vize2=? where id=?", changes)
        if changes:
            dbm.log(g.d, g.user["id"], "vize notları", f"{cid}: {len(changes)} öğrenci")
            flash(f"{len(changes)} öğrencinin vize notu kaydedildi.")
        return redirect(url_for("vize_page", cid=cid))

    # ------------------------------------------------------------------ konuk jüri (fiziksel jürinin parçası)
    @app.post("/studyo/<int:cid>/konuk-davet")
    @login_required("teacher")
    def guest_invite(cid):
        """Grubun yürütücüsü davet ettiği konuk jüri üyesini ekler ya da listeden çıkarır.
        Konukların hesabı yoktur; notlarını yürütücü fiziksel jüri formuna ayrı ayrı girer."""
        c, grp = teacher_course(cid)
        if not grp:
            abort(403)
        ensure_open(c)
        back = url_for("score_page", cid=cid) + "#konuk"
        f, act = request.form, request.form.get("act")
        if act == "add":
            try:
                service.add_guest(g.d, cid, grp["id"], f.get("name", ""), f.get("institution", ""), g.user["id"])
                flash("Konuk jüri üyesi eklendi. Notlarını fiziksel jüri formunda girebilirsiniz.")
            except ValueError as ex:
                flash(str(ex))
            return redirect(back)
        if act == "toggle":
            row = g.d.execute("select * from jury_guests where id=? and course_id=? and group_id=?",
                              (int(f.get("guest_id", 0)), cid, grp["id"])).fetchone()
            if not row:
                abort(404)
            g.d.execute("update jury_guests set active=1-active where id=?", (row["id"],))
            dbm.log(g.d, g.user["id"], "konuk jüri durumu", f"{row['name']}: {'pasif' if row['active'] else 'aktif'}")
            return redirect(back)
        abort(400)

    # ------------------------------------------------------------------ dosyalar ve MiAK
    def course_member(cid):
        """Stüdyonun hocası, hakemi ya da koordinatör. Dönüş: (stüdyo, hocanın grubu ya da None)."""
        c = course_or_404(cid)
        if can_manage(c):
            return c, dbm.teacher_group(g.d, cid, g.user["id"]) if not is_sys() else None
        grp = dbm.teacher_group(g.d, cid, g.user["id"])
        if not grp and not g.d.execute("select 1 from moderators where course_id=? and user_id=?",
                                       (cid, g.user["id"])).fetchone():
            abort(403)
        return c, grp

    @app.route("/studyo/<int:cid>/dosyalar")
    @login_required()
    def files_page(cid):
        c, grp = course_member(cid)
        us = service.units(g.d, cid)
        my_unit = dbm.unit_key(grp) if grp else None
        rows = g.d.execute(
            "select f.*, u.name as uploader, gr.code as group_code, s.number, s.name as student_name, e.label "
            "from files f left join users u on u.id=f.uploaded_by left join groups gr on gr.id=f.group_id "
            "left join enrollments e on e.id=f.enrollment_id left join students s on s.id=e.student_id "
            "where f.course_id=? order by f.uploaded_at desc, f.id desc", (cid,)).fetchall()
        by = {}
        for r in rows:
            by.setdefault((r["unit"], r["category"]), []).append(r)
        miak_files = {}
        for r in rows:
            if r["category"] == "miak" and r["enrollment_id"]:
                miak_files.setdefault(r["enrollment_id"], []).append(r)
        sel = service.miak_selection(g.d, c)
        order = ([my_unit] if my_unit else []) + [u for u in us if u != my_unit]
        return render_template("files.html", c=c, grp=grp, us=us, order=order, my_unit=my_unit, by=by,
                               sel=sel, miak_files=miak_files, CATS=fs.CATEGORIES, size=fs.human_size,
                               manager=can_manage(c) and not blind_pending(c),
                               max_mb=os.getenv("MODULUS_MAX_MB", "100"), allowed=sorted(fs.ALLOWED))

    def may_edit_unit(cid, unit):
        if can_manage(course_or_404(cid)):
            return True
        grp = dbm.teacher_group(g.d, cid, g.user["id"])
        return bool(grp) and dbm.unit_key(grp) == unit

    @app.post("/studyo/<int:cid>/dosyalar")
    @login_required()
    def files_upload(cid):
        c, grp = course_member(cid)
        ensure_open(c)
        f = request.form
        unit, cat = f.get("unit", ""), f.get("category", "")
        if cat not in fs.CATEGORIES or unit not in service.units(g.d, cid) or not may_edit_unit(cid, unit):
            abort(403)
        eid = None
        if cat == "miak":
            eid = int(f.get("eid", 0))
            e = g.d.execute("select e.*, gr.unit, gr.code from enrollments e join groups gr on gr.id=e.group_id "
                            "where e.id=? and e.course_id=?", (eid, cid)).fetchone()
            if not e or (e["unit"] or e["code"]) != unit:
                abort(403)
        uploaded = request.files.getlist("file")
        if not uploaded or not any(u.filename for u in uploaded):
            flash("Dosya seçmediniz.")
            return redirect(url_for("files_page", cid=cid) + f"#{cat}")
        n = 0
        for up in uploaded:
            if not up.filename:
                continue
            try:
                stored, name, size = fs.store(app.config["DATA"], cid, up.filename, up.read())
            except ValueError as ex:
                flash(f"{up.filename}: {ex}")
                continue
            g.d.execute("insert into files(course_id,unit,group_id,enrollment_id,category,title,filename,stored,size,"
                        "uploaded_by) values(?,?,?,?,?,?,?,?,?,?)",
                        (cid, unit, grp["id"] if grp and dbm.unit_key(grp) == unit else None, eid, cat, f.get("title", "").strip()[:120],
                         name, stored, size, g.user["id"]))
            dbm.log(g.d, g.user["id"], "dosya yüklendi", f"{cid} {unit} {cat}: {name}")
            n += 1
        if n:
            flash(f"{n} dosya yüklendi.")
        return redirect(url_for("files_page", cid=cid) + (f"#e{eid}" if eid else f"#{cat}"))

    @app.post("/dosya/<int:fid>/sil")
    @login_required()
    def file_delete(fid):
        r = g.d.execute("select * from files where id=?", (fid,)).fetchone()
        if not r:
            abort(404)
        c, _ = course_member(r["course_id"])
        ensure_open(c)
        if not may_edit_unit(r["course_id"], r["unit"]):
            abort(403)
        g.d.execute("delete from files where id=?", (fid,))
        try:
            fs.path_of(app.config["DATA"], r["stored"]).unlink()
        except (OSError, ValueError):
            pass
        dbm.log(g.d, g.user["id"], "dosya silindi", f"{r['course_id']} {r['unit']}: {r['filename']}")
        flash("Dosya silindi.")
        return redirect(url_for("files_page", cid=r["course_id"]))

    @app.get("/dosya/<int:fid>")
    @login_required()
    def file_get(fid):
        r = g.d.execute("select * from files where id=?", (fid,)).fetchone()
        if not r:
            abort(404)
        course_member(r["course_id"])
        try:
            p = fs.path_of(app.config["DATA"], r["stored"])
        except ValueError:
            abort(404)
        if not p.exists():
            abort(404)
        ext = fs.ext_of(r["filename"])
        inline = ext in fs.INLINE and request.args.get("indir") != "1"
        resp = send_file(p, as_attachment=not inline, download_name=r["filename"],
                         mimetype=fs.INLINE.get(ext, "application/octet-stream"))
        resp.headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'"
        return resp

    def course_file_summary(c, crit, results) -> str:
        """Ders dosyasının değerlendirme bölümü (MiAK EK 3): ölçütler, kurallar, jüri yapısı, sonuç özeti."""
        s = service.summary(results, c["pass_mark"])
        out = [f"{c['term']} · Stüdyo {c['studio']} · {crit['topic']}", "=" * 60, "",
               "DEĞERLENDİRME ÖLÇÜTLERİ (0 kanıt yok · 1 yetersiz · 2 asgari yeterli · 3 iyi · 4 üstün)"]
        for i, lab in enumerate(crit["labels"]):
            codes = crit.get("miak", [[]] * len(crit["labels"]))[i]
            out.append(f"{i + 1}. {lab} · ağırlık %{crit['weights'][i]}{' · kritik' if i in crit['critical'] else ''}")
            if crit["desc"][i]:
                out.append(f"   {crit['desc'][i]}")
            if codes:
                out.append("   MiAK: " + ", ".join(f"{miak.label(x)} ({miak.OUTCOMES[x]['level']})" for x in codes))
        out += ["", "DEĞERLENDİRME KURALLARI",
                "* Her projeye üç görüş: fiziksel jüri notu ve başka gruplardan iki bağımsız görüş.",
                "* Fiziksel jüri notu, grup yürütücüsünün ve davet ettiği konuk jüri üyelerinin notlarının "
                "aritmetik ortalamasıdır; her üyenin notu ayrı ayrı kaydedilir.",
                "* Görüşler birbirini görmeden kilitlenir. Final notu üç görüşün ortalamasıdır.",
                f"* Dönem notu = vize %{c['vize_weight']:g} + final %{100 - c['vize_weight']:g}; geçme sınırı "
                f"{c['pass_mark']:g}; final barajı {c['final_min']:g}.",
                "* Görüşler geçme sınırının iki yanındaysa ya da geçen projede bir görüş kritik ölçütü yetersiz "
                "bulduysa proje hakeme gider. Hakem önce kör görüş verir, sonra gerekçeli nihai notu yazar.",
                "", "JÜRİ"]
        for gr in g.d.execute("select * from groups where course_id=? order by id", (c["id"],)):
            names = [r[0] for r in g.d.execute("select u.name from group_teachers gt join users u on u.id=gt.user_id "
                                               "where gt.group_id=?", (gr["id"],))]
            gnames = [f"{x['name']} ({x['institution']})" if x["institution"] else x["name"]
                      for x in service.guests(g.d, c["id"], gr["id"])]
            out.append(f"Grup {gr['code']}: {', '.join(names)}" + (f" · konuk jüri: {', '.join(gnames)}" if gnames else ""))
        mods = [r[0] for r in g.d.execute("select u.name from moderators m join users u on u.id=m.user_id "
                                          "where m.course_id=?", (c["id"],))]
        out += [f"Hakemler: {', '.join(mods) or '–'}", "", "SONUÇ ÖZETİ",
                f"Öğrenci {s['n']} · notu kesinleşen {s['graded']} · devamsız {s['count']['Devamsız']} · "
                f"hakeme giden {s['count']['Hakemde'] + s['count']['Hakem kararı']} · "
                f"hakemin notu değiştirdiği {s['changed']}",
                f"Final ortalaması {s['avg'] if s['avg'] is not None else '–'} · dönem notuyla geçen "
                f"{s['passed']} / {s['with_term']}", ""]
        return "\n".join(out)

    @app.get("/studyo/<int:cid>/miak.zip")
    @login_required()
    def miak_zip(cid):
        c = managed_course(cid)
        ensure_not_blind(c)
        crit = dbm.criteria(c)
        results = service.course_results(g.d, c)
        sel = service.miak_selection(g.d, c, results)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            lines = ["Birim;Düzey;Numara;Ad Soyad;Vize;Final;Dönem notu;" + ";".join(crit["labels"]) + ";Dosya sayısı"]
            missing = []
            for unit, picks in sel.items():
                for p_ in picks:
                    it, e = p_["item"], p_["item"]["e"]
                    done = [o for o in it["opinions"] if o["levels"]]
                    per = [f"{sum(o['levels'][i] for o in done) / len(done):.1f}" if done else ""
                           for i in range(len(crit["labels"]))]
                    fl = g.d.execute("select * from files where category='miak' and enrollment_id=?", (e["id"],)).fetchall()
                    if not fl:
                        missing.append(f"{unit} {p_['level']} ({e['number']})")
                    lines.append(";".join(str(x) for x in [unit, p_["level"], e["number"], e["student_name"],
                                                          it["vize"] if it["vize"] is not None else "", it["final"],
                                                          it["term"] if it["term"] is not None else "", *per, len(fl)]))
                    folder = f"{MIAK_ORDER[p_['levels'][0]]}_{'-'.join(p_['levels']).replace(' ', '_')}_{e['number']}"
                    for r in fl:
                        try:
                            z.write(fs.path_of(app.config["DATA"], r["stored"]), f"Birim_{unit}/{folder}/{r['filename']}")
                        except (OSError, ValueError):
                            missing.append(f"{unit} {r['filename']} (dosya bulunamadı)")
            z.writestr("MiAK_ornek_projeler.csv", "\ufeff" + "\n".join(lines))
            mat = ["Ölçüt;Ağırlık;Kritik;" + ";".join(f"Düzey {i}" for i in rules.LEVELS)]
            counts = service.level_counts(results, len(crit["labels"]))
            for i, lab in enumerate(crit["labels"]):
                cnt = counts[i]
                mat.append(";".join(str(x) for x in [lab, crit["weights"][i], "Evet" if i in crit["critical"] else "Hayır", *cnt]))
            z.writestr("Olcut_duzey_matrisi.csv", "\ufeff" + "\n".join(mat))
            # MiAK 2.4: yeterlilik eşlemesi ve sağlanma oranları
            bench = benchmark()
            crit.setdefault("miak", [[] for _ in crit["labels"]])
            rep = miak.course_report(crit, results, bench)
            yl = [f"Hedef: öğrencilerin %{bench:g}'i düzey {miak.THRESHOLD} (asgari yeterli) ve üstü", "",
                  "Kod;Yeterlilik;Düzey;Eşlenen ölçütler;Öğrenci;Ortalama düzey;Düzey 2+ oranı %;Hedef"]
            for code in miak.course_codes(crit):
                o, r_ = miak.OUTCOMES[code], rep[code]
                labs = ", ".join(lab for lab, codes in zip(crit["labels"], crit["miak"]) if code in codes)
                yl.append(";".join(str(x) for x in [code, o["name"], o["level"], labs, r_["n"],
                                                    "" if r_["mean"] is None else r_["mean"],
                                                    "" if r_["pct"] is None else r_["pct"],
                                                    "veri yok" if r_["ok"] is None else ("sağlandı" if r_["ok"] else "altında")]))
            z.writestr("MiAK_yeterlilik_raporu.csv", "\ufeff" + "\n".join(yl))
            # MiAK 1.7.1 g: konuk jüri katkısı
            gl = ["Konuk jüri üyesi;Kurum / unvan;Grup;Davet eden yürütücü;Not verdiği proje;Ortalama puan;"
                  "Yürütücü notuna göre fark"]
            for row in service.guest_report(g.d, c, results):
                gg = row["g"]
                gl.append(";".join(str(x) for x in [gg["name"], gg["institution"], gg["group_code"], gg["inviter"] or "",
                                                    gg["n_scores"], "" if gg["avg_score"] is None else gg["avg_score"],
                                                    "" if row["diff"] is None else row["diff"]]))
            z.writestr("Konuk_juri.csv", "\ufeff" + "\n".join(gl))
            z.writestr("Ders_dosyasi_ozeti.txt", course_file_summary(c, crit, results))
            info = [f"{c['term']} · Stüdyo {c['studio']} · {crit['topic']}",
                    "Örnek projeler her birim için dönem notuna (yoksa final notuna) göre otomatik seçilmiştir:",
                    "* Her birimden üç proje: Yüksek (geçenler içinde en yüksek), Orta (geçenlerin ortancası),",
                    "  Sınırda geçer (geçenler içinde en düşük). MiAK Koşulları 2025, EK 3: 'geçer' ve 'en yüksek not'",
                    "  düzeyinde örnekler. Birimde geçen proje yoksa yalnızca Yüksek ve Orta seçilir.",
                    "Aynı proje birden fazla düzeye denk gelirse klasör adında düzeyler birlikte yazılır.", "",
                    "Dosyalar:",
                    "* MiAK_ornek_projeler.csv: seçilen projeler, notları ve ölçüt ortalamaları",
                    "* Olcut_duzey_matrisi.csv: her ölçütte 0–4 düzeylerinin dağılımı",
                    "* MiAK_yeterlilik_raporu.csv: ölçütlerin MiAK yeterliliklerine eşlemesi ve sağlanma oranları",
                    "* Konuk_juri.csv: fiziksel jürideki konuk üyeler ve verdikleri notlar",
                    "* Ders_dosyasi_ozeti.txt: ölçütler, değerlendirme kuralları ve jüri yapısı", ""]
            info += (["Eksik dosyalar:"] + missing) if missing else ["Tüm örnek projelerin dosyaları yüklenmiş."]
            z.writestr("BENIOKU.txt", "\n".join(info))
        dbm.log(g.d, g.user["id"], "MiAK arşivi indirildi", str(cid))
        name = f"MiAK_{c['term']}_Studyo_{c['studio']}.zip".replace(" ", "_")
        return send_file(io.BytesIO(buf.getvalue()), as_attachment=True, download_name=name, mimetype="application/zip")

    # ------------------------------------------------------------------ hakem
    @app.route("/studyo/<int:cid>/hakem")
    @login_required("teacher")
    def moderation(cid):
        c = course_or_404(cid)
        if not g.d.execute("select 1 from moderators where course_id=? and user_id=?",
                           (cid, g.user["id"])).fetchone():
            abort(403)
        crit = dbm.criteria(c)
        items = []
        for it in service.course_results(g.d, c):
            if it["status"] not in ("Hakemde", "Hakem kararı"):
                continue
            mod = it["ops"].get("Moderatör")
            if mod and mod["user_id"] != g.user["id"]:
                continue
            if not mod and g.user["id"] not in service.eligible_moderators(g.d, cid, it):
                continue
            items.append({**it, "mine": mod})
        items.sort(key=lambda x: (x["status"] != "Hakemde", x["e"]["id"]))
        return render_template("moderate.html", c=c, crit=crit, items=items,
                               levels=lambda r: json.loads(r["levels"]) if r and r["levels"] else None)

    @app.post("/studyo/<int:cid>/hakem/<int:eid>")
    @login_required("teacher")
    def moderation_submit(cid, eid):
        c = course_or_404(cid)
        if not g.d.execute("select 1 from moderators where course_id=? and user_id=?",
                           (cid, g.user["id"])).fetchone():
            abort(403)
        ensure_open(c)
        crit = dbm.criteria(c)
        it = next((x for x in service.course_results(g.d, c) if x["e"]["id"] == eid), None)
        if not it or it["status"] != "Hakemde":
            abort(404)
        mod = it["ops"].get("Moderatör")
        back = url_for("moderation", cid=cid) + f"#p{eid}"
        if request.form.get("act") == "blind":
            if mod or g.user["id"] not in service.eligible_moderators(g.d, cid, it):
                abort(403)
            try:
                levels = [int(request.form[f"k{i}"]) for i in range(len(crit["labels"]))]
                sc = rules.score(levels, crit["weights"])
            except (KeyError, ValueError):
                flash("Bütün ölçütleri işaretleyin.")
                return redirect(back)
            try:
                g.d.execute("insert into reviews(enrollment_id,role,user_id,levels,score,note,locked_at) "
                            "values(?, 'Moderatör', ?, ?, ?, ?, current_timestamp)",
                            (eid, g.user["id"], json.dumps(levels), sc,
                             request.form.get("note", "").strip()[:600]))
            except sqlite3.IntegrityError:
                flash("Bu projeyi az önce başka bir hakem aldı.")
                return redirect(back)
            dbm.log(g.d, g.user["id"], "hakem kör görüşü", f"{eid}: {sc}")
            return redirect(back)
        if request.form.get("act") == "decide":
            if not mod or mod["user_id"] != g.user["id"]:
                abort(403)
            reason = request.form.get("reason", "").strip()[:1200]
            try:
                final = round(float(request.form["final"].replace(",", ".")), 1)
                if not 0 <= final <= 100:
                    raise ValueError
            except (KeyError, ValueError):
                flash("Nihai not 0–100 arasında bir sayı olmalı.")
                return redirect(back)
            if not reason:
                flash("Gerekçe yazmanız gerekiyor.")
                return redirect(back)
            try:
                g.d.execute("insert into decisions(enrollment_id,user_id,final,reason) values(?,?,?,?)",
                            (eid, g.user["id"], final, reason))
            except sqlite3.IntegrityError:
                flash("Bu proje için karar zaten kaydedilmiş.")
                return redirect(back)
            dbm.log(g.d, g.user["id"], "hakem kararı", f"{eid}: {final}")
            flash("Karar kaydedildi.")
            return redirect(back)
        abort(400)

    @app.errorhandler(413)
    def too_big(e):
        return render_template("message.html", title="Dosya çok büyük",
                               text=f"Tek seferde en çok {os.getenv('MODULUS_MAX_MB', '100')} MB yüklenebilir. "
                                    "Paftaları PDF olarak sıkıştırın ya da birkaç dosyaya bölün."), 413

    @app.errorhandler(400)
    def badrequest(e):
        return render_template("message.html", title="İstek tamamlanamadı",
                               text=getattr(e, "description", "") or "Sayfayı yenileyip tekrar deneyin."), 400

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("message.html", title="Yetkiniz yok",
                               text="Bu sayfayı görüntüleme yetkiniz bulunmuyor."), 403

    @app.errorhandler(404)
    def notfound(e):
        return render_template("message.html", title="Bulunamadı", text="Aradığınız sayfa yok."), 404

    return app
