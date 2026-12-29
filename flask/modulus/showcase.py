"""v0.9 · Dijital sergi ve bölüm bülteni.

  * Seçim tek tıklamadır: showcase tablosunda proje başına tek satır (mükerrer kayıt olamaz); sergi ve bülten bağımsızdır.
  * Proje künyesi var olan verilerden üretilir: öğrenci adı, dönem, stüdyo, grup, stüdyo konusu, yürütücüler, final PDF.
    Kamuya açık sergide öğrenci numarası, notlar, jüri görüşleri ve hakem kararları yoktur.
  * Orijinal PDF kopyalanmaz. Yalnızca önizleme görselleri (galeri ve büyük görüntüleme JPEG'leri) üretilir; bunlar
    PDF'in SHA-256 özetine bağlıdır ve bir kez üretilip saklanır.
  * Sergi varsayılan olarak taslaktır. Yönetici ya da genel koordinatör "Sergiyi yayımla" dediğinde o andaki seçki
    anlık görüntü olarak yayına girer; sonraki değişiklikler "Sergiyi güncelle" ile yansır.
"""
from __future__ import annotations

import json
import re
import secrets
from collections import defaultdict
from pathlib import Path

from . import db as dbm
from . import miak, pdfdoc, service
from . import storage as stg
from . import submissions as subm

KINDS = {"sergi": ("exhibit", "Sergiye gönder", "Sergiye gönderildi ✓"),
         "bulten": ("bulletin", "Bültene gönder", "Bültene gönderildi ✓")}
MAX_PAGES = 24                 # önizlemesi üretilen en çok sayfa
MAX_IMAGE = 8 * 1024 * 1024    # tek önizleme görseli üst sınırı
CATALOG_PAGES = 4              # katalogda proje başına en çok pafta sayfası
STATUS = {"taslak": "Taslak", "yayinda": "Yayında", "kaldirildi": "Yayından kaldırıldı"}


def studio_name(studio: str) -> str:
    from .balance import EXTRA
    return f"{EXTRA[studio]} Projesi" if studio in EXTRA else f"Mimari Tasarım Stüdyosu {studio}"


def safe_name(s: str) -> str:
    s = subm._ascii(s or "")
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_") or "Ogrenci"


# ------------------------------------------------------------------ seçim
def row(d, eid: int):
    return d.execute("select * from showcase where enrollment_id=?", (eid,)).fetchone()


def ensure(d, eid: int):
    d.execute("insert or ignore into showcase(enrollment_id, token) values(?, ?)", (eid, secrets.token_urlsafe(12)))
    return row(d, eid)


def toggle(d, eid: int, kind: str, actor: int, on: bool | None = None) -> bool:
    """Seçimi açar/kapatır (on=None: tersine çevir). Dönüş: yeni durum."""
    col = KINDS[kind][0]
    r = ensure(d, eid)
    new = (not r[col]) if on is None else bool(on)
    if new == bool(r[col]):
        return new
    stamp = stg.stamp()
    if col == "bulletin" and new:
        nxt = d.execute("select coalesce(max(bulletin_order), 0) + 1 from showcase").fetchone()[0]
        d.execute("update showcase set bulletin=1, bulletin_by=?, bulletin_at=?, bulletin_order=? where enrollment_id=?",
                  (actor, stamp, nxt, eid))
    else:
        d.execute(f"update showcase set {col}=?, {col}_by=?, {col}_at=? where enrollment_id=?",
                  (int(new), actor, stamp, eid))
    if col == "exhibit" and not new:
        # Yayımlanmış sergiden de hemen çıkar: seçimden çıkarılan proje yayında kalmaz.
        d.execute("delete from exhibition_items where enrollment_id=?", (eid,))
    e = subm.enrollment_info(d, eid)
    dbm.log(d, actor, f"{'sergi' if col == 'exhibit' else 'bülten'} seçimi",
            f"{e['term']} · Stüdyo {e['studio']} · {e['number']}: {'eklendi' if new else 'çıkarıldı'}")
    return new


def set_cover(d, eid: int, page: int, actor: int) -> None:
    st = preview_state(d, eid)
    pages = st["pages"] if st and st["status"] == "hazir" else 1
    if not 1 <= page <= max(1, pages):
        raise ValueError("Bu sayfa PDF'te yok.")
    ensure(d, eid)
    d.execute("update showcase set cover=? where enrollment_id=?", (page, eid))
    d.execute("update exhibition_items set cover=? where enrollment_id=?", (page, eid))
    dbm.log(d, actor, "kapak sayfası", f"kayıt {eid}: sayfa {page}")


