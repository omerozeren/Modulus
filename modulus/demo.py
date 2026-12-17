"""Deneme kipi için örnek veriler. Hiçbir gerçek kişi bilgisi içermez."""
from __future__ import annotations

import json
import random
from pathlib import Path

from . import db as dbm
from . import files as fs
from . import rules, service

DEMO_VERSION = "0.4.2"  # fiziksel jüri paneli, sistem yöneticisi ve stüdyo koordinatörleri


def tiny_pdf(text: str) -> bytes:
    """Yalnızca ASCII metinli, tek sayfalık geçerli bir PDF üretir (örnek dosyalar için)."""
    safe = text.encode("ascii", "replace").decode().replace("(", "[").replace(")", "]")
    stream = f"BT /F1 18 Tf 60 760 Td ({safe}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out += f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()
    return out

def is_current(path: Path) -> bool:
    try:
        d = dbm.connect(path)
    except Exception:
        return False
    try:
        row = d.execute("select value from meta where key='demo_version'").fetchone()
        return bool(row) and row[0] == DEMO_VERSION
    except Exception:
        return False
    finally:
        d.close()

STUDIOS = json.loads(Path(__file__).with_name("studios.json").read_text(encoding="utf-8"))

PEOPLE = "A;Hoca 1, Hoca 2, Hoca 3\nB;Hoca 4, Hoca 5\nC;Hoca 6\nD;Hoca 7\nE;Hoca 8"
SIZES = [("A", 30), ("B", 20), ("C", 10), ("D", 10), ("E", 10)]
# Grupların sertlik/gevşeklik eğilimi (düzey cinsinden): B gevşek, D sert.
BIAS = {"A": 0.0, "B": 0.55, "C": 0.1, "D": -0.45, "E": 0.0}


def seed(path: Path, data_dir: Path | None = None) -> None:
    d = dbm.connect(path)
    if d.execute("select 1 from users").fetchone():
        d.close()
        return
    d.execute("insert into users(username,name,role) values('yonetici','Sistem Yöneticisi','admin')")
    admin = d.execute("select id from users where username='yonetici'").fetchone()[0]
    populate(d, admin, data_dir, demo=True)
    d.execute("insert or replace into meta values('demo_version', ?)", (DEMO_VERSION,))
    d.commit()
    d.close()


