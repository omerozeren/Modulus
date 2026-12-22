"""Yürütücü puanlama ekranları (v0.5): konuk jüri kayıtları, fiziksel jürinin kilitlenmesi, kişisel taslaklar
ve öğrenci sıraları.

Kurallar
- Konuk notunu yürütücü girer; konuğun hesabı yoktur. Konuk jüri ekranında "Onayla" o öğrencinin konuk
  kayıtlarını ekip kaydı olarak yazar (guest_entries). Her konuk ya bütün ölçütlerde puan verir ya da
  "Bu projeye katılmadı" olarak işaretlenir; katılmayan ortalamaya girmez. Bu işlem fiziksel jüriyi kilitlemez.
- Final ekranında yürütücü ekip notunu girer; konuk notları salt okunur gelir. Bekleyen (kaydı olmayan) etkin
  konuk varsa kilitlenmez. Kilitlenince yürütücü ve konuk notları birlikte kilitlenir (service.lock_panel).
- Kişisel taslak kullanıcı + görüş (görev, dönem, stüdyo, öğrenci) + konuk kimliğiyle ayrıdır; başka kullanıcı
  göremez. Görüş kilitlenince o görüşün bütün taslakları silinir.
- Eşzamanlı düzenleme: konuk kaydının sürümü (version) ekranda taşınır; başkası değiştirdiyse eski ekran
  üzerine yazamaz.
"""
from __future__ import annotations

import json
import sqlite3

from . import rules
from .db import log

VALID = {"0", "1", "2", "3", "4"}
DONE, DRAFT, WAITING = "Tamamlandı", "Taslak", "Bekliyor"


class Conflict(ValueError):
    """Kayıt, ekran açıldıktan sonra başka biri tarafından değiştirildi ya da kilitlendi."""


# ------------------------------------------------------------------ okuma
def team_review(d: sqlite3.Connection, eid: int) -> sqlite3.Row | None:
    return d.execute("select * from reviews where enrollment_id=? and role='Ekip'", (eid,)).fetchone()


def entries(d: sqlite3.Connection, eid: int) -> dict[int, sqlite3.Row]:
    return {r["guest_id"]: r for r in d.execute("select * from guest_entries where enrollment_id=?", (eid,))}


def panel_guests(d: sqlite3.Connection, group_id: int, eid: int) -> list[sqlite3.Row]:
    """Bu öğrencinin konuk sütunları: etkin konuklar ve listeden çıkarılmış olsa da bu öğrenciye kaydı olanlar."""
    return d.execute(
        "select * from jury_guests where group_id=? and (active=1 or id in (select guest_id from guest_entries "
        "where enrollment_id=?) or id in (select guest_id from panel_scores where enrollment_id=?)) order by id",
        (group_id, eid, eid)).fetchall()


def pending_guests(d: sqlite3.Connection, group_id: int, eid: int) -> list[sqlite3.Row]:
    """Kaydı olmayan etkin konuklar (puan ya da katılmadı seçilmemiş)."""
    have = entries(d, eid)
    return [x for x in panel_guests(d, group_id, eid) if x["active"] and x["id"] not in have]


def drafts(d: sqlite3.Connection, user_id: int, review_id: int) -> dict[int, dict]:
    """Kullanıcının bu görüşteki kişisel taslakları: {konuk id (0 = kendi): {"data", "ts"}}."""
    return {r["guest_id"]: {"data": json.loads(r["data"]), "ts": r["updated_at"]} for r in d.execute(
        "select * from score_drafts where user_id=? and review_id=?", (user_id, review_id))}


# ------------------------------------------------------------------ taslak
def clean_draft(raw: dict, n: int) -> dict:
    k = raw.get("k") or {}
    return {"k": {str(i): str(k[str(i)]) for i in range(n) if str(k.get(str(i), "")) in VALID},
            "note": str(raw.get("note", ""))[:600], "st": "katilmadi" if raw.get("st") == "katilmadi" else ""}