def states(d, eids) -> dict[int, dict]:
    eids = list(eids)
    out = {}
    for i in range(0, len(eids), 500):
        part = eids[i:i + 500]
        q = ",".join("?" * len(part))
        for r in d.execute(f"select s.*, p.sha256 as p_sha, p.pages, p.status as p_status, p.error as p_error, "
                           f"p.warning as p_warning, x.sha256 as f_sha from showcase s "
                           f"left join preview_state p on p.enrollment_id=s.enrollment_id "
                           f"left join submissions x on x.enrollment_id=s.enrollment_id and x.kind='final' "
                           f"where s.enrollment_id in ({q})", part):
            out[r["enrollment_id"]] = dict(r)
    return out


# ------------------------------------------------------------------ önizleme
def final_sub(d, eid: int):
    return d.execute("select * from submissions where enrollment_id=? and kind='final'", (eid,)).fetchone()


def preview_state(d, eid: int):
    return d.execute("select * from preview_state where enrollment_id=?", (eid,)).fetchone()


def preview_info(d, eid: int) -> dict:
    """Önizleme durumu: 'yok' (final PDF yok), 'gerekli', 'hazir', 'hata'."""
    sub = final_sub(d, eid)
    st = preview_state(d, eid)
    if not sub:
        return {"state": "yok", "pages": 0, "sha": "", "error": "", "warning": ""}
    if st and st["sha256"] == sub["sha256"]:
        return {"state": st["status"], "pages": st["pages"], "sha": sub["sha256"], "error": st["error"],
                "warning": st["warning"]}
    return {"state": "gerekli", "pages": 0, "sha": sub["sha256"], "error": "", "warning": ""}


def preview_key(course_id: int, eid: int, sha: str, page: int, size: str) -> str:
    return f"onizleme/{course_id}/{eid}/{sha[:20]}-s{page:02}{size}.jpg"


def save_preview(d, store, eid: int, sha: str, page: int, size: str, data: bytes) -> tuple[int, int]:
    sub = final_sub(d, eid)
    if not sub or sub["sha256"] != sha:
        raise ValueError("Final PDF değişmiş; önizleme yeniden başlatılmalı.")
    if size not in ("k", "b") or not 1 <= page <= MAX_PAGES:
        raise ValueError("Geçersiz sayfa.")
    if len(data) > MAX_IMAGE:
        raise ValueError("Görsel çok büyük.")
    w, h, _ = pdfdoc.jpeg_info(data[:262144])
    limit = 1000 if size == "k" else 4200
    if max(w, h) > limit:
        raise ValueError("Görsel çözünürlüğü sınırı aşıyor.")
    key = preview_key(sub["course_id"], eid, sha, page, size)
    store.save_bytes(key, data)
    d.execute("insert or replace into previews values(?,?,?,?,?,?,?,?,?)",
              (eid, sha, page, size, key, w, h, len(data), stg.stamp()))
    return w, h


def finish_preview(d, eid: int, sha: str, pages: int, warning: str, actor: int, error: str = "") -> None:
    sub = final_sub(d, eid)
    if not sub or sub["sha256"] != sha:
        raise ValueError("Final PDF değişmiş; önizleme yeniden başlatılmalı.")
    if not error:
        have = {(r["page"], r["size"]) for r in d.execute(
            "select page, size from previews where enrollment_id=? and sha256=?", (eid, sha))}
        need = {(p, s) for p in range(1, pages + 1) for s in ("k", "b")}
        if not pages or not need <= have:
            raise ValueError("Önizleme görselleri eksik.")
    d.execute("insert or replace into preview_state values(?,?,?,?,?,?,?,?)",
              (eid, sha, pages if not error else 0, "hata" if error else "hazir", error[:300], warning[:500],
               actor, stg.stamp()))
    r = row(d, eid)
    if r and r["cover"] > max(1, pages):
        d.execute("update showcase set cover=1 where enrollment_id=?", (eid,))


