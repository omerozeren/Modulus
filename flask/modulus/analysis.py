"""v0.9 · Değerlendirme tutarlılığı analizi.

Grup ortalamaları karşılaştırılmaz (grupların gerçek başarı düzeyi farklı olabilir). Bunun yerine AYNI projeye verilen
görüşler karşılaştırılır:

    Fark = Fiziksel jüri notu − (Bağımsız jüri 1 + Bağımsız jüri 2) / 2

Yalnızca üç ana görüşü (fiziksel jüri, bağımsız jüri 1 ve 2) kilitlenmiş, dönem devamsızı olmayan projeler
"karşılaştırılabilir" sayılır. Hakem öncesi ağırlıklı not ve hakem kararı karşılaştırmaya girmez. Kilitlenmemiş (kör)
görüşler hiçbir hesapta kullanılmaz. Bu modül notları değiştirmez; yalnızca okur.

Renkler inceleme kolaylığı içindir; öğretim elemanı başarısı ya da performans sınıfı değildir. Sıralama yapılmaz:
tablolar grup koduna ve ada göre dizilir.
"""
from __future__ import annotations

import json
from collections import defaultdict
from statistics import mean

from . import db as dbm
from . import rules, service

DEFAULT_LIMITS = (5.0, 10.0, 15.0)   # yeşil ≤5 < sarı ≤10 < turuncu ≤15 < kırmızı
DEFAULT_MIN_N = 5
LARGE_DIFF = 15.0                    # "15 puandan fazla farklılık"
COLOR_NAMES = {"yesil": "Yakın (yeşil)", "sari": "Sarı", "turuncu": "Turuncu", "kirmizi": "Kırmızı",
               "yetersiz": "Yetersiz veri"}


# ------------------------------------------------------------------ ayarlar
def limits(d) -> tuple[float, float, float]:
    r = d.execute("select value from meta where key='analiz_esikler'").fetchone()
    try:
        vals = tuple(float(x) for x in r[0].split(","))
        if len(vals) == 3:
            return vals
    except (TypeError, ValueError, AttributeError):
        pass
    return DEFAULT_LIMITS


def min_n(d) -> int:
    r = d.execute("select value from meta where key='analiz_min_n'").fetchone()
    try:
        return max(1, int(r[0]))
    except (TypeError, ValueError):
        return DEFAULT_MIN_N


def save_settings(d, a, b, c, n, actor: int) -> None:
    try:
        vals = [float(str(v).replace(",", ".")) for v in (a, b, c)]
        n = int(n)
    except (TypeError, ValueError):
        raise ValueError("Sınırlar sayı olmalı.") from None
    if not (0 < vals[0] < vals[1] < vals[2] <= 100) or not 1 <= n <= 100:
        raise ValueError("Sınırlar 0 ile 100 arasında ve küçükten büyüğe olmalı; asgari proje sayısı 1–100.")
    old = (limits(d), min_n(d))
    d.execute("insert or replace into meta values('analiz_esikler', ?)", (",".join(f"{v:g}" for v in vals),))
    d.execute("insert or replace into meta values('analiz_min_n', ?)", (str(n),))
    dbm.log(d, actor, "analiz renk sınırları", f"{old} → {tuple(vals)}, en az {n} proje")


def color(value: float | None, n: int, lim=DEFAULT_LIMITS, need: int = DEFAULT_MIN_N) -> str:
    if value is None or n < need:
        return "yetersiz"
    a = abs(value)
    return "yesil" if a <= lim[0] else "sari" if a <= lim[1] else "turuncu" if a <= lim[2] else "kirmizi"


# ------------------------------------------------------------------ veri
def group_teachers(d, course_id: int) -> dict[int, list[tuple[int, str]]]:
    out: dict[int, list[tuple[int, str]]] = defaultdict(list)
    for r in d.execute("select gt.group_id, u.id, u.name from group_teachers gt join groups g on g.id=gt.group_id "
                       "join users u on u.id=gt.user_id where g.course_id=? order by u.name", (course_id,)):
        out[r["group_id"]].append((r["id"], r["name"]))
    return out


