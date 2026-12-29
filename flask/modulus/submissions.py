"""Öğrenci hesabı, teslim tarihleri ve dijital proje teslimi (v0.8).

Kurallar
- Öğrenci hesabı ``students`` satırıdır; numara kimliktir ve bütün eğitim hayatı boyunca aynı kalır. Stüdyo-dönem
  kaydı (``enrollments``) hesaptan bağımsızdır: yeni dönemde başka bir yürütücü öğrenciyi eklediğinde aynı satıra
  yeni bir kayıt bağlanır, dört boş teslim alanı bu kayıtla birlikte doğar. Eski kayıtlar ve dosyalar korunur.
- Hesap ayrıca açılmaz: öğrenci listeye eklendiği anda vardır. İlk giriş yöntemi yöneticinin ayarıdır:
  'ad' (öğrencinin adı soyadı geçici şifredir) ya da 'gecici' (sistemin ürettiği geçici şifre). İki durumda da
  ilk girişte öğrenci kendi şifresini belirler. Kayıtlı öğrencinin şifresi listeye yeniden eklenince değişmez.
- Teslim penceresi: açılış tarihi ile son teslim zamanı arası (Türkiye saati). Bireysel ek süre son teslimi
  yalnızca o öğrenci için uzatır. Kapanan dönemde hiçbir teslim alanı açılmaz. Teslim yapılmaması devamsızlık ya da
  not üretmez.
"""
from __future__ import annotations

import re
import secrets
import sqlite3
import unicodedata
from datetime import datetime


from . import storage
from .db import log

KINDS = {"vize1": "1. Vize", "vize2": "2. Vize", "final": "Final", "surec": "Süreç dosyası"}
FILE_TAGS = {"vize1": "Vize1", "vize2": "Vize2", "final": "Final", "surec": "Surec"}
# Bağımsız değerlendirici ve hakemin göreviyle ilgili dosyalar (final değerlendirmesi).
BLIND_KINDS = ("final", "surec")
PW_MODES = {"ad": "Öğrencinin adı soyadı (pilot için)", "gecici": "Sistemin ürettiği geçici şifre (önerilen)"}
DEFAULT_MAX_MB = 100
MIN_PW = 8
OWN_HASH = "pbkdf2:sha256:600000"
# Rastgele geçici şifre yüksek entropilidir ve ilk girişte değiştirilir; toplu üretim hızlı olsun diye daha az tur.
TEMP_HASH = "pbkdf2:sha256:100000"
_TEMP_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


# ------------------------------------------------------------------ ayarlar
def setting(d: sqlite3.Connection, key: str, default: str) -> str:
    r = d.execute("select value from meta where key=?", (key,)).fetchone()
    return r[0] if r and r[0] is not None else default


def pw_mode(d) -> str:
    v = setting(d, "ogrenci_ilk_giris", "ad")
    return v if v in PW_MODES else "ad"


def max_mb(d) -> int:
    try:
        v = int(float(setting(d, "teslim_max_mb", str(DEFAULT_MAX_MB))))
    except ValueError:
        v = DEFAULT_MAX_MB
    return max(1, min(v, 2048))


def save_settings(d, mode: str, mb, actor: int) -> None:
    if mode not in PW_MODES:
        raise ValueError("İlk giriş yöntemi geçersiz.")
    try:
        mb = int(str(mb).strip())
    except ValueError:
        raise ValueError("Dosya sınırı 1–2048 MB arasında bir tam sayı olmalı.") from None
    if not 1 <= mb <= 2048:
        raise ValueError("Dosya sınırı 1–2048 MB arasında bir tam sayı olmalı.")
    old = (pw_mode(d), max_mb(d))
    d.execute("insert or replace into meta values('ogrenci_ilk_giris', ?)", (mode,))
    d.execute("insert or replace into meta values('teslim_max_mb', ?)", (str(mb),))
    if old != (mode, mb):
        log(d, actor, "öğrenci teslim ayarları", f"ilk giriş: {old[0]} → {mode}; dosya sınırı: {old[1]} → {mb} MB")


