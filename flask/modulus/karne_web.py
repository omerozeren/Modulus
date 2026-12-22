"""Karne çalışma alanı. Tüm plan güncellemeleri sürüm kontrollü tek işlem içindedir."""
from collections import defaultdict
import json
import sqlite3

from flask import abort, current_app, flash, g, redirect, render_template, request, send_file, session, url_for
from io import BytesIO

from . import balance, db, karne as k, karne_pool as pool, karne_reports as reports, service, sheet, submissions, xlsx

TABS = {"ogrenciler": "Öğrenciler", "plan": "Yürütücüler", "dagitim": "Dağıtım", "kesin": "Kesinleştirme"}


FILTERS = ("missing", "repeat", "overlap", "unplaced", "review", "pin")


def list_filter():
    value = request.args.get("filter", request.form.get("back_filter", g.get("resume_filter", "")))
    return value if value in FILTERS else ""


def access():
    if not g.user or not (g.user["role"] == "admin" or
                          g.mode == "karne" and service.karne_coordinator(g.d) == g.user["id"]):
        abort(403)


def limits(f):
    nums = [int(f.get(key) or 0) for key in ("low","target","high")]
    balance.recommend(1,*nums)
    if nums[-1] > 5000:
        raise ValueError("Maksimum kapasite çok yüksek.")
    return nums


def configure(p, f, scope):
    new = limits(f)
    selected = k.scope_of(p,scope)
    for s in selected:
        groups = [dict(gr) for gr in k.planned_groups(p,s)]
        if "count_"+s in f:
            size = f.get("count_"+s)
            if size:
                p["planned"][s] = int(size)
            else:
                p["planned"].pop(s,None)
        for i, gr in enumerate(groups):
            name = f"g_{s}_{i}"
            if name+"_seen" not in f:
                raise ValueError("Grup bilgileri eksik. Sayfayı yenileyin.")
            k.capacity(gr, [int(uid) for uid in f.getlist(name) if uid], new,
                       int(f.get(name+"_aim") or 0), int(f.get(name+"_max") or 0))
        p["studio_limits"][s] = new
        k.stage_groups(p,s,groups)
    if not scope:
        p["limits"] = new
    k.resize(p,selected)
    k.validate_staff(g.d,p,False,selected,planned=True)
    if not scope:
        g.d.execute("insert or replace into meta values('karne_limits',?)", (k.encode(new),))


def draft_key(p,s):
    return f"karne_draft:{g.user['id']}:{p['id']}:{s}"


def draft_base(p,s):
    return k.fingerprint([k.planned_groups(p,s),k.limits_for(p,s),p["planned"].get(s)])


def drafts(p):
    saved = {}
    for s in balance.STUDIOS:
        if s in p["locked"]:
            continue
        entry = g.d.execute("select value from meta where key=?", (draft_key(p,s),)).fetchone()
        if entry:
            saved[s] = json.loads(entry[0])
    return saved


def confirm(f, scope):
    if f.get("confirm") != (scope or "all"):
        raise ValueError("Kapsamı ve sayıları kontrol edip işlemi onaylayın.")


def preview_context(rows):
    matches = {}
    for r in rows:
        for key, label, options in r["pick"]:
            matches.setdefault(label, (key, options))
    return matches


