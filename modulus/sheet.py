"""Excel mantığında liste girişi: yapıştırılan ya da yüklenen hücre tablosunu kayıt satırlarına çevirir.

Kullanıcı özel karakter, grup kodu ya da biçim hazırlamaz. Bu modül:
  * Excel'den kopyalanan metni (sekmeyle ayrılmış, tırnaklı çok satırlı hücre dahil) hücrelere böler,
  * ilk satırın başlık olup olmadığını ve her sütunun ne olduğunu tahmin eder (başlık adından ya da içerikten),
  * ayrı "Ad" ve "Soyad" sütunlarını birleştirir, boş satırları atar, numaradaki baştaki sıfırları korur,
  * eksik, hatalı ve mükerrer hücreleri işaretler.
Tarayıcıdaki tablo bileşeni (static/sheet.js) bu kuralları sunucudan alır; aynı kurallar testlerle denetlenir.
"""
from __future__ import annotations

import re

# Liste türleri: sıralı alanlar (alan, başlık, zorunlu)
KINDS: dict[str, list[tuple[str, str, bool]]] = {
    "students": [("number", "Öğrenci numarası", True), ("name", "Ad soyad", False)],
    "students_group": [("number", "Öğrenci numarası", True), ("name", "Ad soyad", False), ("group", "Grup", True)],
    "teachers": [("name", "Ad soyad", True), ("email", "Kurumsal e-posta", False)],
    "teachers_group": [("group", "Grup", True), ("name", "Ad soyad", True), ("email", "Kurumsal e-posta", False)],
    "accounts": [("name", "Ad soyad", True), ("email", "Kurumsal e-posta", False), ("staff_no", "Personel no", False)],
}
ROLE_LABELS = {"number": "Öğrenci numarası", "name": "Ad soyad", "first": "Ad", "last": "Soyad",
               "email": "Kurumsal e-posta", "staff_no": "Personel no", "group": "Grup", "skip": "Kullanma"}
MAX_ROWS = 2000

_TR = str.maketrans({"İ": "i", "I": "ı", "Ş": "ş", "Ğ": "ğ", "Ü": "ü", "Ö": "ö", "Ç": "ç"})
HEADERS = {
    "number": {"öğrenci no", "öğrenci numarası", "ogrenci no", "ogrenci numarasi", "numara", "no", "öğr no",
               "öğrenci num", "student no", "student id", "okul no", "okul numarası"},
    "name": {"ad soyad", "adı soyadı", "ad soyadı", "adı soyad", "ad-soyad", "adsoyad", "isim soyisim",
             "ad ve soyad", "öğrenci adı", "öğrenci adı soyadı", "öğretim üyesi", "öğretim elemanı",
             "yürütücü", "hoca", "name", "full name", "isim", "ünvan ad soyad", "unvan ad soyad", "adı soyadı unvanı"},
    "first": {"ad", "adı", "first name", "ilk ad"},
    "last": {"soyad", "soyadı", "surname", "last name", "soy ad"},
    "email": {"e-posta", "eposta", "e posta", "email", "e-mail", "mail", "kurumsal e-posta", "kurumsal eposta",
              "e-posta adresi", "eposta adresi"},
    "staff_no": {"personel no", "personel numarası", "sicil no", "sicil", "sicil numarası", "personel"},
    "group": {"grup", "grup kodu", "grubu", "group", "şube", "proje grubu"},
}
NUMBER_RE = re.compile(r"[\w-]{1,32}")
EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
STAFF_RE = re.compile(r"[A-Za-z0-9._-]{2,32}")
# Hoca tablolarında e-posta sütununa var olan hesabın kullanıcı adı da yazılabilir (o hesap bağlanır).
USERNAME_RE = re.compile(r"[a-z0-9][a-z0-9._-]{1,60}")


def norm(s: str) -> str:
    return " ".join(str(s).translate(_TR).lower().replace("_", " ").replace(":", " ").replace(".", " ").split())


def clean(v) -> str:
    """Hücre değeri: boşluklar sadeleşir; Excel'in metin işareti (') ve sayı kalıntısı (.0) atılır."""
    s = " ".join(str(v if v is not None else "").replace("\u00a0", " ").split())
    if s.startswith("'"):
        s = s[1:]
    return s


