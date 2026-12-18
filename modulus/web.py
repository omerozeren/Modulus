"""Web arayüzü (Flask)."""
from __future__ import annotations

import csv
import hashlib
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
from xml.etree.ElementTree import ParseError

from flask import (Flask, Response, abort, flash, g, jsonify, redirect, render_template, request,
                   send_file, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from . import db as dbm
from . import files as fs
from . import evidence, jury, miak, rules, service, coursepdf
from . import sheet as sheetmod
from . import xlsx

BASE = Path(__file__).resolve().parent.parent


ROLE_LABEL = service.ROLE_NAMES  # "Dış 1" → "Bağımsız jüri 1" (veritabanındaki rol adları değişmez)


def fmt_score(v) -> str:
    """Puan gösterimi: tek ondalık, yarım yukarı (rules.r1); 81.25 → 81.3, 75.0 → 75."""
    if v is None:
        return "–"
    return f"{rules.r1(v):g}"


def fmt_level(v) -> str:
    """Düzey gösterimi: tam sayıysa 3, fiziksel jüri ortalamasıysa 2.67."""
    if v is None:
        return "–"
    return f"{v:g}" if float(v).is_integer() else f"{v:.2f}".rstrip("0")


def attachment(name: str) -> str:
    """İndirme başlığı. RFC 5987: Türkçe karakterli ve '–' içeren dönem adları için yüzde kodlaması gerekir."""
    from urllib.parse import quote
    return f"attachment; filename*=UTF-8''{quote(name)}"
STUDIOS = json.loads((Path(__file__).with_name("studios.json")).read_text(encoding="utf-8"))
STUDIO_KEYS = list(STUDIOS)


def create_app(data_dir: Path, demo: bool = False, *, pilot: bool = False) -> Flask:
    if pilot and demo:
        raise ValueError("Pilot ile deneme kipi birlikte kullanılamaz.")
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "modulus.db"
    new_pilot = pilot and not db_path.exists() and not (data_dir / dbm.SETUP_FILE).exists()
    dbm.init(db_path)
    if new_pilot:
        # Yalnızca yeni veritabanına yaz. Mevcut kurulumların parolasını ve kayıtlarını koru.
        d = dbm.connect(db_path)
        try:
            d.execute("insert into users(username,name,role,pw_hash,must_change) "
                      "select 'admin','Sistem Yöneticisi','admin',?,1 where not exists(select 1 from users)",
                      (generate_password_hash(dbm.LEGACY_ADMIN_PASSWORD, method=service.HASH),))
            d.commit()
        finally:
            d.close()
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
    app.jinja_env.filters["r1"] = fmt_score
    app.config["DATA"] = data_dir
    # Yeni veritabanında sayısal kimlikler başa döner. Eski tarayıcı taslaklarını buraya taşımayalım.
    app.jinja_env.globals["instance_id"] = hashlib.sha256(app.secret_key.encode()).hexdigest()[:24]
    if not demo:
        app.config["INITIAL_PASSWORD"] = dbm.flag_legacy_admin(db_path)
        if not dbm.has_admin(db_path):
            app.config["SETUP_CODE"] = dbm.setup_code(data_dir)
    attempts: dict[str, list[float]] = {}

    @app.before_request
    def before():
        g.d = dbm.connect(db_path)
        g.user = None
        g.mode = None
        uid = session.get("uid")
        if uid:
            u = g.d.execute("select * from users where id=? and active=1", (uid,)).fetchone()
            if u and u["version"] == session.get("ver"):
                g.user = u
                g.modes = service.login_modes(g.d, u)
                if session.get("mode") not in g.modes:
                    # Eski oturum ya da yetkisi kalkmış giriş türü (ör. koordinatörlük devredildi).
                    session["mode"] = service.default_mode(g.d, u)
                g.mode = session["mode"]
            else:
                session.clear()
        session.setdefault("csrf", secrets.token_urlsafe(24))
        if request.method == "POST" and request.form.get("csrf") != session["csrf"]:
            abort(400, "Oturum süresi doldu. Sayfayı yenileyip tekrar deneyin.")
        # Aynı kişi başka girişlerde yürütücü veya hakem olabilir. Komisyon ekranını ayrı tut.
        if g.mode == "miak" and request.endpoint not in (
                "home", "miak_queue", "miak_review", "switch_mode", "change_password",
                "login", "logout", "health", "static", None):
            abort(403)
        if g.user and g.user["must_change"] and not demo and request.endpoint not in ("change_password", "logout",
                                                                                     "static", "health"):
            flash("İlk girişte devam etmek için başlangıç parolanızı değiştirin.")
            return redirect(url_for("change_password"))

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
                "can_review_miak": g.get("mode") in ("genel", "miak"),
                "ROLE_LABEL": ROLE_LABEL, "is_sys": bool(u and u["role"] == "admin"),
                "my_studios": sorted(my_studios(), key=miak._roman) if u else [],
                "mode": g.get("mode"), "mode_label": service.mode_label(g.get("mode")),
                "modes": [(m, service.mode_label(m)) for m in g.get("modes", [])] if u else [],
                "can_accounts": bool(u and (is_sys() or is_genel() or my_studios())),
                "is_genel": is_genel(), "can_reports": bool(u and (is_sys() or is_genel())),
                "mode_name": service.mode_label, "sheet_drafts": g.get("sheet_drafts") or {},
                "new_creds": g.get("new_creds") or []}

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
            # Koordinatör yetkisi yalnızca o stüdyonun koordinatör girişiyle kullanılır.
            m = g.get("mode") or ""
            g.studios = ({m[6:]} & service.coordinated_studios(g.d, g.user["id"])) if m.startswith("coord:") else set()
        return g.studios

    def is_genel() -> bool:
        """Genel koordinatör stüdyoları izler, raporlar ve MiAK eşlemeleri hakkında karar verir."""
        return bool(g.get("user") and g.get("mode") == "genel")

    def can_manage(c) -> bool:
        return is_sys() or c["studio"] in my_studios()

    def can_view(c) -> bool:
        return can_manage(c) or is_genel()

    def viewed_course(cid):
        """Yönetici, stüdyonun koordinatörü ya da genel koordinatör (salt izleme) değilse 403."""
        c = course_or_404(cid)
        if not can_view(c):
            abort(403)
        return c

    def report_required(f):
        """Sistem yöneticisi ya da genel koordinatör."""
        @wraps(f)
        def w(*a, **k):
            if not g.user:
                return redirect(url_for("login", next=request.path))
            if not (is_sys() or is_genel()):
                abort(403)
            return f(*a, **k)
        return w

    def managed_course(cid):
        """Sistem yöneticisi ya da stüdyonun koordinatörü değilse 403."""
        c = course_or_404(cid)
        if not can_manage(c):
            abort(403)
        return c

    def staff_required(f):
        """Sistem yöneticisi, genel koordinatör ya da stüdyo koordinatörü (koordinatör girişiyle)."""
        @wraps(f)
        def w(*a, **k):
            if not g.user:
                return redirect(url_for("login", next=request.path))
            if not (is_sys() or is_genel() or my_studios()):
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

    def login_required(role=None, mode=None):
        """role: kullanıcı rolü (ör. 'admin'); mode: gereken giriş türü ('yurutucu', 'hakem')."""
        def deco(f):
            @wraps(f)
            def w(*a, **k):
                if not g.user:
                    return redirect(url_for("login", next=request.path))
                if role and g.user["role"] != role:
                    abort(403)
                if mode and g.mode != mode:
                    text = f"Bu sayfa {service.mode_label(mode).lower()} girişine özeldir."
                    text += (" Üst menüden giriş türünü değiştirebilirsiniz." if mode in g.modes
                             else " Hesabınızın bu giriş türüne yetkisi yok.")
                    return render_template("message.html", title="Giriş türü uygun değil", text=text), 403
                return f(*a, **k)
            return w
        return deco

    def sheet_rows(field="rows"):
        """Tablo bileşeninin gönderdiği satırlar (JSON). Bozuk veri 400."""
        try:
            rows = json.loads(request.form.get(field) or "[]")
        except ValueError:
            abort(400)
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            abort(400)
        if len(rows) > sheetmod.MAX_ROWS:
            abort(413)
        return [{k: ("" if v is None else v) if k == "remove" else str(v if v is not None else "")[:300]
                 for k, v in r.items()} for r in rows]

    def keep_failed(key, rows, results):
        """Kaydedilemeyen satırlar tabloda, hata iletileriyle birlikte yeniden gösterilir (veri kaybolmaz)."""
        failed = [{**r, "_res": x} for r, x in zip(rows, results) if x["status"] == "hata"]
        g.sheet_drafts = {**(g.get("sheet_drafts") or {}), key: failed}
        return failed

    app.jinja_env.globals["SHEET_KINDS"] = sheetmod.KINDS

    @app.template_global()
    def with_drafts(existing, drafts):
        """Kayıtlı satırlar + kaydedilemeyen taslaklar: taslak kayıtlı bir satıra aitse onun yerine geçer."""
        by_id = {str(r.get("id")): r for r in drafts or [] if r.get("id")}
        out = [{**r, **by_id[str(r["id"])], "id": r["id"], "locked": r.get("locked")} if str(r.get("id")) in by_id else r
               for r in existing or []]
        return out + [r for r in drafts or [] if not r.get("id")]

    def sheet_flash(results, what):
        from collections import Counter
        n = Counter(x["status"] for x in results)
        parts = [f"{n['yeni'] + n['uyari']} {what} eklendi" if n["yeni"] + n["uyari"] else "",
                 f"{n['tamam']} kayıt tamamlandı" if n["tamam"] else "",
                 f"{n['cikar']} kayıt çıkarıldı" if n["cikar"] else "",
                 f"{n['hata']} satır kaydedilemedi; tabloda işaretli, düzeltip yeniden kaydedin" if n["hata"] else ""]
        flash(". ".join(x for x in parts if x) + "." if any(parts) else "Değişiklik yok.")
        warns = [x["msg"] for x in results if x["status"] == "uyari"]
        if warns:
            flash(f"{len(warns)} uyarı: " + " · ".join(warns[:3]) + (" …" if len(warns) > 3 else ""))

    def course_or_404(cid):
        c = g.d.execute("select * from courses where id=?", (cid,)).fetchone()
        if not c:
            abort(404)
        return c

    def ensure_open(c):
        if c["closed"]:
            flash("Bu dönem kapatıldı; değişiklik yapılamaz.")
            abort(redirect(request.referrer or url_for("home")))

    def template_rubric(studio: str, labels: list[str]) -> list[list[str]]:
        """Stüdyo şablonundaki 0–4 düzey açıklamaları; adı şablondakiyle aynı olan ölçütler için."""
        tpl = STUDIOS.get(studio) or {}
        tl, tr = tpl.get("labels", []), tpl.get("rubric", [])
        return [tr[i] if i < len(tl) and i < len(tr) and lab.strip() == tl[i] else [] for i, lab in enumerate(labels)]

    def full_criteria(c) -> dict:
        """Ölçütler + düzey açıklamaları + stüdyo asgari yeterliliği. Açıklamaları olmayan eski dönemler için
        stüdyo şablonundaki metinler (ölçüt adı aynıysa) kullanılır."""
        crit = dbm.criteria(c)
        n = len(crit["labels"])
        rub = list(crit.get("rubric") or [])[:n]
        rub += [[]] * (n - len(rub))
        tpl = template_rubric(c["studio"], crit["labels"])
        crit["rubric"] = [r or tpl[i] for i, r in enumerate(rub)]
        tpl_s = STUDIOS.get(c["studio"]) or {}
        if not crit.get("minimum"):
            crit["minimum"] = tpl_s.get("minimum", "")
        ev = list(crit.get("evidence") or [])[:n]
        ev += [""] * (n - len(ev))
        tl, te = tpl_s.get("labels", []), tpl_s.get("evidence", [])
        crit["evidence"] = [x or (te[i] if i < len(tl) and i < len(te) and crit["labels"][i] == tl[i] else "")
                            for i, x in enumerate(ev)]
        crit["aim"], crit["outcomes"] = tpl_s.get("aim", ""), tpl_s.get("outcomes", [])
        return crit

    def calc_text(c) -> str:
        if c["calc"] == "v1":
            return ("Hesap kuralı v1 (v0.4 dönemi): final = üç görüşün eşit ortalaması; bu dönem için korunur.")
        return ("Hesap kuralı v2: final = fiziksel jüri %50 + bağımsız jüri 1 %25 + bağımsız jüri 2 %25; "
                "tek ondalık, yarım yukarı yuvarlama.")

    def benchmark() -> float:
        r = g.d.execute("select value from meta where key='miak_benchmark'").fetchone()
        return float(r[0]) if r else miak.DEFAULT_BENCHMARK

    def miak_report_data(term, bench):
        """Aynı dönem ve onay filtresi hem ekranda hem indirmede geçerli."""
        courses = g.d.execute("select c.*, h.action, h.actor_name, h.at, h.reason from courses c "
                              "left join miak_current h on h.course_id=c.id order by c.created_at,c.id").fetchall()
        selected = [c for c in courses if not term or c["term"] == term]
        approved, improvements = [], []
        for c in selected:
            if c["action"] != "approve" or blind_pending(c):
                continue
            crit = dbm.criteria(c)
            results = service.course_results(g.d, c)
            approved.append((c, crit, results))
            notes, _ = service.improvement_notes(g.d, c)
            for code, r in miak.course_report(crit, results, bench).items():
                if r["ok"] is False or code in notes:
                    improvements.append((c, code, r, notes.get(code)))
        used, mrows = miak.matrix(approved)
        external = evidence.curriculum(g.d, term)
        for r in external:
            label = f"{r['term']} · {r['code']} · {r['title']} ({r['kind']})"
            mrows.append((label, set(r["outcomes"].split(", "))))
        if external:
            used = list(miak.OUTCOMES)
        return dict(rows=miak.program_report(approved, bench), bench=bench, miak=miak, term=term,
                    terms=sorted({c["term"] for c in courses} | {r[0] for r in g.d.execute(
                        "select distinct term from miak_curriculum")}), external=external,
                    used=used, mrows=mrows, selected=selected,
                    improvements=improvements)

    @app.get("/saglik")
    def health():
        g.d.execute("select 1").fetchone()
        return {"durum": "çalışıyor"}

    # ------------------------------------------------------------------ giriş
    @app.route("/ilk-kurulum", methods=["GET", "POST"])
    def first_run():
        """İlk sistem yöneticisi: sunucunun veri klasöründeki tek kullanımlık kurulum koduyla oluşturulur."""
        if g.d.execute("select 1 from users where role='admin'").fetchone():
            return redirect(url_for("login"))
        if request.method == "POST":
            f = request.form
            name, username, pw = f.get("name", "").strip(), f.get("username", "").strip().lower(), f.get("password", "")
            code = dbm.setup_code(data_dir, create=False)
            key = "setup:" + (request.remote_addr or "?")
            now = time.time()
            attempts[key] = [t for t in attempts.get(key, []) if now - t < 900]
            if len(attempts[key]) >= 5:
                flash("Çok sayıda hatalı deneme. 15 dakika sonra tekrar deneyin.")
            elif not code or not secrets.compare_digest(f.get("code", "").strip().upper(), code):
                attempts[key].append(now)
                flash(f"Kurulum kodu hatalı. Kod sunucudaki veri klasöründe {dbm.SETUP_FILE} dosyasındadır.")
            elif not name or not username or len(pw) < 12 or pw != f.get("again"):
                flash("Ad, kullanıcı adı ve en az 12 karakterlik aynı parolayı iki kez yazın.")
            else:
                # Yalnızca hiç sistem yöneticisi yoksa: aynı anda iki kişi denerse ilk gelen olur.
                n = g.d.execute("insert into users(username,name,role,pw_hash) select ?,?,'admin',? "
                                "where not exists(select 1 from users where role='admin')",
                                (username, name, generate_password_hash(pw, method=service.HASH))).rowcount
                if not n:
                    return redirect(url_for("login"))
                try:
                    (data_dir / dbm.SETUP_FILE).unlink()  # kod tek kullanımlıktır
                except OSError:
                    pass
                dbm.log(g.d, None, "sistem yöneticisi oluşturuldu", username)
                flash("Sistem yöneticisi hesabı oluşturuldu. Giriş yapıp koordinatörleri tanımlayın.")
                return redirect(url_for("login"))
        return render_template("first.html", setup_file=dbm.SETUP_FILE)

    @app.route("/giris", methods=["GET", "POST"])
    def login():
        if not g.d.execute("select 1 from users where role='admin'").fetchone():
            return redirect(url_for("first_run"))
        users = g.d.execute("select id,name,role from users where active=1 order by role, name").fetchall() if demo else []
        login_types = [("admin", "Yönetici girişi"), ("genel", "Genel koordinatör girişi")] + \
            [(f"coord:{s}", f"Stüdyo {s} koordinatör girişi") for s in STUDIO_KEYS] + \
            [("yurutucu", "Yürütücü girişi"), ("hakem", "Hakem girişi")]
        if g.d.execute("select 1 from users where active=1 and miak_member=1").fetchone():
            login_types.insert(2, ("miak", "MiAK komisyonu girişi"))
        if not g.d.execute("select 1 from users where active=1 and role='teacher'").fetchone():
            login_types = login_types[:1]

        def page():
            return render_template("login.html", users=users, coord_of=coord_map(), login_types=login_types,
                                   chosen="admin" if len(login_types) == 1 else request.form.get("mode", ""),
                                   genel=service.general_coordinator(g.d))
        if request.method == "POST":
            f = request.form
            key = request.remote_addr or "?"
            now = time.time()
            attempts[key] = [t for t in attempts.get(key, []) if now - t < 300]
            if len(attempts[key]) >= 10:
                flash("Çok sayıda hatalı deneme. Beş dakika sonra tekrar deneyin.")
                return page()
            if demo:
                u = g.d.execute("select * from users where id=? and active=1", (f.get("uid"),)).fetchone()
                ok = u is not None
            else:
                u = g.d.execute("select * from users where username=? and active=1",
                                (f.get("username", "").strip().lower(),)).fetchone()
                ok = bool(u and u["pw_hash"] and check_password_hash(u["pw_hash"], f.get("password", "")))
            mode = f.get("mode", "")
            modes = service.login_modes(g.d, u) if ok else []
            if not ok:
                attempts[key].append(now)
                flash("Kullanıcı adı veya parola hatalı.")
            elif mode and mode not in modes:
                flash(f"Bu hesapla {dict(login_types).get(mode, 'bu giriş türüyle').lower()} yapılamaz. "
                      f"Hesabınızın giriş türleri: {', '.join(service.mode_label(m) for m in modes) or 'yok'}.")
            elif not modes:
                flash("Bu hesabın kullanabileceği bir giriş türü yok.")
            else:
                g.d.execute("update users set last_login=current_timestamp where id=?", (u["id"],))
                session.clear()
                session.permanent = True
                session.update(uid=u["id"], ver=u["version"], csrf=secrets.token_urlsafe(24),
                               mode=mode or service.default_mode(g.d, u))
                nxt = request.args.get("next", "")
                return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("home"))
        return page()

    @app.post("/giris-turu")
    @login_required()
    def switch_mode():
        """Parola sormadan, hesabın yetkili olduğu başka bir giriş türüne geçer."""
        mode = request.form.get("mode", "")
        if mode not in g.modes:
            abort(403)
        session["mode"] = mode
        flash(f"{service.mode_label(mode)} olarak devam ediyorsunuz.")
        return redirect(url_for("home"))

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
                if not demo and check_password_hash(g.user["pw_hash"] or "", f["new"]):
                    flash("Yeni parola eskisiyle aynı olamaz.")
                    return render_template("password.html")
                g.d.execute("update users set pw_hash=?, version=version+1, must_change=0 where id=?",
                            (generate_password_hash(f["new"], method=service.HASH), g.user["id"]))
                session["ver"] = g.user["version"] + 1
                flash("Parolanız değişti.")
                return redirect(url_for("home"))
        return render_template("password.html")

    # ------------------------------------------------------------------ ana sayfa
    @app.route("/")
    @login_required()
    def home():
        if g.mode == "miak":
            return redirect(url_for("miak_queue"))
        states = {}
        if my_studios():
            states = {r["course_id"]: miak.STATES[r["action"]] for r in
                      g.d.execute("select course_id,action from miak_current")}
        tasks = [] if g.mode == "admin" else service.pending_summary(g.d, g.user["id"], g.modes)
        if g.mode == "admin":
            courses = g.d.execute("select * from courses order by created_at desc, id desc").fetchall()
            cards = []
            for c in courses:
                s = service.summary(service.course_results(g.d, c), c["pass_mark"])
                cards.append((c, s))
            return render_template("admin_home.html", cards=cards, coords=service.coordinators(g.d), miak_states=states)
        if g.mode == "genel":
            return redirect(url_for("overview"))
        uid = g.user["id"]
        coord_cards = []
        if my_studios():
            marks = ",".join("?" * len(my_studios()))
            for c in g.d.execute(f"select * from courses where studio in ({marks}) order by created_at desc, id desc",
                                 tuple(my_studios())):
                s = service.summary(service.course_results(g.d, c), c["pass_mark"]) if not blind_pending(c) else None
                coord_cards.append((c, s))
        # Koordinatör girişinde yalnızca stüdyo yönetimi; yürütücü ve hakem girişlerinde kendi görevleri.
        rows = []
        if g.mode == "hakem":
            rows = g.d.execute("select c.* from courses c join moderators m on m.course_id=c.id where m.user_id=? "
                               "order by c.created_at desc, c.id desc", (uid,)).fetchall()
        elif g.mode == "yurutucu":
            rows = g.d.execute("select distinct c.* from courses c where c.id in (select gr.course_id from groups gr "
                               "join group_teachers gt on gt.group_id=gr.id where gt.user_id=?) or c.id in "
                               "(select e.course_id from reviews r join enrollments e on e.id=r.enrollment_id "
                               "where r.user_id=? and r.role in ('Dış 1','Dış 2')) "
                               "order by c.created_at desc, c.id desc", (uid, uid)).fetchall()
        cards = []
        for c in rows:
            grp = dbm.teacher_group(g.d, c["id"], uid)
            if g.mode == "hakem":
                items = service.moderation_items(g.d, c, uid)
                cards.append({"c": c, "group": None, "is_mod": True,
                              "todo": sum(1 for it in items if it["status"] == "Hakemde")})
                continue
            todo = g.d.execute(
                "select count(*) from reviews r join enrollments e on e.id=r.enrollment_id "
                "where e.course_id=? and e.absent=0 and r.locked_at is null and "
                "((r.role='Ekip' and e.group_id=?) or (r.role in ('Dış 1','Dış 2') and r.user_id=?))",
                (c["id"], grp["id"] if grp else -1, uid)).fetchone()[0]
            cards.append({"c": c, "group": grp, "todo": todo, "is_mod": False})
        return render_template("teacher_home.html", cards=cards, coord_cards=coord_cards, tasks=tasks, miak_states=states)

    # ------------------------------------------------------------------ genel koordinatör
    @app.get("/genel")
    @report_required
    def overview():
        """Sekiz stüdyonun durumu, dönem karşılaştırması, kritik eksikler, hakem kararları, puan farklılıkları."""
        rows = []
        decisions = []
        for c in g.d.execute("select * from courses order by studio, created_at, id").fetchall():
            hidden = blind_pending(c)
            res = service.course_results(g.d, c)
            crit = dbm.criteria(c)
            s = service.summary(res, c["pass_mark"])
            done = [it for it in res if it["status"] not in ("Eksik", "Devamsız")]
            spreads = [max(o["score"] for o in it["opinions"]) - min(o["score"] for o in it["opinions"]) for it in done]
            crit_low = sum(1 for it in done if any(min(o["levels"][i] for o in it["opinions"]) < 2
                                                   for i in crit["critical"]))
            rows.append({"c": c, "s": s, "hidden": hidden, "spread": rules.r1(sum(spreads) / len(spreads)) if spreads else None,
                         "big": sum(1 for x in spreads if c["diff_threshold"] and x >= c["diff_threshold"]),
                         "crit_low": crit_low, "unassigned": sum(it["unassigned"] for it in res)})
            if not hidden:
                for it in res:
                    if it["decision"]:
                        decisions.append((c, it))
        studios = sorted({r["c"]["studio"] for r in rows} | set(STUDIO_KEYS), key=miak._roman)
        conflicts = g.d.execute(
            "select number, min(term) term, group_concat(studio, ', ') studios from term_projects "
            "group by term_key, number having count(*)>1 order by term, number").fetchall()
        return render_template("overview.html", rows=rows, decisions=decisions[-50:], studios=studios,
                               conflicts=conflicts,
                               coords=service.coordinators(g.d),
                               tasks=service.pending_summary(g.d, g.user["id"], g.modes) if not is_sys() else [])

    # ------------------------------------------------------------------ yeni stüdyo
    @app.route("/yeni", methods=["GET", "POST"])
    @staff_required
    def new_course():
        def setup_people():
            """Kurulum tablosunda seçilebilecek kayıtlı yürütücüler: aynı kişi için ikinci hesap açılmasın."""
            return [{"name": u["name"], "email": u["email"] or "", "username": u["username"]} for u in g.d.execute(
                "select name, email, username from users where role='teacher' and active=1 and kind<>'hakem' "
                "order by name")]

        f = request.form
        allowed = {k: v for k, v in STUDIOS.items() if k in my_studios()}
        if request.method == "POST":
            if f.get("studio", "") not in allowed:
                abort(403)  # koordinatör yalnızca kendi stüdyosunu kurar
            n = int(f.get("n", 7))
            crit = {"topic": f.get("topic", ""), "labels": [f.get(f"label{i}", "") for i in range(n)],
                    "weights": [f.get(f"w{i}", "0") or "0" for i in range(n)],
                    "desc": [f.get(f"desc{i}", "") for i in range(n)],
                    "critical": [i for i in range(n) if f.get(f"crit{i}")],
                    "minimum": f.get("minimum", "")}
            tpl = STUDIOS.get(f.get("studio", ""))
            if tpl and [s.strip() for s in crit["labels"]] == tpl["labels"]:
                crit["miak"] = tpl.get("miak")  # şablon ölçütleri değişmediyse önerilen MiAK eşlemesi gelir
            crit["rubric"] = template_rubric(f.get("studio", ""), crit["labels"])
            tpl_s = STUDIOS.get(f.get("studio", "")) or {}
            crit["evidence"] = [tpl_s.get("evidence", [""] * n)[i] if i < len(tpl_s.get("labels", [])) and
                                crit["labels"][i].strip() == tpl_s["labels"][i] else "" for i in range(n)]
            tables = "people_rows" in f  # Excel mantığında tablolar (eski metin kutuları da desteklenir)
            people_rows = sheet_rows("people_rows") if tables else None
            student_rows = sheet_rows("students_rows") if tables else None
            drafts = {"people": people_rows or [], "students": student_rows or []}
            try:
                if tables:
                    # Satır hataları önce işaretlenir; hiçbir şey kaydedilmez, tablolar girilen hâliyle geri gelir.
                    pc = sheetmod.validate(people_rows, "teachers_group")
                    codes = {r.get("group", "").strip() for r in people_rows if r.get("group", "").strip()}
                    sc = sheetmod.validate(student_rows, "students_group", codes)
                    term = " ".join(f.get("term", "").split())[:60]
                    prior = service.term_projects(g.d, term)
                    for r, check in zip(student_rows, sc):
                        number = sheetmod.clean(r.get("number", ""))
                        previous = prior.get(number.casefold())
                        if previous:
                            check["errors"]["number"] = service.project_error(number, previous)
                    for key, rows, chk in (("people", people_rows, pc), ("students", student_rows, sc)):
                        drafts[key] = [{**r, "_res": {"status": "hata", "msg": "; ".join(x["errors"].values()),
                                                      "errors": x["errors"]}} if x["errors"] else r
                                       for r, x in zip(rows, chk)]
                    if any(x["errors"] for x in pc + sc):
                        raise ValueError("Tablolarda işaretli hücreleri düzeltin; girdiğiniz bilgiler korunuyor.")
                cid, creds = service.create_course(
                    g.d, term=f.get("term", ""), studio=f.get("studio", "III"), crit=crit,
                    pass_mark=float(f.get("pass_mark") or 50),
                    diff_threshold=float(f.get("diff") if f.get("diff", "") != "" else rules.DEFAULT_DIFF),
                    vize_weight=float(f.get("vize_weight") or 40), final_min=float(f.get("final_min") or 35),
                    people=f.get("people", ""), students=f.get("students", ""), actor=g.user["id"],
                    submission_url=f.get("submission_url", ""), demo=demo, distribute_now=False,
                    people_rows=people_rows, student_rows=student_rows)
            except (ValueError, KeyError) as ex:
                g.d.rollback()
                flash(str(ex))
                return render_template("new_course.html", studios=allowed, form=f, drafts=drafts, people=setup_people()), 422
            if creds:
                return render_template("credentials.html", creds=creds, cid=cid)
            flash("Stüdyo oluşturuldu. Bağımsız jüri dağıtımını aşağıdaki ön izlemeden onaylayın.")
            return redirect(url_for("course", cid=cid) + "#dagitim")
        return render_template("new_course.html", studios=allowed, form={}, drafts={"people": [], "students": []},
                               people=setup_people())

    # ------------------------------------------------------------------ koordinatör
    @app.route("/studyo/<int:cid>")
    @login_required()
    def course(cid):
        c = viewed_course(cid)
        manage = can_manage(c)
        if manage and not c["closed"]:
            service.assign_moderators(g.d, c)
        results = service.course_results(g.d, c)
        crit = full_criteria(c)
        rep = rules.rater_report(service.rater_rows(results))
        names = dict(g.d.execute("select id,name from users"))
        groups = g.d.execute("select * from groups where course_id=? order by id", (cid,)).fetchall()
        gteachers = {gr["id"]: g.d.execute("select u.* from group_teachers gt join users u on u.id=gt.user_id "
                                           "where gt.group_id=? order by u.name", (gr["id"],)).fetchall() for gr in groups}
        teachers = {k: [u["name"] for u in v] for k, v in gteachers.items()}
        mods = g.d.execute("select u.* from moderators m join users u on u.id=m.user_id where course_id=?",
                           (cid,)).fetchall()
        coord = service.coordinators(g.d).get(c["studio"])
        active = g.d.execute("select * from users where role='teacher' and active=1 order by name").fetchall()
        in_course = {u["id"] for v in gteachers.values() for u in v}
        all_users = [u for u in active if not coord or u["id"] != coord["id"]]  # koordinatör kendi stüdyosunda hakem olamaz
        pool = service.external_pool(g.d, cid)
        pool_ids = {u["id"] for u in pool}
        ext_candidates = [u for u in active if u["kind"] != "hakem" and u["id"] not in in_course and u["id"] not in pool_ids]
        no_mod = {it["e"]["id"] for it in results if it["status"] == "Hakemde" and "Moderatör" not in it["ops"]}
        plan = service.distribute(g.d, cid, g.user["id"], dry=True) if manage and not c["closed"] else None
        flt = request.args.get("durum", "")
        shown = [r for r in results if not flt or r["status"] == flt]
        crit.setdefault("miak", [[] for _ in crit["labels"]])
        history = miak.history(g.d, cid)
        applicant = history[0]["actor_id"] if history and history[0]["action"] == "submit" else g.user["id"]
        reviewer = g.d.execute("select 1 from users where active=1 and role='teacher' and id<>? "
                               "and (miak_member=1 or id=?) limit 1",
                               (applicant, service.general_coordinator(g.d))).fetchone()
        notes, prev_notes = service.improvement_notes(g.d, c)
        prior = {}
        if prev_notes:
            prev = course_or_404(next(iter(prev_notes.values()))["course_id"])
            last_prev = miak.current(g.d, prev["id"])
            if last_prev and last_prev["action"] == "approve" and not blind_pending(prev):
                prior = miak.course_report(dbm.criteria(prev), service.course_results(g.d, prev))
        return render_template("course.html", c=c, crit=crit, results=shown, all_results=results, prior=prior,
                               history=history, last=history[0] if history else None, has_reviewer=bool(reviewer),
                               miak=miak, miak_rep=miak.course_report(crit, results, benchmark()),
                               miak_warn=miak.mapping_warning(crit), bench=benchmark(),
                               guest_rows=service.guest_report(g.d, c, results), coord=coord,
                               blind=blind_pending(c), manage=manage,
                               s=service.summary(results, c["pass_mark"]), rep=rep, names=names,
                               groups=groups, teachers=teachers, gteachers=gteachers, mods=mods, all_users=all_users,
                               assignable=[u for u in active if u["id"] not in in_course and u["kind"] != "hakem"],
                               pool=pool, ext_candidates=ext_candidates, plan=plan,
                               reopens=service.reopen_history(g.d, cid), notes=notes, prev_notes=prev_notes,
                               locked=dbm.course_has_scores(g.d, cid), flt=flt,
                               issues=service.close_issues(g.d, c, results) if not c["closed"] else [],
                               rater_list=sorted(rep["raters"].items(), key=lambda kv: -kv[1]["dev"]),
                               no_mod=no_mod,
                               people=[{"name": u["name"], "email": u["email"] or "", "username": u["username"]}
                                       for u in active if u["kind"] != "hakem"],
                               units_text="\n".join(k.replace("+", ",") for k in service.units(g.d, cid) if "+" in k))

    @app.post("/tablo/cozumle")
    @login_required()
    def sheet_parse():
        """Excel'den yapıştırılan metni ya da yüklenen .xlsx/.csv dosyasını tabloya çevirir: başlık ve sütun
        tahmini, ad+soyad birleştirme, boş satır temizliği, mükerrer ve hatalı hücre denetimi. Hiçbir şey kaydetmez."""
        f = request.form
        kind = f.get("kind", "")
        if kind not in sheetmod.KINDS:
            abort(400)
        try:
            if "file" in request.files:
                up = request.files["file"]
                data = up.read(10 * 1024 * 1024 + 1)
                if len(data) > 10 * 1024 * 1024:
                    raise ValueError("Dosya 10 MB'tan büyük.")
                grid = xlsx.read_file(up.filename or "", data)
            elif f.get("grid"):
                grid = json.loads(f["grid"])
                if not isinstance(grid, list):
                    raise ValueError("Tablo okunamadı.")
            else:
                grid = sheetmod.parse_text(f.get("text", ""))
            roles = json.loads(f["roles"]) if f.get("roles") else None
            header = {"1": True, "0": False}.get(f.get("header", ""))
            res = sheetmod.from_grid(grid, kind, roles, header)
            groups = json.loads(f.get("groups") or "null")
        except (ValueError, TypeError) as ex:
            return jsonify(error=str(ex) or "Tablo okunamadı."), 400
        res["checks"] = sheetmod.validate(res["rows"], kind, set(groups) if isinstance(groups, list) else None)
        return jsonify(res)

    @app.post("/studyo/<int:cid>/islem")
    @login_required()
    def course_action(cid):
        f, act = request.form, request.form.get("act")
        if act in ("miak_map", "miak_submit", "miak_withdraw", "criteria"):
            # Aynı anda gelen formların aynı sürümü değiştirmesini engelle.
            g.d.execute("begin immediate")
        c = course_or_404(cid)
        if act == "note" and can_view(c):
            ensure_not_blind(c)
            # MiAK iyileştirme notu: koordinatör, genel koordinatör ya da yönetici; notlar değiştirilmez.
            code, text = f.get("code", ""), " ".join(f.get("note", "").split())[:600]
            if code not in miak.OUTCOMES:
                abort(400)
            if text:
                g.d.execute("insert or replace into improvement_notes(course_id,code,note,user_id,owner,due,proof) "
                            "values(?,?,?,?,?,?,?)", (cid, code, text, g.user["id"], f.get("owner", "").strip()[:100],
                                                       f.get("due", "")[:10], f.get("proof", "").strip()[:300]))
            else:
                g.d.execute("delete from improvement_notes where course_id=? and code=?", (cid, code))
            dbm.log(g.d, g.user["id"], "MiAK iyileştirme notu", f"{cid} {code}")
            flash("İyileştirme notu kaydedildi; aynı stüdyonun sonraki döneminde gösterilir.")
            return redirect(url_for("course", cid=cid) + "#miak")
        if not can_manage(c):
            abort(403)
        if act == "reopen":
            if not is_sys():
                abort(403)  # kapanmış dönemi yalnızca sistem yöneticisi yeniden açar
            g.d.execute("update courses set closed=0 where id=?", (cid,))
            dbm.log(g.d, g.user["id"], "dönem yeniden açıldı", str(cid))
            flash("Dönem yeniden açıldı.")
            return redirect(url_for("course", cid=cid))
        if act in ("miak_map", "miak_submit", "miak_withdraw"):
            action = {"miak_map": "save", "miak_submit": "submit", "miak_withdraw": "withdraw"}[act]
            mapping = [f.getlist(f"miak{i}") for i in range(len(dbm.criteria(c)["labels"]))]
            try:
                miak.change(g.d, c, g.user, g.mode, action, f.get("revision", type=int),
                            mapping=mapping, reason=f.get("reason", ""), partial=f.get("partial") == "1")
            except ValueError as ex:
                g.d.rollback()
                flash(str(ex))
                return redirect(url_for("course", cid=cid) + "#miak")
            flash({"save": "MiAK yeterlilik eşlemesi kaydedildi. Taslak henüz onaya gönderilmedi.",
                   "submit": "Eşleme akademik onaya gönderildi.",
                   "withdraw": "Başvuru geri çekildi. Eşlemeyi düzenleyebilirsiniz."}[action])
            return redirect(url_for("course", cid=cid) + "#miak")
        ensure_open(c)
        back = f.get("back", "")
        try:
            if act == "close":
                issues = service.close_issues(g.d, c)
                if issues:
                    return render_template("close_check.html", c=c, issues=issues), 409
                g.d.execute("update courses set closed=1 where id=?", (cid,))
                dbm.log(g.d, g.user["id"], "dönem kapatıldı", str(cid))
                flash("Dönem kapatıldı. Notlar artık değiştirilemez.")
            elif act == "add_student":
                service.add_student(g.d, c, f.get("number", "").strip(), f.get("name", "").strip(),
                                    f.get("group", ""), g.user["id"], f.get("url", "").strip())
                flash("Öğrenci eklendi; bağımsız jüri görevleri dağıtıldı (eksik kalan varsa dağıtım bölümünde görünür).")
            elif act == "units":
                text = f.get("units")
                if text is None:  # her grup için açılır listeden seçilen ortak birim
                    pick: dict[str, list[str]] = {}
                    for gr in g.d.execute("select id, code from groups where course_id=? order by id", (cid,)):
                        v = f.get(f"unit_{gr['id']}", "")
                        if v:
                            pick.setdefault(v, []).append(gr["code"])
                    lonely = [k for k, v in pick.items() if len(v) < 2]
                    if lonely:
                        raise ValueError("Ortak birimde en az iki grup olmalı: " + ", ".join(
                            f"Ortak birim {k}" for k in lonely) + " tek grupla seçildi.")
                    text = "\n".join(",".join(v) for v in pick.values())
                service.set_units(g.d, cid, text, g.user["id"])
                service.release_invalid(g.d, cid)
                flash("Ortak yürüyen gruplar kaydedildi. Yeni birim yapısına uymayan kilitsiz görevler serbest bırakıldı.")
            elif act == "distribute":
                res = service.distribute(g.d, cid, g.user["id"])
                miss = sum(v[0] for v in res["missing"].values())
                flash(f"{res['assigned']} bağımsız jüri görevi dağıtıldı." + (f" {miss} görev eksik kaldı." if miss else ""))
                back = "dagitim"
            elif act == "ext_add":
                service.add_external_rater(g.d, c, int(f["user_id"]), g.user["id"])
                flash("Bağımsız jüri havuzuna eklendi. Dağıtımı ön izlemeden onaylayın.")
                back = "dagitim"
            elif act == "ext_remove":
                service.remove_external_rater(g.d, c, int(f["user_id"]), g.user["id"])
                back = "dagitim"
            elif act == "gt_sheet":
                gid = int(f["group_id"])
                if not g.d.execute("select 1 from groups where id=? and course_id=?", (gid, cid)).fetchone():
                    abort(404)
                rows = sheet_rows()
                res, creds = service.apply_group_teachers(g.d, c, gid, rows, g.user["id"], demo, f.get("dry") == "1")
                if f.get("dry") == "1":
                    return jsonify(results=res)
                sheet_flash(res, "yürütücü")
                g.new_creds = creds
                if creds or any(x["status"] == "hata" for x in res):
                    keep_failed(f"gt{gid}", rows, res)
                    g.d.commit()
                    return course(cid), (422 if any(x["status"] == "hata" for x in res) else 200)
                back = "gorev"
            elif act == "gt_add":
                service.add_group_teacher(g.d, c, int(f["group_id"]), int(f["user_id"]), g.user["id"])
                flash("Yürütücü gruba eklendi.")
                back = "gorev"
            elif act == "gt_remove":
                service.remove_group_teacher(g.d, c, int(f["group_id"]), int(f["user_id"]), g.user["id"])
                flash("Yürütücü bu dönemin görevinden çıkarıldı; hesabı ve diğer görevleri etkilenmedi.")
                back = "gorev"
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
                    service.assign_moderators(g.d, c)
            elif act == "mod_remove":
                uid = int(f["user_id"])
                g.d.execute("delete from moderators where course_id=? and user_id=?", (cid, uid))
                service.assign_moderators(g.d, c)  # kilitsiz atamaları başka hakeme aktarır
            elif act == "link":
                url = rules.safe_url(f.get("url", ""))
                g.d.execute("update enrollments set project_url=? where id=? and course_id=?", (url, int(f["eid"]), cid))
            elif act == "flag":
                reason = " ".join(f.get("reason", "").split())[:400]
                if len(reason) < 5:
                    raise ValueError("Hakeme göndermek için gerekçe yazın.")
                g.d.execute("update enrollments set manual_flag=1, manual_reason=? where id=? and course_id=?",
                            (reason, int(f["eid"]), cid))
                dbm.log(g.d, g.user["id"], "incelemeye alındı", f"{f['eid']}: {reason}")
                service.assign_moderators(g.d, c)
            elif act == "absent":
                service.set_absent(g.d, c, int(f["eid"]), f.get("value") == "1", g.user["id"])
            elif act == "review_reopen":
                rv = g.d.execute("select r.id from reviews r join enrollments e on e.id=r.enrollment_id "
                                 "where r.id=? and e.course_id=?", (int(f["rid"]), cid)).fetchone()
                if not rv:
                    abort(404)
                service.reopen_review(g.d, rv["id"], f.get("reason", ""), g.user["id"])
                flash("Görüş, ilgili değerlendiricinin düzeltmesi için yeniden açıldı. Eski değer ve gerekçe kaydedildi.")
            elif act == "settings":
                url = rules.safe_url(f.get("submission_url", ""))
                if dbm.course_has_scores(g.d, cid):
                    # Puanlama başladıktan sonra akademik kurallar değişmez; yalnızca teslim bağlantısı.
                    g.d.execute("update courses set submission_url=? where id=?", (url, cid))
                    flash("Puanlama başladığı için yalnızca teslim bağlantısı kaydedildi; geçme sınırı, ağırlıklar, "
                          "baraj ve hakeme gönderme puan farkı kilitli.")
                else:
                    try:
                        pm, dt = float(f["pass_mark"]), float(f.get("diff") or 0)
                        vw, fm = float(f.get("vize_weight") or 40), float(f.get("final_min") or 0)
                        if not 0 < pm < 100 or dt < 0 or not 0 <= vw <= 100 or not 0 <= fm <= 100:
                            raise ValueError
                    except ValueError:
                        raise ValueError("Geçme sınırı 1–99, hakeme gönderme puan farkı 0 veya üstü, vize ağırlığı ve "
                                         "final barajı 0–100 olmalı.")
                    g.d.execute("update courses set pass_mark=?, diff_threshold=?, submission_url=?, vize_weight=?, "
                                "final_min=? where id=?", (pm, dt, url, vw, fm, cid))
                    dbm.log(g.d, g.user["id"], "ayar değişti", f"geçme={pm} fark={dt} vize%={vw} baraj={fm}")
                    flash("Ayarlar kaydedildi.")
            elif act == "criteria":
                last = miak.current(g.d, cid)
                miak.require_draft(last)
                miak.check_revision(last, f.get("revision", 0, type=int))
                if dbm.course_has_scores(g.d, cid):
                    raise ValueError("Puanlama başladığı için ölçütler ve tanımları değiştirilemez.")
                old = full_criteria(c)
                n = len(old["labels"])
                labels = [f.get(f"label{i}", "") for i in range(n)]
                rubric = []
                for i in range(n):
                    vals = [f.get(f"rub{i}_{v}", None) for v in rules.LEVELS]
                    if all(v is None for v in vals):  # form açıklamaları göndermediyse eskisi korunur
                        rubric.append(old["rubric"][i] if labels[i].strip() == old["labels"][i] else [])
                    else:
                        rubric.append([v or "" for v in vals] if any(vals) else [])
                crit = rules.validate_criteria({
                    "topic": f.get("topic", ""), "labels": labels,
                    "weights": [f.get(f"w{i}", "0") for i in range(n)],
                    "desc": [f.get(f"desc{i}", old["desc"][i]) for i in range(n)],
                    "critical": [i for i in range(n) if f.get(f"crit{i}")],
                    "minimum": f.get("minimum", old["minimum"]),
                    "evidence": [f.get(f"ev{i}", old["evidence"][i]) for i in range(n)],
                    "rubric": rubric, "miak": dbm.criteria(c).get("miak")})
                # Düzey 2 açıklaması değiştiyse asgari yeterlilik metni de ona eşitlenir.
                crit["desc"] = [r[2] if r else dsc for r, dsc in zip(crit["rubric"], crit["desc"])]
                encoded = json.dumps(crit, ensure_ascii=False)
                g.d.execute("update courses set criteria=? where id=?", (encoded, cid))
                miak.record(g.d, c, "edit", g.user, g.mode, encoded)
                dbm.log(g.d, g.user["id"], "ölçütler ve tanımlar", str(cid))
                flash("Ölçütler kaydedildi (düzey açıklamaları ve kanıtlar dahil).")
            else:
                abort(400)
        except (ValueError, KeyError) as ex:
            g.d.rollback()
            flash(str(ex) if isinstance(ex, ValueError) else "Eksik bilgi.")
        return redirect(url_for("course", cid=cid) + "#" + back)

    @app.get("/studyo/<int:cid>/csv")
    @login_required()
    def export(cid):
        c = viewed_course(cid)
        ensure_not_blind(c)
        crit = dbm.criteria(c)
        results = service.course_results(g.d, c)
        s = io.StringIO()
        w = csv.writer(s, delimiter=";")

        def safe(v):
            v = "" if v is None else str(v)
            return "'" + v if v[:1] in ("=", "+", "-", "@") else v

        w.writerow([f"{c['term']} · Stüdyo {c['studio']}", safe(crit["topic"]), f"Geçme notu {c['pass_mark']:g}",
                    calc_text(c)])
        jury_col = "Hakem öncesi jüri notu (%50/%25/%25)" if c["calc"] != "v1" else "Hakem öncesi jüri notu (eşit ortalama)"
        w.writerow(["Numara", "Ad Soyad", "Grup", "Etiket", "Vize 1", "Vize 2", "Vize", "Fiziksel jüri",
                    "Bağımsız jüri 1", "Bağımsız jüri 2", jury_col, "Hakem kör görüşü", "Final (kesin)",
                    f"Dönem notu (vize %{c['vize_weight']:g})", "Değerlendirme durumu", "Başarı durumu", "Uyarılar",
                    "Hakem gerekçesi", "Fiziksel jüri dökümü"])
        for it in results:
            e, ops, dec = it["e"], it["ops"], it["decision"]
            mod = ops.get("Moderatör")
            guest_txt = " | ".join(f"{p['name']}: {fmt_score(p['score'])}" for p in it["panel"])
            w.writerow([e["number"], safe(e["student_name"]), e["group_code"], e["label"],
                        "" if e["vize1"] is None else e["vize1"], "" if e["vize2"] is None else e["vize2"],
                        "" if it["vize"] is None else it["vize"],
                        *[fmt_score(ops[k]["score"]) if k in ops and ops[k]["locked_at"] else ""
                          for k in ("Ekip", "Dış 1", "Dış 2")],
                        it["mean"] if it["mean"] is not None else "",
                        fmt_score(mod["score"]) if mod and mod["locked_at"] else "",
                        it["final"] if it["final"] is not None else "",
                        ("" if it["term"] is None else it["term"]) if not it["below_min"] else f"{it['term']} (final barajı altında)",
                        it["status"], it["success"], safe(" | ".join(it["flags"])), safe(dec["reason"] if dec else ""),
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
        hidden = sum(1 for h in hist if not can_view(h["course"]) or blind_pending(h["course"]))
        hist = [h for h in hist if can_view(h["course"]) and not blind_pending(h["course"])]
        if hidden:
            flash(f"Yetkiniz dışındaki {hidden} stüdyo kaydı gösterilmiyor.")
        if no and not st:
            hits = g.d.execute("select * from students where number like ? or name like ? limit 20",
                               (f"%{no}%", f"%{no}%")).fetchall()
            return render_template("student.html", no=no, st=None, hist=[], hits=hits)
        card = {}
        for h in hist:
            course = h["course"]
            last = miak.current(g.d, course["id"])
            if last and last["action"] == "approve":
                for code, level in miak.student_outcomes(dbm.criteria(course), h["item"]).items():
                    card.setdefault(code, []).append((course, level))
        return render_template("student.html", no=no, st=st, hist=hist, hits=[], card=card, miak=miak)

    @app.route("/hesaplar", methods=["GET", "POST"])
    @staff_required
    def accounts():
        """Hesap açma ve yönetme.

        Sistem yöneticisi: genel koordinatör, stüdyo koordinatörü, yürütücü ve hakem hesabı açar; hesap kapatma,
        parola sıfırlama ve kimlik bilgisi tamamlama yalnızca ondadır.
        Genel koordinatör ve stüdyo koordinatörü: yalnızca yürütücü ve hakem hesabı açar. Dönemlik görev ataması
        (gruba yürütücü, hakem, bağımsız jüri) stüdyo sayfasında ayrı bir işlemdir.
        """
        sys_ = is_sys()
        kinds = ([("genel", "Genel koordinatör"), ("koordinator", "Stüdyo koordinatörü")] if sys_ else []) + \
            list(service.KINDS.items())
        coord_of: dict[int, list[str]] = {}
        for studio, u in service.coordinators(g.d).items():
            coord_of.setdefault(u["id"], []).append(studio)
        creds = []
        if request.method == "POST":
            f, act = request.form, request.form.get("act")
            if act == "create":
                kind = f.get("kind", "")
                if kind not in dict(kinds):
                    abort(403)  # koordinatörler yönetici/koordinatör hesabı açamaz
                studio = f.get("studio") if kind == "koordinator" else None
                if studio is not None and studio not in STUDIO_KEYS:
                    abort(400)
                if "rows" in f:  # Excel mantığında tablo: bir ya da çok satır
                    rows = sheet_rows()
                    try:
                        res, new = service.create_accounts_bulk(g.d, rows, kind, g.user["id"], demo, studio,
                                                                f.get("dry") == "1")
                    except ValueError as ex:
                        if f.get("dry") == "1":
                            return jsonify(error=str(ex)), 400
                        flash(str(ex))
                        res, new = [{"status": "hata", "msg": str(ex), "errors": {}} for _ in rows], []
                    if f.get("dry") == "1":
                        return jsonify(results=res)
                    sheet_flash(res, "hesap")
                    keep_failed("accounts", rows, res)
                    creds = new
                    g.new_creds = new
                    return render_accounts(creds, 422 if any(x["status"] == "hata" for x in res) else 200)
                try:
                    _, username, pw = service.create_account(g.d, f.get("name", ""), kind, g.user["id"], demo, studio,
                                                             f.get("email", ""), f.get("staff_no", ""))
                except ValueError as ex:
                    g.d.rollback()
                    flash(str(ex))
                    return redirect(url_for("accounts"))
                label = f"Stüdyo {studio} koordinatörü" if studio else dict(kinds)[kind]
                if pw:
                    return render_template("credentials.html", creds=[(" ".join(f["name"].split()), username, pw)],
                                           back=url_for("accounts"), title="Hesap açıldı",
                                           intro=f"{label} hesabı oluşturuldu. Parola yalnızca bir kez gösterilir.")
                flash(f"{label} hesabı açıldı: {username}")
                return redirect(url_for("accounts"))
            if not sys_:
                abort(403)  # kapatma, parola sıfırlama ve kimlik düzeltme yalnızca sistem yöneticisinde
            if act == "merge":
                # Önce ön izleme (hiçbir şey kaydedilmez), sonra yöneticinin onayıyla birleştirme.
                keep, drop = f.get("keep", type=int), f.get("drop", type=int)
                if not keep or not drop:
                    abort(400)
                try:
                    res = service.merge_accounts(g.d, keep, drop, g.user["id"], dry=f.get("confirm") != "1")
                except ValueError as ex:
                    flash(str(ex))
                    return render_accounts([], 422)
                if f.get("confirm") == "1":
                    flash(f"{res['drop']['username']} hesabı {res['keep']['username']} hesabıyla birleştirildi ve "
                          f"kapatıldı." + (f" {res['released']} kilitsiz bağımsız görev yeniden dağıtılmak üzere "
                                            f"serbest bırakıldı." if res["released"] else ""))
                    return redirect(url_for("accounts") + "#mukerrer")
                g.merge_preview = res
                return render_accounts([])
            u = g.d.execute("select * from users where id=? and role='teacher'", (int(f.get("user_id", 0)),)).fetchone()
            if not u:
                abort(404)
            if act == "reset":
                pw = service.new_password()
                g.d.execute("update users set pw_hash=?, version=version+1 where id=?",
                            (generate_password_hash(pw, method=service.HASH), u["id"]))
                dbm.log(g.d, g.user["id"], "parola yenilendi", u["username"])
                creds = [(u["name"], u["username"], pw)]
            elif act == "toggle":
                g.d.execute("update users set active=1-active, version=version+1 where id=?", (u["id"],))
                dbm.log(g.d, g.user["id"], "hesap durumu", f"{u['username']}: {'kapalı' if u['active'] else 'etkin'}")
                if u["active"]:  # kapanan hesabın kilitsiz görevleri başkasına dağıtılabilir
                    for (cid_,) in g.d.execute("select distinct e.course_id from reviews r join enrollments e "
                                               "on e.id=r.enrollment_id where r.user_id=? and r.locked_at is null",
                                               (u["id"],)).fetchall():
                        service.release_invalid(g.d, cid_)
            elif act == "identity":
                try:
                    service.update_identity(g.d, u["id"], f.get("email", ""), f.get("staff_no", ""), g.user["id"])
                    flash("Kimlik bilgisi kaydedildi.")
                except ValueError as ex:
                    flash(str(ex))
            else:
                abort(400)
        return render_accounts(creds)

    def render_accounts(creds, status=200):
        sys_ = is_sys()
        kinds = ([("genel", "Genel koordinatör"), ("koordinator", "Stüdyo koordinatörü")] if sys_ else []) + \
            list(service.KINDS.items())
        coord_of: dict[int, list[str]] = {}
        for studio, u in service.coordinators(g.d).items():
            coord_of.setdefault(u["id"], []).append(studio)
        if sys_ or is_genel():
            users = g.d.execute("select u.*, c.name as creator from users u left join users c on c.id=u.created_by "
                                "where u.role='teacher' order by u.name").fetchall()
        else:
            # Koordinatör: kendi açtığı hesaplar ile kendi stüdyosunda görevli yürütücü, hakem ve bağımsız jüriler.
            marks = ",".join("?" * len(my_studios()))
            st = tuple(my_studios())
            users = g.d.execute(
                "select u.*, c.name as creator from users u left join users c on c.id=u.created_by "
                "where u.role='teacher' and (u.created_by=? or u.id in (select gt.user_id from group_teachers gt "
                "join groups gr on gr.id=gt.group_id join courses co on co.id=gr.course_id "
                f"where co.studio in ({marks})) or u.id in (select m.user_id from moderators m "
                f"join courses co on co.id=m.course_id where co.studio in ({marks})) or u.id in (select x.user_id "
                f"from external_raters x join courses co on co.id=x.course_id where co.studio in ({marks}))) order by u.name",
                (g.user["id"], *st, *st, *st)).fetchall()
        return render_template("accounts.html", users=users, creds=creds, coord_of=coord_of,
                               kinds=kinds, studios=STUDIO_KEYS, KINDS=service.KINDS, genel=service.general_coordinator(g.d),
                               topics={k: v["topic"] for k, v in STUDIOS.items()},
                               current=service.coordinators(g.d),
                               dups=[(a, b, service.account_usage(g.d, a["id"]), service.account_usage(g.d, b["id"]))
                                     for a, b in service.possible_duplicates(g.d)] if sys_ else [],
                               merge_preview=g.get("merge_preview"),
                               active_teachers=[u for u in users if u["active"]] if sys_ else []), status

    @app.route("/koordinatorler", methods=["GET", "POST"])
    @login_required("admin")
    def coordinators_page():
        """Sistem yöneticisi her stüdyoya (I–VIII) bir koordinatör atar."""
        studios = list(STUDIO_KEYS) + sorted({r[0] for r in g.d.execute("select distinct studio from courses")}
                                             - set(STUDIO_KEYS), key=miak._roman)
        creds = []
        if request.method == "POST":
            f = request.form
            if f.get("act") == "miak_committee":
                g.d.execute("begin immediate")
                selected = set(f.getlist("members"))
                eligible = {str(u["id"]): u for u in g.d.execute(
                    "select * from users where role='teacher' and active=1")}
                if not selected <= eligible.keys():
                    abort(400)
                for uid, teacher in eligible.items():
                    member = uid in selected
                    if member != bool(teacher["miak_member"]):
                        g.d.execute("update users set miak_member=? where id=?", (member, uid))
                        dbm.log(g.d, g.user["id"], "MiAK komisyonuna eklendi" if member else
                                "MiAK komisyonundan çıkarıldı", f"{teacher['name']} (#{uid})")
                flash("MiAK komisyonu kaydedildi.")
                return redirect(url_for("coordinators_page") + "#komisyon")
            for s in studios:
                choice, new_name = f.get(f"u_{s}", ""), " ".join(f.get(f"new_{s}", "").split())
                nn, ne = " ".join(f.get(f"newname_{s}", "").split()), f.get(f"newemail_{s}", "").strip()
                if nn or ne:
                    if not ne:
                        flash(f"Stüdyo {s}: yeni koordinatörün kurumsal e-postasını yazın.")
                        return redirect(url_for("coordinators_page"))
                    new_name = f"{nn or ne.split('@')[0]} <{ne}>"
                if new_name:
                    try:
                        ident = service.parse_ident(new_name)
                        if not ident["email"] and not ident["staff_no"]:
                            raise ValueError(f"Stüdyo {s}: yeni hesap için 'Ad Soyad <e-posta>' biçiminde yazın.")
                        row = service.find_account(g.d, ident["email"], ident["staff_no"])
                        if row:
                            uid, pw = row["id"], None
                        else:
                            uid, username, pw = service.create_account(g.d, ident["name"], "yurutucu", g.user["id"],
                                                                       demo, email=ident["email"],
                                                                       staff_no=ident["staff_no"])
                    except ValueError as ex:
                        g.d.rollback()
                        flash(str(ex))
                        return redirect(url_for("coordinators_page"))
                    if pw:
                        creds.append((ident["name"], username, pw))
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
            gsel = f.get("genel", "")
            if gsel != str(service.general_coordinator(g.d) or ""):
                if gsel and not g.d.execute("select 1 from users where id=? and role='teacher' and active=1",
                                            (int(gsel),)).fetchone():
                    abort(400)
                service.set_general_coordinator(g.d, int(gsel) if gsel else None, g.user["id"])
            if creds:
                return render_template("credentials.html", creds=creds, back=url_for("coordinators_page"),
                                       title="Koordinatör hesapları",
                                       intro="Yeni hesaplar oluşturuldu. Parolalar yalnızca bir kez gösterilir.")
            flash("Stüdyo koordinatörleri kaydedildi.")
            return redirect(url_for("coordinators_page"))
        teachers = g.d.execute("select * from users where role='teacher' and active=1 order by name").fetchall()
        return render_template("coordinators.html", studios=studios, current=service.coordinators(g.d),
                               genel=service.general_coordinator(g.d),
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
    @app.get("/miak/onay")
    @login_required()
    def miak_queue():
        if g.mode not in ("genel", "miak"):
            abort(403)
        items = g.d.execute("select c.term,c.studio,h.* from miak_current h join courses c on c.id=h.course_id "
                            "where h.action in ('submit','return','approve') "
                            "order by (h.action='submit') desc,h.id desc").fetchall()
        return render_template("miak_queue.html", items=items, miak=miak)

    @app.route("/miak/onay/<int:cid>", methods=["GET", "POST"])
    @login_required()
    def miak_review(cid):
        if g.mode not in ("genel", "miak"):
            abort(403)
        if request.method == "POST":
            g.d.execute("begin immediate")
            # Oturum açıkken komisyon veya genel koordinatör yetkisi alınmış olabilir.
            actor = g.d.execute("select * from users where id=? and active=1", (g.user["id"],)).fetchone()
            if not actor or g.mode not in service.login_modes(g.d, actor):
                abort(403)
            action = request.form.get("act")
            if action not in ("approve", "return"):
                abort(400)
            try:
                miak.change(g.d, course_or_404(cid), actor, g.mode, action, request.form.get("revision", type=int),
                            reason=request.form.get("reason", ""))
            except ValueError as ex:
                g.d.rollback()
                flash(str(ex))
                return redirect(url_for("miak_queue"))
            flash("Eşleme onaylandı ve bu dönem için kilitlendi." if action == "approve"
                  else "Eşleme düzeltme için geri gönderildi.")
            return redirect(url_for("miak_queue"))
        c = course_or_404(cid)
        history = miak.history(g.d, cid)
        if not history or history[0]["action"] not in ("submit", "approve", "return"):
            abort(404)
        # Komisyonun öğrenci listesi, puanlar veya ders dosyaları için yetkisi yoktur.
        return render_template("miak_review.html", c=c, crit=dbm.criteria(history[0]), last=history[0],
                               history=history, miak=miak)

    @app.get("/miak/sablon.xlsx")
    @report_required
    def curriculum_template():
        data = xlsx.make_xlsx([evidence.COLUMNS, ["2026 Güz", "MIM201", "Yapı Bilgisi", "Zorunlu",
                                                "IV.1, IV.5", "Kaçış ve tesisat planı, final"]])
        return send_file(io.BytesIO(data), as_attachment=True, download_name="MiAK_dersler.xlsx")

    @app.post("/miak/dersler")
    @report_required
    def curriculum_upload():
        if not is_sys():
            abort(403)
        if request.form.get("act") == "delete":
            term, code = request.form.get("term"), request.form.get("code")
            g.d.execute("delete from miak_curriculum where term=? and code=?", (term, code))
            dbm.log(g.d, g.user["id"], "MiAK ders kaydı kaldırıldı", f"{term} {code}")
        else:
            upload = request.files.get("file")
            if not upload or not upload.filename:
                abort(400)
            try:
                count = evidence.import_courses(g.d, xlsx.read_file(upload.filename, upload.read()))
            except (ValueError, KeyError, zipfile.BadZipFile, ParseError, RuntimeError, OSError) as ex:
                g.d.rollback()
                flash(f"Dersler kaydedilmedi. {ex}")
            else:
                dbm.log(g.d, g.user["id"], "MiAK müfredat aktarımı", str(count))
                flash(f"{count} ders kaydedildi.")
        return redirect(url_for("miak_report") + "#dersler")

    @app.get("/miak/ziyaret")
    @report_required
    def visit():
        term, code = request.args.get("donem", ""), request.args.get("kod", "")
        if code and code not in miak.OUTCOMES:
            abort(400)
        courses = g.d.execute("select c.* from courses c join miak_current h on c.id=h.course_id "
                              "where h.action='approve' order by c.created_at desc,c.id desc").fetchall()
        plans = []
        for c in courses:
            crit = full_criteria(c)
            if (term and c["term"] != term) or (code and code not in miak.course_codes(crit)) or blind_pending(c):
                continue
            data = evidence.inspect(g.d, app.config["DATA"], c)
            fields = evidence.dossier(g.d, c, crit)
            plans.append(dict(c=c, crit=crit, data=data, fields=fields,
                              stats=[evidence.census_line(r) for r in evidence.statistics(g.d, c["id"])],
                              gaps=evidence.checklist(g.d, c, crit, data, fields),
                              picks=list(evidence.sample_records(data))))
        return render_template("visit.html", plans=plans, miak=miak, code=code, term=term,
                               terms=sorted({c["term"] for c in courses}), CATS=fs.CATEGORIES)

    @app.route("/miak", methods=["GET", "POST"])
    @report_required
    def miak_report():
        if request.method == "POST":
            if not is_sys():
                abort(403)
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
        return render_template("miak.html", **miak_report_data(request.args.get("donem", ""), benchmark()))

    @app.get("/miak.csv")
    @report_required
    def miak_csv():
        term = request.args.get("donem", "")
        bench = benchmark()
        report = miak_report_data(term, bench)
        lines = [f"MiAK yeterlilik raporu{' · ' + term if term else ' · tüm dönemler'} · hedef: öğrencilerin "
                 f"%{bench:g}'i düzey {miak.THRESHOLD} ve üstü", "",
                 "Kod;Alan;Yeterlilik;Düzey;Stüdyolar;Proje;Ortalama düzey;Düzey 2+ oranı %;Hedef;Tekil öğrenci"]
        for r in report["rows"]:
            lines.append(";".join(str(x) for x in [
                r["code"], r["area_name"], r["name"], r["level"], ", ".join(r["studios"]), r["n"],
                "" if r["mean"] is None else r["mean"], "" if r["pct"] is None else r["pct"],
                "veri yok" if r["ok"] is None else ("sağlandı" if r["ok"] else "altında"), r["unique"]]))
        used, mrows = report["used"], report["mrows"]
        lines += ["", "Ders–yeterlilik matrisi (EK 2)", "Ders;" + ";".join(miak.label(c) for c in used)]
        lines += [miak.csv_row(name, *("X" if c in codes else "" for c in used)) for name, codes in mrows]
        lines += ["", "Diğer dersler", miak.csv_row(*evidence.COLUMNS)]
        lines.extend(miak.csv_row(*row) for row in report["external"])
        lines += ["", "Eşleme durumu", "Dönem;Stüdyo;Durum;Son işlemi yapan;Tarih (UTC);Açıklama"]
        for c in report["selected"]:
            lines.append(miak.csv_row(c["term"], c["studio"], miak.STATES.get(c["action"], "Taslak"),
                                      c["actor_name"], c["at"], c["reason"]))
        lines += ["", "İyileştirme raporu", "Dönem;Stüdyo;Yeterlilik;Düzey 2+ oranı %;İyileştirme notu;Sorumlu;Hedef tarih;Uygulama kanıtı"]
        for c, code, r, note in report["improvements"]:
            lines.append(miak.csv_row(c["term"], c["studio"], miak.label(code), r["pct"],
                                      note["note"] if note else "Not bekleniyor",
                                      *([note[k] for k in ("owner", "due", "proof")] if note else [""] * 3)))
        name = f"MiAK_yeterlilik_raporu{'_' + term if term else ''}.csv".replace(" ", "_")
        return Response("\ufeff" + "\n".join(lines), mimetype="text/csv",
                        headers={"Content-Disposition": attachment(name)})

    # ------------------------------------------------------------------ hoca
    def teacher_course(cid):
        c = course_or_404(cid)
        grp = dbm.teacher_group(g.d, cid, g.user["id"])
        return c, grp

    # ------------------------------------------------------------------ yürütücü çalışma alanları (v0.5)
    # Vize · Konuk jüri · Final (kendi grubum) · Bağımsız görevlerim · Grubumun sonuçları. Her biri ayrı sayfadır;
    # puanlama ekranında aynı anda tek öğrencinin formu açılır. Yürütücü yetkisiyle açılan hiçbir sayfa ya da veri
    # yanıtı, başka hocaların bağımsız puanlarını, düzeylerini, gerekçelerini ya da kimliklerini içermez.
    def scorer_course(cid):
        """Grubun yürütücüsü ya da bu stüdyoda bağımsız jüri görevi olan hoca (başka stüdyodan da olabilir)."""
        c, grp = teacher_course(cid)
        if not grp and not g.d.execute("select 1 from reviews r join enrollments e on e.id=r.enrollment_id "
                                       "where e.course_id=? and r.user_id=? and r.role in ('Dış 1','Dış 2')",
                                       (cid, g.user["id"])).fetchone():
            abort(403)
        return c, grp

    def group_course(cid):
        c, grp = teacher_course(cid)
        if not grp:
            abort(403)
        return c, grp

    def tnav(c, grp):
        """Üst menü sayaçları (yalnızca oturumdaki hocanın kendi işleri)."""
        uid = g.user["id"]
        ext = jury.ext_rows(g.d, c["id"], uid)
        out = {"ext_done": sum(1 for x in ext if x["status"] == jury.DONE), "ext_total": len(ext), "grp": grp}
        if grp:
            team = jury.team_rows(g.d, c, grp["id"], uid)
            out.update(team_done=sum(1 for x in team if x["final_status"] == jury.DONE), team_total=len(team),
                       guest_waiting=sum(1 for x in team if x["guest_status"] != jury.DONE),
                       n_guests=g.d.execute("select count(*) from jury_guests where group_id=? and active=1",
                                            (grp["id"],)).fetchone()[0])
        return out

    def list_filter(items, status_key):
        q, st = request.args.get("q", "").strip(), request.args.get("durum", "")
        return [x for x in items if (not q or q in x["number"]) and (not st or x[status_key] == st)]

    def member_values(src: dict | None) -> dict:
        """Şablon için bir üyenin değerleri: {"k": {i: v}, "note", "st"}."""
        return src or {"k": {}, "note": "", "st": ""}

    @app.route("/studyo/<int:cid>/puanla")
    @login_required(mode="yurutucu")
    def score_page(cid):
        c, grp = scorer_course(cid)
        return redirect(url_for("final_page", cid=cid) if grp else url_for("ext_page", cid=cid))

    # --- Konuk jüri
    def render_guest(c, grp, eid, posted=None, bad=None, status=200):
        crit = full_criteria(c)
        uid = g.user["id"]
        rows = jury.team_rows(g.d, c, grp["id"], uid)
        guests_all = service.guests(g.d, c["id"], grp["id"])
        nav = tnav(c, grp)
        if not eid:
            shown = list_filter(rows, "guest_status")
            return render_template("t_guest.html", c=c, grp=grp, nav=nav, crit=crit, rows=rows, shown=shown,
                                   guests=guests_all, item=None), status
        pos, prev, nxt = jury.position(rows, "eid", eid)
        if pos is None:
            abort(404)
        item = rows[pos - 1]
        rv = jury.team_review(g.d, eid)
        cols = jury.panel_guests(g.d, grp["id"], eid)
        ent = jury.entry_scores(g.d, eid, crit)
        dr = jury.drafts(g.d, uid, rv["id"])
        locked_panel = {p["guest_id"]: p for p in service.panel_for_course(g.d, c["id"]).get(eid, [])}
        vals, src = {}, {}
        for x in cols:
            gid = x["id"]
            if posted is not None and gid in posted:
                vals[gid], src[gid] = posted[gid], "posted"
            elif gid in dr and not rv["locked_at"]:
                vals[gid], src[gid] = dr[gid]["data"], "draft"
            elif gid in ent:
                e = ent[gid]
                vals[gid] = {"k": {str(i): str(v) for i, v in enumerate(e["levels"] or [])}, "note": e["note"],
                             "st": "katilmadi" if e["status"] == "katilmadi" else ""}
                src[gid] = "entry"
            elif gid in locked_panel:
                vals[gid] = {"k": {str(i): str(v) for i, v in enumerate(locked_panel[gid]["levels"])}, "note": "", "st": ""}
                src[gid] = "entry"
            else:
                vals[gid], src[gid] = member_values(None), ""
        return render_template("t_guest.html", c=c, grp=grp, nav=nav, crit=crit, rows=rows, item=item, pos=pos,
                               prev=prev, nxt=nxt, rv=rv, cols=cols, ent=ent, vals=vals, src=src,
                               drafts_ts={k: v["ts"] for k, v in dr.items()}, guests=guests_all,
                               remaining=sum(1 for x in rows if x["guest_status"] != jury.DONE),
                               bad=bad or {}), status

    @app.get("/studyo/<int:cid>/konuk")
    @login_required(mode="yurutucu")
    def guest_page(cid):
        c, grp = group_course(cid)
        return render_guest(c, grp, request.args.get("e", type=int))

    @app.post("/studyo/<int:cid>/konuk/<int:eid>")
    @login_required(mode="yurutucu")
    def guest_submit(cid, eid):
        c, grp = group_course(cid)
        ensure_open(c)
        if not g.d.execute("select 1 from enrollments where id=? and course_id=? and group_id=? and absent=0",
                           (eid, cid, grp["id"])).fetchone():
            abort(404)
        crit = dbm.criteria(c)
        n = len(crit["labels"])
        f, act = request.form, request.form.get("act", "confirm")
        cols = jury.panel_guests(g.d, grp["id"], eid)
        posted = {x["id"]: jury.parse_member(f, f"g{x['id']}_", n) for x in cols if f"g{x['id']}_v" in f}
        here = url_for("guest_page", cid=cid, e=eid)
        rv = jury.team_review(g.d, eid)
        try:
            if act.startswith("clear:"):
                gid = int(act[6:]) if act[6:].isdigit() else 0
                if gid not in {x["id"] for x in cols}:
                    abort(404)
                jury.clear_guest(g.d, eid, gid, f.get(f"g{gid}_v", "0"), g.user["id"])
                flash("Konuk girişi temizlendi.")
                return redirect(here)
            if act == "draft":
                for gid, m in posted.items():
                    jury.save_draft(g.d, g.user["id"], rv, gid, m, n, f.get(f"g{gid}_v"))
                flash("Taslak kaydedildi (yalnızca sizin hesabınızda görünür).")
                return redirect(here)
            if act not in ("confirm", "confirm_final"):
                abort(400)
            errors = jury.confirm_guests(g.d, c, grp["id"], eid, crit, posted,
                                         {gid: f.get(f"g{gid}_v", "0") for gid in posted}, g.user["id"])
        except jury.Conflict as ex:
            g.d.rollback()
            for gid, m in posted.items():  # kendi girişiniz kaybolmasın: kişisel taslak olarak kalır
                try:
                    jury.save_draft(g.d, g.user["id"], rv, gid, m, n)
                except jury.Conflict:
                    pass
            g.d.commit()
            flash(str(ex))
            return render_guest(c, grp, eid, status=409)
        if errors:
            flash("Onaylanmadı; diğer seçimleriniz korundu. " + " · ".join(m for m, _ in errors.values()) + ".")
            return render_guest(c, grp, eid, posted=posted, bad=errors, status=422)
        rows = jury.team_rows(g.d, c, grp["id"], g.user["id"])
        _, _, nxt = jury.position(rows, "eid", eid)
        flash("Konuk jüri kaydı onaylandı. Fiziksel jüri, Final ekranında yürütücü onayıyla kilitlenir.")
        if act == "confirm_final":
            return redirect(url_for("final_page", cid=cid, e=eid))
        return redirect(url_for("guest_page", cid=cid, e=nxt["eid"]) if nxt else url_for("guest_page", cid=cid))

    # --- Final · kendi grubum
    def render_final(c, grp, eid, posted=None, bad=None, status=200):
        crit = full_criteria(c)
        uid = g.user["id"]
        rows = jury.team_rows(g.d, c, grp["id"], uid)
        nav = tnav(c, grp)
        if not eid:
            return render_template("t_final.html", c=c, grp=grp, nav=nav, crit=crit, rows=rows,
                                   shown=list_filter(rows, "final_status"), item=None), status
        pos, prev, nxt = jury.position(rows, "eid", eid)
        if pos is None:
            abort(404)
        item = rows[pos - 1]
        rv = jury.team_review(g.d, eid)
        cols = jury.panel_guests(g.d, grp["id"], eid)
        ent = jury.entry_scores(g.d, eid, crit)
        panel = service.panel_for_course(g.d, c["id"]).get(eid, []) if rv["locked_at"] else []
        dr = jury.drafts(g.d, uid, rv["id"])
        own = posted if posted is not None else (dr[0]["data"] if 0 in dr and not rv["locked_at"] else member_values(None))
        waiting = [x for x in cols if x["active"] and x["id"] not in ent]
        shown_cols = [x for x in cols if x["id"] in ent and ent[x["id"]]["status"] == "puan"]
        absent_cols = [x for x in cols if x["id"] in ent and ent[x["id"]]["status"] == "katilmadi"]
        return render_template("t_final.html", c=c, grp=grp, nav=nav, crit=crit, rows=rows, item=item, pos=pos,
                               prev=prev, nxt=nxt, rv=rv, ent=ent, own=own, waiting=waiting, gcols=shown_cols,
                               absent_cols=absent_cols, panel=panel, own_ts=dr[0]["ts"] if 0 in dr else "",
                               seen=json.dumps({str(k): str(v["version"]) for k, v in ent.items()}),
                               reopened=service.open_reopen(g.d, rv["id"]) if not rv["locked_at"] else None,
                               remaining=sum(1 for x in rows if x["final_status"] != jury.DONE),
                               bad=bad or set()), status

    @app.get("/studyo/<int:cid>/final")
    @login_required(mode="yurutucu")
    def final_page(cid):
        c, grp = group_course(cid)
        return render_final(c, grp, request.args.get("e", type=int))

    # --- Bağımsız görevlerim
    def render_ext(c, rid, posted=None, bad=None, status=200):
        crit = full_criteria(c)
        uid = g.user["id"]
        rows = jury.ext_rows(g.d, c["id"], uid)
        grp = dbm.teacher_group(g.d, c["id"], uid)
        nav = tnav(c, grp)
        if not rid:
            return render_template("t_ext.html", c=c, grp=grp, nav=nav, crit=crit, rows=rows,
                                   shown=list_filter(rows, "status"), item=None), status
        pos, prev, nxt = jury.position(rows, "rid", rid)
        if pos is None:
            abort(404)
        item = rows[pos - 1]
        dr = jury.drafts(g.d, uid, rid)
        own = posted if posted is not None else (dr[0]["data"] if 0 in dr and not item["locked_at"] else member_values(None))
        return render_template("t_ext.html", c=c, grp=grp, nav=nav, crit=crit, rows=rows, item=item, pos=pos,
                               prev=prev, nxt=nxt, own=own, own_ts=dr[0]["ts"] if 0 in dr else "",
                               lv=json.loads(item["levels"]) if item["levels"] else None,
                               reopened=service.open_reopen(g.d, rid) if not item["locked_at"] else None,
                               remaining=sum(1 for x in rows if x["status"] != jury.DONE),
                               bad=bad or set()), status

    @app.get("/studyo/<int:cid>/bagimsiz")
    @login_required(mode="yurutucu")
    def ext_page(cid):
        c, _ = scorer_course(cid)
        return render_ext(c, request.args.get("r", type=int))

    # --- Grubumun sonuçları (bağımsız görüşler bireysel olarak gösterilmez)
    @app.get("/studyo/<int:cid>/sonuclar")
    @login_required(mode="yurutucu")
    def results_page(cid):
        c, grp = group_course(cid)
        out = []
        for it in service.course_results(g.d, c):
            e = it["e"]
            if e["group_id"] != grp["id"]:
                continue
            team = it["ops"].get("Ekip")
            out.append({"number": e["number"], "name": e["student_name"] or e["label"], "absent": e["absent"],
                        "vize": it["vize"], "vize_wait": it["vize"] is None and (e["vize1"] is not None or
                                                                               e["vize2"] is not None or
                                                                               e["vize1_absent"] or e["vize2_absent"]),
                        "panel_score": team["score"] if team is not None and team["locked_at"] else None,
                        "panel": [{"name": p["name"], "score": p["score"]} for p in it["panel"]],
                        "status": it["status"], "final": it["final"], "term": it["term"] if it["final"] is not None else None,
                        "below_min": it["below_min"], "success": it["success"] if it["final"] is not None else "–"})
        return render_template("t_results.html", c=c, grp=grp, nav=tnav(c, grp), rows=out)

    # --- Kilitleme ve taslak
    @app.post("/studyo/<int:cid>/puanla/<int:rid>")
    @login_required(mode="yurutucu")
    def score_submit(cid, rid):
        c, grp = scorer_course(cid)
        ensure_open(c)
        crit = dbm.criteria(c)
        n = len(crit["labels"])
        r = g.d.execute("select r.*, e.group_id, e.absent, e.course_id from reviews r "
                        "join enrollments e on e.id=r.enrollment_id where r.id=?", (rid,)).fetchone()
        if not r or r["course_id"] != cid or r["role"] == "Moderatör":
            abort(404)
        team = r["role"] == "Ekip"
        mine = (team and grp and r["group_id"] == grp["id"]) or (not team and r["user_id"] == g.user["id"])
        if not mine:
            abort(403)
        eid = r["enrollment_id"]
        here = url_for("final_page", cid=cid, e=eid) if team else url_for("ext_page", cid=cid, r=rid)
        if r["locked_at"]:
            flash("Bu görüş zaten kilitli.")
            return redirect(here)
        if r["absent"]:
            flash("Dönem devamsızı işaretli öğrenci puanlanamaz.")
            return redirect(url_for("final_page", cid=cid) if team else url_for("ext_page", cid=cid))
        form = request.form
        m = jury.parse_member(form, "", n)

        def again(msg, bad, status=422):
            flash(msg)
            return (render_final(c, grp, eid, posted=m, bad=bad, status=status) if team
                    else render_ext(c, rid, posted=m, bad=bad, status=status))
        if form.get("act") == "draft":
            jury.save_draft(g.d, g.user["id"], r, 0, m, n)
            flash("Taslak kaydedildi (yalnızca sizin hesabınızda görünür).")
            return redirect(here)
        if form.get("st"):
            abort(400)
        msg, field = jury.check_member(m, crit, "Yürütücü ekip notu" if team else "Görüşünüz")
        if msg:
            return again(msg + ". Seçimleriniz korundu.", {field})
        levels = [int(m["k"][str(i)]) for i in range(n)]
        note = m["note"]
        rows = (jury.team_rows(g.d, c, grp["id"], g.user["id"]) if team
                else jury.ext_rows(g.d, cid, g.user["id"]))
        if team:
            try:
                seen = json.loads(form["seen"]) if form.get("seen") else None
                sc, members = jury.lock_team(g.d, c, r, grp["id"], crit, levels, note, g.user["id"], seen)
            except jury.Conflict as ex:
                g.d.rollback()
                jury.save_draft(g.d, g.user["id"], r, 0, m, n)
                g.d.commit()
                return again(str(ex), set(), 409)
            except ValueError as ex:
                return again(str(ex), {"guests"}, 409)
            detail = f"{rid}: {sc} (yürütücü + {members - 1} konuk)"
            msg = (f"Fiziksel jüri notu kilitlendi: {fmt_score(sc)} puan "
                   f"(yürütücü ekip ve {members - 1} konuk jüri üyesinin eşit ortalaması)." if members > 1
                   else f"Fiziksel jüri notu kilitlendi: {fmt_score(sc)} puan.")
            _, _, nxt = jury.position(rows, "eid", eid)
            nxt_url = url_for("final_page", cid=cid, e=nxt["eid"]) if nxt else url_for("final_page", cid=cid)
        else:
            sc = rules.score(levels, crit["weights"])
            if not g.d.execute("update reviews set levels=?, score=?, note=?, user_id=?, locked_at=current_timestamp "
                               "where id=? and locked_at is null",
                               (json.dumps(levels), sc, note, g.user["id"], rid)).rowcount:
                return redirect(here)
            service.finish_reopen(g.d, rid, g.user["id"])
            jury.drop_drafts(g.d, rid)
            detail, msg = f"{rid}: {sc}", f"Görüş kilitlendi: {fmt_score(sc)} puan."
            _, _, nxt = jury.position(rows, "rid", rid)
            nxt_url = url_for("ext_page", cid=cid, r=nxt["rid"]) if nxt else url_for("ext_page", cid=cid)
        dbm.log(g.d, g.user["id"], "görüş kilitlendi", detail)
        service.assign_moderators(g.d, c)
        flash(msg)
        return redirect(nxt_url)

    @app.post("/studyo/<int:cid>/taslak")
    @login_required(mode="yurutucu")
    def draft_api(cid):
        """Otomatik kayıt: kişisel taslak (kullanıcı + görüş + konuk). Yanıt yalnızca kayıt durumunu içerir."""
        c, grp = scorer_course(cid)
        if c["closed"]:
            return jsonify(ok=False, conflict=True, msg="Dönem kapatıldı; değişiklik yapılamaz."), 409
        f = request.form
        try:
            rid, gid = int(f.get("rid", 0)), int(f.get("gid", 0))
            data = json.loads(f.get("data") or "{}")
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            abort(400)
        r = g.d.execute("select r.*, e.group_id, e.absent, e.course_id from reviews r "
                        "join enrollments e on e.id=r.enrollment_id where r.id=?", (rid,)).fetchone()
        if not r or r["course_id"] != cid or r["role"] == "Moderatör":
            abort(404)
        team = r["role"] == "Ekip"
        if not ((team and grp and r["group_id"] == grp["id"]) or (not team and r["user_id"] == g.user["id"])):
            abort(403)
        if gid and (not team or not g.d.execute("select 1 from jury_guests where id=? and group_id=?",
                                                (gid, r["group_id"])).fetchone()):
            abort(404)
        if r["absent"]:
            return jsonify(ok=False, conflict=True, msg="Öğrenci dönem devamsızı işaretlendi; puanlanamaz."), 409
        try:
            ts = jury.save_draft(g.d, g.user["id"], r, gid, data, len(dbm.criteria(c)["labels"]), f.get("base"))
        except jury.Conflict as ex:
            return jsonify(ok=False, conflict=True, msg=str(ex)), 409
        return jsonify(ok=True, ts=ts)

    @app.post("/studyo/<int:cid>/devam")
    @login_required(mode="yurutucu")
    def attendance(cid):
        """Dönem devamsızı (eski bağlantılar için); yeni ekranda Vize tablosundaki düğme kullanılır."""
        c, grp = group_course(cid)
        ensure_open(c)
        service.set_absent(g.d, c, int(request.form["eid"]), request.form.get("value") == "1", g.user["id"], grp["id"])
        return redirect(url_for("vize_page", cid=cid) + "#devam")

    def vize_render(c, grp, values=None, orig=None, marks=None, status=200):
        mine = [it for it in service.course_results(g.d, c) if it["e"]["group_id"] == grp["id"]]
        return render_template("vize.html", c=c, grp=grp, mine=mine, values=values or {}, orig=orig or {}, nav=tnav(c, grp),
                               marks=marks or {}, roster=service.group_roster_rows(g.d, c, grp["id"])), status

    @app.get("/studyo/<int:cid>/vize")
    @login_required(mode="yurutucu")
    def vize_page(cid):
        c, grp = teacher_course(cid)
        if not grp:
            abort(403)
        return vize_render(c, grp)

    @app.post("/studyo/<int:cid>/vize")
    @login_required(mode="yurutucu")
    def vize(cid):
        """Vize kaydı: yalnızca kullanıcının değiştirdiği alanlar yazılır. Ekran açıldıktan sonra aynı alanı başka
        bir hoca değiştirdiyse üzerine yazılmaz; güncel değer gösterilir, diğer girişler korunur."""
        c, grp = teacher_course(cid)
        if not grp:
            abort(403)
        ensure_open(c)
        f = request.form

        def norm(raw):
            raw = (raw or "").strip().replace(",", ".")
            if raw == "":
                return None
            v = float(raw)
            if not 0 <= v <= 100:
                raise ValueError
            return round(v, 1)
        rows = g.d.execute("select id, vize1, vize2, vize1_absent, vize2_absent, absent from enrollments "
                           "where course_id=? and group_id=?", (cid, grp["id"])).fetchall()
        saved, saved_m, conflicts, errors = 0, 0, [], []
        values, orig, marks = {}, {}, {}
        for e in rows:
            for k in ("1", "2"):
                key = f"v{k}_{e['id']}"
                if key not in f:
                    continue
                cur = e[f"vize{k}"]
                try:
                    new = norm(f.get(key))
                except ValueError:
                    errors.append(f.get(key))
                    values[key], orig[key], marks[key] = f.get(key), f.get(f"o{key}", ""), "Geçersiz (0–100)"
                    continue
                try:
                    before = norm(f.get(f"o{key}", ""))
                except ValueError:
                    before = cur
                if new == before:
                    continue  # kullanıcı bu alanı değiştirmedi: dokunma (başkasının kaydı korunur)
                if cur != before and cur != new:
                    conflicts.append((e["id"], k, new, cur))
                    values[key] = f.get(key)
                    orig[key] = "" if cur is None else f"{cur:g}"  # yeniden kaydederse bilerek üzerine yazar
                    marks[key] = f"Başka bir hoca {'boş' if cur is None else f'{cur:g}'} olarak kaydetti"
                    continue
                if cur != new:
                    g.d.execute(f"update enrollments set vize{k}=? where id=?", (new, e["id"]))
                    saved += 1
            for k in ("1", "2"):
                # "Vizeye katılmadı": yalnızca o sınavın katılım durumu; puan üretmez, dönem devamsızlığı değildir.
                key = f"m{k}_{e['id']}"
                if f"p{key}" not in f:
                    continue
                new, before, cur = int(bool(f.get(key))), int(f.get(f"o{key}") == "1"), e[f"vize{k}_absent"]
                if new == before:
                    continue
                if cur != before and cur != new:
                    conflicts.append((e["id"], f"m{k}", new, cur))
                    continue
                if cur != new:
                    g.d.execute(f"update enrollments set vize{k}_absent=? where id=?", (new, e["id"]))
                    saved_m += 1
        if saved:
            dbm.log(g.d, g.user["id"], "vize notları", f"{cid}: {saved} alan")
            flash(f"{saved} vize notu kaydedildi.")
        if saved_m:
            dbm.log(g.d, g.user["id"], "vize katılım", f"{cid}: {saved_m} alan")
            flash(f"{saved_m} vize katılım işareti kaydedildi.")
        dv = f.get("devam", "")
        if dv:
            # Dönem devamsızı: mevcut dönemlik devamsızlık alanı. Aynı formla gönderilir; vize girişleri kaybolmaz.
            try:
                eid_s, val = dv.split(":")
                eid_, val = int(eid_s), val == "1"
            except ValueError:
                abort(400)
            st = g.d.execute("select s.number, s.name, e.label from enrollments e join students s on s.id=e.student_id "
                             "where e.id=? and e.course_id=? and e.group_id=?", (eid_, cid, grp["id"])).fetchone()
            if not st:
                abort(404)
            if service.set_absent(g.d, c, eid_, val, g.user["id"], grp["id"]):
                who = f"{st['name'] or st['label']} ({st['number']})"
                flash(f"{who} dönem devamsızı işaretlendi: puanlama, bekleyen görevler ve başarı hesapları dışında. "
                      "Girilmiş notlar silinmedi." if val else
                      f"{who} yeniden değerlendirmede: önceki notları geri geldi, eksik görevler yeniden atandı.")
        if errors:
            flash("0–100 arasında olmayan değerler kaydedilmedi: " + ", ".join(errors[:5]))
        if conflicts:
            flash(f"{len(conflicts)} alanı siz ekranı açtıktan sonra başka bir hoca değiştirmiş; üzerine yazılmadı. "
                  "Güncel değer alanın altında. Kendi değerinizi korumak istiyorsanız tekrar kaydedin.")
        if errors or conflicts:
            return vize_render(c, grp, values, orig, marks, 409)
        return redirect(url_for("vize_page", cid=cid))

    @app.post("/studyo/<int:cid>/liste")
    @login_required(mode="yurutucu")
    def group_roster(cid):
        """Yürütücü yalnızca kendi grubunun öğrenci listesini aktarır ve yanlış eklenen öğrenciyi çıkarır."""
        c, grp = teacher_course(cid)
        if not grp:
            abort(403)
        ensure_open(c)
        f = request.form
        try:
            if f.get("act") == "sheet":
                rows = sheet_rows()
                res = service.apply_group_roster(g.d, c, grp["id"], rows, g.user["id"], f.get("dry") == "1")
                if f.get("dry") == "1":
                    return jsonify(results=res)
                sheet_flash(res, "öğrenci")
                if any(x["status"] == "hata" for x in res):
                    keep_failed("roster", [r for r in rows], res)
                    g.d.commit()
                    return vize_render(c, grp, status=422)
            elif f.get("act") == "import":
                added, updated = service.import_group_roster(g.d, c, grp["id"], f.get("roster", ""), g.user["id"])
                flash(f"{added} öğrenci eklendi, {updated} kaydın adı tamamlandı.")
            elif f.get("act") == "remove":
                service.remove_enrollment(g.d, c, int(f.get("eid", 0)), grp["id"], g.user["id"])
                flash("Öğrenci grubunuzdan çıkarıldı.")
            else:
                abort(400)
        except ValueError as ex:
            g.d.rollback()
            flash(str(ex))
        return redirect(url_for("vize_page", cid=cid) + "#liste")

    # ------------------------------------------------------------------ konuk jüri (fiziksel jürinin parçası)
    @app.post("/studyo/<int:cid>/konuk-davet")
    @login_required(mode="yurutucu")
    def guest_invite(cid):
        """Grubun yürütücüsü davet ettiği konuk jüri üyesini ekler ya da listeden çıkarır.
        Konukların hesabı yoktur; notlarını yürütücü fiziksel jüri formuna ayrı ayrı girer."""
        c, grp = teacher_course(cid)
        if not grp:
            abort(403)
        ensure_open(c)
        back = url_for("guest_page", cid=cid, **({"e": int(request.form["e"])} if request.form.get("e", "").isdigit() else {}))
        f, act = request.form, request.form.get("act")
        if act == "add":
            try:
                service.add_guest(g.d, cid, grp["id"], f.get("name", ""), f.get("institution", ""), g.user["id"])
                flash("Konuk jüri üyesi eklendi. Notlarını Konuk jüri ekranında her öğrenci için girebilirsiniz.")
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
        if is_genel():
            return c, None  # salt izleme (MiAK arşivi); yükleme/silme yetkisi yok
        grp = dbm.teacher_group(g.d, cid, g.user["id"])
        if not grp and not g.d.execute("select 1 from moderators where course_id=? and user_id=?",
                                       (cid, g.user["id"])).fetchone():
            abort(403)
        return c, grp

    @app.route("/studyo/<int:cid>/dosyalar")
    @login_required()
    def files_page(cid):
        c, grp = course_member(cid)
        my_unit = dbm.unit_key(grp) if grp else None
        data = evidence.inspect(g.d, app.config["DATA"], c)
        order = ([my_unit] if my_unit else []) + [u for u in data["us"] if u != my_unit]
        blind = blind_pending(c)
        crit = full_criteria(c)
        fields = evidence.dossier(g.d, c, crit)
        return render_template("files.html", c=c, grp=grp, order=order, my_unit=my_unit, **data,
                               CATS=fs.CATEGORIES, size=fs.human_size, EXAMS=evidence.EXAMS,
                               fields=fields, FIELDS=evidence.FIELDS, codes=miak.course_codes(crit), miak=miak,
                               gaps=evidence.checklist(g.d, c, crit, data, fields), blind=blind,
                               manager=can_manage(c) and not blind, report=can_view(c) and not blind,
                               max_mb=os.getenv("MODULUS_MAX_MB", "100"), allowed=sorted(fs.ALLOWED))

    @app.post("/studyo/<int:cid>/ders-dosyasi")
    @login_required()
    def save_dossier(cid):
        c = managed_course(cid)
        ensure_open(c)
        ensure_not_blind(c)
        fields = {k: request.form.get(k, "").strip() for k in evidence.FIELDS}
        if any(len(v) > 5000 for v in fields.values()):
            abort(400)
        g.d.execute("insert or replace into miak_dossier values(?,?)", (cid, json.dumps(fields, ensure_ascii=False)))
        dbm.log(g.d, g.user["id"], "Ders dosyası güncellendi", str(cid))
        flash("Ders dosyası kaydedildi.")
        return redirect(url_for("files_page", cid=cid))

    @app.post("/studyo/<int:cid>/ornek")
    @login_required()
    def sample_choice(cid):
        g.d.execute("begin immediate")
        c, grp = course_member(cid)
        ensure_open(c)
        f = request.form
        gid, exam, slot = f.get("gid", type=int), f.get("exam"), f.get("slot")
        gr = g.d.execute("select * from groups where id=? and course_id=?", (gid, cid)).fetchone()
        if not gr or not may_edit_unit(cid, dbm.unit_key(gr)) or (blind_pending(c) and
                (not grp or dbm.unit_key(grp) != dbm.unit_key(gr))):
            abort(403)
        if exam not in evidence.EXAMS or slot not in evidence.SLOTS:
            abort(400)
        target = url_for("files_page", cid=cid) + f"#{exam}-{gid}"
        if f.get("act") == "auto":
            g.d.execute("delete from miak_choices where group_id=? and exam=? and slot=?", (gid, exam, slot))
        else:
            reason = f.get("reason", "").strip()
            eid = f.get("eid", type=int)
            rows = [x for x in service.course_results(g.d, c) if x["e"]["group_id"] == gid]
            chosen = next((x for x in evidence.candidates(rows, exam) if x["e"]["id"] == eid), None)
            if not chosen:
                abort(403)
            if not reason or len(reason) > 300:
                flash("Seçiminiz için kısa bir gerekçe yazın.")
                return redirect(target)
            if slot == "pass" and chosen["score"] is not None and chosen["score"] < c["pass_mark"]:
                flash("Geçme sınırı altındaki çalışma sınırda geçer olarak seçilemez.")
                return redirect(target)
            g.d.execute("insert or replace into miak_choices values(?,?,?,?,?)", (gid, exam, slot, eid, reason))
        dbm.log(g.d, g.user["id"], "MiAK örnek seçimi", f"{cid} {gid} {exam} {slot} " + f.get("eid", "otomatik"))
        flash("Örnek seçimi güncellendi.")
        return redirect(target)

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
        exam, code = "final", ""
        if cat == "miak":
            exam = f.get("exam", "final")
            code = f.get("code", "")
            if exam not in evidence.EXAMS or (code and code not in miak.course_codes(dbm.criteria(c))):
                abort(400)
            if blind_pending(c) and (not grp or dbm.unit_key(grp) != unit):
                abort(403)
            eid = f.get("eid", type=int)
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
                        "uploaded_by,exam,evidence_code) values(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (cid, unit, grp["id"] if grp and dbm.unit_key(grp) == unit else None, eid, cat,
                         f.get("title", "").strip()[:120], name, stored, size, g.user["id"], exam, code))
            dbm.log(g.d, g.user["id"], "dosya yüklendi", f"{cid} {unit} {cat} {exam if eid else ''} {eid or ''}: {name}")
            n += 1
        if n:
            flash(f"{n} dosya yüklendi.")
        return redirect(url_for("files_page", cid=cid) + (f"#{exam}-{e['group_id']}" if eid else f"#{cat}"))

    @app.post("/dosya/<int:fid>/sil")
    @login_required()
    def file_delete(fid):
        r = g.d.execute("select * from files where id=?", (fid,)).fetchone()
        if not r:
            abort(404)
        c, grp = course_member(r["course_id"])
        ensure_open(c)
        if r["category"] == "miak" and blind_pending(c) and (not grp or dbm.unit_key(grp) != r["unit"]):
            abort(403)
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
        c, grp = course_member(r["course_id"])
        if r["category"] == "miak" and blind_pending(c) and (not grp or dbm.unit_key(grp) != r["unit"]):
            abort(403)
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
        out = [f"{c['term']} · Stüdyo {c['studio']} · {crit['topic']}", "=" * 60, ""]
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
        out += ["", "DEĞERLENDİRME KURALLARI", f"* {calc_text(c)}",
                "* Her projeye üç ana görüş: fiziksel jüri ve iki bağımsız jüri (öğrencinin grubunun/biriminin dışından).",
                "* Fiziksel jüri notu = yürütücü ekibin tek ortak puanı ile puan veren her konuk jüri üyesinin puanının "
                "eşit aritmetik ortalaması (konuk yoksa yürütücü ekip puanı); her üyenin notu ayrı ayrı kaydedilir.",
                "* Görüşler birbirini görmeden kilitlenir. Üç ana görüş tamamlanmadan not kesinleşmez.",
                f"* Dönem notu = vize %{c['vize_weight']:g} + final %{100 - c['vize_weight']:g}; geçme sınırı "
                f"{c['pass_mark']:g}; final barajı {c['final_min']:g}.",
                "* Hakeme gider: görüşler geçme sınırının ya da final barajının iki yanındaysa; "
                + ("" if c["calc"] == "v1" else "üç ana görüş de bir kritik ölçütü 2'nin altında bulduysa; ")
                + "geçen projede bir ya da daha fazla ana görüş kritik ölçütü 2'nin altında bulduysa"
                + (f"; görüşler arası en büyük fark {c['diff_threshold']:g} puan ya da üstüyse" if c["diff_threshold"] else "")
                + "; koordinatör gerekçeyle incelemeye aldıysa. Hakem önce kör görüş verir, sonra gerekçeli nihai notu "
                "yazar. Hakem puanı otomatik bir formülle nota katılmaz.",
                "* MiAK yeterlilik oranı final notundan ayrı hesaplanır: eşlenen ölçütlerde üç ana görüşün düzey ortalaması.",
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

    @app.get("/studyo/<int:cid>/ders.pdf")
    @login_required()
    def course_pdf(cid):
        c = viewed_course(cid)
        ensure_not_blind(c)
        crit, results = full_criteria(c), service.course_results(g.d, c)
        data = evidence.inspect(g.d, app.config["DATA"], c, results)
        fields = evidence.dossier(g.d, c, crit)
        gaps = evidence.checklist(g.d, c, crit, data, fields)
        summary = course_file_summary(c, crit, results)
        text = evidence.dossier_text(g.d, c, crit, data, fields, gaps, summary)
        return send_file(io.BytesIO(coursepdf.render(text)), mimetype="application/pdf", as_attachment=True,
                         download_name=f"EK3_Studyo_{c['studio']}_{cid}.pdf")

    @app.get("/studyo/<int:cid>/miak.zip")
    @login_required()
    def miak_zip(cid):
        c = viewed_course(cid)
        ensure_not_blind(c)
        crit = full_criteria(c)
        results = service.course_results(g.d, c)
        history = miak.history(g.d, cid)
        status = miak.STATES[history[0]["action"]] if history else "Taslak"
        status_line = "MiAK eşlemesi · " + status
        if not history or history[0]["action"] != "approve":
            status_line += " · Ön izleme, program raporuna dahil edilmedi."
        data = evidence.inspect(g.d, app.config["DATA"], c, results)
        fields = evidence.dossier(g.d, c, crit)
        missing = evidence.checklist(g.d, c, crit, data, fields)
        buf = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            evidence.append_archive(z, app.config["DATA"], data, crit, missing)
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
            yl = [status_line, f"Hedef: öğrencilerin %{bench:g}'i düzey {miak.THRESHOLD} (asgari yeterli) ve üstü", "",
                  "Kod;Yeterlilik;Düzey;Eşlenen ölçütler;Öğrenci;Ortalama düzey;Düzey 2+ oranı %;Hedef"]
            for code in miak.course_codes(crit):
                o, r_ = miak.OUTCOMES[code], rep[code]
                labs = ", ".join(lab for lab, codes in zip(crit["labels"], crit["miak"]) if code in codes)
                yl.append(";".join(str(x) for x in [code, o["name"], o["level"], labs, r_["n"],
                                                    "" if r_["mean"] is None else r_["mean"],
                                                    "" if r_["pct"] is None else r_["pct"],
                                                    "veri yok" if r_["ok"] is None else ("sağlandı" if r_["ok"] else "altında")]))
            z.writestr("MiAK_yeterlilik_raporu.csv", "\ufeff" + "\n".join(yl))
            decisions = ["İşlem;Tarih (UTC);Ad soyad;Rol;Açıklama;Ölçüt;Yeterlilikler"]
            for h in reversed(history):
                snap = dbm.criteria(h)
                for lab, codes in zip(snap["labels"], snap.get("miak", [])):
                    decisions.append(miak.csv_row(miak.ACTIONS[h["action"]], h["at"], h["actor_name"],
                                                  service.mode_label(h["actor_mode"]), h["reason"], lab,
                                                  ", ".join(codes)))
            z.writestr("MiAK_karar_gecmisi.csv", "\ufeff" + "\n".join(decisions))
            notes, _ = service.improvement_notes(g.d, c)
            improvements = [status_line, "Yeterlilik;Düzey 2+ oranı %;Hedef %;İyileştirme notu;Yazan;Tarih (UTC);Sorumlu;Hedef tarih;Uygulama kanıtı"]
            for code, r in rep.items():
                note = notes.get(code)
                if r["ok"] is False or note:
                    improvements.append(miak.csv_row(miak.label(code), r["pct"], bench,
                                                     note["note"] if note else "Not bekleniyor",
                                                     note["name"] if note else "", note["at"] if note else "",
                                                     *([note[k] for k in ("owner","due","proof")] if note else [""] * 3)))
            z.writestr("MiAK_iyilestirme.csv", "\ufeff" + "\n".join(improvements))
            # MiAK 1.7.1 g: konuk jüri katkısı
            gl = ["Konuk jüri üyesi;Kurum / unvan;Grup;Davet eden yürütücü;Not verdiği proje;Ortalama puan;"
                  "Yürütücü notuna göre fark"]
            for row in service.guest_report(g.d, c, results):
                gg = row["g"]
                gl.append(";".join(str(x) for x in [gg["name"], gg["institution"], gg["group_code"], gg["inviter"] or "",
                                                    gg["n_scores"], "" if gg["avg_score"] is None else gg["avg_score"],
                                                    "" if row["diff"] is None else row["diff"]]))
            z.writestr("Konuk_juri.csv", "\ufeff" + "\n".join(gl))
            summary = course_file_summary(c, crit, results)
            text = evidence.dossier_text(g.d, c, crit, data, fields, missing, summary)
            z.writestr("Ders_dosyasi_ozeti.txt", status_line + "\n" + summary)
            z.writestr("EK3_Ders_dosyasi.pdf", coursepdf.render(text))
            info = [f"{c['term']} · Stüdyo {c['studio']} · {crit['topic']}", status_line,
                    "Her şube ve sınav ayrı değerlendirilir. İyi en yüksek, Orta ortanca, Sınırda geçer "
                    "ise geçme sınırını sağlayan en düşük nottur. Hoca seçimleri gerekçesiyle kaydedilir.",
                    "Orta isteğe bağlıdır. Aynı çalışma birden fazla düzeye karşılık gelebilir.",
                    "* MiAK_sinav_kanitlari.csv: 1. vize, 2. vize ve final örnekleri ile dosya yolları",
                    "* MiAK_ornek_projeler.csv: final örnekleri ve ölçüt ortalamaları",
                    "* EK3_Ders_dosyasi.pdf: ders bilgileri, istatistikler ve eksik listesi",
                    "* Olcut_duzey_matrisi.csv: her ölçütte 0–4 düzeylerinin dağılımı",
                    "* MiAK_yeterlilik_raporu.csv: ölçütlerin MiAK yeterliliklerine eşlemesi ve sağlanma oranları",
                    "* MiAK_karar_gecmisi.csv: dönem boyunca kaydedilen eşlemeler, işlemler ve karar gerekçeleri",
                    "* MiAK_iyilestirme.csv: hedef altındaki yeterlilikler ve iyileştirme notları",
                    "* Konuk_juri.csv: fiziksel jürideki konuk üyeler ve verdikleri notlar",
                    "* Ders_dosyasi_ozeti.txt: ölçütler, değerlendirme kuralları ve jüri yapısı", ""]
            info += (["Eksik dosyalar:"] + missing) if missing else ["Tüm örnek projelerin dosyaları yüklenmiş."]
            z.writestr("BENIOKU.txt", "\n".join(info))
        dbm.log(g.d, g.user["id"], "MiAK arşivi indirildi", str(cid))
        name = f"MiAK_{c['term']}_Studyo_{c['studio']}.zip".replace(" ", "_")
        length = buf.tell()
        buf.seek(0)

        def chunks():
            with buf:
                while chunk := buf.read(256 * 1024):
                    yield chunk

        resp = Response(chunks(), mimetype="application/zip",
                        headers={"Content-Disposition": attachment(name), "Content-Length": str(length)})
        resp.call_on_close(buf.close)
        return resp

    # ------------------------------------------------------------------ hakem
    @app.route("/studyo/<int:cid>/hakem")
    @login_required(mode="hakem")
    def moderation(cid):
        c = course_or_404(cid)
        if not g.d.execute("select 1 from moderators where course_id=? and user_id=?",
                           (cid, g.user["id"])).fetchone():
            abort(403)
        crit = full_criteria(c)
        items = service.moderation_items(g.d, c, g.user["id"])
        return render_template("moderate.html", c=c, crit=crit, items=items,
                               levels=lambda r: json.loads(r["levels"]) if r and r["levels"] else None)

    @app.post("/studyo/<int:cid>/hakem/<int:eid>")
    @login_required(mode="hakem")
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
        # Hakem yalnızca kendisine atanan projeyi inceler (atama: service.assign_moderators, yük dengeli).
        if not mod or mod["user_id"] != g.user["id"]:
            abort(403)
        if request.form.get("act") == "blind":
            if mod["locked_at"] or g.user["id"] not in service.eligible_moderators(g.d, cid, it):
                abort(403)
            try:
                levels = [int(request.form[f"k{i}"]) for i in range(len(crit["labels"]))]
                sc = rules.score(levels, crit["weights"])
            except (KeyError, ValueError):
                flash("Bütün ölçütleri işaretleyin.")
                return redirect(back)
            g.d.execute("update reviews set levels=?, score=?, note=?, locked_at=current_timestamp "
                        "where id=? and locked_at is null",
                        (json.dumps(levels), sc, request.form.get("note", "").strip()[:600], mod["id"]))
            dbm.log(g.d, g.user["id"], "hakem kör görüşü", f"{eid}: {sc}")
            return redirect(back)
        if request.form.get("act") == "decide":
            if not mod["locked_at"]:
                abort(403)  # önce kör görüş: diğer puanlar görülmeden karar verilemez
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