def import_rows(f, actor):
    kind = f.get("kind")
    if kind not in pool.HEADERS:
        abort(400)
    if f["act"] == "preview":
        up = request.files.get("file")
        if up and up.filename:
            data = up.read(10*1024*1024+1)
            if len(data) > 10*1024*1024:
                raise ValueError("Excel dosyası en fazla 10 MB olabilir.")
            grid = xlsx.read_file(up.filename,data)
        else:
            grid = sheet.parse_text(f.get("text",""))
        rows = pool.parse(grid,kind)
        review = pool.preview(g.d,rows,kind)
        session["karne_payload"] = k.fingerprint([kind,rows])
        session["karne_preview"] = k.fingerprint([kind,rows,review])
        return page("ogrenciler", None, review=review, kind=kind, raw=k.encode(rows),
                    matches=preview_context(review), errors=sum(bool(r["errors"]) for r in review))
    rows = json.loads(f.get("data","[]"))
    if not isinstance(rows,list) or not rows or len(rows)>5000 or any(not isinstance(r,dict) for r in rows):
        abort(400)
    if session.get("karne_payload") != k.fingerprint([kind,rows]):
        raise ValueError("Önizleme değişti. Listeyi yeniden kontrol edin.")
    review = pool.preview(g.d,rows,kind)
    if session.get("karne_preview") != k.fingerprint([kind,rows,review]):
        raise ValueError("Önizleme veya kayıtlar değişti. Listeyi yeniden kontrol edin.")
    matches = preview_context(review)
    choices = {key:f.get(matches[label][0],"") for r in review for key,label,_ in r["pick"]}
    reviewed = pool.preview(g.d,rows,kind,choices)
    if any(r["errors"] for r in reviewed):
        return page("ogrenciler",None,review=reviewed,kind=kind,raw=k.encode(rows),matches=matches,
                    errors=sum(bool(r["errors"]) for r in reviewed)),422
    pool.apply_import(g.d,reviewed,kind,actor)
    session.pop("karne_preview",None)
    session.pop("karne_payload",None)
    flash(f"{len(rows)} kayıt aktarıldı. Açık dönem planında havuzu yenileyebilirsiniz.")
    return redirect(url_for("karne"))


def staff_accounts(f, actor):
    """Karne girişinden yürütücü hesabı açma. Önce önizleme; hatasız liste onaylanınca hesaplar açılır.
    Kayıtlı kişi için yeni hesap açılmaz (kimlik e-posta ya da personel numarasıdır)."""
    text = f.get("people","")
    if len(text) > 200000:
        abort(413)
    grid = sheet.strip_empty(sheet.parse_text(text))
    guessed = sheet.guess(grid,"accounts") if grid else {"roles":[],"header":False}
    rows = sheet.apply(grid,guessed["roles"],guessed["header"],"accounts") if grid else []
    if not rows:
        raise ValueError("Yürütücü listesini yapıştırın: ad soyad ve kurumsal e-posta ya da personel no.")
    if len(rows) > sheet.MAX_ROWS:
        abort(413)
    demo = current_app.config.get("DEMO",False)
    pid = f.get("pid",type=int)
    review,_ = service.create_accounts_bulk(g.d,rows,"yurutucu",actor,demo,dry=True)
    failed = any(r["status"]=="hata" for r in review)
    if f.get("step") != "create" or failed:
        return page("plan",pid,staff_preview=list(zip(rows,review)),people=text,staff_failed=failed),\
            (422 if failed and f.get("step")=="create" else 200)
    results,creds = service.create_accounts_bulk(g.d,rows,"yurutucu",actor,demo)
    opened = sum(r["status"] in ("yeni","uyari") for r in results)
    known = sum(r["status"]=="kayitli" for r in results)
    text = f"{opened} yürütücü hesabı açıldı" + (f", {known} kişinin hesabı zaten vardı" if known else "") + "."
    back = url_for("karne",tab="plan",plan=pid,studio=f.get("back_s") or None)
    if creds:
        return render_template("credentials.html",creds=creds,back=back,title="Yürütücü hesapları açıldı",
                               intro=text+" Parolalar yalnızca bir kez gösterilir. Yürütücüleri şimdi gruplara "
                                          "seçebilirsiniz.")
    flash(text)
    return redirect(back)


def redirect_page(tab,p=None,**query):
    return redirect(url_for("karne",tab=tab,plan=p and p["id"],**query))


