"""Karne çalışma alanı. Tüm plan güncellemeleri sürüm kontrollü tek işlem içindedir."""
from collections import defaultdict
import json
import sqlite3

from flask import abort, flash, g, redirect, render_template, request, send_file, session, url_for
from io import BytesIO

from . import balance, db, karne as k, karne_pool as pool, karne_reports as reports, service, sheet, submissions, xlsx

TABS = {"ogrenciler": "Öğrenciler", "plan": "Dönem planlama", "dagitim": "Grup dağıtımı", "kesin": "Kesinleşen listeler"}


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


def configure(p, f):
    new = limits(f)
    for s, groups in p["groups"].items():
        size = f.get("count_"+s, "")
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
    p["limits"] = new
    k.resize(p)
    k.validate_staff(g.d,p,False)
    k.clear(p)
    g.d.execute("insert or replace into meta values('karne_limits',?)", (k.encode(new),))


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


def redirect_page(tab,p=None,**query):
    return redirect(url_for("karne",tab=tab,plan=p and p["id"],**query))


def post():
    d, f, actor = g.d, request.form, g.user["id"]
    act = f.get("act","")
    if act in ("preview","import"):
        return import_rows(f,actor)
    if act == "student":
        pool.set_student(d,f.get("sid",type=int),sheet.clean(f.get("number")),sheet.clean(f.get("name")),
                         f.get("status"),bool(f.get("active")),actor)
        flash("Öğrenci bilgileri kaydedildi.")
        return redirect_page("ogrenciler")
    if act == "create":
        pid = k.create(d,f.get("term",""),actor)
        return redirect(url_for("karne",tab="plan",plan=pid))
    p = k.get(d,f.get("pid",type=int))
    if act == "publish" and p["final"]:
        return redirect_page("kesin",p)
    if p["rev"] != f.get("rev",type=int):
        raise ValueError("Başka bir işlem bu planı güncelledi. Güncel listeyi kontrol edin.")
    s, sid, code = f.get("studio",""), f.get("sid",type=int), f.get("code","")
    tab, details, credentials = "plan", "", []
    if p["final"]:
        tab = "kesin"
        if act == "correct_group":
            details = k.change_group(d,p,s,code,[int(uid) for uid in f.getlist("teacher") if uid],
                                     int(f.get("aim") or 0),int(f.get("maximum") or 0))
        elif act == "pin":
            details = k.manual(p,sid,act)
        elif act in ("add","disable","enable","move"):
            if act == "add":
                if not sid:
                    sid = pool.set_student(d,None,sheet.clean(f.get("number")),sheet.clean(f.get("name")),
                                           "active",True,actor)
            details = k.correct(d,p,sid,act,code,s)
            if act == "add":
                credentials = submissions.auto_issue(d,[k.find(p,sid)["number"]],actor)
        else:
            abort(403)
    elif act == "refresh":
        k.refresh(d,p)
        details = "Havuz yenilendi"
    elif act == "override":
        r = k.find(p,sid)
        k.override(r,f.get("desired",""))
        k.resize(p)
        k.clear(p)
        details = f"{r['number']} · öneri {r['suggested']} → {r['studio'] or 'dahil değil'}"
    elif act == "previous":
        k.previous_groups(d,p,f.get("previous",""))
        details = "Yürütücü planı alındı · " + f.get("previous","")
    elif act in ("configure","distribute","again"):
        if act != "again":
            configure(p,f)
        if act == "distribute" and any(not gr["teachers"] for groups in p["groups"].values() for gr in groups):
            k.save(d,p,actor,"Grup planı kaydedildi")
            flash("Plan kaydedildi. Dağıtmak için her gruba yürütücü seçin.")
            return redirect_page("plan",p)
        if act in ("distribute","again"):
            k.run(d,p)
            details,tab = "Sabitler korunarak dağıtıldı","dagitim"
        else:
            details = "Grup ve kapasite planı kaydedildi"
    elif act in ("pin","move","swap"):
        other = next((r["sid"] for r in p["rows"] if r["number"] == f.get("other","").strip()),None)
        details,tab = k.manual(p,sid,act,code,other),"dagitim"
    elif act == "publish":
        credentials = k.publish(d,p,actor)
        details,tab = "Dağılım kesinleşti","kesin"
    else:
        abort(400)
    k.save(d,p,actor,details)
    flash(details)
    if credentials:
        return render_template("credentials.html",creds=[],student_creds=credentials,
                               title=details,back=url_for("karne",tab=tab,plan=p["id"]))
    return redirect_page(tab,p,studio=f.get("back_s") or None,edit=sid if act=="pin" else None)


