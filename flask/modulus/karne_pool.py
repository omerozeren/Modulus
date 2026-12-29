"""Tekil öğrenci havuzu, OBS kayıtları ve kesinleşmiş MODULUS sonuçları."""
import json
import re
from collections import defaultdict, Counter

from . import db, sheet
from .balance import STUDIOS

STATUSES = {"active": "Aktif öğrenci", "new": "Yeni kayıt", "repeat": "Stüdyo tekrarı",
            "frozen": "Kayıt dondurmuş", "leave": "İzinli", "transfer": "Yatay geçiş",
            "skip": "Bu dönem stüdyo almıyor", "complete": "Stüdyo derslerini tamamlamış",
            "graduate": "Mezun", "pending": "Sonucu bekleniyor"}
EXCLUDE = {"frozen", "leave", "skip", "complete", "graduate"}
RESULTS = {"pass": "Geçti", "fail": "Kaldı", "pending": "Bekliyor"}
HEADERS = {
    "pool": ["Öğrenci numarası", "Ad soyad", "Son stüdyo", "Harf notu", "Başarı durumu", "Öğrenci durumu", "Puan"],
    "history": ["Öğrenci no", "Dönem", "Stüdyo", "Yürütücü", "Harf notu", "Sonuç", "Puan", "Yürütücü 2", "Yürütücü 3"],
    "obs": ["Öğrenci no", "Dönem", "Stüdyo", "Harf notu", "Başarı durumu", "Puan"],
}
FIELDS = {"number": ("öğrenci numarası", "öğrenci no", "numara", "no", "öğrenci num", "öğr no"),
          "name": ("ad soyad", "adı soyadı", "ad soyadı", "öğrenci adı soyadı", "öğrenci"),
          "studio": ("son stüdyo", "stüdyo", "std"), "grade": ("harf notu", "harf", "not"),
          "result": ("başarı durumu", "sonuç", "başarı"), "status": ("öğrenci durumu", "durum", "kayıt durumu"),
          "term": ("dönem", "akademik dönem"), "score": ("puan", "sayısal not", "dönem notu", "notu"),
          "gender": ("cinsiyet",), "topic": ("proje konusu", "konu"),
          "first": ("ad", "adı"), "last": ("soyad", "soyadı")}
def norm(value):
    return sheet.norm(value).translate(str.maketrans("ıüğşöç", "iugsoc"))


LOOKUP = {norm(x): k for k, names in FIELDS.items() for x in names}
STAT_LABELS = {norm(v): k for k, v in STATUSES.items()}
STAT_LABELS.update({"aktif": "active", "tekrar": "repeat", "dondurmus": "frozen"})
OUTCOME = {norm(v): k for k, v in RESULTS.items()}
OUTCOME.update({"basarili": "pass", "basarisiz": "fail", "sonucu bekleniyor": "pending", "": "pending"})


def studio(value):
    x = re.sub(r"^(studyo|std)\s*", "", norm(value)).upper()
    if x in tuple(map(str, range(1, 9))):
        return STUDIOS[int(x)-1]
    if x and x not in STUDIOS:
        raise ValueError("Stüdyo I ile VIII arasında olmalı.")
    return x


def valid_term(term):
    parts = db.term_parts(term)
    years = [int(n) for n in re.findall(r"\d{4}", term)]
    if (not parts["season"] or not years or len(years) > 2 or
            (len(years) == 2 and years[1] != years[0]+1) or len(term) > 60):
        raise ValueError("Dönemi 2026 Güz veya 2026–2027 Bahar biçiminde girin.")
    return db.academic_key(term)


def column(value):
    key = norm(value)
    if key.startswith(("yurutucu", "ogretim elemani", "hoca", "personel no", "e-posta")):
        return "teacher"
    return LOOKUP.get(key)