def parse_text(text: str) -> list[list[str]]:
    """Excel/Numbers/Google E-Tablolar'dan kopyalanan metin: satırlar yeni satırla, hücreler sekmeyle ayrılır.
    Sekme yoksa ve satırlarda noktalı virgül varsa (CSV kopyası) ona göre bölünür. Tırnaklı hücre çok satırlı olabilir."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if "\t" not in text:
        sep = ";" if ";" in text else None
    else:
        sep = "\t"
    rows, row, cell, i, quoted = [], [], [], 0, False
    if sep is None:
        return [[ln] for ln in text.split("\n")]
    while i < len(text):
        ch = text[i]
        if quoted:
            if ch == '"' and text[i + 1:i + 2] == '"':
                cell.append('"')
                i += 1
            elif ch == '"':
                quoted = False
            else:
                cell.append(ch)
        elif ch == '"' and not cell:
            quoted = True
        elif ch == sep:
            row.append("".join(cell))
            cell = []
        elif ch == "\n":
            row.append("".join(cell))
            rows.append(row)
            row, cell = [], []
        else:
            cell.append(ch)
        i += 1
    if cell or row:
        row.append("".join(cell))
        rows.append(row)
    return rows


SKIP_HEADERS = {"sıra", "sıra no", "sira no", "#", "s no", "sn"}


def _header_role(cell: str) -> str | None:
    n = norm(cell)
    if not n:
        return None
    if n in SKIP_HEADERS:
        return "skip"
    for role, words in HEADERS.items():
        if n in {norm(w) for w in words}:
            return role
    # "Öğrenci Numarası (zorunlu)" gibi uzun başlıklar
    for role, keys in (("email", ("posta", "mail")), ("number", ("numara", "öğrenci no")), ("staff_no", ("personel", "sicil")),
                       ("last", ("soyad",)), ("group", ("grup",))):
        if any(k in n for k in keys) and not (role == "last" and n.startswith("ad")):
            return role
    if "ad" in n.split() and "soyad" in n:
        return "name"
    return None


def _looks_number(v: str) -> bool:
    return bool(re.fullmatch(r"\d{4,}", v))


def _looks_group(v: str) -> bool:
    return 0 < len(v) <= 3 and v.replace("-", "").isalnum() and not v.isdigit() or v.isdigit() and len(v) <= 2


def strip_empty(grid: list[list]) -> list[list[str]]:
    rows = [[clean(c) for c in r] for r in grid[:MAX_ROWS + 1]]
    rows = [r for r in rows if any(r)]
    width = max((len(r) for r in rows), default=0)
    rows = [r + [""] * (width - len(r)) for r in rows]
    keep = [j for j in range(width) if any(r[j] for r in rows)]
    return [[r[j] for j in keep] for r in rows]


def guess(grid: list[list[str]], kind: str) -> dict:
    """{'header': ilk satır başlık mı, 'roles': her sütunun rolü}. grid: strip_empty sonrası."""
    fields = [f for f, _, _ in KINDS[kind]]
    if not grid:
        return {"header": False, "roles": []}
    width = len(grid[0])
    head = [_header_role(c) for c in grid[0]]
    known = sum(1 for r in head if r and r != "skip")
    header = known >= 1 and sum(1 for r in head if r) >= max(1, (width + 1) // 2)
    body = grid[1:] if header else grid
    roles: list[str] = []
    if header:
        for r in head:
            if r in fields or r in ("first", "last") and "name" in fields:
                roles.append(r if r not in roles or r in ("skip",) else "skip")
            else:
                roles.append("skip")
        # Başlığı tanınmayan sütunlar içerikten tahmin edilir
        unknown = [j for j, r in enumerate(head) if r is None]
    else:
        roles = ["skip"] * width
        unknown = list(range(width))
    taken = set(roles)

    def col(j):
        return [r[j] for r in body if r[j]]

    def share(j, pred):
        vals = col(j)
        return sum(1 for v in vals if pred(v)) / len(vals) if vals else 0

    for role, pred in (("email", lambda v: "@" in v), ("number", _looks_number)):
        if role in fields and role not in taken:
            best = max(unknown, key=lambda j: share(j, pred), default=None)
            if best is not None and share(best, pred) >= .6:
                roles[best] = role
                taken.add(role)
                unknown.remove(best)
    if "group" in fields and "group" not in taken:
        cands = [j for j in unknown if share(j, _looks_group) >= .8]
        if cands:
            roles[cands[-1]] = "group"
            taken.add("group")
            unknown.remove(cands[-1])
    text_cols = [j for j in unknown if share(j, lambda v: not _looks_number(v) and "@" not in v) >= .6]
    if "name" in fields and not taken & {"name", "first", "last"}:
        if len(text_cols) >= 2 and not header and all(len(v.split()) == 1 for j in text_cols[:2] for v in col(j)):
            roles[text_cols[0]], roles[text_cols[1]] = "first", "last"  # ayrı ad ve soyad sütunları
        elif text_cols:
            roles[text_cols[0]] = "name"
    elif "name" in fields and "first" in taken and "last" not in taken and text_cols:
        roles[text_cols[0]] = "last"
    if "staff_no" in fields and "staff_no" not in taken:
        rest = [j for j in unknown if roles[j] == "skip" and share(j, lambda v: bool(STAFF_RE.fullmatch(v))) >= .8]
        if rest:
            roles[rest[0]] = "staff_no"
    return {"header": header, "roles": roles}


def apply(grid: list[list[str]], roles: list[str], header: bool, kind: str) -> list[dict]:
    """Eşleştirmeye göre kayıt satırları. Ad ve soyad sütunları birleşir; tamamen boş satır atılır.
    Grup sütunu boşsa üstteki satırın grubu kullanılır (Excel'de birleştirilmiş hücre gibi)."""
    fields = [f for f, _, _ in KINDS[kind]]
    out, last_group = [], ""
    for r in grid[1 if header else 0:]:
        rec = {f: "" for f in fields}
        first = last = ""
        for j, role in enumerate(roles):
            v = r[j] if j < len(r) else ""
            if role == "first":
                first = v
            elif role == "last":
                last = v
            elif role in rec and v:
                rec[role] = (rec[role] + " " + v).strip() if role == "name" else v
        if first or last:
            rec["name"] = " ".join(x for x in (first, rec.get("name", ""), last) if x)
        if not any(rec.values()):
            continue
        if "group" in rec:
            if rec["group"]:
                last_group = rec["group"]
            elif any(v for k, v in rec.items() if k != "group"):
                rec["group"] = last_group
        if rec.get("number", "").endswith(".0") and rec["number"][:-2].isdigit():
            rec["number"] = rec["number"][:-2]
        out.append(rec)
    return out


def validate(rows: list[dict], kind: str, groups: set[str] | None = None) -> list[dict]:
    """Her satır için {'errors': {alan: ileti}}. Mükerrer satırlar iki tarafta da işaretlenir."""
    spec = KINDS[kind]
    res = [{"errors": {}} for _ in rows]
    seen: dict[tuple[str, str], int] = {}
    gmap = {g.casefold(): g for g in groups} if groups is not None else None
    for i, r in enumerate(rows):
        if r.get("remove"):
            continue
        err = res[i]["errors"]
        for f, label, req in spec:
            v = (r.get(f) or "").strip()
            if req and not v:
                err[f] = f"{label} boş"
        no = (r.get("number") or "").strip()
        if no and not NUMBER_RE.fullmatch(no):
            err["number"] = "Numara yalnızca harf, rakam ve tire içerebilir (en çok 32)"
        em = (r.get("email") or "").strip()
        if em and not EMAIL_RE.fullmatch(em) and not (kind.startswith("teachers") and USERNAME_RE.fullmatch(em.lower())):
            err["email"] = "E-posta geçersiz" + (" (ya da kayıtlı bir kullanıcı adı yazın)" if kind.startswith("teachers") else "")
        sn = (r.get("staff_no") or "").strip()
        if sn and not STAFF_RE.fullmatch(sn):
            err["staff_no"] = "Personel no geçersiz"
        if len((r.get("name") or "")) > 100:
            err["name"] = "Ad soyad 100 karakterden uzun"
        g = (r.get("group") or "").strip()
        if g and gmap is not None and g.casefold() not in gmap:
            err["group"] = f"'{g}' adlı grup yok"
        if kind.startswith("teachers") and not em and len((r.get("name") or "").strip()) < 3 and "name" not in err:
            err["name"] = "Ad soyad yazın"
        for key_field in ("number", "email", "staff_no"):
            v = (r.get(key_field) or "").strip().casefold()
            if not v:
                continue
            k = (key_field, v)
            if k in seen:
                j = seen[k]
                msg = "Listede iki kez var"
                res[i]["errors"].setdefault(key_field, msg)
                res[j]["errors"].setdefault(key_field, msg)
            else:
                seen[k] = i
    return res


def from_grid(grid: list[list], kind: str, roles: list[str] | None = None, header: bool | None = None) -> dict:
    """Ham hücrelerden tam sonuç: temizlenmiş tablo, tahmin edilen (ya da verilen) eşleştirme ve satırlar."""
    if kind not in KINDS:
        raise ValueError("Liste türü geçersiz.")
    g = strip_empty(grid)
    if len(g) > MAX_ROWS:
        raise ValueError(f"Tek seferde en çok {MAX_ROWS} satır aktarılabilir.")
    auto = guess(g, kind)
    width = len(g[0]) if g else 0
    if roles is None or len(roles) != width or any(r not in ROLE_LABELS for r in roles):
        roles = auto["roles"]
    if header is None:
        header = auto["header"]
    return {"grid": g, "header": header, "roles": roles, "auto": auto, "rows": apply(g, roles, header, kind),
            "fields": KINDS[kind], "role_labels": ROLE_LABELS}