def page(tab,pid,**extra):
    d = g.d
    plans = d.execute("select id,term,final from karne_plans order by id desc").fetchall()
    staff = pool.teachers(d)
    names = {uid:u["name"] for uid,u in staff.items()}
    available = {uid:u for uid,u in staff.items() if u["active"]}
    scope = request.args.get("studio","")
    if scope and scope not in balance.STUDIOS:
        scope = ""
    if tab not in TABS:
        abort(404)
    if tab != "ogrenciler" and not pid:
        pid = next((x["id"] for x in plans if bool(x["final"]) == (tab=="kesin")),None)
    p = k.get(d,pid) if pid and tab != "ogrenciler" else None
    if p and p["final"] != (tab == "kesin"):
        return redirect_page("kesin" if p["final"] else "plan",p)
    ctx = dict(staff=staff,available=available,names=names,tab=tab,tabs=TABS,plans=plans,p=p,scope=scope,
               studios=balance.STUDIOS,statuses=pool.STATUSES,outcomes=pool.RESULTS,headers=pool.HEADERS,
               excluded=pool.EXCLUDE,**extra)
    if tab == "ogrenciler":
        if not extra:
            rows = pool.population(d)
            ctx.update(rows=rows,active_n=sum(r["active"] for r in rows),
                       missing_n=sum(r["missing"] for r in rows))
        return render_template("karne.html",**ctx)
    if not p:
        return render_template("karne.html",**ctx)
    report = k.summary(p)
    jobs = defaultdict(list)
    for s, groups in p["groups"].items():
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
    if p["final"]:
        people = {r["id"]:r for r in d.execute("select id,number,name,active from students order by number")}
        enrolled = set()
        for row in p["rows"]:
            if row.get("eid"):
                enrolled.add(row["sid"])
                row["name"] = people[row["sid"]]["name"]
        ctx.update(candidates=[v for uid,v in people.items() if v["active"] and uid not in enrolled])
    why = {r["sid"]:k.explain(p,r,names) for r in p["rows"]}
    selected = request.args.get("edit",type=int)
    row = next((r for r in p["rows"] if r["sid"] == selected),None)
    if row and p["final"] and row.get("eid"):
        ctx["impact"] = k.impact(d,row["eid"])
    if p["final"] and scope and request.args.get("group"):
        gr = k.get_group(p,scope,request.args["group"])
        impacts = [(r,k.impact(d,r["eid"])) for r in k.active(p,scope) if r["group"]==gr["code"]]
        ctx.update(editgroup=gr,impacts=impacts)
    flags = request.args.get("filter","")
    rows = [r for r in p["rows"] if not scope or r["studio"] == scope]
    if tab in ("dagitim","kesin"):
        rows = [r for r in rows if r["studio"] and (not p["final"] or r.get("eid"))]
    if flags in ("missing","repeat","overlap","unplaced","review","pin"):
        rows = [r for r in rows if {"missing":r["missing"],"repeat":r["repeat"],"overlap":why[r["sid"]],
                                    "unplaced":not r["group"],"review":not r["studio"],"pin":r["pin"]}[flags]]
    log = d.execute("select a.at,a.detail,u.name from audit a left join users u on u.id=a.user_id "
                    "where a.action='Karne planı' and a.detail like ? order by a.id desc limit 50",
                    (str(pid)+" · %",)).fetchall()
    ctx.update(rows=rows,report=report,jobs=dict(jobs),prior=prior,why=why,selected=row,flags=flags,
               log=log,teachable=teachable,totals={key:sum(x[key] for x in report.values()) for key in
               ("n","repeat","new","suggested","unplaced","overlaps","missing","deficit")},
               planned=sum(len(g) for g in p["groups"].values()))
    return render_template("karne.html",**ctx)


def register(app):
    @app.route("/karne",methods=["GET","POST"])
    def karne():
        access()
        tab = request.args.get("tab","ogrenciler")
        pid = request.args.get("plan",type=int)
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
            if p["final"]:
                names = dict(g.d.execute("select id,name from students"))
                for r in p["rows"]:
                    r["name"] = names[r["sid"]]
            names = {i:u["name"] for i,u in pool.teachers(g.d).items()}
            s, group = request.args.get("studio",""),request.args.get("group","")
            if s and s not in balance.STUDIOS:
                abort(404)
            if group:
                k.get_group(p,s,group)
            data = reports.export(p,names,kind,s,group)
        except ValueError:
            abort(404)
        ext = "xlsx" if kind in ("excel","class") else "pdf"
        return send_file(BytesIO(data),as_attachment=True,download_name=f"MODULUS_{p['term']}_{kind}.{ext}")
