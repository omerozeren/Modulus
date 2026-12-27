"""Değerlendirme kuralları. Web katmanından bağımsızdır, böylece test edilebilir.

Hesap kuralı dönem başına saklanır (courses.calc); kesinleşmiş eski notlar yeniden hesaplanmaz.

v2 (v0.5 ile kurulan dönemler):
  * Her projeye üç ana görüş: fiziksel jüri + iki bağımsız jüri.
  * Fiziksel jüri notu = yürütücü ekibin tek ortak puanı ile puan veren her konuğun puanının eşit aritmetik
    ortalaması (konuk yoksa yürütücü ekip puanı).
  * Hakem öncesi jüri notu = fiziksel jüri × 0,50 + bağımsız jüri 1 × 0,25 + bağımsız jüri 2 × 0,25.
    Üç ana görüş tamamlanmadan not kesinleşmez; eksik görüş sıfır sayılmaz.
  * Hakeme gider: görüşlere göre geçme sınırının ya da final barajının iki yanında kalınıyorsa; üç ana görüş de
    kritik bir ölçütü 2'nin altında bulduysa (not ne olursa olsun); proje geçtiği hâlde herhangi bir ana görüş
    kritik bir ölçütü 2'nin altında bulduysa; birbirinden en uzak
    iki görüş arasındaki fark "hakeme gönderme puan farkı" kadar ya da fazlaysa; koordinatör gerekçeyle
    incelemeye aldıysa. Otomatik başarısızlık kararı verilmez.
  * Yuvarlama: ara değerler yuvarlanmaz. Yalnızca gösterilen ve kaydedilen sonuç notları (görüş puanları
    gösterimde, hakem öncesi jüri notu, vize, dönem notu) tek ondalığa "yarım yukarı" yuvarlanır: 81,25 → 81,3.
    Tarayıcıdaki önizleme aynı kuralı kullanır (r1). Dönem notu, gösterilen (yuvarlanmış) vize ve final
    notlarından hesaplanır; böylece herkes çıktıdaki sayılardan aynı sonuca ulaşır.

v1 (v0.4 ve öncesinde kurulan dönemler; yalnızca geçmiş için korunur):
  * Proje notu = üç görüşün eşit ortalaması; Python round(…, 1) ile yuvarlanır.
  * Kritik ölçüt kuralı: proje geçiyor ve görüşlerden biri 2'nin altında, biri 2 ve üstündeyse.
"""
from __future__ import annotations

import math
import random
from collections import Counter
from statistics import mean

from .miak import validate_mapping

LEVELS = (0, 1, 2, 3, 4)
LEVEL_NAMES = {0: "Kanıt yok", 1: "Yetersiz", 2: "Asgari yeterli", 3: "İyi", 4: "Üstün"}
CALC_CURRENT = "v2"
FINAL_WEIGHTS = (0.5, 0.25, 0.25)  # fiziksel jüri, bağımsız jüri 1, bağımsız jüri 2
DEFAULT_DIFF = 15  # yeni dönemlerde hakeme gönderme puan farkı


def r1(x: float | None) -> float | None:
    """Tek ondalığa yarım yukarı yuvarlama (ör. 81,25 → 81,3). Tarayıcıdaki r1 ile aynıdır:
    Math.floor(x*10 + 0.5 + 1e-9) / 10. 1e-9 kayan nokta gürültüsünü (81,2499999…) düzeltir."""
    if x is None:
        return None
    return math.floor(x * 10 + 0.5 + 1e-9) / 10


def rnd(x: float | None, calc: str = CALC_CURRENT) -> float | None:
    """Dönemin kuralına göre sonuç yuvarlaması: v2 yarım yukarı, v1 Python round."""
    if x is None:
        return None
    return r1(x) if calc != "v1" else round(x, 1)


