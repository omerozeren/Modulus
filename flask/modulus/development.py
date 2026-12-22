"""v0.9 · Öğrenci akademik gelişim haritası.

Ayrı bir öğrenci bilgi sistemi değildir: öğrenci numarası, dönemlik stüdyo kayıtları, stüdyo ölçütleri ve MiAK
yeterlilik eşlemeleri kullanılır.

  * Bir stüdyo-dönemde yeterlilik değeri = o yeterliliğe eşlenmiş ölçütlerin, notu kesinleşmiş projede üç ana görüşteki
    düzey ortalamasının ortalaması (miak.student_outcomes ile aynı hesap; 0–4).
  * Yalnızca aynı yeterliliğe eşlenmiş ölçütler aynı satırda gösterilir. Stüdyoların ölçütleri ve zorluk düzeyleri
    farklıdır; değerler eğilim göstergesidir.
  * Kesinleşmemiş, eşlenmemiş ya da alınmamış stüdyo "değerlendirilmedi" (gri) gösterilir, sıfır sayılmaz.
  * Öğrenciye "başarılı / başarısız / yetersiz" gibi bir etiket verilmez.
"""
from __future__ import annotations

from statistics import mean

from . import db as dbm
from . import miak, service
from . import submissions as subm

STUDIO_COLUMNS = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII"]
BANDS = [(2.0, "g1", "0–1,99"), (2.5, "g2", "2–2,49"), (3.0, "g3", "2,50–2,99"), (4.01, "g4", "3–4")]
BAND_COLORS = {"g1": "#E9A79E", "g2": "#F3DB7A", "g3": "#BFE3C9", "g4": "#2E7D4F", "g0": "#E5E2DA"}


def band(v: float | None) -> str:
    if v is None:
        return "g0"
    for limit, cls, _ in BANDS:
        if v < limit:
            return cls
    return "g4"


def fmt(v: float | None) -> str:
    return "—" if v is None else f"{v:.2f}".replace(".", ",")


def build(d, number: str, detail: bool = True, visible: set[str] | None = None) -> dict | None:
    """detail=False (yürütücü görünümü): bağımsız jürilerin tek tek düzeyleri verilmez, yalnızca ortalamalar.
    visible: notları, dosyaları ve görüş ayrıntıları gösterilecek stüdyolar (None: hepsi). Stüdyo koordinatörü
    başka stüdyoların yalnızca yeterlilik ortalamalarını görür; o stüdyoların notları ve dosyaları gizlenir."""
    st, hist = service.student_history(d, number)
    if not st:
        return None
    approved = {}
    for h in hist:
        last = miak.current(d, h["course"]["id"])
        approved[h["course"]["id"]] = bool(last and last["action"] == "approve")
    subs = subm.for_enrollments(d, [h["item"]["e"]["id"] for h in hist])
    return assemble(st, hist, approved, subs, detail, visible)


