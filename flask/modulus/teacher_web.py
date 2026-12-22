"""Yürütücü, hakem ve stüdyo koordinatörü ana sayfası ile görev seçimi."""
from flask import g, render_template, url_for

from . import jury, miak, service


def home(studios, blind_pending):
    uid = g.user["id"]
    coord_cards = []
    if studios:
        marks = ",".join("?" * len(studios))
        for c in g.d.execute(f"select * from courses where studio in ({marks}) order by created_at desc, id desc",
                             tuple(studios)):
            s = service.summary(service.course_results(g.d, c), c["pass_mark"]) if not blind_pending(c) else None
            coord_cards.append((c, s))
    # Koordinatör girişinde yalnızca stüdyo yönetimi; yürütücü ve hakem girişlerinde kendi görevleri.
    cards = []
    if g.mode == "hakem":
        rows = g.d.execute("select c.* from courses c join moderators m on m.course_id=c.id where m.user_id=? "
                           "order by c.created_at desc, c.id desc", (uid,)).fetchall()
        for c in rows:
            items = service.moderation_items(g.d, c, uid)
            cards.append({"c": c, "todo": sum(1 for it in items if it["status"] == "Hakemde")})
    elif g.mode == "yurutucu":
        cards = jury.teacher_progress(g.d, uid, open_only=False)
    return render_template("teacher_home.html", cards=cards, coord_cards=coord_cards, miak_states=miak.current_states(g.d) if studios else {},
                           multiple_tasks="genel" in g.modes or len(set(g.modes) - {"karne"}) > 1)


def user_tasks(u, modes) -> list[dict]:
    """v0.10 Görevlerim: hesabın her stüdyo ve görevi ayrı satır. Her görevin ilerlemesi kendi sayısıyla
    gösterilir (ör. Grubum 3/10, Bağımsız jüri 0/20); toplam bekleyen sayı birleştirilmez.
    key: sunucuda yeniden hesaplanıp doğrulanan görev anahtarı; url: görevin açık listesi ya da sıradaki kaydı."""
    uid, out = u["id"], []
    if "admin" in modes:
        return [{"key": "admin", "mode": "admin", "title": "Sistem yönetimi", "lines": [], "url": url_for("home"),
                 "done": True}]
    if "karne" in modes:
        out.append({"key": "karne", "mode": "karne", "title": "Karne ve Dönem Planlama", "lines": [],
                    "url": url_for("karne"), "done": False})
    if "genel" in modes:
        n = g.d.execute("select count(*) from courses where closed=0").fetchone()[0]
        out.append({"key": "genel", "mode": "genel", "title": "Genel koordinatörlük",
                    "lines": [("Açık stüdyo-dönem", f"{n}")], "url": url_for("overview"), "done": False})
    for m in modes:
        if not m.startswith("coord:"):
            continue
        st = m[6:]
        cs = g.d.execute("select * from courses where studio=? order by closed, created_at desc, id desc",
                         (st,)).fetchall()
        open_cs = [c for c in cs if not c["closed"]]
        if not open_cs:
            out.append({"key": m, "mode": m, "title": f"Stüdyo {st} koordinatörlüğü",
                        "lines": [("Açık dönem", "yok")], "url": url_for("home"), "done": True})
        for c in open_cs:
            res = service.course_results(g.d, c)
            hak = sum(1 for it in res if it["status"] == "Hakemde")
            una = sum(1 for it in res if it["unassigned"])
            out.append({"key": f"{m}:{c['id']}", "mode": m, "title": f"Stüdyo {st} koordinatörlüğü · {c['term']}",
                        "lines": [("Öğrenci", f"{len(res)}"), ("Bağımsız jüri ataması eksik", f"{una}"),
                                  ("Hakemde", f"{hak}")],
                        "url": url_for("course", cid=c["id"]), "done": not (hak or una)})
    if "yurutucu" in modes:
        cards = jury.teacher_progress(g.d, uid, open_only=True)
        for card in cards:
            if not card["group"]:
                continue
            c, grp = card["c"], card["group"]
            done, total = card["team_done"], card["team_total"]
            out.append({"key": f"grup:{c['id']}", "mode": "yurutucu",
                        "title": f"Stüdyo {c['studio']} · Grup {grp['code']} yürütücülüğü · {c['term']}",
                        "lines": [("Grubum", f"{done}/{total}")],
                        "url": url_for("group_page", cid=c["id"]), "done": done == total})
        for card in cards:
            if not card["has_ext"]:
                continue
            c = card["c"]
            done, total = card["ext_done"], card["ext_total"]
            out.append({"key": f"ext:{c['id']}", "mode": "yurutucu",
                        "title": f"Stüdyo {c['studio']} · bağımsız jüri · {c['term']}",
                        "lines": [("Bağımsız jüri", f"{done}/{total}")],
                        "url": url_for("ext_page", cid=c["id"], r=card["next_rid"]), "done": done == total})
        if not out and "hakem" not in modes:
            out.append({"key": "yurutucu", "mode": "yurutucu", "title": "Jüri görevlerim",
                        "lines": [("Açık görev", "yok")], "url": url_for("home"), "done": True})
    if "hakem" in modes:
        hc = g.d.execute("select c.* from courses c join moderators m on m.course_id=c.id where m.user_id=? "
                         "and c.closed=0 order by c.studio, c.id", (uid,)).fetchall()
        for c in hc:
            items = service.moderation_items(g.d, c, uid)
            wait = sum(1 for it in items if it["status"] == "Hakemde")
            out.append({"key": f"hakem:{c['id']}", "mode": "hakem",
                        "title": f"Stüdyo {c['studio']} · hakemlik · {c['term']}",
                        "lines": [("Hakem kararı", f"{len(items) - wait}/{len(items)}")],
                        "url": url_for("moderation", cid=c["id"]), "done": not wait})
        if not hc and not out:
            out.append({"key": "hakem", "mode": "hakem", "title": "Hakemlik",
                        "lines": [("Atanan stüdyo", "yok")], "url": url_for("home"), "done": True})
    return out