def save_draft(d: sqlite3.Connection, user_id: int, review: sqlite3.Row, guest_id: int, data: dict, n: int,
               base: str | None = None) -> str:
    """Kişisel taslağı yazar. Görüş kilitliyse ya da konuk kaydı ekran açıldıktan sonra değiştiyse Conflict."""
    if review["locked_at"]:
        raise Conflict("Bu kayıt kilitlendi; taslağınız uygulanmadı. Güncel kaydı görmek için sayfayı yenileyin.")
    if guest_id and base not in (None, ""):
        cur = d.execute("select version from guest_entries where enrollment_id=? and guest_id=?",
                        (review["enrollment_id"], guest_id)).fetchone()
        if str(cur["version"] if cur else 0) != str(base):
            raise Conflict("Bu konuğun kaydı siz ekranı açtıktan sonra başka bir yürütücü tarafından değiştirildi; "
                           "taslağınız onun kaydının üzerine yazılmadı. Sayfayı yenileyin.")
    data = clean_draft(data, n)
    if not data["k"] and not data["note"] and not data["st"]:
        d.execute("delete from score_drafts where user_id=? and review_id=? and guest_id=?",
                  (user_id, review["id"], guest_id))
    else:
        d.execute("insert into score_drafts(user_id,review_id,guest_id,data,updated_at) values(?,?,?,?,"
                  "strftime('%Y-%m-%d %H:%M:%f','now')) on conflict(user_id,review_id,guest_id) do update set "
                  "data=excluded.data, updated_at=excluded.updated_at",
                  (user_id, review["id"], guest_id, json.dumps(data, ensure_ascii=False)))
    return d.execute("select strftime('%Y-%m-%d %H:%M:%f','now')").fetchone()[0]


def drop_drafts(d: sqlite3.Connection, review_id: int, user_id: int | None = None, guests_only: bool = False) -> None:
    sql, args = "delete from score_drafts where review_id=?", [review_id]
    if user_id is not None:
        sql += " and user_id=?"
        args.append(user_id)
    if guests_only:
        sql += " and guest_id<>0"
    d.execute(sql, args)


# ------------------------------------------------------------------ konuk jüri
def parse_member(form, prefix: str, n: int) -> dict:
    """Formdan bir üyenin girişi: {"k": {i: değer}, "note", "st"}."""
    return {"k": {str(i): form.get(f"{prefix}k{i}", "") for i in range(n) if form.get(f"{prefix}k{i}", "") in VALID},
            "note": form.get(f"{prefix}note", "").strip()[:600],
            "st": "katilmadi" if form.get(f"{prefix}st") == "katilmadi" else ""}


def check_member(m: dict, crit: dict, name: str, required: bool = True) -> tuple[str | None, str]:
    """Dönüş: (hata iletisi ya da None, hatalı alan: 'k' | 'note' | '')."""
    n = len(crit["labels"])
    if m["st"] == "katilmadi":
        return None, ""
    if not m["k"]:
        return (f"{name}: puan girin ya da “Bu projeye katılmadı” seçin" if required else None), "k"
    missing = [crit["labels"][i] for i in range(n) if str(i) not in m["k"]]
    if missing:
        return f"{name}: eksik ölçüt ({', '.join(missing)})", "k"
    lv = [int(m["k"][str(i)]) for i in range(n)]
    if rules.needs_note(lv, crit["critical"]) and not m["note"]:
        return f"{name}: kritik ölçütte 0 veya 1 verildi, kısa gerekçe yazın", "note"
    return None, ""


