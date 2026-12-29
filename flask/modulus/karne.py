"""Dönem planı ve canlı stüdyo kayıtları arasındaki işlem sınırı."""
from collections import Counter, defaultdict
import hashlib
import json
import secrets
from pathlib import Path

from . import balance, db, karne_pool as pool, rules, service, submissions
from .balance import STUDIOS

TEMPLATES = json.loads(Path(__file__).with_name("studios.json").read_text(encoding="utf8"))
DEFAULTS = [10, 11, 12]


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def fingerprint(rows):
    return hashlib.sha256(encode(rows).encode()).hexdigest()


def get(d, pid):
    p = d.execute("select * from karne_plans where id=?", (pid,)).fetchone()
    if p is None:
        raise ValueError("Dönem planı bulunamadı.")
    plan = dict(json.loads(p["data"]), id=p["id"], term=p["term"], final=bool(p["final"]), rev=p["revision"])
    # v0.11 kayıtlarını ilk okumada yorumla, veritabanını yalnız kayıtta güncelle.
    used = [s for s in STUDIOS if plan["groups"][s] or active(plan,s)]
    plan.setdefault("locked", used.copy() if plan["final"] else [])
    plan.setdefault("distributed", used.copy() if plan["ready"] else [])
    plan.setdefault("pending", {})
    plan.setdefault("studio_limits", {})
    return plan


def locked(d, course):
    row = d.execute("select id from karne_plans where period=?", (db.academic_key(course["term"]),)).fetchone()
    return bool(row and course["studio"] in get(d,row[0])["locked"])


def scope_of(p, scope=""):
    if scope and scope not in STUDIOS:
        raise ValueError("Stüdyo seçimi geçersiz.")
    if p["final"] or scope in p["locked"]:
        raise ValueError("Kesinleşen stüdyo bu işlemle değiştirilemez.")
    return [scope] if scope else [s for s in STUDIOS if s not in p["locked"]]


def targets(p, scope=""):
    return [s for s in scope_of(p,scope) if active(p,s) or planned_groups(p,s)]


def planned_groups(p, s):
    return p["pending"].get(s, p["groups"][s])


def limits_for(p, s):
    return p["studio_limits"].get(s, p["limits"])


def stage_groups(p, s, groups):
    """Dağılımı bozan yapısal değişiklikleri onaylı dağıtıma kadar ayrı tut."""
    if s in p["locked"]:
        raise ValueError("Kesinleşen stüdyo değiştirilemez.")
    caps = {gr["code"]:gr["max"] for gr in groups}
    rows = active(p,s)
    pins = Counter(r["group"] for r in rows if r["pin"])
    if any(n > caps.get(code,0) for code,n in pins.items()):
        raise ValueError("Sabit öğrencilerin grubu veya kapasitesi değişemez. Önce sabitlemeyi kaldırın.")
    counts = Counter(r["group"] for r in rows if r["group"])
    if any(n > caps.get(code,0) for code,n in counts.items()):
        p["pending"][s] = groups
    else:
        p["pending"].pop(s,None)
        p["groups"][s] = groups


def revision_matches(p, revision, studio=""):
    """Tek stüdyoda yalnızca o stüdyonun son kaydından eski formlar çakışır."""
    if revision == p["rev"]:
        return True
    last = p.get("studio_revisions", {}).get(studio, p["rev"])
    return studio in STUDIOS and revision is not None and last <= revision < p["rev"]


def save(d, p, actor, detail, studio=""):
    # Eski planlarda son ortak sürüm başlangıçtır. Toplu işlemler tüm formları eskitir.
    if studio:
        revisions = p.setdefault("studio_revisions", dict.fromkeys(STUDIOS, p["rev"]))
        revisions[studio] = p["rev"] + 1
    else:
        p.pop("studio_revisions", None)
    payload = {k: v for k, v in p.items() if k not in ("id", "term", "final", "rev")}
    cur = d.execute("update karne_plans set data=?,final=?,revision=revision+1 where id=? and revision=?",
                    (encode(payload), int(p["final"]), p["id"], p["rev"]))
    if cur.rowcount != 1:
        raise ValueError("Plan değişti. Sayfayı yenileyin.")
    p["rev"] += 1
    db.log(d, actor, "Karne planı", f"{p['id']} · {p['term']} · {detail}")