def preview_file(d, store, eid: int, sha: str, page: int, size: str) -> Path | None:
    r = d.execute("select stored from previews where enrollment_id=? and sha256=? and page=? and size=?",
                  (eid, sha, page, size)).fetchone()
    if not r or not store.exists(r["stored"]):
        return None
    return store.open_path(r["stored"])


# ------------------------------------------------------------------ künye ve listeler
def teachers_by_group(d, course_ids) -> dict[int, list[str]]:
    out: dict[int, list[str]] = defaultdict(list)
    ids = list(course_ids)
    if not ids:
        return out
    q = ",".join("?" * len(ids))
    for r in d.execute(f"select gt.group_id, u.name from group_teachers gt join groups g on g.id=gt.group_id "
                       f"join users u on u.id=gt.user_id where g.course_id in ({q}) order by u.name", ids):
        out[r["group_id"]].append(r["name"])
    return out


def selected(d, course_ids, kind: str | None = None) -> list[dict]:
    """Seçilmiş projeler (künye + durum). kind: 'sergi', 'bulten' ya da None (ikisinden biri)."""
    ids = list(course_ids)
    if not ids:
        return []
    q = ",".join("?" * len(ids))
    cond = {"sergi": "s.exhibit=1", "bulten": "s.bulletin=1", None: "(s.exhibit=1 or s.bulletin=1)"}[kind]
    rows = d.execute(f"select s.*, e.course_id, e.group_id, e.absent, st.name as student_name, st.number, "
                     f"c.term, c.studio, c.criteria, c.closed, gr.code as group_code from showcase s "
                     f"join active_enrollments e on e.id=s.enrollment_id join students st on st.id=e.student_id "
                     f"join courses c on c.id=e.course_id join groups gr on gr.id=e.group_id "
                     f"where e.course_id in ({q}) and {cond}", ids).fetchall()
    teachers = teachers_by_group(d, {r["course_id"] for r in rows})
    st = states(d, [r["enrollment_id"] for r in rows])
    out = []
    for r in rows:
        topic = json.loads(r["criteria"]).get("topic", "")
        parts = dbm.term_parts(r["term"])
        s = st.get(r["enrollment_id"], {})
        fresh = bool(s.get("f_sha")) and s.get("p_sha") == s.get("f_sha")
        out.append({"eid": r["enrollment_id"], "token": r["token"], "name": r["student_name"] or r["number"],
                    "number": r["number"], "term": r["term"], "term_key": parts["key"], "year": parts["year"],
                    "season": parts["season"], "sort": parts["sort"], "studio": r["studio"],
                    "studio_name": studio_name(r["studio"]), "group": r["group_code"], "group_id": r["group_id"],
                    "course_id": r["course_id"], "topic": topic, "teachers": teachers.get(r["group_id"], []),
                    "exhibit": bool(r["exhibit"]), "bulletin": bool(r["bulletin"]), "cover": r["cover"],
                    "order": r["bulletin_order"], "has_final": bool(s.get("f_sha")), "final_sha": s.get("f_sha") or "",
                    "preview": ("yok" if not s.get("f_sha") else s.get("p_status") if fresh else "gerekli"),
                    "pages": (s.get("pages") or 0) if fresh else 0, "warning": (s.get("p_warning") or "") if fresh else "",
                    "error": (s.get("p_error") or "") if fresh else ""})
    out.sort(key=lambda x: (x["sort"], miak._roman(x["studio"]), x["order"] if kind == "bulten" else 0,
                            x["group"], x["name"]))
    return out


def issues(items: list[dict]) -> list[str]:
    """Katalog ve yayın öncesi uyarılar."""
    out = []
    for it in items:
        who = f"Stüdyo {it['studio']} · {it['group']} · {it['name']}"
        if not it["has_final"]:
            out.append(f"{who}: final PDF yüklenmemiş")
        elif it["preview"] == "hata":
            out.append(f"{who}: PDF önizlemesi oluşturulamadı ({it['error'] or 'bilinmeyen hata'})")
        elif it["preview"] != "hazir":
            out.append(f"{who}: önizleme görselleri henüz oluşturulmadı")
        if it["warning"]:
            out.append(f"{who}: {it['warning']}")
    return out