def parse(grid, kind, headers=None):
    if kind not in HEADERS:
        raise ValueError("Aktarım türünü seçin.")
    # Başlıksız tablodaki tümü boş not sütunları konumlarını korumalı.
    grid = [[sheet.clean(c) for c in row] for row in grid if any(sheet.clean(c) for c in row)]
    if not grid or len(grid) > 5001:
        raise ValueError("1–5000 satır içeren bir tablo verin.")
    roles = [column(s) for s in grid[0]]
    header = "number" in roles
    if not header:
        roles = [column(s) for s in headers or HEADERS[kind]]
    elif any(k and k != "teacher" and roles.count(k) > 1 for k in roles):
        raise ValueError("Aynı başlık birden çok sütunda yer alıyor.")
    rows = []
    for i, cells in enumerate(grid[int(header):], 1 + int(header)):
        fields = dict(zip(roles, map(sheet.clean, cells)))
        rec = {k: fields.get(k, "") for k in FIELDS}
        rec["name"] = rec["name"] or (rec["first"] + " " + rec["last"]).strip()
        rec["line"] = i
        rec["staff"] = [item.strip() for key, cell in zip(roles, cells) if key == "teacher"
                        for item in re.split(r"[,;|\n]+", str(cell)) if item.strip()]
        rows.append(rec)
    if not rows:
        raise ValueError("Başlığın altına veri ekleyin.")
    return rows


def teachers(d, active=False):
    return {u["id"]: dict(u) for u in d.execute(
        "select id,name,username,staff_no,email,active,kind from users where role='teacher' "
        + ("and active=1 " if active else "") + "order by name,id")}


def preview(d, rows, kind, choices=None):
    from . import service  # Django tarafı bu modülü Werkzeug olmadan da içe aktarabilsin
    people = teachers(d)
    existing = {s["number"].casefold(): s for s in d.execute("select id,name,number from students")}
    old = {(r["student_id"], r["period"]): r for r in d.execute("select * from karne_history")}
    named, unique = defaultdict(set), defaultdict(set)
    for uid, u in people.items():
        named[norm(u["name"])].add(uid)
        for key in ("username", "staff_no", "email"):
            if u[key]:
                unique[u[key].casefold()].add(uid)
    counts = Counter((r["number"].casefold(), db.academic_key(r["term"])) for r in rows)
    suggestions = {}
    out = []
    for i, src in enumerate(rows):
        r = dict(src, errors=[], warnings=[], pick=[], teachers=[], unresolved=[], period="", state="")
        out.append(r)
        num, term = r["number"].casefold(), r["term"]
        st = existing.get(num)
        r["sid"] = st["id"] if st else None
        if counts[num, db.academic_key(term)] > 1:
            r["errors"].append("Mükerrer öğrenci ve dönem.")
        if not re.fullmatch(r"[\w-]{1,40}", num):
            r["errors"].append("Öğrenci numarasını kontrol edin.")
        if not st and kind != "pool":
            r["errors"].append("Önce öğrenci havuzuna ekleyin.")
        if kind == "pool" and not r["name"]:
            r["errors"].append("Ad soyad gerekli.")
        if len(r["name"]) > 100 or len(r["grade"]) > 16:
            r["errors"].append("Ad veya harf notu çok uzun.")
        if st:
            if r["name"] and st["name"] and norm(st["name"]) != norm(r["name"]):
                r["errors"].append("Kayıtlı ad farklı. Önce kontrol edin.")
            r["name"] = st["name"] or r["name"]
            r["number"] = st["number"]
        try:
            if term or kind != "pool":
                r["period"] = valid_term(term)
            r["studio"] = studio(r["studio"])
            if not r["studio"] and (kind != "pool" or r["grade"] or r["result"] or r["score"] or r["staff"]):
                raise ValueError("Sonuç için stüdyo gerekli.")
            r["grade"] = r["grade"].upper()
            r["outcome"] = OUTCOME.get(norm(r["result"]))
            if not r["outcome"]:
                raise ValueError("Sonuç geçti, kaldı veya bekliyor olmalı.")
            if r["score"]:
                try:
                    value = float(r["score"].replace(",", "."))
                except ValueError:
                    value = -1
                if not 0 <= value <= 100:
                    raise ValueError("Puan 0 ile 100 arasında olmalı.")
                r["score"] = value
            else:
                r["score"] = None
            if r["status"]:
                r["state"] = STAT_LABELS.get(norm(r["status"]))
                if not r["state"]:
                    raise ValueError("Öğrenci durumu tanınmadı.")
            elif not st:
                r["state"] = "active" if r["studio"] else "new"
            prev = old.get((r["sid"], r["period"]))
            if prev and r["studio"]:
                r["warnings"].append(f"Mevcut OBS kaydı · STD {prev['studio']} {prev['grade']} {RESULTS[prev['result']]}")
                if not r["staff"]:
                    r["teachers"] = json.loads(prev["teachers"])
                    r["unresolved"] = json.loads(prev["unresolved"])
            if r["studio"] and r["outcome"] == "pending":
                r["warnings"].append("Sonuç bekleniyor. Harf notundan başarı çıkarılmaz.")
        except ValueError as e:
            r["errors"].append(str(e))
        for j, label in enumerate(r["staff"]):
            key = f"match_{i}_{j}"
            # Önce benzersiz personel numarası, kullanıcı adı veya e-posta.
            exact = unique[label.casefold()]
            byname = named[norm(label)]
            if len(exact) == 1 and not (byname - exact):
                uid = next(iter(exact))
            else:
                if label not in suggestions:
                    suggestions[label] = sorted(byname) or [u["id"] for u in service.similar_accounts(d, label)
                                                         if u["id"] in people]
                candidates = suggestions[label]
                chosen = (choices or {}).get(key)
                r["pick"].append((key, label, candidates))
                if chosen == "unknown":
                    r["unresolved"].append(label)
                    continue
                if chosen and chosen.isdigit() and int(chosen) in people:
                    uid = int(chosen)
                else:
                    if choices is not None:
                        r["errors"].append(label + " için hesap seçin veya eksik olarak kaydedin.")
                    continue
            if uid not in r["teachers"]:
                r["teachers"].append(uid)
    return out


