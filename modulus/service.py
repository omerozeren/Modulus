"""İş kuralları: dönem/stüdyo kurulumu, sonuçlar, raporlar."""
from __future__ import annotations

import json
import re
import secrets
import sqlite3
import unicodedata
from statistics import mean

from werkzeug.security import generate_password_hash

from . import rules
from .db import criteria, log, unit_key

HASH = "pbkdf2:sha256:600000"


def slug(name: str) -> str:
    tr = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    s = unicodedata.normalize("NFKD", name.translate(tr)).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", ".", s.lower()).strip(".")
    return s or "hoca"


def new_password() -> str:
    return secrets.token_urlsafe(9)


def ensure_teacher(d: sqlite3.Connection, name: str, demo: bool) -> tuple[int, str | None]:
    """Hocayı adına göre bulur ya da oluşturur. Yeni hesapsa parolayı döndürür."""
    row = d.execute("select id from users where lower(name)=lower(?) and role='teacher'", (name,)).fetchone()
    if row:
        return row["id"], None
    base = slug(name)
    username, n = base, 1
    while d.execute("select 1 from users where username=?", (username,)).fetchone():
        n += 1
        username = f"{base}{n}"
    pw = None if demo else new_password()
    d.execute("insert into users(username,name,role,pw_hash) values(?,?,?,?)",
              (username, name, "teacher", generate_password_hash(pw, method=HASH) if pw else None))
    return d.execute("select last_insert_rowid()").fetchone()[0], pw


def create_course(d: sqlite3.Connection, *, term: str, studio: str, crit: dict, pass_mark: float,
                  diff_threshold: float, people: str, students: str, actor: int,
                  submission_url: str = '',
                  demo: bool = False, seed: int | None = None) -> tuple[int, list[tuple[str, str, str]]]:
    """Yeni dönem-stüdyo oluşturur. Dönüş: (course_id, [(ad, kullanıcı adı, parola), ...])."""
    term = term.strip()[:60]
    if not term:
        raise ValueError("Dönemi yazın.")
    if not 0 < pass_mark < 100:
        raise ValueError("Geçme notu 1–99 arasında olmalı.")
    crit = rules.validate_criteria(crit)
    plan = rules.parse_people(people)
    roster = rules.parse_students(students, {g for g, _ in plan})
    if d.execute("select 1 from courses where term=? and studio=?", (term, studio)).fetchone():
        raise ValueError(f"{term} için Stüdyo {studio} zaten var.")
    d.execute("insert into courses(term,studio,criteria,pass_mark,diff_threshold,submission_url) values(?,?,?,?,?,?)",
              (term, studio, json.dumps(crit, ensure_ascii=False), pass_mark, diff_threshold,
               rules.safe_url(submission_url)))
    cid = d.execute("select last_insert_rowid()").fetchone()[0]
    creds, gid_by_code, group_teachers = [], {}, {}
    for code, names in plan:
        d.execute("insert into groups(course_id,code) values(?,?)", (cid, code))
        gid = d.execute("select last_insert_rowid()").fetchone()[0]
        gid_by_code[code] = gid
        group_teachers[gid] = []
        for name in names:
            uid, pw = ensure_teacher(d, name, demo)
            if d.execute("select 1 from group_teachers gt join groups g on g.id=gt.group_id "
                         "where g.course_id=? and gt.user_id=?", (cid, uid)).fetchone():
                raise ValueError(f"{name} bu stüdyoda iki grupta yer alıyor.")
            d.execute("insert into group_teachers values(?,?)", (gid, uid))
            group_teachers[gid].append(uid)
            if pw:
                username = d.execute("select username from users where id=?", (uid,)).fetchone()[0]
                creds.append((name, username, pw))
    enrolled = []
    for k, (no, name, code, link) in enumerate(roster, 1):
        row = d.execute("select id,name from students where number=?", (no,)).fetchone()
        if row:
            sid = row["id"]
            if name and name != row["name"]:
                d.execute("update students set name=? where id=?", (name, sid))
        else:
            d.execute("insert into students(number,name) values(?,?)", (no, name))
            sid = d.execute("select last_insert_rowid()").fetchone()[0]
        gid = gid_by_code[code]
        d.execute("insert into enrollments(course_id,student_id,group_id,label,project_url) values(?,?,?,?,?)",
                  (cid, sid, gid, f"Öğrenci {k}", link))
        enrolled.append((d.execute("select last_insert_rowid()").fetchone()[0], gid))
    ext = rules.assign_external(enrolled, group_teachers, seed=seed)
    for eid, _ in enrolled:
        a, b = ext[eid]
        d.execute("insert into reviews(enrollment_id,role) values(?, 'Ekip')", (eid,))
        d.execute("insert into reviews(enrollment_id,role,user_id) values(?, 'Dış 1', ?)", (eid, a))
        d.execute("insert into reviews(enrollment_id,role,user_id) values(?, 'Dış 2', ?)", (eid, b))
    log(d, actor, "stüdyo kuruldu", f"{term} Stüdyo {studio}: {len(roster)} öğrenci, {len(plan)} grup")
    return cid, creds


