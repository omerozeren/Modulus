"""Değerlendirme kuralları. Web katmanından bağımsızdır, böylece test edilebilir.

Kurallar (bölümün kabul ettiği hâliyle):
  * Her projeye üç görüş: yürütücü ekipten bir ortak görüş + başka gruplardan iki bağımsız görüş.
  * Her görüş 7 ölçütü 0–4 arasında puanlar. Puan = Σ(ağırlık × düzey) / 4  → 0–100.
  * Proje notu = üç görüşün ortalaması.
  * Hakeme gider: görüşlerden biri geçer, biri kalır diyorsa; ya da proje ortalamayla
    geçtiği hâlde bir görüş kritik bir ölçütü 0–1 bulduysa. İsteğe bağlı: görüşler arası fark eşiği.
  * Hakem önce kör görüş verir, sonra üç görüşü görür ve gerekçeli nihai notu yazar.
"""
from __future__ import annotations

import random
from collections import Counter
from statistics import mean

from .miak import validate_mapping

LEVELS = (0, 1, 2, 3, 4)
LEVEL_NAMES = {0: "Kanıt yok", 1: "Yetersiz", 2: "Asgari yeterli", 3: "İyi", 4: "Üstün"}


def score(levels: list[int], weights: list[int]) -> float:
    """0–4 düzeylerinden 0–100 puan."""
    if len(levels) != len(weights):
        raise ValueError("Ölçüt sayısı ağırlık sayısıyla aynı olmalı.")
    if any(v not in LEVELS for v in levels):
        raise ValueError("Düzeyler 0–4 arasında olmalı.")
    return round(sum(w * v for w, v in zip(weights, levels)) / 4, 1)


def needs_note(levels: list[int], critical: list[int]) -> bool:
    """Kritik bir ölçütte 0 veya 1 verildiyse kısa gerekçe zorunludur."""
    return any(levels[i] < 2 for i in critical)


def validate_criteria(c: dict) -> dict:
    labels = [s.strip() for s in c["labels"]]
    weights = [int(w) for w in c["weights"]]
    if len(labels) != len(weights) or not 3 <= len(labels) <= 10:
        raise ValueError("3–10 ölçüt olmalı ve her birinin ağırlığı bulunmalı.")
    if any(not s for s in labels) or len(set(labels)) != len(labels):
        raise ValueError("Ölçüt adları boş veya tekrarlı olamaz.")
    if min(weights) < 1 or sum(weights) != 100:
        raise ValueError("Ağırlıklar en az 1 olmalı ve toplamı 100 etmeli.")
    critical = sorted({int(i) for i in c.get("critical", [])})
    if any(i < 0 or i >= len(labels) for i in critical):
        raise ValueError("Kritik ölçüt numarası geçersiz.")
    desc = [str(d).strip() for d in c.get("desc", [""] * len(labels))]
    desc += [""] * (len(labels) - len(desc))
    return {"topic": str(c.get("topic", "")).strip(), "labels": labels, "weights": weights,
            "critical": critical, "desc": desc[: len(labels)],
            "miak": validate_mapping(c.get("miak"), len(labels))}


def flags(opinions: list[dict], critical: list[int], labels: list[str],
          pass_mark: float, diff_threshold: float = 0, vize_score: float | None = None,
          vize_weight: float = 40, final_min: float = 0) -> list[str]:
    """Üç görüş tamamlandığında hakem gerektiren durumları döndürür.

    Vize girilmişse karar, her görüşle hesaplanan dönem notuna göre verilir: görüşlerden biriyle
    öğrenci geçip diğeriyle kalıyorsa (ya da biri final barajının altındaysa) hakeme gider.
    Vize yoksa final jüri notu geçme sınırıyla karşılaştırılır.
    opinions: [{"score": float, "levels": [int, ...]}, ...]
    """
    if len(opinions) < 3:
        return []
    scores = [o["score"] for o in opinions]
    out = []
    if vize_score is not None:
        terms = [vize_score * vize_weight / 100 + sc * (100 - vize_weight) / 100 for sc in scores]
        if min(terms) < pass_mark <= max(terms):
            out.append("Görüşlere göre dönem notu geçme sınırının iki yanında")
        if final_min and min(scores) < final_min <= max(scores):
            out.append("Görüşlerden biri final barajının altında")
        passing = vize_score * vize_weight / 100 + mean(scores) * (100 - vize_weight) / 100 >= pass_mark \
            and mean(scores) >= final_min
    else:
        if min(scores) < pass_mark <= max(scores):
            out.append("Görüşler geçme sınırının iki yanında")
        passing = mean(scores) >= pass_mark
    if passing:
        # Geçen projede bir görüş kritik ölçütü yetersiz buluyorsa: haksız geçme riski.
        for i in critical:
            vals = [o["levels"][i] for o in opinions]
            if min(vals) < 2 <= max(vals):
                out.append(f"{labels[i]}: geçiyor ama bir görüş kritik ölçütü yetersiz buldu")
    if diff_threshold and max(scores) - min(scores) >= diff_threshold:
        out.append(f"Görüşler arası fark {max(scores) - min(scores):g} puan")
    return out