def create(d, term, actor):
    term = " ".join(term.split())
    key = pool.valid_term(term)
    if d.execute("select 1 from karne_plans where period=?", (key,)).fetchone():
        raise ValueError("Dönem planı zaten var. Üst menüden seçin.")
    rows = pool.population(d, term)
    p = dict(rows=rows, source=fingerprint(rows), groups={s: [] for s in STUDIOS}, limits=DEFAULTS.copy(),
             planned={}, ready=False, locked=[], distributed=[], pending={}, studio_limits={}, final=False)
    row = d.execute("select value from meta where key='karne_limits'").fetchone()
    if row:
        p["limits"] = json.loads(row[0])
    resize(p)
    # Aynı dönemin önceden kurulmuş boş stüdyolarını öner.
    for c in courses(d, term).values():
        if not c["closed"] and not d.execute("select 1 from enrollments where course_id=?", (c["id"],)).fetchone():
            use_groups(d, p, c)
    pid = d.execute("insert into karne_plans(term,period,data) values(?,?,?)", (term,key,encode(p))).lastrowid
    db.log(d, actor, "Karne planı", f"{pid} · {term} · oluşturuldu")
    return pid


def courses(d, term):
    out = {}
    for c in d.execute("select * from courses"):
        if c["studio"] in STUDIOS and db.academic_key(c["term"]) == db.academic_key(term):
            if c["studio"] in out:
                raise ValueError("Aynı dönem ve stüdyoya ait birden çok eski kayıt var. Önce kayıtları kontrol edin.")
            out[c["studio"]] = c
    return out


def group(code, limit, staff=None, unit=""):
    return dict(code=code, teachers=staff or [], target=limit[1] * (len(staff or []) or 1),
                max=limit[2] * (len(staff or []) or 1), weight=0, unit=unit, custom=False)


def use_groups(d, p, c):
    s = c["studio"]
    enabled = pool.teachers(d, active=True)
    groups = []
    for g in d.execute("select * from groups where course_id=? order by id", (c["id"],)):
        staff = [r[0] for r in d.execute("select user_id from group_teachers where group_id=? order by user_id",
                                         (g["id"],)) if r[0] in enabled]
        groups.append(group(g["code"], limits_for(p,s), staff, g["unit"]))
    if groups:
        stage_groups(p,s,groups)
        p["planned"][s] = len(groups)


def previous_groups(d, p, term, scope=""):
    selected = scope_of(p,scope)
    if db.term_parts(term)["sort"][:2] >= db.term_parts(p["term"])["sort"][:2]:
        raise ValueError("Önceki bir dönemi seçin.")
    found = courses(d, term)
    if not set(found).intersection(selected):
        raise ValueError("Kaynak stüdyo bulunamadı.")
    for s, c in found.items():
        if s in selected and active(p,s):
            use_groups(d, p, c)


def find(p, sid):
    row = next((r for r in p["rows"] if r["sid"] == sid), None)
    if not row:
        raise ValueError("Öğrenci bu planda bulunamadı.")
    return row


def override(row, desired):
    if not row["active"] or row["status"] in pool.EXCLUDE:
        raise ValueError("Önce öğrencinin havuz durumunu güncelleyin.")
    if desired not in (*STUDIOS, "-", "auto"):
        raise ValueError("Stüdyo seçin.")
    if row["pin"]:
        raise ValueError("Stüdyo değiştirmeden önce sabitlemeyi kaldırın.")
    row["manual"] = desired != "auto"
    before = row["studio"]
    row["studio"] = row["suggested"] if desired == "auto" else ("" if desired == "-" else desired)
    if before != row["studio"]:
        row["group"] = ""
    row["fails"] = sum(x["studio"] == row["studio"] and x["result"] == "fail" for x in row["history"])
    row["repeat"] = bool(row["fails"] or (row["status"] == "repeat" and not row["history"]))