def set_student(d, sid, number, name, status, enabled, actor):
    from . import service  # Django tarafı bu modülü Werkzeug olmadan da içe aktarabilsin
    if status not in STATUSES or not name.strip() or len(name) > 100:
        raise ValueError("Adı ve öğrenci durumunu kontrol edin.")
    if not sid:
        if not re.fullmatch(r"[\w-]{1,40}", number):
            raise ValueError("Geçerli öğrenci numarası girin.")
        if d.execute("select 1 from students where number=? collate nocase", (number,)).fetchone():
            raise ValueError("Bu numara kayıtlı. Öğrenci satırından düzenleyin.")
        sid = service._student_id(d, number, name)
    row = d.execute("select * from students where id=?", (sid,)).fetchone()
    if not row:
        raise ValueError("Öğrenci bulunamadı.")
    d.execute("update students set name=?,version=version+(active<>?),active=? where id=?",
              (name, int(enabled), int(enabled), sid))
    d.execute("insert or replace into karne_pool values(?,?)", (sid, status))
    db.log(d, actor, "Karne öğrenci kaydı", f"{row['number']} · {STATUSES[status]} · {'aktif' if enabled else 'pasif'}")
    return sid


def apply_import(d, records, kind, actor):
    from . import service  # Django tarafı bu modülü Werkzeug olmadan da içe aktarabilsin
    if not records or any(r["errors"] for r in records):
        raise ValueError("İşaretli satırları düzeltin. Hiçbir kayıt değişmedi.")
    for r in records:
        sid = r["sid"] or service._student_id(d, r["number"], r["name"])
        if r["name"]:
            d.execute("update students set name=? where id=? and name=''", (r["name"], sid))
        if r["state"]:
            d.execute("insert or replace into karne_pool values(?,?)", (sid, r["state"]))
        if r["studio"]:
            d.execute("insert or replace into karne_history values(?,?,?,?,?,?,?,?,?)",
                      (sid, r["period"], r["term"], r["studio"], r["grade"], r["outcome"], r["score"],
                       json.dumps(r["teachers"]), json.dumps(r["unresolved"], ensure_ascii=False)))
    db.log(d, actor, "Karne Excel aktarımı", f"{kind} · {len(records)} satır")