def move(d, eid: int, delta: int, course_ids) -> None:
    """Bülten sırası: aynı dönem ve stüdyodaki komşusuyla yer değiştirir."""
    items = selected(d, course_ids, "bulten")
    me = next((x for x in items if x["eid"] == eid), None)
    if not me:
        return
    peers = [x for x in items if x["term_key"] == me["term_key"] and x["studio"] == me["studio"]]
    for i, x in enumerate(peers, 1):
        d.execute("update showcase set bulletin_order=? where enrollment_id=?", (i, x["eid"]))
        x["order"] = i
    idx = peers.index(me)
    j = idx + delta
    if 0 <= j < len(peers):
        other = peers[j]
        d.execute("update showcase set bulletin_order=? where enrollment_id=?", (other["order"], me["eid"]))
        d.execute("update showcase set bulletin_order=? where enrollment_id=?", (me["order"], other["eid"]))


# ------------------------------------------------------------------ sergi yayını
def terms(d) -> list[dict]:
    """Bütün dönemler (yeniden eskiye) ve sergi durumları."""
    seen: dict[str, dict] = {}
    for c in d.execute("select term from courses"):
        p = dbm.term_parts(c["term"])
        seen.setdefault(p["key"], {"key": p["key"], "term": c["term"], "sort": p["sort"], "year": p["year"],
                                   "season": p["season"]})
    ex = {r["term_key"]: r for r in d.execute("select * from exhibitions")}
    out = []
    for k, t in seen.items():
        r = ex.get(k)
        t["status"] = r["status"] if r else "taslak"
        t["published_at"] = r["published_at"] if r else ""
        t["items"] = d.execute("select count(*) from exhibition_items where term_key=?", (k,)).fetchone()[0]
        out.append(t)
    return sorted(out, key=lambda t: t["sort"], reverse=True)


def courses_of_term(d, term_key: str) -> list[int]:
    return [c["id"] for c in d.execute("select id, term from courses") if dbm.term_key(c["term"]) == term_key]


def publish(d, term_key: str, actor: int, confirmation: str) -> dict:
    """Seçkiyi yayımlar ya da günceller. Önizlemesi hazır olmayan projeler yayına girmez (rapor edilir)."""
    if not confirmation.strip():
        raise ValueError("Yayımlamadan önce izin ve kişisel bilgi kontrolünü onaylayın.")
    cids = courses_of_term(d, term_key)
    if not cids:
        raise ValueError("Bu dönem bulunamadı.")
    items = selected(d, cids, "sergi")
    ready = [x for x in items if x["preview"] == "hazir" and x["pages"]]
    skipped = [x for x in items if x not in ready]
    if not ready:
        raise ValueError("Yayımlanabilecek proje yok: seçili projelerin önizlemeleri hazır değil.")
    term = d.execute("select term from courses where id=?", (cids[0],)).fetchone()[0]
    stamp = stg.stamp()
    d.execute("delete from exhibition_items where term_key=?", (term_key,))
    for pos, x in enumerate(ready, 1):
        d.execute("insert into exhibition_items values(?,?,?,?,?,?)",
                  (term_key, x["eid"], pos, min(x["cover"], x["pages"]), x["final_sha"], x["pages"]))
    old = d.execute("select status from exhibitions where term_key=?", (term_key,)).fetchone()
    d.execute("insert or replace into exhibitions values(?,?,?,?,?,?,?)",
              (term_key, term, "yayinda", stamp, actor, stamp, confirmation.strip()[:300]))
    dbm.log(d, actor, "sergi güncellendi" if old and old["status"] == "yayinda" else "sergi yayımlandı",
            f"{term}: {len(ready)} proje; yayına girmeyen {len(skipped)}")
    return {"published": len(ready), "skipped": [f"{x['name']} (Stüdyo {x['studio']})" for x in skipped]}


def unpublish(d, term_key: str, actor: int) -> None:
    r = d.execute("select * from exhibitions where term_key=?", (term_key,)).fetchone()
    if not r or r["status"] != "yayinda":
        raise ValueError("Bu dönemin sergisi yayında değil.")
    d.execute("update exhibitions set status='kaldirildi', updated_at=? where term_key=?", (stg.stamp(), term_key))
    dbm.log(d, actor, "sergi yayından kaldırıldı", r["term"])


def published_terms(d) -> list[dict]:
    rows = d.execute("select * from exhibitions where status='yayinda'").fetchall()
    out = [{"key": r["term_key"], "term": r["term"], "sort": dbm.term_parts(r["term"])["sort"],
            "published_at": r["published_at"]} for r in rows]
    return sorted(out, key=lambda t: t["sort"], reverse=True)