def refresh(d, p):
    scope_of(p)
    fresh = pool.population(d, p["term"])
    p["source"] = fingerprint(fresh)
    old = {r["sid"]: r for r in p["rows"]}
    for i,row in enumerate(fresh):
        other = old.get(row["sid"])
        if other and other["studio"] in p["locked"]:
            fresh[i] = other
            continue
        if other and other["manual"] and row["active"] and row["status"] not in pool.EXCLUDE:
            override(row, other["studio"] or "-")
        if row["studio"] in p["locked"]:
            row.update(studio="",reason="Kesin listeye ayrıca ekleyin")
        if other and row["studio"] == other["studio"]:
            for key in ("pin","group","moved"):
                if key in other:
                    row[key] = other[key]
        elif other and other["pin"]:
            raise ValueError(row["number"] + " için önce sabitlemeyi kaldırın.")
    p["rows"] = fresh
    resize(p, preserve=True)


def resize(p, selected=None, preserve=False):
    counts = Counter(r["studio"] for r in p["rows"])
    for s in STUDIOS if selected is None else selected:
        if s in p["locked"]:
            continue
        groups = list(planned_groups(p,s))
        limits = limits_for(p,s)
        k = p["planned"].get(s) or balance.recommend(counts[s], *limits)
        if k < 0 or k > 500:
            raise ValueError("Grup sayısı 0 ile 500 arasında olmalı.")
        if preserve and (s in p["distributed"] or any(g["teachers"] for g in groups)):
            continue
        del groups[k:]
        i = 0
        while len(groups) < k:
            code = chr(65+i) if i < 26 else f"G{i+1}"
            i += 1
            if not any(g["code"] == code for g in groups):
                groups.append(group(code, limits))
        stage_groups(p,s,groups)


def capacity(g, ids, limits, target=0, top=0):
    if len(set(ids)) != len(ids):
        raise ValueError("Aynı yürütücüyü bir gruba iki kez ekleyemezsiniz.")
    k = len(ids) or 1
    default = limits[1] * k
    maximum = top or limits[2] * k
    aim = target or min(maximum, default)
    if not 1 <= aim <= maximum <= 5000:
        raise ValueError("Hedef pozitif olmalı ve maksimum kapasiteyi aşmamalı.")
    g.update(teachers=ids, target=aim, max=maximum,
             weight=aim if aim != default else 0, custom=bool(top or target))


def validate_staff(d, p, required=True, selected=None, planned=False):
    available = pool.teachers(d, active=True)
    for s in STUDIOS if selected is None else selected:
        groups = planned_groups(p,s) if planned else p["groups"][s]
        assigned = set()
        for g in groups:
            if required and not g["teachers"]:
                raise ValueError(f"STD {s} · Grup {g['code']} için bir yürütücü seçin. "
                                 "Yürütücüsüz grup kesinleştirilemez.")
            for uid in g["teachers"]:
                if uid not in available:
                    raise ValueError(f"STD {s} · Grup {g['code']} için aktif hesap seçin.")
                if uid in assigned:
                    raise ValueError(f"{available[uid]['name']} STD {s} içinde iki grupta. Ortak gruba ekleyebilirsiniz.")
                assigned.add(uid)


def check_source(d, p):
    if fingerprint(pool.population(d, p["term"])) != p["source"]:
        raise ValueError("Öğrenci havuzu veya sonuçlar değişti. Öğrenciler adımında havuzu yenileyin.")


def run(d, p, scope=""):
    selected = targets(p,scope)
    if not selected:
        raise ValueError("Dağıtılacak stüdyo yok.")
    # Yürütücü dağıtım için zorunlu değil: boş gruplar kapasite, harf ve tekrar dengesine göre dolar.
    # Seçilmiş yürütücüler hesaba katılır. Kesinleştirmede her grupta yürütücü aranır.
    validate_staff(d, p, required=False, selected=selected, planned=True)
    check_source(d, p)
    for s in selected:
        if s in p["pending"]:
            p["groups"][s] = p["pending"].pop(s)
        rows = active(p,s)
        balance.distribute(rows, p["groups"][s], secrets.randbits(64))
        for r in rows:
            if not r["pin"]:
                r["moved"] = False
        if s not in p["distributed"]:
            p["distributed"].append(s)
    p["ready"] = True


def staffless(p, s):
    return [g["code"] for g in p["groups"][s] if not g["teachers"]]


def matchable(p, s):
    return (not p["final"] and s not in p["locked"] and s in p["distributed"] and s not in p["pending"]
            and len([g for g in p["groups"][s] if g["teachers"]]) > 1)