# ------------------------------------------------------------------ şifre
_TR_LOWER = str.maketrans({"İ": "i", "I": "ı"})
_ASCII = str.maketrans("çğıöşüâîûÇĞİÖŞÜÂÎÛ", "cgiosuaiuCGIOSUAIU")


def name_key(s: str) -> str:
    """Türkçe büyük/küçük harf kuralıyla, boşluksuz: 'AHMET YILMAZ' = 'ahmet yılmaz'."""
    s = unicodedata.normalize("NFC", s or "").translate(_TR_LOWER).lower()
    return "".join(s.split())


def ascii_key(s: str) -> str:
    """Türkçe karakteri olmayan klavyeyle yazılan ad: 'Ahmet Yilmaz' = 'Ahmet Yılmaz'."""
    return name_key(s).translate(_ASCII)


def name_matches(typed: str, name: str) -> bool:
    if not name or len(name_key(name)) < 3:
        return False
    same = lambda a, b: secrets.compare_digest(a.encode("utf-8"), b.encode("utf-8"))  # str yalnızca ASCII kabul eder
    return same(name_key(typed), name_key(name)) or same(ascii_key(typed), ascii_key(name))


def check_password(d, st: sqlite3.Row, pw: str) -> bool:
    """Öğrencinin şifresi doğru mu. Şifresi hiç belirlenmemişse ilk giriş yöntemine göre ad soyad kabul edilir."""
    from werkzeug.security import check_password_hash, generate_password_hash  # Django Werkzeug olmadan içe aktarır
    if st["pw_hash"]:
        return check_password_hash(st["pw_hash"], pw or "")
    return pw_mode(d) == "ad" and name_matches(pw or "", st["name"])


def first_login_hint(d, st: sqlite3.Row) -> str:
    if st["pw_hash"]:
        return ""
    if pw_mode(d) == "ad" and st["name"]:
        return "İlk girişte şifreniz kayıttaki bütün adınız ve soyadınızdır (ör. Ayşe Nur Yılmaz); boşluk, büyük/küçük harf ve Türkçe karakter fark etmez."
    return "Geçici şifrenizi yürütücünüzden alın."


def set_own_password(d, st: sqlite3.Row, new: str, again: str) -> None:
    from werkzeug.security import check_password_hash, generate_password_hash  # Django Werkzeug olmadan içe aktarır
    if len(new or "") < MIN_PW or new != again:
        raise ValueError(f"Yeni şifre en az {MIN_PW} karakter olmalı ve iki kez aynı yazılmalı.")
    if name_key(new) in (name_key(st["name"]), name_key(st["number"])) or ascii_key(new) == ascii_key(st["name"]):
        raise ValueError("Yeni şifre adınız ya da öğrenci numaranız olamaz.")
    if st["pw_hash"] and check_password_hash(st["pw_hash"], new):
        raise ValueError("Yeni şifre eskisiyle aynı olamaz.")
    d.execute("update students set pw_hash=?, must_change=0, version=version+1, pw_set_at=? where id=?",
              (generate_password_hash(new, method=OWN_HASH), storage.stamp(), st["id"]))


def new_temp_password() -> str:
    pick = lambda n: "".join(secrets.choice(_TEMP_ALPHABET) for _ in range(n))
    return f"{pick(4)}-{pick(4)}"


def issue_temp(d, sid: int, actor: int, why: str = "geçici şifre oluşturuldu") -> str:
    from werkzeug.security import check_password_hash, generate_password_hash  # Django Werkzeug olmadan içe aktarır
    pw = new_temp_password()
    d.execute("update students set pw_hash=?, must_change=1, version=version+1 where id=?",
              (generate_password_hash(pw, method=TEMP_HASH), sid))
    n = d.execute("select number from students where id=?", (sid,)).fetchone()
    log(d, actor, "öğrenci " + why, n["number"] if n else str(sid))
    return pw