def assemble(st, hist, approved: dict, subs: dict, detail: bool = True, visible: set[str] | None = None) -> dict:
    """build çekirdeği, veritabanından bağımsız (Django da kullanır). hist: [{"course", "item"}];
    approved: {stüdyo id: MiAK onaylı mı}; subs: {kayıt id: {tür: teslim}}."""
    entries = []
    for h in hist:
        course, item = h["course"], h["item"]
        crit = dbm.criteria(course)
        parts = dbm.term_parts(course["term"])
        per = miak.per_criterion_levels(item)
        mapped: dict[str, list[int]] = {}
        for i, codes in enumerate(crit.get("miak", [])):
            for code in codes:
                mapped.setdefault(code, []).append(i)
        outcomes = {code: mean(per[i] for i in idx) for code, idx in mapped.items()} if per else {}
        e = item["e"]
        en_subs = subs.get(e["id"], {})
        # opinions sırası: fiziksel jüri (Ekip), bağımsız jüri 1, bağımsız jüri 2
        ops = list(zip(("Ekip", "Dış 1", "Dış 2"), (o["levels"] for o in item["opinions"]))) if detail and per else []
        entries.append({
            "eid": e["id"], "course": course, "term": course["term"], "sort": parts["sort"], "studio": course["studio"],
            "group": e["group_code"], "topic": crit.get("topic", ""), "labels": crit["labels"], "per": per,
            "mapped": mapped, "outcomes": outcomes, "approved": approved.get(course["id"], False),
            "status": "Dönem devamsızı" if e["absent"] else item["status"], "final": item["final"],
            "term_grade": item["term"] if item["final"] is not None else None, "absent": bool(e["absent"]),
            "closed": bool(course["closed"]), "finalized": per is not None, "subs": en_subs, "ops": ops,
            "hidden": False})
        if visible is not None and course["studio"] not in visible:
            entries[-1].update({"hidden": True, "final": None, "term_grade": None, "subs": {}, "ops": [],
                                "status": "Tamamlandı" if per is not None else "Sürüyor"})
    entries.sort(key=lambda x: (x["sort"], x["course"]["id"]))
    for i, en in enumerate(entries, 1):
        en["n"] = i
    used = [c for c in miak.OUTCOMES if any(c in en["mapped"] for en in entries)]
    extra_cols = sorted({en["studio"] for en in entries} - set(STUDIO_COLUMNS), key=miak._roman)
    cols = STUDIO_COLUMNS + extra_cols
    rows = []
    for code in used:
        cells = []
        for col in cols:
            taken = [en for en in entries if en["studio"] == col]
            attempts = [{"entry": en, "value": en["outcomes"].get(code), "mapped": code in en["mapped"]}
                        for en in taken if code in en["mapped"]]
            values = [a["value"] for a in attempts if a["value"] is not None]
            if not taken:
                why = "Stüdyo alınmadı"
            elif not attempts:
                why = "Bu stüdyonun ölçütleri bu yeterliliğe eşlenmemiş"
            elif not values:
                why = "Not kesinleşmedi"
            else:
                why = ""
            cells.append({"studio": col, "attempts": attempts, "value": values[-1] if values else None,
                          "band": band(values[-1] if values else None), "why": why})
        rows.append({"code": code, "label": miak.label(code), "name": miak.OUTCOMES[code]["name"], "cells": cells})
    studio_counts: dict[str, int] = {}
    for en in entries:
        studio_counts[en["studio"]] = studio_counts.get(en["studio"], 0) + 1
    below = []
    for en in entries:
        if en["per"]:
            for lab, v in zip(en["labels"], en["per"]):
                if v < miak.THRESHOLD:
                    below.append({"entry": en, "label": lab, "value": v})
    return {"student": st, "entries": entries, "rows": rows, "cols": cols, "codes": used,
            "completed": [en for en in entries if en["final"] is not None],
            "repeated": {s: n for s, n in studio_counts.items() if n > 1},
            "below": below, "detail": detail}


def series(data: dict, code: str) -> tuple[list[str], list[float | None]]:
    """Seçilen yeterlilik için kronolojik değerler (stüdyoyu alıp yeterliliği eşlenmiş kayıtlar)."""
    xs, vs = [], []
    for en in data["entries"]:
        if code in en["mapped"]:
            xs.append(f"STD {en['studio']}\n{en['term']}")
            vs.append(en["outcomes"].get(code))
    return xs, vs