def suggest_staff(p, s):
    """Yürütücü takımlarının önerilen yerleşimi; planı değiştirmez. Dönüş: (taşımalar, önceki ve sonraki
    hoca tekrarı sayısı)."""
    if not matchable(p, s):
        return [], 0, 0
    groups = [dict(g, teachers=list(g["teachers"])) for g in p["groups"][s]]
    rows = active(p, s)
    def overlaps(gs):
        by = {g["code"]: g for g in gs}
        return sum(bool(balance.overlap(r, by[r["group"]])) for r in rows if r["group"])
    before = overlaps(groups)
    moves = balance.match_teachers(rows, groups)
    return moves, before, overlaps(groups)


def match_staff(d, p, s):
    scope_of(p, s)
    if not matchable(p, s):
        raise ValueError("Önce dağıtımı yapın ve en az iki gruba yürütücü seçin.")
    validate_staff(d, p, required=False, selected=[s])
    moves = balance.match_teachers(active(p, s), p["groups"][s])
    return moves


def active(p, s):
    return [r for r in p["rows"] if r["studio"] == s and not r.get("off")]


def get_group(p, s, code):
    g = next((g for g in p["groups"].get(s, []) if g["code"] == code), None)
    if g is None:
        raise ValueError("Seçilen grup stüdyoya ait değil.")
    return g


def check_size(p, require_all=False, selected=STUDIOS):
    assigned = set()
    for r in p["rows"]:
        if not r["studio"] or r.get("off"):
            continue
        if r["sid"] in assigned:
            raise ValueError(f"{r['number']} birden çok kez atandı.")
        assigned.add(r["sid"])
        if r["studio"] not in selected:
            continue
        if r["group"]:
            get_group(p, r["studio"], r["group"])
        elif require_all or r["pin"]:
            raise ValueError(f"{r['number']} atanamadı. Kapasiteyi ve grup seçimini kontrol edin.")
    if require_all and not any(active(p,s) for s in selected):
        raise ValueError("Kesinleştirilecek öğrenci bulunamadı.")
    for s in selected:
        counts = Counter(r["group"] for r in active(p, s))
        for g in p["groups"][s]:
            if counts[g["code"]] > g["max"]:
                raise ValueError(f"STD {s} · Grup {g['code']} kapasitesi {g['max']} öğrenci. Yer değiştirin.")


def manual(p, sid, action, code="", other=None):
    r = find(p, sid)
    if r["studio"] not in p["distributed"] or r.get("off") or r["studio"] in p["pending"]:
        raise ValueError("Önce dağıtım yapın.")
    old = r["group"]
    if action == "pin" and old:
        r["pin"] = not r["pin"]
        return f"{r['number']} · {old} · " + ("sabitlendi" if r["pin"] else "sabitleme kaldırıldı")
    if r["pin"]:
        raise ValueError("Önce sabitlemeyi kaldırın.")
    if action == "swap":
        t = find(p, other)
        if t["pin"] or t["studio"] != r["studio"] or t.get("off") or t["sid"] == sid:
            raise ValueError("Aynı stüdyodan sabitlenmemiş başka bir öğrenci seçin.")
        r["group"], t["group"] = t["group"], old
        t["moved"] = True
        log = f"{r['number']} ↔ {t['number']} · {old} ↔ {r['group']}"
    elif action == "move":
        get_group(p, r["studio"], code)
        r["group"] = code
        log = f"{r['number']} · {old} → {code}"
    else:
        raise ValueError("Grup seçilmedi.")
    r["moved"] = True
    check_size(p)
    return log