def score(levels: list[int], weights: list[int]) -> float:
    """0–4 düzeylerinden 0–100 puan. Ara yuvarlama yapılmaz: sonuç 0,25'in katıdır (ör. 81,25)."""
    if len(levels) != len(weights):
        raise ValueError("Ölçüt sayısı ağırlık sayısıyla aynı olmalı.")
    if any(v not in LEVELS for v in levels):
        raise ValueError("Düzeyler 0–4 arasında olmalı.")
    return sum(w * v for w, v in zip(weights, levels)) / 4


def needs_note(levels: list[int], critical: list[int]) -> bool:
    """Kritik bir ölçütte 0 veya 1 verildiyse kısa gerekçe zorunludur."""
    return any(levels[i] < 2 for i in critical)


def jury_score(scores: list[float], calc: str = CALC_CURRENT) -> float:
    """Üç ana görüşten hakem öncesi jüri notu. v2: %50 / %25 / %25; v1: eşit ortalama."""
    if calc == "v1":
        return round(mean(scores), 1)
    return r1(sum(w * s for w, s in zip(FINAL_WEIGHTS, scores)))


def panel_score(scores: list[float]) -> float:
    """Fiziksel jüri notu: yürütücü ekip puanı ve puan veren her konuğun puanının eşit ortalaması (yuvarlanmaz)."""
    return sum(scores) / len(scores)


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
            "minimum": " ".join(str(c.get("minimum") or "").split())[:1500],
            "rubric": validate_rubric(c.get("rubric"), len(labels)),
            "evidence": ([" ".join(str(x).split())[:400] for x in (c.get("evidence") or [])][:len(labels)]
                         + [""] * len(labels))[:len(labels)],
            "miak": validate_mapping(c.get("miak"), len(labels))}


def validate_rubric(rubric, n: int) -> list[list[str]]:
    """Ölçüt başına 0–4 düzey açıklamaları: her ölçüt için ya beş metin ya da boş liste (açıklama yok)."""
    rubric = list(rubric or [])[:n]
    rubric += [[]] * (n - len(rubric))
    out = []
    for i, r in enumerate(rubric):
        r = [" ".join(str(x).split())[:400] for x in (r or [])]
        if r and len(r) != len(LEVELS):
            raise ValueError(f"{i + 1}. ölçütün düzey açıklamaları 0–4 için beş metin olmalı.")
        out.append(r if any(r) else [])
    return out


def flags(opinions: list[dict], critical: list[int], labels: list[str],
          pass_mark: float, diff_threshold: float = 0, vize_score: float | None = None,
          vize_weight: float = 40, final_min: float = 0, calc: str = CALC_CURRENT) -> list[str]:
    """Üç ana görüş tamamlandığında hakem gerektiren durumları döndürür.

    Vize girilmişse karar, her görüşle ayrı ayrı hesaplanan dönem notuna göre verilir: görüşlerden biriyle öğrenci
    geçip diğeriyle kalıyorsa (ya da biri final barajının altındaysa) hakeme gider. Vize yoksa final notu geçme
    sınırıyla karşılaştırılır. Proje geçiyorsa kritik ölçüt denetimi yapılır.
    opinions: [{"score": float, "levels": [int, ...]}, ...]  (fiziksel jüri, bağımsız 1, bağımsız 2)
    """
    if len(opinions) < 3:
        return []
    scores = [o["score"] for o in opinions]
    jury = jury_score(scores, calc)
    out = []
    if vize_score is not None:
        terms = [vize_score * vize_weight / 100 + sc * (100 - vize_weight) / 100 for sc in scores]
        if min(terms) < pass_mark <= max(terms):
            out.append("Görüşlere göre dönem notu geçme sınırının iki yanında")
        if final_min and min(scores) < final_min <= max(scores):
            out.append("Görüşlerden biri final barajının altında")
        term = rnd(rnd(vize_score, calc) * vize_weight / 100 + jury * (100 - vize_weight) / 100, calc)
        passing = term >= pass_mark and jury >= final_min
    else:
        if min(scores) < pass_mark <= max(scores):
            out.append("Görüşler geçme sınırının iki yanında")
        passing = jury >= pass_mark
    for i in critical:
        vals = [o["levels"][i] for o in opinions]
        low = sum(1 for v in vals if v < 2)
        if calc == "v1":  # v0.4 kuralı: yalnızca geçen projede görüş ayrılığı
            if passing and low and max(vals) >= 2:
                out.append(f"{labels[i]}: geçiyor ama bir görüş kritik ölçütü yetersiz buldu")
        elif low == len(vals):
            # v2: üç görüş de kritik ölçütü yetersiz bulduysa, not ne olursa olsun hakem bakar (otomatik "kaldı" yok)
            out.append(f"{labels[i]}: üç görüş de kritik ölçütü yetersiz buldu")
        elif low and passing:
            out.append(f"{labels[i]}: geçiyor ama {low} görüş kritik ölçütü yetersiz buldu")
    if diff_threshold and max(scores) - min(scores) >= diff_threshold:
        out.append(f"Görüşler arası fark {r1(max(scores) - min(scores)):g} puan (eşik {diff_threshold:g})")
    return out