def opinions_for(d: sqlite3.Connection, enrollment_id: int) -> dict[str, sqlite3.Row]:
    return {r["role"]: r for r in d.execute(
        "select r.*, u.name as rater from reviews r left join users u on u.id=r.user_id "
        "where enrollment_id=?", (enrollment_id,))}


def as_opinion(r: sqlite3.Row | None) -> dict:
    if r is None or r["locked_at"] is None:
        return {"score": None, "levels": None}
    return {"score": r["score"], "levels": json.loads(r["levels"])}


def course_results(d: sqlite3.Connection, course: sqlite3.Row) -> list[dict]:
    c = criteria(course)
    panels = panel_for_course(d, course["id"])
    out = []
    rows = d.execute(
        "select e.*, s.number, s.name as student_name, g.code as group_code from enrollments e "
        "join students s on s.id=e.student_id join groups g on g.id=e.group_id "
        "where e.course_id=? order by e.id", (course["id"],)).fetchall()
    for e in rows:
        ops = opinions_for(d, e["id"])
        dec = d.execute("select d.*, u.name as moderator from decisions d join users u on u.id=d.user_id "
                        "where enrollment_id=?", (e["id"],)).fetchone()
        three = [as_opinion(ops.get(k)) for k in ("Ekip", "Dış 1", "Dış 2")]
        vz = rules.vize(e["vize1"], e["vize2"])
        if e["absent"]:
            res = {"status": "Devamsız", "mean": None, "final": None, "flags": [], "done": 0}
        else:
            res = rules.project_result(three, {"final": dec["final"]} if dec else None, c["critical"],
                                       c["labels"], course["pass_mark"], course["diff_threshold"],
                                       bool(e["manual_flag"]), vz, course["vize_weight"], course["final_min"])
        tg = rules.term_grade(vz, res["final"], course["vize_weight"], course["final_min"])
        out.append({"e": e, "ops": ops, "decision": dec, "opinions": three, **res,
                    "vize": vz, "term": tg["grade"], "below_min": tg["below_min"],
                    "panel": panels.get(e["id"], [])})
    return out


# ------------------------------------------------------------------ fiziksel jüri
def panel_for_course(d: sqlite3.Connection, course_id: int) -> dict[int, list[dict]]:
    """Kayıt id → fiziksel jüri dökümü [{"guest_id", "name", "levels", "score"}, ...]; yürütücü ilk sırada."""
    out: dict[int, list[dict]] = {}
    for r in d.execute("select p.*, jg.name, jg.institution from panel_scores p "
                       "join enrollments e on e.id=p.enrollment_id left join jury_guests jg on jg.id=p.guest_id "
                       "where e.course_id=? order by p.enrollment_id, p.guest_id", (course_id,)):
        out.setdefault(r["enrollment_id"], []).append(
            {"guest_id": r["guest_id"], "name": "Yürütücü" if r["guest_id"] == 0 else r["name"],
             "institution": r["institution"] or "", "levels": json.loads(r["levels"]), "score": r["score"]})
    return out