def post():
    d, f, actor = g.d, request.form, g.user["id"]
    act = f.get("act","")
    if act in ("preview","import"):
        return import_rows(f,actor)
    if act == "accounts":
        return staff_accounts(f,actor)
    if act == "student":
        pool.set_student(d,f.get("sid",type=int),sheet.clean(f.get("number")),sheet.clean(f.get("name")),
                         f.get("status"),bool(f.get("active")),actor)
        flash("Öğrenci bilgileri kaydedildi.")
        return redirect(url_for("karne",tab="ogrenciler",plan=f.get("pid"),studio=f.get("back_s") or None,
                                filter=list_filter() or None))
    if act == "create":
        pid = k.create(d,f.get("term",""),actor)
        return redirect(url_for("karne",tab="ogrenciler",plan=pid))
    p = k.get(d,f.get("pid",type=int))
    s, sid, code = f.get("studio",""), f.get("sid",type=int), f.get("code","")
    back = f.get("back_s") or s
    if s and s not in balance.STUDIOS:
        abort(400)
    if act == "publish" and (p["final"] or s in p["locked"]):
        return redirect_page("kesin",p,studio=s or None)
    if act in ("pin","move","swap","override","enable","disable"):
        actual = k.find(p,sid)["studio"]
        if (back and back != actual) or (s and s != actual):
            abort(403)
        back = actual
    else:
        actual = s
    # Kapsamı sunucudaki güncel kayıttan belirle. Havuz ve stüdyolar arası işlemler ortak kalır.
    scoped = ("configure", "previous", "draft", "discard", "match", "again", "distribute", "publish",
              "pin", "move", "swap", "enable", "disable", "correct_group")
    studio = actual if act in scoped else ""
    current = k.revision_matches(p, f.get("rev", type=int), studio)
    if act == "draft":
        if (not s or s in p["locked"] or back!=s or request.args.get("studio") not in (None,"",s)
                or not current or f.get("base") != draft_base(p,s)):
            return "Plan değişti",409
        data = {key:f.getlist(key) for key in f if key in ("low","target","high","count_"+s)
                or key.startswith("g_"+s+"_")}
        payload = k.encode(dict(base=f["base"],fields=data))
        if len(payload)>250000:
            abort(413)
        d.execute("insert or replace into meta values(?,?)",(draft_key(p,s),payload))
        return "",204
    if not current:
        if studio:
            raise ValueError(f"STD {studio} veya dönem planı değişti. Seçimleriniz kaydedilmedi. "
                             "Güncel bilgileri kontrol edip yeniden kaydedin.")
        raise ValueError("Başka bir işlem bu planı güncelledi. Güncel listeyi kontrol edin.")
    tab, details, credentials = "plan", "", []
    if act in ("previous","configure","discard") and (
            (back and back!=s) or request.args.get("studio") not in (None,"",s)):
        raise ValueError("Önce stüdyoyu seçin.")
    if act == "match" and (not s or (back and back!=s) or request.args.get("studio") not in (None,"",s)):
        raise ValueError("Önce stüdyoyu seçin.")
    if act == "match" and s in drafts(p):
        raise ValueError("Önce Yürütücüler adımındaki taslak değişiklikleri kaydedin veya geri alın.")
    if act == "discard" and s:
        d.execute("delete from meta where key=?",(draft_key(p,s),))
        return redirect_page("plan",p,studio=s)
    if act in ("again","publish","distribute"):
        if ((s and ((back and s!=back) or request.args.get("studio") not in (None,"",s))) or
                (not s and (back or request.args.get("studio")) and f.get("all")!="1")):
            raise ValueError("İşlem kapsamını seçin.")
        selected = k.targets(p,s)
        if act == "publish" or set(selected).intersection(p["distributed"]):
            confirm(f,s)
        if set(drafts(p)).intersection(selected) and act!="distribute":
            raise ValueError("Önce Yürütücüler adımındaki taslak değişiklikleri kaydedin veya geri alın.")
    if actual in p["locked"] and act in ("add","correct_group","disable","enable","move","pin"):
        tab = "kesin"
        if act == "correct_group":
            details = k.change_group(d,p,s,code,[int(uid) for uid in f.getlist("teacher") if uid],
                                     int(f.get("aim") or 0),int(f.get("maximum") or 0))
        elif act == "pin":
            details = k.manual(p,sid,act)
        else:
            if act == "add" and not sid:
                sid = pool.set_student(d,None,sheet.clean(f.get("number")),sheet.clean(f.get("name")),
                                       "active",True,actor)
            details = k.correct(d,p,sid,act,code,s)
            if act == "add":
                credentials = submissions.auto_issue(d,[k.find(p,sid)["number"]],actor)
    elif act == "refresh":
        k.refresh(d,p)
        tab,details = "ogrenciler","Havuz yenilendi"
    elif act == "override":
        r = k.find(p,sid)
        k.scope_of(p,actual)
        k.override(r,f.get("desired",""))
        k.scope_of(p,r["studio"])
        k.resize(p,{actual,r["studio"]}-{""},preserve=True)
        tab = "ogrenciler"
        details = f"{r['number']} · öneri {r['suggested']} → {r['studio'] or 'dahil değil'}"
    elif act == "previous":
        k.previous_groups(d,p,f.get("previous",""),s)
        details = "Yürütücü planı alındı · " + f.get("previous","")
    elif act in ("configure","distribute","again"):
        if act != "again":
            configure(p,f,s)
            if s:
                d.execute("delete from meta where key=?",(draft_key(p,s),))
        if act in ("distribute","again"):
            k.run(d,p,s)
            details,tab = "Sabitler korunarak dağıtıldı","dagitim"
        else:
            details = "Grup ve kapasite planı kaydedildi"
    elif act in ("pin","move","swap"):
        k.scope_of(p,actual)
        other = next((r["sid"] for r in p["rows"] if r["number"] == f.get("other","").strip()),None)
        details,tab = k.manual(p,sid,act,code,other),"dagitim"
    elif act == "publish":
        credentials = k.publish(d,p,actor,s)
        details,tab = "Dağılım kesinleşti","kesin"
    elif act == "match":
        moves = k.match_staff(d,p,s)
        names = {uid:u["name"] for uid,u in pool.teachers(d).items()}
        tab = "dagitim"
        details = ("Önerilen yürütücü eşleşmesi uygulandı · " +
                   "; ".join(f"{code}: {', '.join(names.get(u,str(u)) for u in new)}" for code,_,new in moves)
                   if moves else "Yürütücü eşleşmesi zaten en uygun durumda")
    else:
        abort(400)
    if act in ("configure","previous","again","distribute","publish","match"):
        details = ("STD "+s if s else "Tüm açık stüdyolar") + " · " + details
    if act in ("configure","previous") and any(x in p["pending"] for x in k.scope_of(p,s)):
        flash("Mevcut dağılım korundu. Yeni planı uygulamak için Dağıtım adımında yeniden dağıtımı onaylayın.")
    k.save(d,p,actor,details,studio)
    flash(details)
    if credentials:
        return render_template("credentials.html",creds=[],student_creds=credentials,
                               title=details,back=url_for("karne",tab=tab,plan=p["id"],studio=back or None))
    flag = list_filter() if act in ("pin", "move", "swap", "enable", "disable", "override") else ""
    return redirect_page(tab,p,studio=back or None,filter=flag or None,edit=sid if act=="pin" else None)