def issue_missing(d, course_id: int, group_id: int | None, actor: int, only_new: bool = True) -> list[tuple]:
    """Geçici şifre listesi: (ad, numara, şifre). only_new: şifresi hiç belirlenmemiş öğrenciler (güvenli kipte yeni
    eklenenler). Aksi hâlde henüz kendi şifresini belirlememiş (ilk girişi bekleyen) bütün öğrenciler."""
    sql = ("select s.id, s.number, s.name from active_enrollments e join students s on s.id=e.student_id "
           "where e.course_id=? and s.active=1 and s.must_change=1")
    args: list = [course_id]
    if only_new:
        sql += " and s.pw_hash is null"
    if group_id is not None:
        sql += " and e.group_id=?"
        args.append(group_id)
    out = []
    for r in d.execute(sql + " order by s.number", args).fetchall():
        out.append((r["name"] or "–", r["number"], issue_temp(d, r["id"], actor)))
    return out


def auto_issue(d, numbers, actor: int) -> list[tuple]:
    """Güvenli kipte listeye az önce eklenen öğrencilerden şifresi hiç belirlenmemiş olanlara geçici şifre üretir.
    Ad kipinde boş döner. Kendi şifresi olan (ör. önceki dönemden gelen) öğrencinin şifresine dokunulmaz."""
    if pw_mode(d) != "gecici":
        return []
    out = []
    for no in dict.fromkeys(n for n in numbers if n):
        r = d.execute("select id, number, name from students where number=? and pw_hash is null and active=1",
                      (no,)).fetchone()
        if r:
            out.append((r["name"] or "–", r["number"], issue_temp(d, r["id"], actor)))
    return out


def can_manage_student(d, user_id: int, sid: int, studios: set[str], is_admin: bool) -> bool:
    """Yönetici herkes; koordinatör kendi stüdyosundaki; yürütücü kendi grubundaki öğrenciler."""
    if is_admin:
        return True
    if studios and d.execute("select 1 from active_enrollments e join courses c on c.id=e.course_id where e.student_id=? "
                             f"and c.studio in ({','.join('?' * len(studios))}) limit 1",
                             (sid, *studios)).fetchone():
        return True
    return bool(d.execute("select 1 from active_enrollments e join group_teachers gt on gt.group_id=e.group_id "
                          "where e.student_id=? and gt.user_id=? limit 1", (sid, user_id)).fetchone())


# ------------------------------------------------------------------ tarih biçimleri
def parse_local(value: str, date_only: bool = False) -> str:
    """Formdan gelen tarih: 'YYYY-MM-DD' ya da 'YYYY-MM-DDTHH:MM' → aynı biçimde doğrulanmış metin ('' boş)."""
    value = (value or "").strip().replace(" ", "T")
    if not value:
        return ""
    fmt = "%Y-%m-%d" if date_only else "%Y-%m-%dT%H:%M"
    try:
        return datetime.strptime(value[:10] if date_only else value[:16], fmt).strftime(fmt)
    except ValueError:
        raise ValueError(f"Tarih anlaşılamadı: {value}") from None


def to_dt(value: str) -> datetime | None:
    if not value:
        return None
    if len(value) == 10:
        return datetime.strptime(value, "%Y-%m-%d")
    return datetime.strptime(value[:16].replace(" ", "T"), "%Y-%m-%dT%H:%M")


def show(value: str | None) -> str:
    """'2027-01-10T17:00' → '10.01.2027 17:00'; '2026-10-15' → '15.10.2026'."""
    if not value:
        return "–"
    dt = to_dt(value) if "T" in value or len(value) == 10 else datetime.strptime(value[:19], "%Y-%m-%d %H:%M:%S")
    return dt.strftime("%d.%m.%Y") if len(value) == 10 else dt.strftime("%d.%m.%Y %H:%M")


# ------------------------------------------------------------------ teslim tarihleri
def deadlines(d, course_id: int) -> dict[str, sqlite3.Row]:
    return {r["kind"]: r for r in d.execute("select * from deadlines where course_id=?", (course_id,))}


