"""Deneme kipi için örnek veriler. Hiçbir gerçek kişi bilgisi içermez."""
from __future__ import annotations

import json
import random
from pathlib import Path

from . import db as dbm
from . import files as fs
from . import rules, service

DEMO_VERSION = "0.5.0"  # sekiz stüdyo, genel koordinatör, tek gruplu örnek, v1/v2 hesap kuralları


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

def T(n: int) -> str:
    """Örnek hoca: kimlik e-postadır (ad soyad kimlik sayılmaz)."""
    return f"Hoca {n} <hoca{n}@ornek.edu.tr>"


# Stüdyo II ve III: 5 grup, 8 yürütücü, 80 öğrenci; D ve E ortak yürür.
PEOPLE = "\n".join(f"{g};{', '.join(T(n) for n in ns)}" for g, ns in
                   (("A", (1, 2, 3)), ("B", (4, 5)), ("C", (6,)), ("D", (7,)), ("E", (8,))))
SIZES = [("A", 30), ("B", 20), ("C", 10), ("D", 10), ("E", 10)]
# Grupların sertlik/gevşeklik eğilimi (düzey cinsinden): B gevşek, D sert.
BIAS = {"A": 0.0, "B": 0.55, "C": 0.1, "D": -0.45, "E": 0.0}