def progress(p, s, x, unsaved):
    """Bir stüdyonun dört adımdaki durumu ve sıradaki tek işi.
    Dönüş: {"done": {adım: bool}, "title", "text", "tab", "button", "ok"}"""
    groups = k.planned_groups(p, s)
    staffed = bool(groups) and all(gr["teachers"] for gr in groups)
    placed = s in p["distributed"] and s not in p["pending"] and not x["unplaced"]
    done = {"ogrenciler": bool(x["n"]), "plan": staffed and s not in unsaved, "dagitim": placed,
            "kesin": s in p["locked"]}
    def step(title, text, tab, button, ok=False):
        return dict(done=done, title=title, text=text, tab=tab, button=button, ok=ok)
    if s in p["locked"]:
        return step(f"STD {s} kesinleşti", "Öğrenci listeleri İndir menüsünde. Sonradan gelen öğrenciyi veya grup "
                    "değişikliğini bu ekrandan yapabilirsiniz.", "", "", True)
    if not x["n"]:
        return step("Bu stüdyoda öğrenci yok", "Öğrenciler adımında havuzu ve önerileri kontrol edin.",
                    "ogrenciler", "Öğrencilere git")
    if s in unsaved:
        return step("Kaydedilmemiş yürütücü seçimi var", "Yürütücüler adımında planı kaydedin ya da taslağı geri alın.",
                    "plan", "Yürütücülere dön")
    if not groups:
        return step("Grupları planlayın", "Grup sayısını ve yürütücüleri belirleyin.", "plan", "Yürütücülere git")
    if s not in p["distributed"]:
        return step("Öğrencileri gruplara dağıtın", "Yürütücüler henüz belli değilse grupları boş bırakıp şimdi "
                    "dağıtabilir, yürütücüleri sonra seçebilirsiniz.", "dagitim", "Dağıtıma geç")
    if s in p["pending"]:
        return step("Grup planı değişti, yeniden dağıtın", "Mevcut dağılım korunuyor. Yeni plan yeniden dağıtımla "
                    "uygulanır.", "dagitim", "Dağıtıma geç")
    if x["unplaced"]:
        return step(f"{x['unplaced']} öğrenci gruplara sığmadı", "Grup sayısını ya da üst sınırı artırıp yeniden "
                    "dağıtın.", "plan", "Kapasiteyi düzenle")
    if not staffed:
        return step("Yürütücüsüz grup var", "Kesinleştirmeden önce her gruba en az bir yürütücü seçin.", "plan",
                    "Yürütücüleri seç")
    return step("Dağılım hazır", "Gruplardaki dengeyi kontrol edin, sonra stüdyoyu kesinleştirin.", "kesin",
                "Kesinleştirmeye geç")