def public_items(d, term_key: str, include_draft: bool = False) -> list[dict]:
    """Kamuya açık künyeler (öğrenci numarası, not ve jüri bilgisi yok). include_draft: yönetim önizlemesi."""
    if include_draft:
        items = [x for x in selected(d, courses_of_term(d, term_key), "sergi") if x["preview"] == "hazir"]
        snap = {x["eid"]: {"cover": min(x["cover"], x["pages"]), "sha": x["final_sha"], "pages": x["pages"]}
                for x in items}
    else:
        snap = {r["enrollment_id"]: {"cover": r["cover"], "sha": r["sha256"], "pages": r["pages"], "pos": r["position"]}
                for r in d.execute("select * from exhibition_items where term_key=? order by position", (term_key,))}
        items = [x for x in selected(d, courses_of_term(d, term_key), "sergi") if x["eid"] in snap]
    out = []
    for x in items:
        s = snap[x["eid"]]
        out.append({"token": x["token"], "name": x["name"], "studio": x["studio"], "studio_name": x["studio_name"],
                    "group": x["group"], "topic": x["topic"], "teachers": x["teachers"], "year": x["year"],
                    "season": x["season"], "term": x["term"], "pages": s["pages"], "cover": s["cover"],
                    "sha": s["sha"], "eid": x["eid"], "pos": s.get("pos", 0)})
    out.sort(key=lambda x: (miak._roman(x["studio"]), x["pos"], x["group"], x["name"]))
    return out


def public_lookup(d, token: str) -> dict | None:
    """Kamuya açık görsel isteği: yalnızca yayındaki bir sergide yer alan proje."""
    r = d.execute("select x.*, s.enrollment_id as eid from showcase s join exhibition_items x on "
                  "x.enrollment_id=s.enrollment_id join exhibitions ex on ex.term_key=x.term_key "
                  "where s.token=? and ex.status='yayinda'", (token,)).fetchone()
    return dict(r) if r else None


# ------------------------------------------------------------------ dışa aktarma
def kunye_rows(items: list[dict]) -> list[list]:
    rows = [["Öğrenci adı soyadı", "Akademik yıl", "Dönem", "Stüdyo", "Grup", "Proje konusu",
             "Stüdyo yürütücüleri", "Final PDF", "Kapak sayfası", "Sergi", "Bülten"]]
    for x in items:
        rows.append([x["name"], x["year"], x["season"], x["studio_name"], x["group"], x["topic"],
                     ", ".join(x["teachers"]), "var" if x["has_final"] else "yok", x["cover"],
                     "evet" if x["exhibit"] else "", "evet" if x["bulletin"] else ""])
    return rows


def kunye_text(x: dict) -> str:
    return (f"Öğrenci: {x['name']}\nAkademik yıl: {x['year']}\nDönem: {x['season']}\nStüdyo: {x['studio_name']}\n"
            f"Grup: {x['group']}\nProje konusu: {x['topic']}\nStüdyo yürütücüleri: {', '.join(x['teachers'])}\n")


def base_name(x: dict) -> str:
    return f"{subm.studio_tag(x['studio'])}_{x['group']}_{safe_name(x['name'])}"