# ------------------------------------------------------------------ PDF raporu
def pdf_report(data: dict, viewer: str) -> bytes:
    from . import pdfdoc
    doc = pdfdoc.Doc(pdfdoc.A4_LANDSCAPE, title="Akademik gelişim raporu")
    st = data["student"]
    W, H = pdfdoc.A4_LANDSCAPE

    def new_page():
        p = doc.page()
        p.rect(0, H - 40, W, 40, fill="#16181D")
        p.text(36, H - 26, "MODULUS · Akademik gelişim raporu", 12, True, "#F4F2EC")
        p.text(W - 36, H - 26, f"{st['name'] or ''} · {st['number']}", 10, False, "#F4F2EC", align="right")
        p.text(36, 22, f"{viewer} · Gizli: yalnızca yetkili akademik personel içindir. Öğrenciye etiket vermez; "
                       "değerlendirilmemiş yeterlilik sıfır sayılmaz.", 7.5, False, "#5B5F68")
        p.text(W - 36, 22, f"{len(doc.pages)}", 8, False, "#5B5F68", align="right")
        return p

    p = new_page()
    y = H - 72
    p.text(36, y, st["name"] or st["number"], 20, True)
    p.text(36, y - 18, f"No {st['number']} · {len(data['entries'])} stüdyo kaydı · "
                       f"{len(data['completed'])} tamamlanan", 10, False, "#5B5F68")
    y -= 44
    p.text(36, y, "Gelişim matrisi (MiAK yeterlilikleri, 0–4)", 12, True)
    y -= 8
    cols = [("Yeterlilik", 214, "left")] + [(f"STD {c}", (W - 72 - 214) / len(data["cols"]), "center")
                                            for c in data["cols"]]
    rows, fills = [], {}
    for ri, r in enumerate(data["rows"]):
        line = [r["label"]]
        for ci, cell in enumerate(r["cells"], 1):
            vals = [fmt(a["value"]) for a in cell["attempts"] if a["value"] is not None]
            line.append(" / ".join(vals) if vals else "—")
            fills[(ri, ci)] = BAND_COLORS[cell["band"]]
        rows.append(line)
    p, y = pdfdoc.table(doc, p, 36, y, cols, rows, size=8, fills=lambda ri, ci: fills.get((ri, ci)),
                        new_page=new_page, top_margin=60)
    y -= 14
    x = 36
    for (limit, cls, lab) in BANDS:
        p.rect(x, y - 4, 12, 9, fill=BAND_COLORS[cls])
        p.text(x + 16, y - 2, lab, 8)
        x += 70
    p.rect(x, y - 4, 12, 9, fill=BAND_COLORS["g0"])
    p.text(x + 16, y - 2, "Değerlendirilmedi", 8)
    y -= 18
    y = p.paragraph(36, y, "Sekiz stüdyonun ölçütleri ve zorluk düzeyleri farklıdır; yalnızca aynı yeterliliğe "
                           "eşlenmiş ölçütler aynı satırda gösterilir. Aynı stüdyo tekrar alındıysa değerler "
                           "dönem sırasıyla (önceki / sonraki) yazılır.", W - 72, 8, color="#5B5F68")
    p = new_page()
    y = H - 72
    p.text(36, y, "Dönemler boyunca değerlendirme sonuçları", 12, True)
    rows = []
    for en in data["entries"]:
        files = ", ".join(subm.KINDS[k] for k in subm.KINDS if k in en["subs"]) or "—"
        rows.append([en["term"], f"STD {en['studio']}", en["group"], en["topic"], en["status"],
                     "—" if en["final"] is None else f"{en['final']:g}",
                     "—" if en["term_grade"] is None else f"{en['term_grade']:g}", files])
    p, y = pdfdoc.table(doc, p, 36, y - 8, [("Dönem", 92, "left"), ("Stüdyo", 64, "left"), ("Grup", 36, "center"),
                                           ("Konu", 150, "left"), ("Durum", 90, "left"), ("Final", 46, "right"),
                                           ("Dönem notu", 62, "right"), ("Teslim edilen dosyalar", 230, "left")],
                        rows, size=8, new_page=new_page)
    y -= 22
    if data["repeated"]:
        p.text(36, y, "Tekrar edilen stüdyolar: " + ", ".join(f"Stüdyo {s} ({n} kez)"
                                                              for s, n in data["repeated"].items()), 9)
        y -= 18
    p.text(36, y, f"Asgari yeterlilik düzeyinin ({miak.THRESHOLD}) altında kalan ölçütler", 12, True)
    y -= 8
    rows = [[b["entry"]["term"], f"Stüdyo {b['entry']['studio']}", b["label"], fmt(b["value"])] for b in data["below"]]
    if rows:
        pdfdoc.table(doc, p, 36, y, [("Dönem", 120, "left"), ("Stüdyo", 90, "left"), ("Ölçüt", 220, "left"),
                                     ("Ortalama düzey", 90, "right")], rows, size=8, new_page=new_page)
    else:
        p.text(36, y - 14, "Yok.", 9)
    return doc.bytes()
