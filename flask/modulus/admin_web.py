"""Yönetici ana sayfası ve genel koordinatör raporu. Yetkileri web.py denetler."""
from flask import g, render_template, request

from . import db as dbm, miak, rules, service


def home(studios):
    listing = request.args.get("studios")
    studio = request.args.get("s")
    open_only = request.args.get("open") == "1"
    status = request.args.get("durum") if not listing else None
    if status not in ("Eksik", "Hakemde"):
        status = None
    filters, params = [], []
    if not listing or open_only:
        filters.append("closed=0")
    if listing and studio:
        filters.append("studio=?")
        params.append(studio)
    sql = "select * from courses"
    if filters:
        sql += " where " + " and ".join(filters)
    cards, matches = [], []
    for c in g.d.execute(sql + " order by created_at desc, id desc", params):
        results = service.course_results(g.d, c)
        cards.append((c, service.summary(results, c["pass_mark"])))
        if status:
            students = [it["e"] for it in results if it["status"] == status]
            if students:
                matches.append((c, students))
    has_courses = bool(cards) or g.d.execute("select 1 from courses limit 1").fetchone() is not None
    if listing:
        return render_template("admin_home.html", cards=cards, has_courses=has_courses,
                               coords=service.coordinators(g.d), miak_states=miak.current_states(g.d), open_only=open_only,
                               keys=sorted(studios, key=miak._roman))
    pending = {key: sum(s["count"][key] for _, s in cards) for key in ("Eksik", "Hakemde")}
    pending["plans"] = g.d.execute("select count(*) from karne_plans where final=0").fetchone()[0]
    pending["miak"] = g.d.execute("select count(*) from miak_current where action='submit' and actor_id<>?",
                                  (g.user["id"],)).fetchone()[0]
    return render_template("admin_home.html", cards=cards, has_courses=has_courses,
                           pending=pending, opened=len(cards), status=status, matches=matches)


def overview(studio_keys, blind_pending, is_admin):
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
    studios = sorted({r["c"]["studio"] for r in rows} | set(studio_keys), key=miak._roman)
    conflicts = g.d.execute(
        "select number, min(term) term, group_concat(studio, ', ') studios from term_projects "
        "group by term_key, number having count(*)>1 order by term, number").fetchall()
    return render_template("overview.html", rows=rows, decisions=decisions[-50:], studios=studios,
                           conflicts=conflicts,
                           coords=service.coordinators(g.d),
                           tasks=service.pending_summary(g.d, g.user["id"], g.modes) if not is_admin else [])