def lock_panel(d: sqlite3.Connection, review_id: int, crit: dict, own: list[int],
               guests: dict[int, list[int]], note: str, user_id: int) -> float:
    """Fiziksel jüri görüşünü kilitler.

    own: yürütücünün düzeyleri; guests: {konuk id: düzeyler}. Fiziksel jüri notu, yürütücü ve konuk jüri
    üyelerinin puanlarının aritmetik ortalamasıdır; ölçüt düzeyleri de aynı biçimde ortalanır (puan doğrusal
    olduğundan ortalama düzeylerin puanı, puanların ortalamasına eşittir). Dönüş: fiziksel jüri notu.
    """
    entries = [(0, own)] + sorted(guests.items())
    scores = [rules.score(lv, crit["weights"]) for _, lv in entries]
    avg_levels = [round(mean(lv[i] for _, lv in entries), 4) for i in range(len(own))]
    panel = round(mean(scores), 1)
    r = d.execute("select enrollment_id from reviews where id=? and role='Ekip' and locked_at is null",
                  (review_id,)).fetchone()
    if not r:
        raise ValueError("Bu görüş zaten kilitli.")
    for (gid, lv), sc in zip(entries, scores):
        d.execute("insert into panel_scores(enrollment_id,guest_id,levels,score) values(?,?,?,?)",
                  (r["enrollment_id"], gid, json.dumps(lv), sc))
    d.execute("update reviews set levels=?, score=?, note=?, user_id=?, locked_at=current_timestamp "
              "where id=? and locked_at is null", (json.dumps(avg_levels), panel, note, user_id, review_id))
    return panel


def level_counts(results: list[dict], n_criteria: int) -> list[list[int]]:
    """Ölçüt başına 0–4 düzey dağılımı. Fiziksel jüride her üyenin (yürütücü, konuklar) düzeyi ayrı sayılır."""
    cnt = [[0] * 5 for _ in range(n_criteria)]
    for it in results:
        if it["status"] == "Devamsız":
            continue
        sets = [o["levels"] for o in it["opinions"][1:] if o["levels"]]
        if it["panel"]:
            sets += [p["levels"] for p in it["panel"]]
        elif it["opinions"][0]["levels"]:
            sets.append(it["opinions"][0]["levels"])
        for lv in sets:
            for i in range(n_criteria):
                cnt[i][int(round(lv[i]))] += 1
    return cnt


def eligible_moderators(d: sqlite3.Connection, course_id: int, item: dict) -> list[int]:
    raters = {r["user_id"] for r in item["ops"].values() if r["user_id"]}
    group_members = {r[0] for r in d.execute("select user_id from group_teachers where group_id=?",
                                             (item["e"]["group_id"],))}
    mods = [r[0] for r in d.execute("select user_id from moderators where course_id=? order by user_id",
                                    (course_id,))]
    # Stüdyo koordinatörü bütün puanları görür; kendi stüdyosunda kör hakem görüşü veremez.
    coord = {r[0] for r in d.execute("select sc.user_id from studio_coordinators sc join courses c "
                                     "on c.studio=sc.studio where c.id=?", (course_id,))}
    return [m for m in mods if m not in raters and m not in group_members and m not in coord]


def rater_rows(results: list[dict]) -> list[dict]:
    rows = []
    for it in results:
        if it["status"] in ("Eksik", "Devamsız"):
            continue
        ops = it["ops"]
        rows.append({
            "group": it["e"]["group_code"],
            "team": ops["Ekip"]["score"],
            "ext": [ops["Dış 1"]["score"], ops["Dış 2"]["score"]],
            "raters": [(ops[k]["user_id"], ops[k]["score"]) for k in ("Ekip", "Dış 1", "Dış 2")],
        })
    return rows


def summary(results: list[dict], pass_mark: float) -> dict:
    count = {k: 0 for k in ("Eksik", "Hakemde", "Hakem kararı", "Tamam", "Devamsız")}
    for it in results:
        count[it["status"]] += 1
    finals = [it["final"] for it in results if it["final"] is not None]
    terms = [it for it in results if it["term"] is not None]
    changed = sum(1 for it in results if it["decision"] is not None and it["mean"] is not None
                  and abs(it["mean"] - it["decision"]["final"]) >= 0.05)
    return {"count": count, "n": len(results), "avg": round(mean(finals), 1) if finals else None,
            "passed": sum(1 for it in terms if it["term"] >= pass_mark and not it["below_min"]),
            "with_term": len(terms), "graded": len(finals),
            "changed": changed}