def populate(d, admin: int, data_dir: Path | None, demo: bool) -> list[tuple[str, str, str]]:
    """Örnek stüdyoları (II ve III), hocaları, konuk jüriyi, notları ve dosyaları var olan bir sisteme ekler.
    demo=False ise hoca hesaplarına parola üretilir. Dönüş: [(ad, kullanıcı adı, parola), ...]."""
    rng = random.Random(7)
    creds: list[tuple[str, str, str]] = []
    numbers = [f"2301{n:04d}" for n in range(1, 81)]
    ability = {no: rng.gauss(2.35, 0.65) for no in numbers}

    def roster(groups):
        out, k = [], 0
        for g, n in groups:
            for _ in range(n):
                out.append(f"{numbers[k]};Öğrenci {k + 1};{g}")
                k += 1
        return "\n".join(out)

    def fill(cid, studio, share, with_decisions):
        course = d.execute("select * from courses where id=?", (cid,)).fetchone()
        crit = dbm.criteria(course)
        rows = d.execute(
            "select r.id, r.role, r.user_id, e.id as eid, s.number, g.code, e.group_id from reviews r "
            "join enrollments e on e.id=r.enrollment_id join students s on s.id=e.student_id "
            "join groups g on g.id=e.group_id where e.course_id=?", (cid,)).fetchall()
        tg = {}
        for gid, uid in d.execute("select group_id, user_id from group_teachers gt join groups g on g.id=gt.group_id "
                                  "where g.course_id=?", (cid,)):
            tg.setdefault(gid, []).append(uid)
        owner = {uid: gid for gid, us in tg.items() for uid in us}
        code = dict(d.execute("select id, code from groups where course_id=?", (cid,)).fetchall())
        panel = {}
        for x in service.guests(d, cid, active_only=True):
            panel.setdefault(x["group_id"], []).append(x["id"])
        for r in rows:
            if rng.random() > share:
                continue
            uid = r["user_id"] or tg[r["group_id"]][0]
            bias = BIAS[code[owner[uid]]]
            levels = [max(0, min(4, round(ability[r["number"]] + bias + rng.gauss(0, 0.55)))) for _ in crit["labels"]]
            note = "Kritik ölçütte asgari düzey sağlanmadı." if rules.needs_note(levels, crit["critical"]) else ""
            if r["role"] == "Ekip":
                # Fiziksel jüri: yürütücü ve (o gün jüride olan) konuk jüri üyeleri; notları yürütücü girer.
                gl = {gid: [max(0, min(4, round(ability[r["number"]] + rng.gauss(0.1, 0.6)))) for _ in crit["labels"]]
                      for gid in panel.get(r["group_id"], []) if rng.random() < 0.85}
                if any(rules.needs_note(lv, crit["critical"]) for lv in gl.values()):
                    note = "Kritik ölçütte asgari düzey sağlanmadı."
                service.lock_panel(d, r["id"], crit, levels, gl, note, uid)
                continue
            d.execute("update reviews set levels=?, score=?, note=?, user_id=?, locked_at=datetime('now') where id=?",
                      (json.dumps(levels), rules.score(levels, crit["weights"]), note, uid, r["id"]))
        for e in d.execute("select e.id, s.number, g.code from enrollments e join students s on s.id=e.student_id "
                           "join groups g on g.id=e.group_id where e.course_id=?", (cid,)).fetchall():
            base = (ability[e["number"]] + BIAS[e["code"]]) * 25
            v1, v2 = (max(0, min(100, round(base + rng.gauss(-5, 8), 0))) for _ in range(2))
            d.execute("update enrollments set vize1=?, vize2=? where id=?", (v1, v2, e["id"]))
        if with_decisions:
            for it in service.course_results(d, course):
                if it["status"] != "Hakemde" or rng.random() > 0.5:
                    continue
                mods = service.eligible_moderators(d, cid, it)
                if not mods:
                    continue
                lv = [max(0, min(4, round(ability[it["e"]["number"]] + rng.gauss(0, 0.4)))) for _ in crit["labels"]]
                sc = rules.score(lv, crit["weights"])
                d.execute("insert into reviews(enrollment_id,role,user_id,levels,score,locked_at) "
                          "values(?, 'Moderatör', ?, ?, ?, datetime('now'))", (it["e"]["id"], mods[0], json.dumps(lv), sc))
                final = round((it["mean"] * 3 + sc) / 4, 1)
                d.execute("insert into decisions(enrollment_id,user_id,final,reason) values(?,?,?,?)",
                          (it["e"]["id"], mods[0], final,
                           "Dört görüş birlikte değerlendirildi; plan kurgusu ve yapım bilgisi belirleyici oldu."))

    for term, studio, share, dec in (("2025–2026 Bahar", "II", 1.0, True), ("2026–2027 Güz", "III", 0.82, True)):
        p = STUDIOS[studio]
        cid, new = service.create_course(
            d, term=term, studio=studio, crit={k: p[k] for k in ("topic", "labels", "weights", "desc", "critical", "miak")},
            pass_mark=50, diff_threshold=0, people=PEOPLE, students=roster(SIZES), actor=admin, demo=demo, seed=11,
            submission_url="https://classroom.google.com/")
        creds += new
        for name in ("Hoca 6", "Hoca 7"):
            uid = d.execute("select id from users where name=?", (name,)).fetchone()[0]
            d.execute("insert into moderators values(?,?)", (cid, uid))
        # Grup yürütücülerinin davet ettiği konuk jüri üyeleri (fiziksel jürinin parçası, hesapları yok).
        for gcode, names in (("A", [(f"Konuk Mimar {studio}", "Serbest mimar"),
                                    (f"Konuk Akademisyen {studio}", "Dr. Öğr. Üyesi, örnek üniversite")]),
                             ("B", [(f"Konuk Mühendis {studio}", "İnşaat mühendisi")])):
            gid = d.execute("select id from groups where course_id=? and code=?", (cid, gcode)).fetchone()[0]
            inviter = d.execute("select user_id from group_teachers where group_id=? order by user_id",
                                (gid,)).fetchone()[0]
            for name, inst in names:
                service.add_guest(d, cid, gid, name, inst, inviter)
        fill(cid, studio, share, dec)
        service.set_units(d, cid, "D,E", admin)
        if data_dir is not None:
            uploads = [("A", "kaynak", "Stüdyo programı ve takvim", "Studyo_programi.pdf"),
                       ("A", "surec", "1. ara teslim değerlendirme notları", "Ara_teslim_1.pdf"),
                       ("B", "kaynak", "Okuma listesi", "Okuma_listesi.pdf"),
                       ("D+E", "kaynak", "Ortak saha gezisi notları", "Saha_gezisi.pdf")]
            for unit, cat, title, fname in uploads:
                gid = d.execute("select id from groups where course_id=? and (unit=? or (unit='' and code=?))",
                                (cid, unit, unit)).fetchone()[0]
                uid = d.execute("select user_id from group_teachers where group_id=?", (gid,)).fetchone()[0]
                stored, name, size = fs.store(data_dir, cid, fname, tiny_pdf(f"Ornek dosya: {fname}"))
                d.execute("insert into files(course_id,unit,group_id,category,title,filename,stored,size,uploaded_by) "
                          "values(?,?,?,?,?,?,?,?,?)", (cid, unit, gid, cat, title, name, stored, size, uid))
            course = d.execute("select * from courses where id=?", (cid,)).fetchone()
            for unit, picks in service.miak_selection(d, course).items():
                if unit not in ("A", "D+E"):
                    continue
                for pk in picks[:2]:
                    e = pk["item"]["e"]
                    gid = e["group_id"]
                    uid = d.execute("select user_id from group_teachers where group_id=?", (gid,)).fetchone()[0]
                    fname = f"{e['number']}_paftalar.pdf"
                    stored, name, size = fs.store(data_dir, cid, fname, tiny_pdf(f"Ornek pafta: {e['number']}"))
                    d.execute("insert into files(course_id,unit,group_id,enrollment_id,category,filename,stored,size,"
                              "uploaded_by) values(?,?,?,?,?,?,?,?,?)",
                              (cid, unit, gid, e["id"], "miak", name, stored, size, uid))
    # Stüdyo koordinatörleri: sistem yöneticisi tanımlar (her stüdyoya bir koordinatör).
    for studio, name in (("II", "Hoca 8"), ("III", "Hoca 5")):
        uid = d.execute("select id from users where name=?", (name,)).fetchone()[0]
        d.execute("insert or replace into studio_coordinators values(?,?)", (studio, uid))
    return creds
