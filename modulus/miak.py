"""MiAK-MAK Akreditasyon Koşulları (2025), madde 2.4: mezunun kazanması gereken bilgi, beceri ve yetkinlikler.

Adlar ve düzeyler (Anlama / Beceri) MiAK belgesinden alınmıştır. Kodlar (I.1, IV.7 …) MiAK'a değil MODULUS'a
aittir; yalnızca kısa gösterim içindir.

Rapor mantığı (madde 2.4: "Program, öğrencilerin bu ölçütleri sağlayıp sağlamadığını değerlendirir ve
sonuçlarını belgeler."):
  * Her stüdyo ölçütü bir ya da birkaç MiAK yeterliliğine eşlenir. MiAK her ders için en az 1, en çok 5
    yeterlilik işaretlenmesini bekler.
  * Notu kesinleşen her projede, ölçütün üç görüşteki düzeylerinin ortalaması alınır.
  * Öğrencinin yeterlilik düzeyi = o yeterliliğe eşlenen ölçütlerin ortalaması.
  * Düzeyi 2 (asgari yeterli) ve üstü olan öğrenci o yeterliliği "sağladı" sayılır.
  * Sağlayanların oranı programın belirlediği hedefle (varsayılan %80) karşılaştırılır.
"""
from __future__ import annotations

from statistics import mean

ANLAMA, BECERI = "Anlama", "Beceri"

AREAS = [
    ("I", "Mimarlık - Tasarım / Yaratıcı Düşünme", [
        ("Eleştirel Düşünme", BECERI), ("İletişim", BECERI), ("Araştırma", BECERI), ("Tasarlama", BECERI)]),
    ("II", "Mimarlık - Tarih / Kuram, Kültür / Sanat", [
        ("Dünya Mimarlığı", ANLAMA), ("Yerel Mimarlık / Kültürel Çeşitlilik", ANLAMA),
        ("Kültürel Miras ve Koruma", ANLAMA)]),
    ("III", "Mimarlık - Çevre / Kent / Toplum", [
        ("Sürdürülebilirlik", BECERI), ("Toplumsal Sorumluluk", ANLAMA), ("Doğa ve İnsan", ANLAMA),
        ("Coğrafi Koşullar", ANLAMA), ("Çoklu Krizler ve Afetler", BECERI)]),
    ("IV", "Mimarlık - Teknoloji", [
        ("Yaşam Güvenliği", ANLAMA), ("Taşıyıcı Sistemler", ANLAMA), ("Yapı Fiziği ve Çevresel Sistemler", ANLAMA),
        ("Bina Kabuğu Sistemleri", ANLAMA), ("Bina Servis Sistemleri", ANLAMA),
        ("Yapı Malzemeleri ve Uygulamaları", ANLAMA), ("Bina Sistemlerinin Bütünleştirilmesi", BECERI)]),
    ("V", "Mimarlık - Meslek Ortamı", [
        ("Program Hazırlama ve Değerlendirme", BECERI), ("Geniş Kapsamlı Proje Geliştirme", BECERI),
        ("Bina Maliyetinin Gözetilmesi", ANLAMA), ("Mimar-İşveren İlişkisi", ANLAMA),
        ("Takım Çalışması ve İşbirliği", BECERI), ("Proje Yönetimi", ANLAMA), ("Uygulama Yönetimi", ANLAMA),
        ("Liderlik", ANLAMA), ("Yasal Haklar ve Sorumluluklar", ANLAMA), ("Meslek Pratiği", ANLAMA),
        ("Meslek Etiği", ANLAMA)]),
]

# kod → {"code", "name", "level", "area", "area_name"}
OUTCOMES: dict[str, dict] = {}
for _area, _area_name, _items in AREAS:
    for _i, (_name, _level) in enumerate(_items, 1):
        _code = f"{_area}.{_i}"
        OUTCOMES[_code] = {"code": _code, "name": _name, "level": _level, "area": _area, "area_name": _area_name}

THRESHOLD = 2  # 0–4 ölçeğinde "asgari yeterli"
DEFAULT_BENCHMARK = 80.0
MAX_PER_COURSE = 5


def label(code: str) -> str:
    o = OUTCOMES.get(code)
    return f"{code} {o['name']}" if o else code


def validate_mapping(mapping, n: int) -> list[list[str]]:
    """Ölçüt başına yeterlilik kodu listesi. Bilinmeyen kod hata verir; eksik ölçütler boş listeyle doldurulur."""
    mapping = list(mapping or [])[:n]
    mapping += [[] for _ in range(n - len(mapping))]
    out = []
    for codes in mapping:
        if isinstance(codes, str):
            codes = [c for c in codes.replace(";", ",").split(",")]
        clean = []
        for c in codes:
            c = str(c).strip().upper()
            if not c:
                continue
            if c not in OUTCOMES:
                raise ValueError(f"'{c}' adlı MiAK yeterliliği yok.")
            if c not in clean:
                clean.append(c)
        out.append(clean)
    return out