def project_result(opinions: list[dict], decision: dict | None, critical: list[int],
                   labels: list[str], pass_mark: float, diff_threshold: float = 0,
                   manual_flag: bool = False, vize_score: float | None = None,
                   vize_weight: float = 40, final_min: float = 0, calc: str = CALC_CURRENT,
                   manual_reason: str = "") -> dict:
    """Bir projenin değerlendirme durumunu ve notunu hesaplar.

    mean: hakem öncesi jüri notu (v2'de ağırlıklı, v1'de eşit ortalama). final: kesinleşen not
    (hakem kararı varsa hakemin gerekçeli notu)."""
    done = [o for o in opinions if o.get("score") is not None]
    if len(done) < 3:
        return {"status": "Eksik", "mean": None, "final": None, "flags": [], "done": len(done)}
    avg = jury_score([o["score"] for o in done], calc)
    fl = flags(done, critical, labels, pass_mark, diff_threshold, vize_score, vize_weight, final_min, calc)
    if manual_flag:
        fl.append("Koordinatör incelemeye aldı" + (f": {manual_reason}" if manual_reason else ""))
    if decision is not None:
        return {"status": "Hakem kararı", "mean": avg, "final": decision["final"], "flags": fl, "done": 3}
    if fl:
        return {"status": "Hakemde", "mean": avg, "final": None, "flags": fl, "done": 3}
    return {"status": "Tamam", "mean": avg, "final": avg, "flags": [], "done": 3}


def success(final: float | None, term: float | None, below_min: bool, pass_mark: float) -> str:
    """Akademik başarı durumu; değerlendirme durumundan (Eksik/Hakemde/Tamam) ayrı gösterilir."""
    if final is None:
        return "Belirsiz"
    if below_min:
        return "Kaldı (final barajı)"
    if term is not None:
        return "Geçti" if term >= pass_mark else "Kaldı"
    return "Geçti (vize bekleniyor)" if final >= pass_mark else "Kaldı (vize bekleniyor)"