def page(tab,pid,**extra):
    d = g.d
    plans = d.execute("select id,term,final from karne_plans order by id desc").fetchall()
    staff = pool.teachers(d)
    names = {uid:u["name"] for uid,u in staff.items()}
    available = {uid:u for uid,u in staff.items() if u["active"]}
    scope = request.args.get("studio",g.get("resume_studio",""))
    if scope and scope not in balance.STUDIOS:
        scope = ""
    if tab not in TABS:
        abort(404)
    if not pid and plans:
        pid = next((x["id"] for x in plans if not x["final"]),plans[0]["id"])
    p = k.get(d,pid) if pid else None
    flags = list_filter()
    if request.method=="GET":
        cursor = k.encode(dict(tab=tab,plan=pid,studio=scope,filter=flags))
        d.execute("insert or replace into meta values(?,?)",(f"karne_cursor:{g.user['id']}",cursor))
        d.commit()
    ctx = dict(staff=staff,available=available,names=names,tab=tab,tabs=TABS,plans=plans,p=p,scope=scope,
               studios=balance.STUDIOS,statuses=pool.STATUSES,outcomes=pool.RESULTS,headers=pool.HEADERS,
               excluded=pool.EXCLUDE,**extra)
    if "review" in extra:
        return render_template("karne.html",**ctx)
    live = pool.population(d,p["term"] if p else "") if tab=="ogrenciler" or not p else []
    if tab=="ogrenciler":
        ctx.update(active_n=sum(r["active"] for r in live),missing_n=sum(r["missing"] for r in live),
                   pool_n=len(live),stale=p and not p["final"] and k.fingerprint(live)!=p["source"])
    if not p:
        blank = dict(groups={s:[] for s in balance.STUDIOS},rows=live,limits=k.DEFAULTS,studio_limits={})
        report = k.summary(blank)
        ctx.update(report=report,rows=[r for r in live if r["studio"]==scope] if scope or flags=="review" else [],
                   flags=flags,review_n=sum(not r["studio"] for r in live))
        return render_template("karne.html",**ctx)
    report = k.summary(p)
    remaining = [] if p["final"] else k.targets(p)
    pending = drafts(p)
    def counts(studios):
        return dict(studios=len(studios),groups=sum(len(k.planned_groups(p,s)) for s in studios),
                    students=sum(report[s]["n"] for s in studios),
                    ready=bool(studios) and all(s in p["distributed"] and s not in p["pending"] and
                      not report[s]["unplaced"] and s not in pending and
                      all(gr["teachers"] for gr in p["groups"][s]) for s in studios))
    if scope:
        ctx["next"] = progress(p,scope,report[scope],pending)
    else:
        waiting = [(s,progress(p,s,report[s],pending)) for s in balance.STUDIOS
                   if report[s]["n"] and s not in p["locked"]]
        ctx["waiting"] = waiting
    ctx.update(remaining=remaining,whole=counts(remaining),one=counts([scope]) if scope else None,
               locked=scope in p["locked"],drafts=pending,review_n=sum(not r["studio"] for r in p["rows"]),
               config={s:k.planned_groups(p,s) for s in balance.STUDIOS},
               limits=k.limits_for(p,scope),base=draft_base(p,scope) if scope else "")
    jobs = defaultdict(list)
    for s, groups in ctx["config"].items():
        for gr in groups:
            for uid in gr["teachers"]:
                jobs[uid].append(f"STD {s} · {gr['code']}")
    for c in k.courses(d,p["term"]).values():
        for u in d.execute("select gt.user_id,g.code from group_teachers gt join groups g on g.id=gt.group_id "
                           "where g.course_id=?", (c["id"],)):
            label = f"STD {c['studio']} · {u['code']}"
            if label not in jobs.get(u["user_id"],[]):
                jobs[u["user_id"]].append(label)
    teachable = available
    prior = sorted({r[0] for r in d.execute("select distinct term from courses")
                    if db.term_parts(r[0])["sort"][:2] < db.term_parts(p["term"])["sort"][:2]},
                   key=lambda x:db.term_parts(x)["sort"],reverse=True)
    if scope in p["locked"]:
        people = {r["id"]:r for r in d.execute("select id,number,name,active from students order by number")}
        enrolled = set()
        for row in p["rows"]:
            if row["studio"]:
                enrolled.add(row["sid"])
                row["name"] = people[row["sid"]]["name"]
        ctx.update(candidates=[v for uid,v in people.items() if v["active"] and uid not in enrolled])
    if scope and tab=="dagitim":
        moves,before,after = k.suggest_staff(p,scope)
        ctx.update(suggestion=dict(moves=moves,before=before,after=after) if moves else None)
    if scope and scope in p["distributed"] and scope not in p["locked"]:
        ctx["staffless"] = k.staffless(p,scope)
    why = {r["sid"]:k.explain(p,r,names) for r in p["rows"]}
    selected = request.args.get("edit",type=int)
    row = next((r for r in p["rows"] if r["sid"] == selected and r["studio"]==scope),None)
    if row and scope in p["locked"] and row.get("eid"):
        ctx["impact"] = k.impact(d,row["eid"])
    if scope in p["locked"] and request.args.get("group"):
        gr = k.get_group(p,scope,request.args["group"])
        impacts = [(r,k.impact(d,r["eid"])) for r in k.active(p,scope) if r["group"]==gr["code"]]
        ctx.update(editgroup=gr,impacts=impacts)
    rows = [r for r in p["rows"] if r["studio"]==scope] if scope or flags=="review" else []
    if tab=="ogrenciler":
        actual = {r["sid"]:r for r in live}
        rows = [dict(r,active=actual[r["sid"]]["active"],name=actual[r["sid"]]["name"],
                     status=actual[r["sid"]]["status"]) for r in rows if r["sid"] in actual]
        old_ids = {r["sid"] for r in p["rows"]}
        extra_rows = [dict(r,studio="",reason="Planda yok",outside=True) for r in live if r["sid"] not in old_ids]
        ctx["review_n"] += len(extra_rows)
        if flags=="review":
            rows.extend(extra_rows)
    if flags in FILTERS:
        rows = [r for r in rows if {"missing":r["missing"],"repeat":r["repeat"],"overlap":why.get(r["sid"]),
                                    "unplaced":not r["group"],"review":not r["studio"],"pin":r["pin"]}[flags]]
    log = d.execute("select a.at,a.detail,u.name from audit a left join users u on u.id=a.user_id "
                    "where a.action='Karne planı' and a.detail like ? order by a.id desc limit 50",
                    (str(pid)+" · %",)).fetchall()
    ctx.update(rows=rows,report=report,jobs=dict(jobs),prior=prior,why=why,selected=row,flags=flags,
               log=log,teachable=teachable,totals={key:sum(x[key] for x in report.values()) for key in
               ("n","repeat","new","suggested","unplaced","overlaps","missing","deficit")},
               planned=sum(len(g) for g in ctx["config"].values()))
    if tab=="plan":
        ctx["totals"]["deficit"] = sum(max(0,report[s]["n"]-sum(g["max"] for g in groups))
                                       for s,groups in ctx["config"].items())
    else:
        ctx["planned"] = sum(len(g) for g in p["groups"].values())
    return render_template("karne.html",**ctx)