def save_deadlines(d, course: sqlite3.Row, values: dict[str, tuple[str, str]], actor: int) -> int:
    """values: {tür: (açılış tarihi, son teslim)}. Dönüş: değişen tür sayısı. Uzatma ve değişiklikler kayda geçer."""
    if course["closed"]:
        raise ValueError("Dönem kapandı; teslim tarihleri değiştirilemez.")
    old = deadlines(d, course["id"])
    changed = 0
    for kind in KINDS:
        if kind not in values:
            continue
        opens = parse_local(values[kind][0], date_only=True)
        due = parse_local(values[kind][1])
        if opens and not due:
            raise ValueError(f"{KINDS[kind]}: son teslim tarihini ve saatini de seçin.")
        if opens and due and to_dt(opens) > to_dt(due):
            raise ValueError(f"{KINDS[kind]}: açılış tarihi son teslim tarihinden sonra olamaz.")
        prev = old.get(kind)
        before = (prev["opens_at"], prev["due_at"]) if prev else ("", "")
        if before == (opens, due):
            continue
        d.execute("insert or replace into deadlines(course_id,kind,opens_at,due_at,updated_by,updated_at) "
                  "values(?,?,?,?,?,?)", (course["id"], kind, opens, due, actor, storage.stamp()))
        what = "süre uzatıldı" if before[1] and due and to_dt(due) > to_dt(before[1]) else "teslim tarihi"
        log(d, actor, what, f"{course['term']} Stüdyo {course['studio']} · {KINDS[kind]}: "
                            f"{show(before[0])}–{show(before[1])} → {show(opens)}–{show(due)}")
        changed += 1
    return changed


def extensions(d, eids) -> dict[tuple[int, str], sqlite3.Row]:
    eids = list(eids)
    if not eids:
        return {}
    marks = ",".join("?" * len(eids))
    return {(r["enrollment_id"], r["kind"]): r for r in d.execute(
        f"select x.*, u.name as by_name from extensions x left join users u on u.id=x.user_id "
        f"where x.enrollment_id in ({marks})", eids)}


def grant_extension(d, course: sqlite3.Row, eid: int, kind: str, due: str, reason: str, actor: int) -> None:
    if course["closed"]:
        raise ValueError("Dönem kapandı; ek süre verilemez.")
    if kind not in KINDS:
        raise ValueError("Teslim türü geçersiz.")
    reason = " ".join((reason or "").split())[:300]
    due = parse_local(due)
    st = d.execute("select s.number from active_enrollments e join students s on s.id=e.student_id where e.id=? "
                   "and e.course_id=?", (eid, course["id"])).fetchone()
    if not st:
        raise ValueError("Kayıt bulunamadı.")
    if not due:
        d.execute("delete from extensions where enrollment_id=? and kind=?", (eid, kind))
        log(d, actor, "bireysel ek süre kaldırıldı", f"{course['id']} {st['number']} {KINDS[kind]}")
        return
    if len(reason) < 5:
        raise ValueError("Ek süre için gerekçe yazın.")
    base = deadlines(d, course["id"]).get(kind)
    if not base or not base["due_at"]:
        raise ValueError("Önce koordinatörün bu teslim için tarih belirlemesi gerekir.")
    if to_dt(due) <= to_dt(base["due_at"]):
        raise ValueError(f"Ek süre stüdyonun son teslim zamanından ({show(base['due_at'])}) sonra olmalı.")
    d.execute("insert or replace into extensions(enrollment_id,kind,due_at,reason,user_id,at) values(?,?,?,?,?,?)",
              (eid, kind, due, reason, actor, storage.stamp()))
    log(d, actor, "bireysel ek süre", f"{course['id']} {st['number']} {KINDS[kind]} → {show(due)}: {reason}")