def plan_external(students: list[dict], internal: dict[int, str], external: list[int],
                  load: Counter | None = None, seed: int | None = None, tries: int = 40) -> tuple[dict, dict]:
    """Bağımsız jüri dağıtımı (yalnızca eksik görevler için).

    students: [{"id": kayıt, "unit": öğrencinin birimi, "have": [atanmış hoca, ...], "need": eksik görev sayısı, "exclude": varsa hariç tutulan hocalar}]
    internal: {hoca: birim} — stüdyonun yürütücüleri (öğrencinin biriminden olanlar onu değerlendiremez)
    external: başka stüdyolardan koordinatörün seçtiği hocalar (stüdyoda yürütücü değiller)
    load: hocaların mevcut bağımsız jüri yükü (kilitli ve atanmış görevler)
    Öncelik: (1) farklı iki dış birimden birer yürütücü, (2) aynı dış birimden iki farklı yürütücü, (3) bir
    yürütücü + başka stüdyodan bir hoca, (4) başka stüdyodan iki hoca. Aynı öğrenciye aynı hoca iki kez verilmez.
    Her öncelik düzeyinde yük, hocalar arasında olabildiğince eşit dağıtılır.
    Dönüş: ({kayıt: [yeni hoca, ...]}, {kayıt: (eksik kalan sayı, neden)})
    """
    rng = random.Random(seed) if seed is not None else random.SystemRandom()
    base = Counter(load or {})
    unit_of = {**{t: u for t, u in internal.items()}, **{t: None for t in external if t not in internal}}
    pool = sorted(unit_of)
    eligible = {s["id"]: [t for t in pool if unit_of[t] != s["unit"] and t not in s.get("exclude", ())]
                for s in students}
    best = None
    for _ in range(tries):
        ld = Counter(base)
        res: dict[int, list[int]] = {}
        order = [s for s in students if s["need"] > 0]
        rng.shuffle(order)
        # Seçeneği az olan öğrenciler önce
        order.sort(key=lambda s: len(eligible[s["id"]]))
        for st in order:
            have = list(st["have"])
            cand = [t for t in eligible[st["id"]] if t not in have]
            picks: list[int] = []
            for _k in range(st["need"]):
                chosen = picks + have
                units = {unit_of[t] for t in chosen if unit_of.get(t) is not None}

                def key(t):
                    ext = unit_of[t] is None
                    same_unit = (not ext) and unit_of[t] in units
                    return (ext, same_unit, ld[t], rng.random())
                options = [t for t in cand if t not in picks]
                if not options:
                    break
                t = min(options, key=key)
                picks.append(t)
                ld[t] += 1
            res[st["id"]] = picks
        cost = (sum(st["need"] - len(res.get(st["id"], [])) for st in order),
                max(ld.values(), default=0) - min((ld[t] for t in pool), default=0),
                sum(v * v for v in ld.values()))
        if best is None or cost < best[0]:
            best = (cost, res)
    res = best[1] if best else {}
    missing = {}
    for st in students:
        got = len(res.get(st["id"], []))
        short = st["need"] - got
        if short > 0:
            avail = eligible[st["id"]]
            if not avail:
                why = ("Öğrencinin biriminin dışında uygun hoca yok. Tek gruplu ya da bütünüyle ortak yürütülen "
                       "stüdyoda başka stüdyolardan iki bağımsız jüri seçin.")
            else:
                why = (f"Yalnızca {len(avail)} uygun hoca var; aynı hoca iki görüş veremez. "
                       "Başka stüdyodan bağımsız jüri ekleyin.")
            missing[st["id"]] = (short, why)
    return res, missing


def assign_external(students: list[tuple[int, int]], group_teachers: dict[int, list[int]],
                    seed: int | None = None, tries: int = 60) -> dict[int, tuple[int, int]]:
    """Geriye uyumluluk: her grubun ayrı birim olduğu, dış hocanın bulunmadığı tam atama.
    Tam atama yapılamazsa ValueError."""
    internal = {t: g for g, ts in group_teachers.items() for t in ts}
    res, missing = plan_external([{"id": sid, "unit": gid, "have": [], "need": 2} for sid, gid in students],
                                 internal, [], seed=seed, tries=tries)
    if missing:
        raise ValueError(next(iter(missing.values()))[1])
    return {k: tuple(v) for k, v in res.items()}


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
    """Her satır bir grup kodu ve o grubun yürütücülerini içerir. Excel'den sekmeyle yapıştırma da olur.

    Hoca şöyle yazılabilir: 'Ad Soyad <eposta@kurum.edu.tr>', 'eposta@kurum.edu.tr', 'Ad Soyad [personel no]'
    ya da yalnızca 'Ad Soyad'. Kimlik e-posta/personel numarasıdır; ad kimlik sayılmaz (bkz. service.resolve_teacher).
    En az bir grup ve her grupta en az bir yürütücü yeterlidir.
    """
    out, seen_g, seen_t = [], set(), set()
    for n, line in enumerate(text.strip().splitlines(), 1):
        if not line.strip():
            continue
        parts = [p.strip() for p in line.replace("\t", ";").split(";") if p.strip()]
        if len(parts) != 2:
            raise ValueError(f"Hoca listesi {n}. satır: 'Grup;Hoca' biçiminde olmalı.")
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
    if not out:
        raise ValueError("En az bir grup ve bir yürütücü yazın.")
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