def project_rows(d, course, results=None, teachers=None) -> list[dict]:
    """Stüdyo-dönemin bütün projeleri; 'comparable' alanı karşılaştırmaya girip girmediğini gösterir.
    results ve teachers verilirse veritabanı kullanılmaz (Django)."""
    results = service.course_results(d, course) if results is None else results
    teachers = group_teachers(d, course["id"]) if teachers is None else teachers
    crit = dbm.criteria(course)
    parts = dbm.term_parts(course["term"])
    out = []
    for it in results:
        e = it["e"]
        if e["absent"]:
            continue
        ops = it["ops"]
        ek, d1, d2 = (ops.get(k) for k in ("Ekip", "Dış 1", "Dış 2"))
        locked = [r is not None and r["locked_at"] is not None and r["score"] is not None for r in (ek, d1, d2)]
        team = teachers.get(e["group_id"], [])
        row = {"course_id": course["id"], "term": course["term"], "term_key": parts["key"], "year": parts["year"],
               "season": parts["season"], "sort": parts["sort"], "studio": course["studio"],
               "group": e["group_code"], "group_id": e["group_id"], "team": tuple(uid for uid, _ in team),
               "team_names": [n for _, n in team], "joint": len(team) > 1, "comparable": all(locked),
               "missing_ext": bool(locked[0]) and not all(locked[1:]), "labels": crit["labels"]}
        if row["comparable"]:
            ext = [d1["score"], d2["score"]]
            own = next((p["score"] for p in it["panel"] if p["guest_id"] == 0), None)
            row.update({
                "physical": ek["score"], "ext": ext, "ext_mean": mean(ext), "diff": ek["score"] - mean(ext),
                "own": own if own is not None else ek["score"],  # v0.4 dönemlerinde fiziksel jüri = yürütücü notu
                "guests": max(0, len(it["panel"]) - 1),
                "ext_gap": abs(ext[0] - ext[1]),
                "referred": it["status"] in ("Hakemde", "Hakem kararı"),
                "lv_physical": json.loads(ek["levels"]),
                "lv_ext": [mean(pair) for pair in zip(json.loads(d1["levels"]), json.loads(d2["levels"]))]})
        out.append(row)
    return out


def stats(rows: list[dict]) -> dict:
    rows = [r for r in rows if r["comparable"]]
    n = len(rows)
    if not n:
        return {"n": 0, "physical": None, "ext": None, "diff": None, "abs": None, "large": 0, "large_pct": None,
                "ext_gap": None, "referred": 0, "referred_pct": None, "own": None, "own_diff": None}
    diffs = [r["diff"] for r in rows]
    large = sum(1 for x in diffs if abs(x) > LARGE_DIFF)
    referred = sum(1 for r in rows if r["referred"])
    own = mean(r["own"] for r in rows)
    ext = mean(r["ext_mean"] for r in rows)
    return {"n": n, "physical": mean(r["physical"] for r in rows), "ext": ext, "diff": mean(diffs),
            "abs": mean(abs(x) for x in diffs), "large": large, "large_pct": 100 * large / n,
            "ext_gap": mean(r["ext_gap"] for r in rows), "referred": referred, "referred_pct": 100 * referred / n,
            "own": own, "own_diff": own - ext}


def r1(x):
    return None if x is None else rules.r1(x)


# ------------------------------------------------------------------ tablolar
def group_table(rows: list[dict], lim, need, multi_course: bool) -> list[dict]:
    by = defaultdict(list)
    for r in rows:
        by[(r["sort"], r["studio"], r["course_id"], r["group"])].append(r)
    out = []
    multi_term = len({r["sort"] for r in rows}) > 1
    for key in sorted(by, key=lambda k: (k[0], service._roman_key(k[1]), k[3])):
        rs = by[key]
        st = stats(rs)
        first = rs[0]
        label = f"STD {first['studio']} · {first['group']}" if multi_course else first["group"]
        if multi_term:
            label = f"{first['term']} · {label}"
        out.append({"label": label,
                    "term": first["term"], "studio": first["studio"], "group": first["group"],
                    "teachers": " · ".join(first["team_names"]) or "—", "joint": first["joint"],
                    "missing_ext": sum(1 for r in rs if r["missing_ext"]), "total": len(rs),
                    **st, "color": color(st["diff"], st["n"], lim, need)})
    return out


def teacher_table(rows: list[dict], lim, need) -> list[dict]:
    """Yürütücü (ya da ortak yürüten ekip) başına. Ortak not bireysel not gibi yorumlanmaz: ekip satırı ayrıdır."""
    by = defaultdict(list)
    names = {}
    for r in rows:
        by[r["team"]].append(r)
        names[r["team"]] = r["team_names"]
    out = []
    for team in sorted(by, key=lambda t: (len(t) > 1, " ".join(names[t]))):
        st = stats(by[team])
        out.append({"label": " · ".join(names[team]) or "—", "joint": len(team) > 1, "team": team,
                    "groups": sorted({f"STD {r['studio']} · {r['group']}" for r in by[team]}), **st,
                    "color": color(st["own_diff"], st["n"], lim, need)})
    return out