def window(course, kind: str, dl: sqlite3.Row | None, ext: sqlite3.Row | None, at: datetime | None = None) -> dict:
    """Teslim alanının durumu. state: acik, bekliyor, doldu, belirsiz, kapali."""
    at = at or storage.now()
    due = ext["due_at"] if ext else (dl["due_at"] if dl else "")
    opens = dl["opens_at"] if dl else ""
    out = {"opens": opens, "due": due, "base_due": dl["due_at"] if dl else "", "ext": ext}
    if course["closed"]:
        return {**out, "state": "kapali", "text": "Dönem kapandı"}
    if not dl or not dl["due_at"]:
        return {**out, "state": "belirsiz", "text": "Tarih belirlenmedi"}
    if opens and at < to_dt(opens):
        return {**out, "state": "bekliyor", "text": f"{show(opens)} tarihinde açılır"}
    if at > to_dt(due):
        return {**out, "state": "doldu", "text": "Süre doldu"}
    return {**out, "state": "acik", "text": "Açık"}


def current_kind(dls: dict) -> str:
    """Yürütücü özetinde gösterilecek teslim: açılmış olanlardan sonuncusu; hiçbiri açılmadıysa 1. vize."""
    at, pick = storage.now(), "vize1"
    for kind in KINDS:
        dl = dls.get(kind)
        if dl and dl["due_at"] and (not dl["opens_at"] or to_dt(dl["opens_at"]) <= at):
            pick = kind
    return pick


# ------------------------------------------------------------------ dosya adları
def _ascii(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").translate(_ASCII)).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")


def term_slug(term: str) -> str:
    """'2026–2027 Güz' → '2026_Guz'; tanınmayan biçimler sadeleştirilir."""
    year = re.search(r"(19|20)\d\d", term or "")
    low = name_key(term)
    season = next((v for k, v in (("güz", "Guz"), ("bahar", "Bahar"), ("yaz", "Yaz")) if k in low), "")
    if year and season:
        return f"{year.group(0)}_{season}"
    return _ascii(term) or "Donem"


def studio_tag(studio: str) -> str:
    from .balance import EXTRA
    from .miak import _roman
    if studio in EXTRA:
        return studio
    r = _roman(studio)
    return f"STD{r[1]}" if r[0] == 0 else "STD" + (_ascii(studio) or "X")


def download_name(term: str, studio: str, group: str, number: str, kind: str) -> str:
    """Öğrenciden özel ad istenmez: '2026_Guz_STD3_B_231405012_Final.pdf'."""
    return f"{term_slug(term)}_{studio_tag(studio)}_{_ascii(group) or 'G'}_{_ascii(number)}_{FILE_TAGS[kind]}.pdf"


def blind_name(code: str, kind: str) -> str:
    """Yalnızca sistemin ürettiği kodu dosya adına taşı."""
    safe = code if re.fullmatch(r"K-[0-9]{3,}", code or "") else "Proje"
    return f"{safe}_{FILE_TAGS[kind]}.pdf"


# ------------------------------------------------------------------ okuma
def for_enrollments(d, eids) -> dict[int, dict[str, sqlite3.Row]]:
    eids = list(eids)
    out: dict[int, dict[str, sqlite3.Row]] = {}
    for i in range(0, len(eids), 500):
        part = eids[i:i + 500]
        for r in d.execute(f"select * from submissions where enrollment_id in ({','.join('?' * len(part))})", part):
            out.setdefault(r["enrollment_id"], {})[r["kind"]] = r
    return out


def enrollment_info(d, eid: int) -> sqlite3.Row | None:
    return d.execute("select e.*, s.number, s.name as student_name, g.code as group_code, c.term, c.studio, "
                     "c.closed from active_enrollments e join students s on s.id=e.student_id join groups g on "
                     "g.id=e.group_id join courses c on c.id=e.course_id where e.id=?", (eid,)).fetchone()


def teachers_of(d, group_id: int) -> list[str]:
    return [r[0] for r in d.execute("select u.name from group_teachers gt join users u on u.id=gt.user_id "
                                    "where gt.group_id=? order by u.name", (group_id,))]


def student_enrollments(d, sid: int) -> list[dict]:
    """Öğrencinin bütün stüdyo-dönem kayıtları, en yeniden eskiye."""
    rows = d.execute("select e.*, c.term, c.studio, c.closed, c.created_at, c.criteria, g.code as group_code "
                     "from active_enrollments e join courses c on c.id=e.course_id join groups g on g.id=e.group_id "
                     "where e.student_id=? order by c.created_at desc, c.id desc", (sid,)).fetchall()
    subs = for_enrollments(d, [r["id"] for r in rows])
    out = []
    for r in rows:
        out.append({"e": r, "teachers": teachers_of(d, r["group_id"]), "subs": subs.get(r["id"], {})})
    return out