def confirm_guests(d: sqlite3.Connection, course: sqlite3.Row, group_id: int, eid: int, crit: dict,
                   members: dict[int, dict], versions: dict[int, str], actor: int) -> dict[int, tuple[str, str]]:
    """Konuk jüri ekranında "Onayla": bu öğrencinin etkin konuk kayıtlarını birlikte yazar.
    Hata varsa hiçbir şey yazılmaz; dönüş {konuk id: (ileti, alan)}. Başkası değiştirdiyse Conflict."""
    rv = team_review(d, eid)
    if rv is None or rv["locked_at"]:
        raise Conflict("Bu öğrencinin fiziksel jürisi kilitli; konuk notları değiştirilemez.")
    cur = entries(d, eid)
    cols = [x for x in panel_guests(d, group_id, eid) if x["active"] or x["id"] in cur]
    errors: dict[int, tuple[str, str]] = {}
    for x in cols:
        m = members.get(x["id"]) or {"k": {}, "note": "", "st": ""}
        if not x["active"] and not m["k"] and not m["st"]:
            continue  # listeden çıkarılmış konuğun eski kaydı aynen kalır
        msg, field = check_member(m, crit, x["name"])
        if msg:
            errors[x["id"]] = (msg, field)
    if errors:
        return errors
    changed = [x for x in cols if str(cur[x["id"]]["version"] if x["id"] in cur else 0) != str(versions.get(x["id"], "0"))]
    if changed:
        raise Conflict(", ".join(x["name"] for x in changed) + " için kayıt, siz ekranı açtıktan sonra başka bir "
                       "yürütücü tarafından değiştirildi. Güncel kayıt gösteriliyor; kendi girişiniz taslak olarak duruyor.")
    n = len(crit["labels"])
    for x in cols:
        m = members.get(x["id"])
        if not x["active"] and (not m or (not m["k"] and not m["st"])):
            continue
        st = "katilmadi" if m["st"] == "katilmadi" else "puan"
        lv = json.dumps([int(m["k"][str(i)]) for i in range(n)]) if st == "puan" else None
        note = m["note"] if st == "puan" else ""
        if x["id"] in cur:
            old = cur[x["id"]]
            if (old["status"], old["levels"], old["note"]) == (st, lv, note):
                continue
            d.execute("update guest_entries set status=?, levels=?, note=?, version=version+1, updated_by=?, "
                      "updated_at=current_timestamp where enrollment_id=? and guest_id=?",
                      (st, lv, note, actor, eid, x["id"]))
        else:
            d.execute("insert into guest_entries(enrollment_id,guest_id,status,levels,note,updated_by) values(?,?,?,?,?,?)",
                      (eid, x["id"], st, lv, note, actor))
    drop_drafts(d, rv["id"], actor, guests_only=True)
    log(d, actor, "konuk jüri kaydı", f"{eid}: " + ", ".join(
        f"{x['name']}={'katılmadı' if (members.get(x['id']) or {}).get('st') else 'puan'}" for x in cols))
    return {}


def clear_guest(d: sqlite3.Connection, eid: int, guest_id: int, version: str, actor: int) -> None:
    """Yanlışlıkla başlatılan konuk girişini temizler (onaylanmış kaydı ve kullanıcının taslağını)."""
    rv = team_review(d, eid)
    if rv is None or rv["locked_at"]:
        raise Conflict("Bu öğrencinin fiziksel jürisi kilitli; konuk notları değiştirilemez.")
    cur = d.execute("select version from guest_entries where enrollment_id=? and guest_id=?", (eid, guest_id)).fetchone()
    if cur and str(cur["version"]) != str(version):
        raise Conflict("Bu konuğun kaydı siz ekranı açtıktan sonra değiştirildi; temizlenmedi. Güncel kaydı kontrol edin.")
    d.execute("delete from guest_entries where enrollment_id=? and guest_id=?", (eid, guest_id))
    d.execute("delete from score_drafts where review_id=? and guest_id=? and user_id=?", (rv["id"], guest_id, actor))
    log(d, actor, "konuk jüri kaydı temizlendi", f"{eid}/{guest_id}")