def project_result(opinions: list[dict], decision: dict | None, critical: list[int],
                   labels: list[str], pass_mark: float, diff_threshold: float = 0,
                   manual_flag: bool = False, vize_score: float | None = None,
                   vize_weight: float = 40, final_min: float = 0) -> dict:
    """Bir projenin durumunu ve notunu hesaplar."""
    done = [o for o in opinions if o.get("score") is not None]
    if len(done) < 3:
        return {"status": "Eksik", "mean": None, "final": None, "flags": [],
                "done": len(done)}
    avg = round(mean(o["score"] for o in done), 1)
    fl = flags(done, critical, labels, pass_mark, diff_threshold, vize_score, vize_weight, final_min)
    if manual_flag:
        fl.append("Koordinatör incelemeye aldı")
    if decision is not None:
        return {"status": "Hakem kararı", "mean": avg, "final": decision["final"],
                "flags": fl, "done": 3}
    if fl:
        return {"status": "Hakemde", "mean": avg, "final": None, "flags": fl, "done": 3}
    return {"status": "Tamam", "mean": avg, "final": avg, "flags": [], "done": 3}


def assign_external(students: list[tuple[int, int]], group_teachers: dict[int, list[int]],
                    seed: int | None = None, tries: int = 60) -> dict[int, tuple[int, int]]:
    """Her öğrenciye kendi grubunun dışından, birbirinden farklı gruplardan iki hoca atar.

    students: [(öğrenci_kayıt_id, grup_id), ...]
    group_teachers: {grup_id: [hoca_id, ...]}
    Dönüş: {öğrenci_kayıt_id: (hoca_1, hoca_2)}
    Yük, hocalar arasında olabildiğince eşit dağıtılır.
    """
    if len(group_teachers) < 3:
        raise ValueError("Bağımsız görüş için en az üç grup gerekir.")
    teacher_group = {t: g for g, ts in group_teachers.items() for t in ts}
    teachers = sorted(teacher_group)
    rng = random.Random(seed) if seed is not None else random.SystemRandom()
    best = None
    for _ in range(tries):
        load = Counter({t: 0 for t in teachers})
        result = {}
        order = list(students)
        rng.shuffle(order)
        # En az seçeneği olan öğrenciler (kalabalık grup) önce atanır.
        size = {g: len(ts) for g, ts in group_teachers.items()}
        order.sort(key=lambda s: -size[s[1]])
        for sid, gid in order:
            pairs = [(a, b) for a in teachers for b in teachers
                     if a < b and teacher_group[a] != gid and teacher_group[b] != gid
                     and teacher_group[a] != teacher_group[b]]
            rng.shuffle(pairs)
            a, b = min(pairs, key=lambda p: (max(load[p[0]], load[p[1]]), load[p[0]] + load[p[1]]))
            load.update([a, b])
            result[sid] = (a, b)
        cost = (max(load.values()) - min(load.values()), sum(v * v for v in load.values()))
        if best is None or cost < best[0]:
            best = (cost, result)
    return best[1]


def rater_report(rows: list[dict]) -> dict:
    """Hoca ve grup bazında sertlik/gevşeklik.

    rows: tamamlanmış projeler için
      {"group": grup_kodu, "team": ekip_puanı, "ext": [dış_1, dış_2],
       "raters": [(hoca_id, puan), (hoca_id, puan), (hoca_id, puan)]}
    Grup sapması = ekip puanı − dış görüşlerin ortalaması (+ gevşek, − sert).
    Hoca sapması = hocanın puanı − aynı projedeki diğer iki görüşün ortalaması.
    """
    groups: dict[str, list[float]] = {}
    raters: dict[int, list[float]] = {}
    for r in rows:
        groups.setdefault(r["group"], []).append(r["team"] - mean(r["ext"]))
        for i, (t, s) in enumerate(r["raters"]):
            others = [x[1] for j, x in enumerate(r["raters"]) if j != i]
            raters.setdefault(t, []).append(s - mean(others))
    g = {k: {"n": len(v), "dev": round(mean(v), 1)} for k, v in groups.items()}
    t = {k: {"n": len(v), "dev": round(mean(v), 1)} for k, v in raters.items()}
    return {"groups": g, "raters": t}