def student_history(d: sqlite3.Connection, number: str) -> tuple[sqlite3.Row | None, list[dict]]:
    st = d.execute("select * from students where number=?", (number,)).fetchone()
    if not st:
        return None, []
    hist = []
    for e in d.execute("select e.*, c.term, c.studio, c.id as cid from enrollments e "
                       "join courses c on c.id=e.course_id where e.student_id=? "
                       "order by c.created_at, c.id", (st["id"],)):
        course = d.execute("select * from courses where id=?", (e["cid"],)).fetchone()
        item = next(x for x in course_results(d, course) if x["e"]["id"] == e["id"])
        c = criteria(course)
        done = [o for o in item["opinions"] if o["levels"]]
        per = [round(mean(o["levels"][i] for o in done), 1) if done else None for i in range(len(c["labels"]))]
        hist.append({"course": course, "item": item, "labels": c["labels"], "per": per})
    return st, hist


def add_student(d: sqlite3.Connection, course: sqlite3.Row, number: str, name: str, group_code: str,
                actor: int, link: str = "") -> int:
    """Kurulumdan sonra öğrenci ekler; dış görüşleri en az yüklü uygun hocalara atar."""
    gid_row = d.execute("select id from groups where course_id=? and lower(code)=lower(?)",
                        (course["id"], group_code.strip())).fetchone()
    if not gid_row:
        raise ValueError(f"'{group_code}' adlı grup yok.")
    rows = rules.parse_students(f"{number};{name};{group_code}" + (f";{link}" if link else ""),
                                {group_code.strip()})
    no, name, _, link = rows[0]
    gid = gid_row["id"]
    st = d.execute("select id from students where number=?", (no,)).fetchone()
    if st:
        sid = st["id"]
        if name:
            d.execute("update students set name=? where id=?", (name, sid))
    else:
        d.execute("insert into students(number,name) values(?,?)", (no, name))
        sid = d.execute("select last_insert_rowid()").fetchone()[0]
    if d.execute("select 1 from enrollments where course_id=? and student_id=?", (course["id"], sid)).fetchone():
        raise ValueError(f"{no} bu stüdyoda zaten kayıtlı.")
    k = d.execute("select count(*) from enrollments where course_id=?", (course["id"],)).fetchone()[0] + 1
    d.execute("insert into enrollments(course_id,student_id,group_id,label,project_url) values(?,?,?,?,?)",
              (course["id"], sid, gid, f"Öğrenci {k}", link))
    eid = d.execute("select last_insert_rowid()").fetchone()[0]
    teachers = d.execute(
        "select gt.user_id, gt.group_id, (select count(*) from reviews r join enrollments e on e.id=r.enrollment_id "
        "where r.user_id=gt.user_id and e.course_id=? and r.role in ('Dış 1','Dış 2')) as load "
        "from group_teachers gt join groups g on g.id=gt.group_id where g.course_id=? and gt.group_id!=?",
        (course["id"], course["id"], gid)).fetchall()
    best = None
    for a in teachers:
        for b in teachers:
            if a["user_id"] < b["user_id"] and a["group_id"] != b["group_id"]:
                key = (max(a["load"], b["load"]), a["load"] + b["load"])
                if best is None or key < best[0]:
                    best = (key, a["user_id"], b["user_id"])
    if best is None:
        raise ValueError("Bağımsız görüş için yeterli grup yok.")
    d.execute("insert into reviews(enrollment_id,role) values(?, 'Ekip')", (eid,))
    d.execute("insert into reviews(enrollment_id,role,user_id) values(?, 'Dış 1', ?)", (eid, best[1]))
    d.execute("insert into reviews(enrollment_id,role,user_id) values(?, 'Dış 2', ?)", (eid, best[2]))
    log(d, actor, "öğrenci eklendi", f"{course['id']}: {no}")
    return eid