def entry_scores(d: sqlite3.Connection, eid: int, crit: dict) -> dict[int, dict]:
    """Onaylanmış konuk kayıtları: {konuk id: {"status", "levels", "score", "note", "version"}}."""
    out = {}
    for gid, r in entries(d, eid).items():
        lv = json.loads(r["levels"]) if r["levels"] else None
        out[gid] = {"status": r["status"], "levels": lv, "note": r["note"], "version": r["version"],
                    "score": rules.score(lv, crit["weights"]) if lv else None}
    return out


def lock_team(d: sqlite3.Connection, course: sqlite3.Row, review: sqlite3.Row, group_id: int, crit: dict,
              own: list[int], note: str, actor: int, seen: dict[str, str] | None = None) -> tuple[float, int]:
    """Final ekranında yürütücü onayı: ekip notu + onaylanmış konuk notları birlikte kilitlenir.
    seen: ekranda gösterilen konuk kayıt sürümleri; değiştiyse Conflict. Dönüş: (fiziksel jüri notu, üye sayısı)."""
    from . import service
    eid = review["enrollment_id"]
    waiting = pending_guests(d, group_id, eid)
    if waiting:
        raise ValueError("Konuk kaydı bekleniyor: " + ", ".join(x["name"] for x in waiting) + ". Konuk jüri "
                         "ekranında bu öğrenci için puanını girin ya da “Bu projeye katılmadı” seçin; sonra kilitleyin.")
    cur = entry_scores(d, eid, crit)
    if seen is not None:
        now = {str(k): str(v["version"]) for k, v in cur.items()}
        if now != {str(k): str(v) for k, v in seen.items()}:
            raise Conflict("Konuk notları siz ekranı açtıktan sonra değişti. Güncel değerler gösteriliyor; "
                           "kontrol edip yeniden kilitleyin. Kendi seçimleriniz korundu.")
    guests = {gid: e["levels"] for gid, e in cur.items() if e["status"] == "puan"}
    notes = [note] if note else []
    names = {x["id"]: x["name"] for x in panel_guests(d, group_id, eid)}
    notes += [f"Konuk {names.get(gid, gid)}: {e['note']}" for gid, e in cur.items() if e["status"] == "puan" and e["note"]]
    sc = service.lock_panel(d, review["id"], crit, own, guests, " | ".join(notes)[:1200], actor)
    drop_drafts(d, review["id"])
    return sc, 1 + len(guests)


# ------------------------------------------------------------------ öğrenci sıraları
def teacher_progress(d: sqlite3.Connection, user_id: int, *, open_only: bool) -> list[dict]:
    """Stüdyo başına ekip ve bağımsız görev sayıları. Kör görevlerde yalnızca sıradaki görüşün kimliği gerekir."""
    cards = {}

    def card_for(row):
        if row["id"] not in cards:
            course = {key: row[key] for key in ("id", "term", "studio", "created_at")}
            cards[row["id"]] = dict(c=course, group=None, team_total=0, team_done=0, has_ext=False,
                                    ext_total=0, ext_done=0, next_rid=None)
        return cards[row["id"]]

    for group in d.execute(
            "select c.id, c.term, c.studio, c.created_at, g.code, count(r.id) as total, count(r.locked_at) as done "
            "from group_teachers gt join groups g on g.id=gt.group_id join courses c on c.id=g.course_id "
            "left join active_enrollments e on e.group_id=g.id and e.course_id=c.id and e.absent=0 "
            "left join reviews r on r.enrollment_id=e.id and r.role='Ekip' "
            "where gt.user_id=? and (?=0 or c.closed=0) group by g.id", (user_id, open_only)):
        card_for(group).update(group=group, team_total=group["total"], team_done=group["done"])
    for row in d.execute(
            "select c.id, c.term, c.studio, c.created_at, e.absent, r.id as rid, r.locked_at from reviews r "
            "join active_enrollments e on e.id=r.enrollment_id join courses c on c.id=e.course_id "
            "where r.user_id=? and r.role in ('Dış 1','Dış 2') and (?=0 or c.closed=0) "
            "order by e.course_id, e.blind_code, r.role", (user_id, open_only)):
        card = card_for(row)
        card["has_ext"] = True
        if row["absent"]:
            continue
        card["ext_total"] += 1
        if row["locked_at"]:
            card["ext_done"] += 1
        elif card["next_rid"] is None:
            card["next_rid"] = row["rid"]
    order = "studio" if open_only else "created_at"
    return sorted(cards.values(), key=lambda x: (x["c"][order], x["c"]["id"]), reverse=not open_only)