def catalog(d, store, items: list[dict], out, title_term: str, image=None) -> list[str]:
    """A4 yatay katalog: kapak, dönem, içindekiler, stüdyo kapakları, projeler, künyeler, yürütücüler.
    Dönüş: uyarılar (eksik ya da hatalı dosyalar katalogda boş kutu olarak işaretlenir).
    image(x, sayfa): büyük önizleme görselinin yolu ya da None (Django kendi deposunu verir)."""
    image = image or (lambda x, page: preview_file(d, store, x["eid"], x["final_sha"], page, "b"))
    W, H = pdfdoc.A4_LANDSCAPE
    doc = pdfdoc.Doc(pdfdoc.A4_LANDSCAPE, title=f"Proje kataloğu {title_term}")
    warnings = issues(items)
    by_studio: dict[str, list[dict]] = defaultdict(list)
    for x in items:
        by_studio[x["studio"]].append(x)
    studios = sorted(by_studio, key=miak._roman)
    year = items[0]["year"] if items else ""
    season = items[0]["season"] if items else ""
    INK, MUTED, RULE = "#16181D", "#6B6E75", "#D8D4CA"

    def pages_of(x):
        return max(1, min(CATALOG_PAGES, x["pages"])) if x["preview"] == "hazir" else 1

    # sayfa planı (içindekiler için)
    plan, n = {}, 4
    for s in studios:
        plan[s] = n
        n += 1 + sum(pages_of(x) for x in by_studio[s])
    kunye_per = 22
    plan["kunye"] = n
    n += max(1, -(-len(items) // kunye_per))
    plan["teachers"] = n

    def folio(p, label=""):
        p.line(48, 40, W - 48, 40, RULE, 0.5)
        p.text(48, 26, f"MODULUS · {title_term} proje kataloğu", 7.5, False, MUTED)
        if label:
            p.text(W / 2, 26, label, 7.5, False, MUTED, align="center")
        p.text(W - 48, 26, str(len(doc.pages)), 7.5, False, MUTED, align="right")

    # 1. kapak
    p = doc.page()
    p.rect(48, H - 64, 8, 8, stroke=INK, lw=1)
    p.rect(60, H - 65, 10, 10, fill="#B8430E")
    p.rect(74, H - 64, 8, 8, stroke=INK, lw=1)
    p.text(92, H - 63, "MODULUS", 10, True)
    p.text(48, H / 2 + 40, "Mimarlık Stüdyoları", 38, True)
    p.text(48, H / 2 - 4, "Proje Kataloğu", 38, False)
    p.line(48, H / 2 - 30, 300, H / 2 - 30, INK, 1.2)
    p.text(48, H / 2 - 56, title_term, 16)
    p.text(48, 60, f"{len(items)} proje · {len(studios)} stüdyo", 10, False, MUTED)
    # 2. akademik yıl ve dönem
    p = doc.page()
    p.text(48, H - 120, "Akademik yıl", 11, False, MUTED)
    p.text(48, H - 150, year or title_term, 30, True)
    p.text(48, H - 200, "Dönem", 11, False, MUTED)
    p.text(48, H - 230, f"{season} dönemi" if season else title_term, 30, True)
    y = H - 300
    for s in studios:
        p.text(48, y, f"{studio_name(s)} · {len(by_studio[s])} proje", 11)
        y -= 18
    folio(p)
    # 3. içindekiler
    p = doc.page()
    p.text(48, H - 90, "İçindekiler", 26, True)
    y = H - 140
    for label, page_no in [(f"Stüdyo {s} · {by_studio[s][0]['topic']}", plan[s]) for s in studios] + \
                          [("Proje künyeleri", plan["kunye"]), ("Yürütücü bilgileri", plan["teachers"])]:
        p.text(48, y, pdfdoc.fit(label, W - 200, 13), 13)
        p.line(48 + pdfdoc.width(pdfdoc.fit(label, W - 200, 13), 13) + 8, y + 3, W - 90, y + 3, RULE, 0.5)
        p.text(W - 48, y, str(page_no), 13, align="right")
        y -= 26
    folio(p)
    # 4–5. stüdyo kapakları ve projeler
    for s in studios:
        xs = by_studio[s]
        p = doc.page()
        p.text(48, H / 2 + 30, f"Stüdyo {s}", 44, True)
        p.text(48, H / 2 - 6, studio_name(s), 14, False, MUTED)
        p.text(48, H / 2 - 40, xs[0]["topic"], 18)
        teachers = sorted({t for x in xs for t in x["teachers"]})
        p.paragraph(48, H / 2 - 74, "Yürütücüler: " + ", ".join(teachers), W - 96, 10, color=MUTED)
        p.text(48, 60, f"{len(xs)} proje", 10, False, MUTED)
        folio(p, f"Stüdyo {s}")
        for x in xs:
            pages = pages_of(x)
            order = [x["cover"]] + [i for i in range(1, x["pages"] + 1) if i != x["cover"]]
            for k in range(pages):
                p = doc.page()
                box_w = W - 96 - (230 if k == 0 else 0)
                img = None
                if x["preview"] == "hazir":
                    path = image(x, order[k])
                    if path:
                        try:
                            img = doc.add_jpeg(path)
                        except (OSError, ValueError):
                            warnings.append(f"Stüdyo {s} · {x['name']}: sayfa {order[k]} görseli okunamadı")
                if img:
                    p.image(img, 48, 56, box_w, H - 56 - 48)
                else:
                    p.rect(48, 56, box_w, H - 104, fill="#F1EFE9")
                    p.text(48 + box_w / 2, H / 2, "Pafta görseli yok", 12, False, MUTED, align="center")
                if k == 0:
                    x0 = W - 48 - 210
                    p.text(x0, H - 72, pdfdoc.fit(x["name"], 210, 15, True), 15, True)
                    y = H - 96
                    for lab, val in (("Proje konusu", x["topic"]), ("Stüdyo", x["studio_name"]),
                                     ("Grup", x["group"]), ("Dönem", f"{x['year']} {x['season']}".strip()),
                                     ("Yürütücüler", ", ".join(x["teachers"]))):
                        p.text(x0, y, lab, 7.5, False, MUTED)
                        y = p.paragraph(x0, y - 12, val or "—", 210, 9.5) - 6
                else:
                    p.text(W - 48, H - 40, f"{x['name']} · {order[k]}. pafta", 7.5, False, MUTED, align="right")
                folio(p, f"Stüdyo {s}")
    # 6. proje künyeleri
    rows = [[x["name"], f"STD {x['studio']}", x["group"], x["topic"], ", ".join(x["teachers"])] for x in items]
    p = doc.page()
    p.text(48, H - 70, "Proje künyeleri", 22, True)
    cols = [("Öğrenci", 170, "left"), ("Stüdyo", 60, "left"), ("Grup", 40, "center"), ("Proje konusu", 180, "left"),
            ("Stüdyo yürütücüleri", W - 96 - 450, "left")]
    start = 0
    while True:
        chunk = rows[start:start + kunye_per]
        pdfdoc.table(doc, p, 48, H - 90, cols, chunk, size=8.5, header_fill="#F1EFE9")
        folio(p, "Proje künyeleri")
        start += kunye_per
        if start >= len(rows):
            break
        p = doc.page()
        p.text(48, H - 70, "Proje künyeleri (devam)", 14, True)
    # 7. yürütücü bilgileri
    p = doc.page()
    p.text(48, H - 70, "Yürütücü bilgileri", 22, True)
    y = H - 110
    for s in studios:
        if y < 90:
            folio(p, "Yürütücü bilgileri")
            p = doc.page()
            y = H - 70
        p.text(48, y, f"{studio_name(s)} · {by_studio[s][0]['topic']}", 12, True)
        y -= 18
        groups: dict[str, list[str]] = {}
        for x in by_studio[s]:
            groups.setdefault(x["group"], x["teachers"])
        for code in sorted(groups):
            p.text(60, y, f"Grup {code}: {', '.join(groups[code]) or '—'}", 10)
            y -= 15
        y -= 10
    folio(p, "Yürütücü bilgileri")
    doc.write(out)
    return warnings


def bulletin_zip_items(d, store, items: list[dict], final_path=None, image=None):
    """(arşivdeki ad, dosya yolu) listesi ve metin dosyaları. Orijinal PDF'ler yerinden okunur (kopya yok).
    final_path(x) ve image(x, sayfa) verilmezse SQLite kayıtları kullanılır."""
    image = image or (lambda x, page: preview_file(d, store, x["eid"], x["final_sha"], page, "b"))

    def sqlite_final(x):
        sub = final_sub(d, x["eid"])
        return store.open_path(sub["stored"]) if sub else None
    final_path = final_path or sqlite_final
    files, texts = [], []
    by_studio: dict[str, list[dict]] = defaultdict(list)
    for x in items:
        by_studio[x["studio"]].append(x)
    for s in sorted(by_studio, key=miak._roman):
        folder = f"Stüdyo {s}"
        for x in by_studio[s]:
            name = base_name(x)
            texts.append((f"{folder}/Proje künyeleri/{name}.txt", kunye_text(x)))
            if x["has_final"]:
                path = final_path(x)
                if path:
                    files.append((f"{folder}/PDF dosyaları/{name}_Final.pdf", path))
            if x["preview"] == "hazir":
                for page in range(1, x["pages"] + 1):
                    path = image(x, page)
                    if path:
                        files.append((f"{folder}/Pafta görselleri/{name}_s{page:02}.jpg", path))
    return files, texts