def summary(p):
    out = {}
    for s in p.get("studios", STUDIOS):
        rows, groups = active(p, s), p["groups"][s]
        count = len(rows)
        repeat = sum(r["repeat"] for r in rows)
        grades = sorted({r["grade"] or "Yok" for r in rows})
        stats = []
        for g in groups:
            pupils = [r for r in rows if r["group"] == g["code"]]
            scores = [r["score"] for r in pupils if r["score"] is not None]
            stats.append(dict(**g, n=len(pupils), repeats=sum(r["repeat"] for r in pupils),
                              avg=round(sum(scores)/len(scores), 2) if scores else None,
                              overlaps=sum(bool(balance.overlap(r,g)) for r in pupils),
                              letters=Counter(r["grade"] or "Yok" for r in pupils)))
        def balanced(fn):
            total = sum(fn(g) for g in stats)
            w = sum(balance.weight(g) for g in stats)
            if not w:
                return not rows
            return all(abs(fn(g)*w - total*balance.weight(g)) < w for g in stats)
        out[s] = dict(n=count, new=count-repeat, repeat=repeat, suggested=balance.recommend(count,*limits_for(p,s)),
                      deficit=max(count-sum(g["max"] for g in groups), 0), groups=stats, grades=grades,
                      repeats_ok=balanced(lambda g: g["repeats"]), size_ok=balanced(lambda g: g["n"]),
                      grades_ok=all(balanced(lambda g: g["letters"][x]) for x in grades),
                      missing=sum(r["missing"] for r in rows), unplaced=sum(not r["group"] for r in rows),
                      overlaps=sum(g["overlaps"] for g in stats))
    return out


def explain(p, row, names):
    if not row["studio"] or not row["group"] or row.get("off"):
        return ""
    groups = p["groups"][row["studio"]]
    shared = balance.overlap(row, get_group(p, row["studio"], row["group"]))
    if not shared:
        return ""
    if row["pin"]:
        why = "Sabit atama"
    elif all(balance.overlap(row, g) for g in groups):
        why = "Tüm gruplarda eski yürütücü var"
    elif row.get("moved"):
        why = "Manuel değişiklik"
    else:
        why = "Kapasite, sabitler ve diğer öğrencilerin geçmişi birlikte değerlendirildi"
    return why + " · " + ", ".join(names.get(u, str(u)) + (" (başarısız)" if u in row["failed"] else
                                  " (son dönem)" if u in row["last"] else "") for u in sorted(shared))


def enroll(d, cid, gid, sid):
    k = d.execute("select count(*)+1 from enrollments where course_id=?", (cid,)).fetchone()[0]
    eid = d.execute("insert into enrollments(course_id,student_id,group_id,label) values(?,?,?,?)",
                    (cid,sid,gid,f"Öğrenci {k}")).lastrowid
    service._create_review_slots(d, eid)
    return eid


def ensure_unique(d, p, sid):
    prior = d.execute("select c.term,c.studio from enrollments e join courses c on e.course_id=c.id "
                      "where e.student_id=?", (sid,))
    if any(db.academic_key(r["term"]) == db.academic_key(p["term"]) for r in prior):
        raise ValueError("Öğrencinin bu dönemde bir kaydı var. Mevcut kaydı düzeltin.")


def publish(d, p, actor, scope=""):
    """Çağıran kod tek bir BEGIN IMMEDIATE içinde planı kaydeder. Hatalar tüm dönem için geri alınır."""
    if p["final"] or scope in p["locked"]:
        return []
    selected = targets(p,scope)
    if not selected or any(s not in p["distributed"] or s in p["pending"] for s in selected):
        raise ValueError("Önce ilgili stüdyolarda dağıtımı çalıştırıp sonuçları kontrol edin.")
    check_source(d,p)
    validate_staff(d,p,selected=selected)
    check_size(p,True,selected)
    old = courses(d, p["term"])
    numbers = []
    for s in selected:
        groups = p["groups"][s]
        if not groups:
            continue
        c = old.get(s)
        if c:
            cid = c["id"]
            if c["closed"] or d.execute("select 1 from enrollments where course_id=?", (cid,)).fetchone():
                raise ValueError(f"STD {s} kapalı veya kayıtlı öğrencileri var. Yalnız boş taslak eşleştirilebilir.")
        else:
            template = {**TEMPLATES[s], "topic": ""}
            cid, _ = service.create_course(d, term=p["term"], studio=s, crit=template, pass_mark=50,
                                            diff_threshold=rules.DEFAULT_DIFF, people="", students="", actor=actor,
                                            distribute_now=False, academic_only=True)
        current = {x["code"]: x for x in d.execute("select * from groups where course_id=?", (cid,))}
        for code, old_g in current.items():
            if d.execute("select 1 from jury_guests where group_id=?", (old_g["id"],)).fetchone():
                raise ValueError(f"STD {s} için önce konuk jüri kayıtlarını kontrol edin.")
            d.execute("delete from group_teachers where group_id=?", (old_g["id"],))
            if code not in {g["code"] for g in groups}:
                d.execute("delete from groups where id=?", (old_g["id"],))
        for g in groups:
            if g["code"] in current:
                gid = current[g["code"]]["id"]
            else:
                gid = d.execute("insert into groups(course_id,code,unit) values(?,?,?)",
                                (cid, g["code"], g["unit"])).lastrowid
            g.update(gid=gid, cid=cid)
            for uid in g["teachers"]:
                service.add_group_teacher(d, d.execute("select * from courses where id=?", (cid,)).fetchone(),
                                          gid, uid, actor)
        for r in active(p, s):
            ensure_unique(d,p,r["sid"])
            r["eid"] = enroll(d,cid,get_group(p,s,r["group"])["gid"],r["sid"])
            numbers.append(r["number"])
        db.assign_blind_codes(d, cid)
    p["locked"].extend(selected)
    p["final"] = not targets(p)
    return submissions.auto_issue(d, numbers, actor)