# Vize sınavı durumu (enrollments.vizeN_absent): 0 katıldı / henüz girilmedi, 1 katılmadı,
# 2 mazeretli, 3 telafiye katıldı, 4 katılım bildirildi ama puan henüz yok.
# Geçmişteki 0 değerinin anlamı puan olup olmadığına göre korunur.
VIZE_STATES = {0: "Henüz girilmedi", 4: "Katıldı", 1: "Vizeye katılmadı",
               2: "Mazeretli (telafi bekleniyor)", 3: "Telafiye katıldı"}


def vize_exam(score: float | None, state) -> dict:
    """Bir vize sınavının geçerli kaydı. value yalnızca geçerli bir puan varsa doludur; ortalama, MiAK, kapanış ve
    raporlar bu değeri kullanır. Puan ile "katılmadı/mazeretli" birlikteyse kayıt çelişkilidir: puan kullanılmaz,
    kayıt kendiliğinden değiştirilmez."""
    try:
        state = int(state or 0)
    except (TypeError, ValueError):
        state = 1
    if state not in VIZE_STATES:
        state = 1
    if state in (1, 2):
        if score is not None:
            return {"value": None, "state": state, "code": "celiskili", "score": score,
                    "text": f"Çelişkili kayıt: {score:g} puan ve “{VIZE_STATES[state]}” birlikte işaretli"}
        return {"value": None, "state": state, "code": "katilmadi" if state == 1 else "mazeretli", "score": None,
                "text": VIZE_STATES[state]}
    if score is None:
        if state == 4:
            return {"value": None, "state": state, "code": "puan_bekliyor", "score": None,
                    "text": "Katıldı, not bekleniyor"}
        return {"value": None, "state": state, "code": "telafi_bekliyor" if state == 3 else "girilmedi",
                "score": None, "text": "Telafi notu girilmedi" if state == 3 else "Girilmedi"}
    return {"value": score, "state": state, "code": "telafi" if state == 3 else "katildi", "score": score,
            "text": VIZE_STATES[state or 4]}


VIZE_CLOSE_REASON = {
    "girilmedi": "girilmedi",
    "puan_bekliyor": "katıldı, not girilmedi",
    "katilmadi": "vizeye katılmadı; not için bölüm kararı (telafi ya da not girişi) bekleniyor",
    "mazeretli": "mazeretli, telafi sınavı bekleniyor",
    "telafi_bekliyor": "telafiye katıldı, telafi notu girilmedi",
    "celiskili": "çelişkili kayıt, puan ile sınav durumu uyuşmuyor",
}


def vize(v1: float | None, v2: float | None, calc: str = CALC_CURRENT) -> float | None:
    """İki vize jürisinin ortalaması. Biri eksikse vize de eksiktir."""
    if v1 is None or v2 is None:
        return None
    return rnd((v1 + v2) / 2, calc)


def term_grade(vz: float | None, final: float | None, vize_weight: float, final_min: float,
               calc: str = CALC_CURRENT) -> dict:
    """Dönem sonu başarı notu (bilgi amaçlı): vize × ağırlık + final × (100 − ağırlık).

    Finalde asgari not (baraj) altında kalan öğrenci, ortalamadan bağımsız olarak başarısız sayılır.
    """
    if vz is None or final is None:
        return {"grade": None, "below_min": False}
    g = rnd(vz * vize_weight / 100 + final * (100 - vize_weight) / 100, calc)
    return {"grade": g, "below_min": final < final_min}