def parse_people(text: str) -> list[tuple[str, list[str]]]:
    """'Grup;Hoca 1, Hoca 2' satırları. Excel'den sekmeyle yapıştırma da olur."""
    out, seen_g, seen_t = [], set(), set()
    for n, line in enumerate(text.strip().splitlines(), 1):
        if not line.strip():
            continue
        parts = [p.strip() for p in line.replace("\t", ";").split(";") if p.strip()]
        if len(parts) != 2:
            raise ValueError(f"Hoca listesi {n}. satır: 'Grup;Hoca adı' biçiminde olmalı.")
        g, names = parts
        names = [" ".join(x.split()) for x in names.split(",") if x.strip()]
        if g.casefold() in seen_g:
            raise ValueError(f"'{g}' grubu iki kez yazılmış.")
        for t in names:
            if t.casefold() in seen_t:
                raise ValueError(f"'{t}' iki grupta yer alıyor. Her hoca tek grupta olmalı.")
            seen_t.add(t.casefold())
        if not names:
            raise ValueError(f"'{g}' grubunda hoca yok.")
        seen_g.add(g.casefold())
        out.append((g, names))
    if len(out) < 3:
        raise ValueError("Bağımsız görüş için en az üç grup gerekir.")
    return out


def safe_url(u: str) -> str:
    u = u.strip()
    if not u:
        return ""
    if not (u.startswith("https://") or u.startswith("http://")) or len(u) > 500 or any(c in u for c in "<>\"' "):
        raise ValueError(f"Bağlantı geçersiz: {u[:60]}")
    return u


def parse_students(text: str, groups: set[str]) -> list[tuple[str, str, str, str]]:
    """'Numara;Ad Soyad;Grup' ya da 'Numara;Grup' satırları; isteğe bağlı 4. sütun proje bağlantısı."""
    out, seen = [], set()
    gmap = {g.casefold(): g for g in groups}
    for n, line in enumerate(text.strip().splitlines(), 1):
        if not line.strip():
            continue
        parts = [p.strip() for p in line.replace("\t", ";").split(";")]
        if n == 1 and parts[0].casefold() in ("numara", "no", "öğrenci no", "öğrenci numarası"):
            continue
        link = ""
        if parts and parts[-1].startswith(("http://", "https://")):
            link = safe_url(parts.pop())
        if len(parts) == 2:
            parts.insert(1, "")
        if len(parts) != 3:
            raise ValueError(f"Öğrenci listesi {n}. satır: 'Numara;Ad Soyad;Grup' olmalı.")
        no, name, g = parts
        if not no or len(no) > 32 or not all(ch.isalnum() or ch in "-_" for ch in no):
            raise ValueError(f"Öğrenci listesi {n}. satır: numara geçersiz.")
        if no.casefold() in seen:
            raise ValueError(f"{no} numarası iki kez yazılmış.")
        if g.casefold() not in gmap:
            raise ValueError(f"Öğrenci listesi {n}. satır: '{g}' adlı grup yok.")
        seen.add(no.casefold())
        out.append((no, name[:100], gmap[g.casefold()], link))
    if not out:
        raise ValueError("Öğrenci listesi boş.")
    return out


def vize(v1: float | None, v2: float | None) -> float | None:
    """İki vize jürisinin ortalaması. Biri eksikse vize de eksiktir."""
    if v1 is None or v2 is None:
        return None
    return round((v1 + v2) / 2, 1)


def term_grade(vz: float | None, final: float | None, vize_weight: float, final_min: float) -> dict:
    """Dönem sonu başarı notu (bilgi amaçlı): vize × ağırlık + final × (100 − ağırlık).

    Finalde asgari not (baraj) altında kalan öğrenci, ortalamadan bağımsız olarak başarısız sayılır.
    """
    if vz is None or final is None:
        return {"grade": None, "below_min": False}
    g = round(vz * vize_weight / 100 + final * (100 - vize_weight) / 100, 1)
    return {"grade": g, "below_min": final < final_min}