def units(d: sqlite3.Connection, course_id: int) -> dict[str, list[sqlite3.Row]]:
    """Birim anahtarı → gruplar. Birim, ortak yürüyen grupların birleşimidir."""
    out: dict[str, list[sqlite3.Row]] = {}
    for gr in d.execute("select * from groups where course_id=? order by id", (course_id,)):
        out.setdefault(unit_key(gr), []).append(gr)
    return out


def set_units(d: sqlite3.Connection, course_id: int, text: str, actor: int) -> None:
    """'A,B' biçiminde satırlar: her satır ortak yürüyen grupları tanımlar."""
    codes = {r["code"].casefold(): r["code"] for r in d.execute("select code from groups where course_id=?", (course_id,))}
    seen, plan = set(), []
    for line in text.strip().splitlines():
        parts = [p.strip() for p in line.replace("+", ",").replace(";", ",").split(",") if p.strip()]
        if not parts:
            continue
        if len(parts) < 2:
            raise ValueError(f"'{line.strip()}': ortak birim en az iki grup içermeli.")
        real = []
        for p in parts:
            if p.casefold() not in codes:
                raise ValueError(f"'{p}' adlı grup yok.")
            if p.casefold() in seen:
                raise ValueError(f"'{p}' grubu iki ortak birimde yer alıyor.")
            seen.add(p.casefold())
            real.append(codes[p.casefold()])
        plan.append(sorted(real))
    d.execute("update groups set unit='' where course_id=?", (course_id,))
    for members in plan:
        key = "+".join(members)
        for code in members:
            d.execute("update groups set unit=? where course_id=? and code=?", (key, course_id, code))
    log(d, actor, "ortak birimler", f"{course_id}: " + (" | ".join("+".join(m) for m in plan) or "yok"))




MIAK_LEVELS = ("Yüksek", "Orta", "Sınırda geçer")


def passes(item: dict, pass_mark: float) -> bool:
    """Dönem notu varsa ona (ve final barajına), yoksa final notuna göre geçiyor mu."""
    if item["term"] is not None:
        return item["term"] >= pass_mark and not item["below_min"]
    return item["final"] is not None and item["final"] >= pass_mark