def team_rows(d: sqlite3.Connection, course: sqlite3.Row, group_id: int, user_id: int) -> list[dict]:
    """Grubun değerlendirmedeki öğrencileri (dönem devamsızları hariç), Final ve Konuk jüri ekranları için."""
    rows = d.execute(
        "select e.id as eid, e.label, s.number, s.name as student_name, r.id as rid, r.locked_at, r.score, "
        "(select count(*) from score_drafts x where x.review_id=r.id and x.user_id=? and x.guest_id=0) as own_draft, "
        "(select count(*) from score_drafts x where x.review_id=r.id and x.user_id=? and x.guest_id<>0) as guest_draft, "
        "(select count(*) from guest_entries ge where ge.enrollment_id=e.id) as n_entries "
        "from active_enrollments e join students s on s.id=e.student_id join reviews r on r.enrollment_id=e.id "
        "and r.role='Ekip' where e.course_id=? and e.group_id=? and e.absent=0 order by e.id",
        (user_id, user_id, course["id"], group_id)).fetchall()
    active = [x["id"] for x in d.execute("select id from jury_guests where group_id=? and active=1", (group_id,))]
    have: dict[int, set[int]] = {}
    for r in d.execute("select ge.enrollment_id, ge.guest_id from guest_entries ge join active_enrollments e on "
                       "e.id=ge.enrollment_id where e.course_id=? and e.group_id=?", (course["id"], group_id)):
        have.setdefault(r[0], set()).add(r[1])
    out = []
    for r in rows:
        waiting = [] if r["locked_at"] else [gid for gid in active if gid not in have.get(r["eid"], set())]
        final = DONE if r["locked_at"] else (DRAFT if r["own_draft"] else WAITING)
        guest = DONE if r["locked_at"] or not waiting else (DRAFT if r["guest_draft"] or r["n_entries"] else WAITING)
        out.append({**dict(r), "waiting": waiting, "final_status": final, "guest_status": guest})
    return out


def ext_rows(d: sqlite3.Connection, course_id: int, user_id: int) -> list[dict]:
    """Oturumdaki hocanın bu stüdyodaki bağımsız görevleri (yalnızca kendi görüşü)."""
    rows = d.execute(
        # Kör görev: öğrenci adı, numarası, grubu, sıra etiketi ve yürütücü bilgisi seçilmez; yalnızca dönemlik kod.
        "select r.id as rid, r.role, r.locked_at, r.score, r.levels, r.note, e.id as eid, e.blind_code, "
        "(select count(*) from score_drafts x where x.review_id=r.id and "
        "x.user_id=?) as own_draft from reviews r join active_enrollments e on e.id=r.enrollment_id "
        "where e.course_id=? and r.user_id=? and "
        "r.role in ('Dış 1','Dış 2') and e.absent=0 order by e.blind_code, r.role", (user_id, course_id, user_id)).fetchall()
    return [{**dict(r), "status": DONE if r["locked_at"] else (DRAFT if r["own_draft"] else WAITING)} for r in rows]


def position(items: list[dict], key: str, value) -> tuple[int | None, dict | None, dict | None]:
    """(sıra 1.., önceki, sonraki)."""
    for i, it in enumerate(items):
        if it[key] == value:
            return i + 1, (items[i - 1] if i else None), (items[i + 1] if i + 1 < len(items) else None)
    return None, None, None