def slots(d, item: dict, at=None) -> list[dict]:
    """Öğrenci ekranının dört satırı: tür, son teslim, durum, dosya."""
    e = item["e"]
    dls = deadlines(d, e["course_id"])
    exts = extensions(d, [e["id"]])
    out = []
    for kind, label in KINDS.items():
        w = window(e, kind, dls.get(kind), exts.get((e["id"], kind)), at)
        out.append({"kind": kind, "label": label, "w": w, "sub": item["subs"].get(kind)})
    return out


def write_log(d, *, eid=None, kind="", sid=None, uid=None, action, detail="", size=None, sha="", ip=""):
    d.execute("insert into submission_log(at,enrollment_id,kind,student_id,user_id,action,detail,size,sha256,ip) "
              "values(?,?,?,?,?,?,?,?,?,?)", (storage.stamp(), eid, kind, sid, uid, action, detail[:500], size,
                                              sha, ip[:60]))


def record(d, e: sqlite3.Row, kind: str, saved: dict, original: str, late: bool) -> str | None:
    """Kaydedilmiş dosyayı veritabanına bağlar. Çağıran 'begin immediate' içinde olmalı.
    Dönüş: değiştirilen eski dosyanın yolu (çağıran, işlem kaydedildikten sonra siler) ya da None."""
    old = d.execute("select stored from submissions where enrollment_id=? and kind=?", (e["id"], kind)).fetchone()
    d.execute("insert into submissions(enrollment_id,course_id,student_id,kind,stored,size,sha256,original,"
              "uploaded_at,late) values(?,?,?,?,?,?,?,?,?,?) on conflict(enrollment_id,kind) do update set "
              "stored=excluded.stored, size=excluded.size, sha256=excluded.sha256, original=excluded.original, "
              "uploaded_at=excluded.uploaded_at, late=excluded.late, version=submissions.version+1",
              (e["id"], e["course_id"], e["student_id"], kind, saved["key"], saved["size"], saved["sha256"],
               (original or "")[:200], storage.stamp(), 1 if late else 0))
    return old["stored"] if old else None


def totals(d) -> dict:
    r = d.execute("select count(*), coalesce(sum(size),0) from submissions").fetchone()
    f = d.execute("select count(*), coalesce(sum(size),0) from files").fetchone()
    return {"submissions": r[0], "sub_bytes": r[1], "files": f[0], "file_bytes": f[1],
            "count": r[0] + f[0], "bytes": r[1] + f[1]}


def course_status(d, course: sqlite3.Row, group_id: int | None = None) -> dict:
    """Yürütücü / koordinatör teslim tablosu: öğrenci satırları ve özet."""
    sql = ("select e.id, e.label, e.absent, e.group_id, e.vize1, e.vize2, e.vize1_absent, e.vize2_absent, "
           "g.code as group_code, s.id as sid, s.number, "
           "s.name as student_name, s.active as st_active, s.must_change, s.pw_hash, s.last_login "
           "from active_enrollments e join students s on s.id=e.student_id join groups g on g.id=e.group_id "
           "where e.course_id=?")
    args: list = [course["id"]]
    if group_id is not None:
        sql += " and e.group_id=?"
        args.append(group_id)
    rows = d.execute(sql + " order by g.id, e.id", args).fetchall()
    subs = for_enrollments(d, [r["id"] for r in rows])
    exts = extensions(d, [r["id"] for r in rows])
    dls = deadlines(d, course["id"])
    out = []
    for r in rows:
        out.append({"r": r, "subs": subs.get(r["id"], {}),
                    "ext": {k: exts[(r["id"], k)] for k in KINDS if (r["id"], k) in exts}})
    return {"rows": out, "deadlines": dls}