def histories(d, before=""):
    """Her dönemi tek kez say. OBS başarı kaydı aynı dönem için önceliklidir."""
    from . import service  # Django tarafı bu modülü Werkzeug olmadan da içe aktarabilsin
    history = defaultdict(dict)
    limit = db.term_parts(before)["sort"][:2] if before else None
    staff = defaultdict(list)
    for row in d.execute("select group_id,user_id from group_teachers order by user_id"):
        staff[row[0]].append(row[1])
    for c in d.execute("select * from courses order by id").fetchall():
        if c["studio"] not in STUDIOS or (limit and db.term_parts(c["term"])["sort"][:2] >= limit):
            continue
        for it in service.course_results(d, c):
            e = it["e"]
            result = "pending"
            if it["term"] is not None and it["status"] in ("Tamam", "Hakem kararı"):
                result = "pass" if it["success"] == "Geçti" else "fail"
            history[e["student_id"]][db.academic_key(c["term"])] = dict(
                studio=c["studio"], term=c["term"], result=result, grade="", source="MODULUS",
                score=it["term"] if result != "pending" else None, teachers=staff[e["group_id"]], unresolved=[])
    for row in d.execute("select * from karne_history order by period"):
        r = dict(row)
        if limit and r["term"] and db.term_parts(r["term"])["sort"][:2] >= limit:
            continue
        records = history[r["student_id"]]
        local = records.get(r["period"])
        ids = json.loads(r["teachers"])
        if local and local["studio"] == r["studio"]:
            ids = sorted(set(ids) | set(local["teachers"]))
            if r["score"] is None and r["result"] == local["result"]:
                r["score"] = local["score"]
        r.update(teachers=ids, unresolved=json.loads(r["unresolved"]), source="OBS")
        records[r["period"]] = r
    ordered = {}
    for sid, records in history.items():
        # Dönemsiz ilk yükleme yalnızca başlangıç bilgisidir. Aynı denemeyi iki kez sayma.
        first = records.get("")
        if first and any(k and x["studio"] == first["studio"] for k, x in records.items()):
            del records[""]
        ordered[sid] = sorted(records.values(), key=lambda r: db.term_parts(r["term"])["sort"])
    return ordered


def population(d, before=""):
    histories_by_id = histories(d, before)
    rows = []
    for s in d.execute("select s.id,s.name,s.number,s.active,coalesce(k.status,'active') status from students s "
                       "left join karne_pool k on k.student_id=s.id order by s.number"):
        h = histories_by_id.get(s["id"], [])
        prev = h[-1] if h else {}
        status, outcome = s["status"], prev.get("result")
        dest, reason = "", ""
        if not s["active"]:
            reason = "Pasif hesap"
        elif status in EXCLUDE:
            reason = STATUSES[status]
        elif status == "pending" or outcome == "pending":
            reason = "İnceleme bekliyor"
        elif outcome in ("pass", "fail"):
            i = STUDIOS.index(prev["studio"]) + (outcome == "pass")
            if i < 8:
                dest = STUDIOS[i]
            else:
                reason = STATUSES["complete"]
        elif status == "new":
            dest = "I"
        else:
            reason = "İnceleme bekliyor"
        past = [u for x in h for u in x["teachers"]]
        failed = [u for x in h if x["result"] == "fail" for u in x["teachers"]]
        missing = (not h or any(not x["teachers"] or x["unresolved"] for x in h) or
                   not set(STUDIOS[:STUDIOS.index(prev["studio"])]).issubset({x["studio"] for x in h}))
        rows.append(dict(sid=s["id"], number=s["number"], name=s["name"], active=bool(s["active"]),
                         status=status, studio=dest, suggested=dest, reason=reason, group="", pin=False, manual=False,
                         grade=prev.get("grade", "") if outcome in ("pass", "fail") else "",
                         score=prev.get("score") if outcome in ("pass", "fail") else None,
                         past=past, last=prev.get("teachers", []), failed=failed, missing=bool(missing),
                         repeat=outcome == "fail" or (status == "repeat" and not h), history=h,
                         fails=sum(x["result"] == "fail" and x["studio"] == dest for x in h)))
    return rows