def impact(d, eid):
    """Teslimler aynı kayıt kimliğinde korunur. Akademik kayıtlar varken otomatik taşıma yapılmaz."""
    e = d.execute("select * from enrollments where id=?", (eid,)).fetchone()
    if not e:
        raise ValueError("Dönem kaydı bulunamadı.")
    blockers = []
    if e["vize1"] is not None or e["vize2"] is not None or e["vize1_absent"] or e["vize2_absent"]:
        blockers.append("Vize notu veya katılım")
    if e["manual_flag"] or e["absent"]:
        blockers.append("Devam veya inceleme kaydı")
    tests = {"Jüri ataması veya notu": "reviews where enrollment_id=? and (user_id is not null or "
             "score is not null or locked_at is not null or levels is not null)",
             "Jüri taslağı": "score_drafts x join reviews r on x.review_id=r.id where r.enrollment_id=?",
             "Düzeltme geçmişi": "review_reopens where enrollment_id=?",
             "Konuk girişi": "guest_entries where enrollment_id=?", "Ekip puanı": "panel_scores where enrollment_id=?",
             "Hakem kararı": "decisions where enrollment_id=?", "Kanıt dosyası": "files where enrollment_id=?",
             "MİAK seçimi": "miak_choices where enrollment_id=?", "Yayın seçimi": "showcase where enrollment_id=?"}
    for title, sql in tests.items():
        n = d.execute("select count(*) from " + sql, (eid,)).fetchone()[0]
        if n:
            blockers.append(f"{title} ({n})")
    return dict(blockers=blockers, files=d.execute("select count(*) from submissions where enrollment_id=?",
                                                 (eid,)).fetchone()[0])


def opened(d, p, g):
    c = d.execute("select c.* from courses c join groups g on g.course_id=c.id where g.id=? and c.id=?",
                  (g["gid"], g["cid"])).fetchone()
    if not c or c["studio"] not in p["locked"] or c["closed"] or db.academic_key(c["term"]) != db.academic_key(p["term"]):
        raise ValueError("Stüdyo kapalı veya kayıt değişti.")
    return c