def miak_selection(d: sqlite3.Connection, course: sqlite3.Row, results: list[dict] | None = None) -> dict:
    """Her birim için en çok üç MiAK örnek projesi seçer: Yüksek, Orta, Sınırda geçer.

    Seçim geçen projeler arasından yapılır (dönem notu varsa ona ve final barajına, yoksa final notuna göre):
      * Yüksek: en yüksek not,
      * Orta: geçenlerin ortancası,
      * Sınırda geçer: geçenler içinde en düşük not (MiAK Akreditasyon Koşulları 2025, EK 3: bir "geçer"
        düzeydeki ve bir "en yüksek not" almış öğrenci örneği).
    Birimde geçen proje yoksa yalnızca Yüksek ve Orta seçilir. Aynı proje birden fazla düzeye denk gelirse
    tek kez seçilir ve düzeyleri birlikte yazılır (ör. "Orta / Sınırda geçer"). Devamsızlar dışarıda kalır.
    Dönüş: {birim: [{"level": "Yüksek", "levels": ["Yüksek"], "item": ...}, ...]} (yüksekten düşüğe)
    """
    results = results if results is not None else course_results(d, course)
    by_unit: dict[str, list[dict]] = {}
    gmap = {gr["id"]: gr for gr in d.execute("select * from groups where course_id=?", (course["id"],))}
    for it in results:
        if it["final"] is None:
            continue
        by_unit.setdefault(unit_key(gmap[it["e"]["group_id"]]), []).append(it)
    out = {}
    for u, items in units(d, course["id"]).items():
        cand = sorted(by_unit.get(u, []), key=lambda x: (x["term"] if x["term"] is not None else x["final"], x["e"]["id"]))
        picks = []
        if cand:
            pool = [i for i, it in enumerate(cand) if passes(it, course["pass_mark"])]
            idx = {}
            if pool:
                idx = {"Yüksek": pool[-1], "Orta": pool[(len(pool) - 1) // 2], "Sınırda geçer": pool[0]}
            else:
                idx = {"Yüksek": len(cand) - 1, "Orta": (len(cand) - 1) // 2}
            by_index: dict[int, list[str]] = {}
            for lv in MIAK_LEVELS:
                if lv in idx:
                    by_index.setdefault(idx[lv], []).append(lv)
            for i in sorted(by_index, reverse=True):
                picks.append({"level": " / ".join(by_index[i]), "levels": by_index[i], "item": cand[i]})
        out[u] = picks
    return out


# ------------------------------------------------------------------ konuk jüri
def add_guest(d: sqlite3.Connection, course_id: int, group_id: int, name: str, institution: str, actor: int) -> int:
    """Grubun yürütücüsünün davet ettiği konuk jüri üyesini ekler. Konuğun hesabı yoktur; notunu yürütücü girer."""
    name = " ".join(name.split())[:100]
    if len(name) < 3:
        raise ValueError("Konuk jüri üyesinin adını ve soyadını yazın.")
    institution = " ".join(institution.split())[:150]
    if d.execute("select 1 from jury_guests where group_id=? and lower(name)=lower(?) and active=1",
                 (group_id, name)).fetchone():
        raise ValueError(f"{name} bu grubun konuk jürisinde zaten var.")
    d.execute("insert into jury_guests(course_id,group_id,name,institution,invited_by) values(?,?,?,?,?)",
              (course_id, group_id, name, institution, actor))
    log(d, actor, "konuk jüri eklendi", f"{course_id}/{group_id}: {name} ({institution})")
    return d.execute("select last_insert_rowid()").fetchone()[0]


def guests(d: sqlite3.Connection, course_id: int, group_id: int | None = None,
           active_only: bool = False) -> list[sqlite3.Row]:
    sql = ("select jg.*, gr.code as group_code, inv.name as inviter, "
           "(select count(*) from panel_scores p where p.guest_id=jg.id) as n_scores, "
           "(select round(avg(score),1) from panel_scores p where p.guest_id=jg.id) as avg_score "
           "from jury_guests jg join groups gr on gr.id=jg.group_id left join users inv on inv.id=jg.invited_by "
           "where jg.course_id=?")
    args: list = [course_id]
    if group_id is not None:
        sql += " and jg.group_id=?"
        args.append(group_id)
    if active_only:
        sql += " and jg.active=1"
    return d.execute(sql + " order by gr.code, jg.id", args).fetchall()


def guest_report(d: sqlite3.Connection, course: sqlite3.Row, results: list[dict]) -> list[dict]:
    """Konuk jüri katkısı (MiAK 1.7.1 g): kim, hangi grup, kaç proje, aynı projelerde yürütücüyle farkı."""
    own = {it["e"]["id"]: p["score"] for it in results for p in it["panel"] if p["guest_id"] == 0}
    rows = []
    for g in guests(d, course["id"]):
        diffs = [r["score"] - own[r["enrollment_id"]] for r in
                 d.execute("select * from panel_scores where guest_id=?", (g["id"],)) if r["enrollment_id"] in own]
        rows.append({"g": g, "diff": round(mean(diffs), 1) if diffs else None})
    return rows


# ------------------------------------------------------------------ koordinatörler
def coordinators(d: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    """Stüdyo → koordinatör (kullanıcı satırı)."""
    return {r["studio"]: r for r in d.execute(
        "select sc.studio, u.* from studio_coordinators sc join users u on u.id=sc.user_id")}


def coordinated_studios(d: sqlite3.Connection, user_id: int) -> set[str]:
    return {r[0] for r in d.execute("select studio from studio_coordinators sc join users u on u.id=sc.user_id "
                                    "where sc.user_id=? and u.active=1", (user_id,))}


def pending_own_reviews(d: sqlite3.Connection, course_id: int, user_id: int) -> int:
    """Kullanıcının bu stüdyoda henüz kilitlemediği bağımsız (dış) görüş sayısı."""
    return d.execute("select count(*) from reviews r join enrollments e on e.id=r.enrollment_id "
                     "where e.course_id=? and e.absent=0 and r.user_id=? and r.role in ('Dış 1','Dış 2') "
                     "and r.locked_at is null", (course_id, user_id)).fetchone()[0]