def register(app):
    @app.route("/karne",methods=["GET","POST"])
    def karne():
        access()
        tab = request.args.get("tab","ogrenciler")
        pid = request.args.get("plan",type=int)
        if request.method=="GET" and not request.args:
            last = g.d.execute("select value from meta where key=?", (f"karne_cursor:{g.user['id']}",)).fetchone()
            if last:
                saved = json.loads(last[0])
                tab,pid = saved["tab"],saved["plan"]
                g.resume_studio = saved["studio"]
                g.resume_filter = saved.get("filter","")
        try:
            if request.method == "POST":
                g.d.execute("begin immediate")
                access()
                result = post()
                g.d.commit()
                return result
            return page(tab,pid)
        except (ValueError,sqlite3.IntegrityError,TypeError,KeyError) as ex:
            g.d.rollback()
            text = str(ex) if isinstance(ex,ValueError) else "Girilen değerleri ve ilişkili kayıtları kontrol edin."
            flash(text)
            if request.method == "POST":
                try:
                    if not request.args:
                        tab = request.form.get("view",tab)
                        g.resume_studio = request.form.get("back_s","")
                    return page(tab,request.form.get("pid",type=int) or pid), 422
                except ValueError:
                    pass
            return render_template("message.html",title="İşlem tamamlanamadı",text=text),422

    @app.get("/karne/sablon/<kind>.xlsx")
    def karne_template(kind):
        access()
        if kind not in pool.HEADERS:
            abort(404)
        return send_file(BytesIO(reports.template(kind)), as_attachment=True, download_name=f"Karne_{kind}.xlsx")

    @app.get("/karne/<int:pid>/indir/<kind>")
    def karne_export(pid,kind):
        access()
        try:
            p = k.get(g.d,pid)
            if not p["ready"]:
                abort(409)
            if p["locked"]:
                names = dict(g.d.execute("select id,name from students"))
                for r in p["rows"]:
                    r["name"] = names[r["sid"]]
            names = {i:u["name"] for i,u in pool.teachers(g.d).items()}
            s, group = request.args.get("studio",""),request.args.get("group","")
            if s and s not in balance.STUDIOS:
                abort(404)
            if s and s not in p["distributed"]:
                abort(409)
            if group:
                k.get_group(p,s,group)
            data = reports.export(p,names,kind,s,group)
        except ValueError:
            abort(404)
        ext = "xlsx" if kind in ("excel","class") else "pdf"
        return send_file(BytesIO(data),as_attachment=True,download_name=f"MODULUS_{p['term']}_{kind}.{ext}")