def correct(d, p, sid, action, code="", studio=""):
    if action == "add":
        if any(r["sid"]==sid and r["studio"] for r in p["rows"]):
            raise ValueError("Öğrenci başka bir stüdyoda planlanmış veya kayıtlı.")
        fresh = pool.population(d, p["term"])
        if not p["final"] and fingerprint([r for r in fresh if r["sid"]!=sid]) == p["source"]:
            p["source"] = fingerprint(fresh)
        new = next((r for r in fresh if r["sid"] == sid), None)
        if not new or not new["active"] or new["status"] in pool.EXCLUDE:
            raise ValueError("Öğrenciyi havuzda aktifleştirin.")
        ensure_unique(d, p, sid)
        target = get_group(p, studio, code)
        c = opened(d,p,target)
        override(new, studio)
        new.update(group=code,moved=True)
        new["eid"] = enroll(d,c["id"],target["gid"],sid)
        db.assign_blind_codes(d,c["id"])
        p["rows"] = [r for r in p["rows"] if r["sid"] != sid] + [new]
        check_size(p, True, [studio])
        return f"{new['number']} · STD {studio} · {code} eklendi"
    r = find(p,sid)
    if not r.get("eid"):
        raise ValueError("Dönem kaydı yok.")
    g = get_group(p, r["studio"], r["group"])
    opened(d,p,g)
    blocked = impact(d, r["eid"])["blockers"]
    if blocked:
        raise ValueError("Önce akademik düzeltme gerekli. " + " · ".join(blocked))
    if r["pin"]:
        raise ValueError("Önce sabitlemeyi kaldırın.")
    if action == "move" and not r.get("off"):
        target = get_group(p,r["studio"],code)
        desc = manual(p,sid,"move",code)
        d.execute("update enrollments set group_id=? where id=?", (target["gid"],r["eid"]))
    elif action in ("disable","enable"):
        r["off"] = action == "disable"
        if not r["off"] and not d.execute("select 1 from students where id=? and active=1", (sid,)).fetchone():
            raise ValueError("Önce öğrenci hesabını etkinleştirin.")
        d.execute("update enrollments set inactive=? where id=?", (r["off"],r["eid"]))
        desc = r["number"] + (" · kayıt pasif" if r["off"] else " · yeniden aktif")
    else:
        raise ValueError("Geçersiz işlem.")
    check_size(p)
    return desc


def change_group(d, p, s, code, ids, target, maximum):
    g = get_group(p,s,code)
    c = opened(d,p,g)
    old = set(g["teachers"])
    capacity(g,ids,limits_for(p,s),target,maximum)
    check_size(p)
    if old == set(ids):
        return f"STD {s} {code} · kapasite {g['target']}/{g['max']}"
    validate_staff(d,p,selected=[s])
    issues = []
    for r in active(p,s):
        if r["group"] == code:
            hits = impact(d, r["eid"])["blockers"]
            if hits:
                issues.append(r["number"] + " · " + ", ".join(hits))
    if d.execute("select 1 from jury_guests where group_id=? and active=1", (g["gid"],)).fetchone():
        issues.append("Etkin konuk jüri")
    for uid in set(ids)-old:
        if d.execute("select 1 from reviews r join enrollments e on e.id=r.enrollment_id "
                     "where e.course_id=? and r.user_id=?", (c["id"],uid)).fetchone():
            issues.append("Yeni yürütücünün mevcut jüri görevi")
    if issues:
        raise ValueError("Önce akademik düzeltme gerekli. " + " / ".join(issues[:6]))
    d.execute("delete from group_teachers where group_id=?", (g["gid"],))
    for uid in ids:
        d.execute("delete from external_raters where course_id=? and user_id=?", (c["id"],uid))
        d.execute("insert into group_teachers values(?,?)", (g["gid"],uid))
    return f"STD {s} {code} · yürütücüler {sorted(old)} → {ids} · kapasite {g['target']}/{g['max']}"


def merge_identity(d, keep, drop):
    """Hesap birleştirmede OBS ve planlardaki kalıcı referansları da taşı."""
    d.execute("update meta set value=? where key='karne_coordinator' and value=?", (str(keep), str(drop)))
    def merged(ids):
        return list(dict.fromkeys(keep if i == drop else i for i in ids))
    for r in d.execute("select rowid,teachers from karne_history").fetchall():
        ids = json.loads(r["teachers"])
        if drop in ids:
            d.execute("update karne_history set teachers=? where rowid=?", (encode(merged(ids)),r["rowid"]))
    for r in d.execute("select id,data from karne_plans").fetchall():
        p = json.loads(r["data"])
        changed = False
        for groups in [*p["groups"].values(), *p.get("pending",{}).values()]:
            for g in groups:
                if drop in g["teachers"]:
                    g["teachers"] = merged(g["teachers"])
                    changed = True
        for row in p["rows"]:
            if drop in row["past"]:
                changed = True
                for h in row["history"]:
                    h["teachers"] = merged(h["teachers"])
                for key in ("past", "failed", "last"):
                    row[key] = [keep if uid == drop else uid for uid in row[key]]
        if changed:
            p.pop("studio_revisions", None)
            d.execute("update karne_plans set data=?,revision=revision+1 where id=?", (encode(p),r["id"]))