# Diğer stüdyolar: farklı yapılar (2026–2027 Güz). (stüdyo, gruplar [(kod, hocalar, öğrenci)], ortak birim,
# başka stüdyolardan bağımsız jüri havuzu)
SMALL = [
    ("I", [("A", (9,), 12)], "", (1, 4, 7)),                       # tek grup, tek yürütücü; bağımsız jüri havuzdan
    ("IV", [("A", (13, 14), 8), ("B", (15, 16), 8)], "", ()),          # iki grup, ikişer yürütücü
    ("V", [("A", (17,), 6), ("B", (18,), 6), ("C", (19,), 6)], "B,C", (14,)),  # ortak yürüyen B+C
    ("VI", [("A", (20,), 7), ("B", (21,), 7)], "", (2, 13)),          # iki grup, birer yürütücü + havuz
    ("VII", [("A", (22,), 5), ("B", (23,), 5), ("C", (24,), 5), ("D", (25,), 5)], "", ()),
    ("VIII", [("A", (26, 27), 10)], "", (3, 17)),                     # tek grup, iki yürütücü
]
COORDS = {"I": 9, "II": 8, "III": 5, "IV": 16, "V": 20, "VI": 21, "VII": 25, "VIII": 27}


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
    """Sekiz stüdyoyu, hocaları, hakemleri, konuk jüriyi, notları ve dosyaları var olan bir sisteme ekler.
    demo=False ise hesaplara parola üretilir. Dönüş: [(ad, kullanıcı adı, parola), ...]."""
    rng = random.Random(7)
    creds: list[tuple[str, str, str]] = []
    numbers = [f"2301{n:04d}" for n in range(1, 81)] + [f"2401{n:04d}" for n in range(1, 200)]
    ability = {no: rng.gauss(2.35, 0.65) for no in numbers}

    def roster(groups, base=0):
        out, k = [], base
        for g, n in groups:
            for _ in range(n):
                out.append(f"{numbers[k]};Öğrenci {k + 1};{g}")
                k += 1
        return "\n".join(out)

    def account(name, kind, email):
        uid, username, pw = service.create_account(d, name, kind, admin, demo, email=email)
        if pw:
            creds.append((name, username, pw))
        return uid

    # Hakem hesapları, genel koordinatör ve aynı adlı iki farklı kişi (kimlik e-postadır, birleştirilmez).
    hakem = [account(f"Hakem {n}", "hakem", f"hakem{n}@ornek.edu.tr") for n in (1, 2, 3)]
    genel = account("Genel Koordinatör", "genel", "genel.koordinator@ornek.edu.tr")
    same = [account("Deniz Kaya", "yurutucu", "deniz.kaya@ornek.edu.tr"),
            account("Deniz Kaya", "yurutucu", "dkaya@ornek.edu.tr")]

    def uid_of(n):
        return d.execute("select id from users where email=?", (f"hoca{n}@ornek.edu.tr",)).fetchone()[0]

    def fill(cid, share, with_decisions):
        course = d.execute("select * from courses where id=?", (cid,)).fetchone()
        crit = dbm.criteria(course)
        rows = d.execute(
            "select r.id, r.role, r.user_id, e.id as eid, s.number, g.code, e.group_id from reviews r "
            "join enrollments e on e.id=r.enrollment_id join students s on s.id=e.student_id "
            "join groups g on g.id=e.group_id where e.course_id=? and r.role<>'Moderatör'", (cid,)).fetchall()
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
            if r["role"] != "Ekip" and r["user_id"] is None:
                continue  # atanmamış bağımsız jüri: sıfır sayılmaz, bekler
            uid = r["user_id"] or tg[r["group_id"]][0]
            bias = BIAS.get(code[owner[uid]], 0.0) if uid in owner else 0.0
            levels = [max(0, min(4, round(ability[r["number"]] + bias + rng.gauss(0, 0.55)))) for _ in crit["labels"]]
            note = "Kritik ölçütte asgari düzey sağlanmadı." if rules.needs_note(levels, crit["critical"]) else ""
            if r["role"] == "Ekip":
                # Fiziksel jüri: yürütücü ekip ve o gün jüride olan konuklar; notları yürütücü girer.
                gl = {gid: [max(0, min(4, round(ability[r["number"]] + rng.gauss(0.1, 0.6)))) for _ in crit["labels"]]
                      for gid in panel.get(r["group_id"], []) if rng.random() < 0.85}
                if any(rules.needs_note(lv, crit["critical"]) for lv in gl.values()):
                    note = "Kritik ölçütte asgari düzey sağlanmadı."
                service.lock_panel(d, r["id"], crit, levels, gl, note, uid)
                continue
            d.execute("update reviews set levels=?, score=?, note=?, locked_at=datetime('now') where id=?",
                      (json.dumps(levels), rules.score(levels, crit["weights"]), note, r["id"]))
        for e in d.execute("select e.id, s.number, g.code from enrollments e join students s on s.id=e.student_id "
                           "join groups g on g.id=e.group_id where e.course_id=?", (cid,)).fetchall():
            base = (ability[e["number"]] + BIAS.get(e["code"], 0.0)) * 25
            v1, v2 = (max(0, min(100, round(base + rng.gauss(-5, 8), 0))) for _ in range(2))
            d.execute("update enrollments set vize1=?, vize2=? where id=?", (v1, v2, e["id"]))
        service.assign_moderators(d, course)
        if with_decisions:
            # Atanan hakemlerin bir kısmı kör görüşünü verip gerekçeli karar yazmış; kalanlar bekliyor.
            for it in service.course_results(d, course):
                mod = it["ops"].get("Moderatör")
                if it["status"] != "Hakemde" or not mod or rng.random() > with_decisions:
                    continue
                lv = [max(0, min(4, round(ability[it["e"]["number"]] + rng.gauss(0, 0.4)))) for _ in crit["labels"]]
                sc = rules.score(lv, crit["weights"])
                d.execute("update reviews set levels=?, score=?, locked_at=datetime('now') where id=?",
                          (json.dumps(lv), sc, mod["id"]))
                final = rules.r1(sc if abs(sc - it["mean"]) > 8 else it["mean"])
                d.execute("insert into decisions(enrollment_id,user_id,final,reason) values(?,?,?,?)",
                          (it["e"]["id"], mod["user_id"], final,
                           "Görüşler ve proje birlikte incelendi; plan kurgusu ve yapım bilgisi belirleyici oldu."))

    def add_guests(cid, studio, spec):
        for gcode, names in spec:
            gid = d.execute("select id from groups where course_id=? and code=?", (cid, gcode)).fetchone()[0]
            inviter = d.execute("select user_id from group_teachers where group_id=? order by user_id",
                                (gid,)).fetchone()[0]
            for name, inst in names:
                service.add_guest(d, cid, gid, name, inst, inviter)

    def crit_of(studio):
        p = STUDIOS[studio]
        return {k: p[k] for k in ("topic", "labels", "weights", "desc", "critical", "miak", "minimum", "rubric",
                                  "evidence") if k in p}

    # 1) Eski dönem (v0.4 kuralı korunur: üç görüşün eşit ortalaması) ve 2) yeni dönem (v0.5 kuralı).
    for term, studio, share, dec, calc in (("2025–2026 Bahar", "II", 1.0, 0.7, "v1"),
                                           ("2026–2027 Güz", "III", 0.82, 0.35, rules.CALC_CURRENT)):
        cid, new = service.create_course(
            d, term=term, studio=studio, crit=crit_of(studio), pass_mark=50,
            diff_threshold=0 if calc == "v1" else rules.DEFAULT_DIFF, people=PEOPLE, students=roster(SIZES),
            actor=admin, demo=demo, seed=11, submission_url="https://classroom.google.com/", calc=calc,
            distribute_now=False)
        creds += new
        service.set_units(d, cid, "D,E", admin)
        service.distribute(d, cid, admin, seed=11)
        for uid in [*hakem[:2], uid_of(6)]:
            d.execute("insert into moderators values(?,?)", (cid, uid))
        add_guests(cid, studio, (("A", [(f"Konuk Mimar {studio}", "Serbest mimar"),
                                        (f"Konuk Akademisyen {studio}", "Dr. Öğr. Üyesi, örnek üniversite")]),
                                 ("B", [(f"Konuk Mühendis {studio}", "İnşaat mühendisi")])))
        fill(cid, share, dec)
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
        if calc == "v1":
            d.execute("insert or replace into improvement_notes(course_id,code,note,user_id) values(?,?,?,?)",
                      (cid, "B.1", "Yapım bilgisi ölçütünde hedefin altında kalındı; ara teslimde detay paftası "
                                   "zorunlu olacak.", uid_of(8)))

    # 3) Diğer altı stüdyo: farklı grup yapıları, kısmen girilmiş notlar.
    for k, (studio, groups, unit, pool) in enumerate(SMALL):
        people = "\n".join(f"{g};{', '.join(T(n) for n in ns)}" for g, ns, _ in groups)
        cid, new = service.create_course(
            d, term="2026–2027 Güz", studio=studio, crit=crit_of(studio), pass_mark=50,
            diff_threshold=rules.DEFAULT_DIFF, people=people,
            students=roster([(g, n) for g, _, n in groups], base=80 + 20 * k),
            actor=admin, demo=demo, distribute_now=False)
        creds += new
        if unit:
            service.set_units(d, cid, unit, admin)
        course = d.execute("select * from courses where id=?", (cid,)).fetchone()
        for n in pool:
            service.add_external_rater(d, course, uid_of(n), admin)
        if studio == "VI":
            service.add_external_rater(d, course, same[0], admin)
        service.distribute(d, cid, admin)
        d.execute("insert into moderators values(?,?)", (cid, hakem[k % 3]))
        if studio == "I":
            add_guests(cid, studio, (("A", [("Konuk Mimar I", "Serbest mimar")]),))
        fill(cid, 0.75 if studio != "VII" else 0.3, 0.0)

    # Koordinatörler: sistem yöneticisi tanımlar (her stüdyoya bir); genel koordinatör yukarıda atandı.
    for studio, n in COORDS.items():
        d.execute("insert or replace into studio_coordinators values(?,?)", (studio, uid_of(n)))
    for cid, in d.execute("select id from courses").fetchall():
        service.assign_moderators(d, d.execute("select * from courses where id=?", (cid,)).fetchone())
    return creds