def criteria_table(rows: list[dict]) -> list[dict]:
    """Stüdyo-dönem başına ölçüt karşılaştırması (0–4). Her stüdyonun kendi ölçütleri kullanılır."""
    by = defaultdict(list)
    for r in rows:
        if r["comparable"]:
            by[(r["sort"], r["studio"], r["course_id"])].append(r)
    out = []
    for key in sorted(by, key=lambda k: (k[0], service._roman_key(k[1]))):
        rs = by[key]
        labels = rs[0]["labels"]
        crit = []
        for i, lab in enumerate(labels):
            p = mean(r["lv_physical"][i] for r in rs)
            x = mean(r["lv_ext"][i] for r in rs)
            crit.append({"label": lab, "physical": p, "ext": x, "diff": p - x})
        out.append({"term": rs[0]["term"], "studio": rs[0]["studio"], "n": len(rs), "criteria": crit})
    return out


def trend(rows: list[dict]) -> list[dict]:
    """Dönem başına özet (kronolojik)."""
    by = defaultdict(list)
    for r in rows:
        by[(r["sort"], r["term"])].append(r)
    return [{"term": term, **stats(by[(s, term)])} for s, term in sorted(by)]


# ------------------------------------------------------------------ dışa aktarma
def export_rows(groups, teachers, crits, summary, trend_rows, lim, need) -> list[tuple[str, list[list]]]:
    """Excel sayfaları: [(ad, satırlar)]."""
    f = lambda v: "" if v is None else round(v, 2)
    s = [["Gösterge", "Değer"],
         ["Karşılaştırılabilir proje", summary["n"]],
         ["Ortalama işaretli fark (fiziksel − bağımsız)", f(summary["diff"])],
         ["Ortalama mutlak fark", f(summary["abs"])],
         [f"{LARGE_DIFF:g} puandan fazla fark (proje)", summary["large"]],
         [f"{LARGE_DIFF:g} puandan fazla fark (%)", f(summary["large_pct"])],
         ["Bağımsız jüriler arası ortalama mutlak fark", f(summary["ext_gap"])],
         ["Hakeme yönlendirilen (proje)", summary["referred"]],
         ["Hakeme yönlendirilen (%)", f(summary["referred_pct"])],
         ["Renk sınırları", f"yeşil ≤{lim[0]:g}, sarı ≤{lim[1]:g}, turuncu ≤{lim[2]:g}, üstü kırmızı; "
                            f"{need} projeden az: yetersiz veri"],
         ["Not", "Renkler inceleme kolaylığı içindir; öğretim elemanı başarısı ya da performans sınıflandırması değildir."]]
    gr = [["Dönem", "Stüdyo", "Grup", "Yürütücü", "Ortak", "Proje sayısı", "Fiziksel jüri", "Bağımsız jüri",
           "Ortalama fark", "Ortalama mutlak fark", "Eksik bağımsız görüş", "Gösterim"]]
    for g in groups:
        gr.append([g["term"], g["studio"], g["group"], g["teachers"], "evet" if g["joint"] else "", g["n"],
                   f(g["physical"]), f(g["ext"]), f(g["diff"]), f(g["abs"]), g["missing_ext"], COLOR_NAMES[g["color"]]])
    te = [["Yürütücü / ekip", "Değerlendirme türü", "Gruplar", "Kendi değerlendirmesi", "Bağımsız jüri ortalaması",
           "Fark", "Proje sayısı", "Gösterim"]]
    for t in teachers:
        te.append([t["label"], "Ortak değerlendirme" if t["joint"] else "Bireysel", ", ".join(t["groups"]),
                   f(t["own"]), f(t["ext"]), f(t["own_diff"]), t["n"], COLOR_NAMES[t["color"]]])
    cr = [["Dönem", "Stüdyo", "Ölçüt", "Fiziksel jüri (0–4)", "Bağımsız jüri (0–4)", "Fark", "Proje sayısı"]]
    for c in crits:
        for x in c["criteria"]:
            cr.append([c["term"], c["studio"], x["label"], f(x["physical"]), f(x["ext"]), f(x["diff"]), c["n"]])
    tr = [["Dönem", "Ortalama fark", "Ortalama mutlak fark", "Hakeme yönlendirme (%)", "Karşılaştırılan proje"]]
    for t in trend_rows:
        tr.append([t["term"], f(t["diff"]), f(t["abs"]), f(t["referred_pct"]), t["n"]])
    return [("Özet", s), ("Gruplar", gr), ("Yürütücüler", te), ("Ölçütler", cr), ("Dönemler", tr)]