def course_codes(crit: dict) -> list[str]:
    """Bir stüdyonun eşlendiği yeterlilikler, MiAK sırasıyla."""
    used = {c for codes in crit.get("miak", []) for c in codes}
    return [c for c in OUTCOMES if c in used]


def mapping_warning(crit: dict) -> str | None:
    n = len(course_codes(crit))
    if n == 0:
        return "Ölçütler henüz MiAK yeterliliklerine eşlenmedi."
    if n > MAX_PER_COURSE:
        return (f"Bu stüdyo {n} yeterliliğe eşlenmiş. MiAK her ders için en fazla {MAX_PER_COURSE} "
                "yeterliliğin işaretlenmesini bekler; en belirleyici olanları bırakın.")
    return None


def per_criterion_levels(item: dict) -> list[float] | None:
    """Notu kesinleşen proje için ölçüt başına üç görüşün ortalama düzeyi."""
    if item["status"] in ("Eksik", "Devamsız"):
        return None
    done = [o["levels"] for o in item["opinions"] if o["levels"]]
    if not done:
        return None
    return [mean(lv[i] for lv in done) for i in range(len(done[0]))]


def student_outcomes(crit: dict, item: dict) -> dict[str, float]:
    per = per_criterion_levels(item)
    if per is None:
        return {}
    acc: dict[str, list[float]] = {}
    for i, codes in enumerate(crit.get("miak", [])):
        for c in codes:
            acc.setdefault(c, []).append(per[i])
    return {c: mean(v) for c, v in acc.items()}


def _summarize(levels: list[float], benchmark: float) -> dict:
    if not levels:
        return {"n": 0, "mean": None, "pct": None, "ok": None}
    pct = round(100 * sum(1 for v in levels if v >= THRESHOLD) / len(levels), 1)
    return {"n": len(levels), "mean": round(mean(levels), 2), "pct": pct, "ok": pct >= benchmark}


def course_report(crit: dict, results: list[dict], benchmark: float = DEFAULT_BENCHMARK) -> dict[str, dict]:
    """{kod: {"n", "mean", "pct", "ok"}} — tek stüdyo için."""
    acc: dict[str, list[float]] = {c: [] for c in course_codes(crit)}
    for it in results:
        for c, v in student_outcomes(crit, it).items():
            acc[c].append(v)
    return {c: _summarize(v, benchmark) for c, v in acc.items()}


def program_report(courses: list[tuple], benchmark: float = DEFAULT_BENCHMARK) -> list[dict]:
    """courses: [(course_row, crit, results), ...]. Her MiAK yeterliliği için bir satır (eşlenmemişler de)."""
    pooled: dict[str, list[float]] = {c: [] for c in OUTCOMES}
    where: dict[str, list[str]] = {c: [] for c in OUTCOMES}
    for course, crit, results in courses:
        for c in course_codes(crit):
            tag = f"Stüdyo {course['studio']}"
            if tag not in where[c]:
                where[c].append(tag)
        for it in results:
            for c, v in student_outcomes(crit, it).items():
                pooled[c].append(v)
    return [{**OUTCOMES[c], "studios": where[c], **_summarize(pooled[c], benchmark)} for c in OUTCOMES]


def matrix(courses: list[tuple]) -> tuple[list[str], list[tuple[str, set[str]]]]:
    """Ders–yeterlilik matrisi (MiAK EK 2). Her stüdyo için en son dönemin eşlemesi kullanılır.

    Dönüş: (kullanılan kodlar, [(stüdyo adı, kod kümesi), ...])
    """
    latest: dict[str, tuple] = {}
    for course, crit, _ in courses:
        key = course["studio"]
        if key not in latest or (course["created_at"], course["id"]) > (latest[key][0]["created_at"], latest[key][0]["id"]):
            latest[key] = (course, crit)
    rows = []
    for key in sorted(latest, key=_roman):
        course, crit = latest[key]
        rows.append((f"Stüdyo {key} · {crit.get('topic', '')}", set(course_codes(crit))))
    used = [c for c in OUTCOMES if any(c in s for _, s in rows)]
    return used, rows


def _roman(s: str) -> tuple:
    vals = {"I": 1, "V": 5, "X": 10}
    if s and all(ch in vals for ch in s):
        total = 0
        for a, b in zip(s, s[1:] + " "):
            total += -vals[a] if b in vals and vals[b] > vals[a] else vals[a]
        return (0, total, s)
    return (1, 0, s)
