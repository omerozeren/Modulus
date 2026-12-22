"""İş kuralları: dönem/stüdyo kurulumu, sonuçlar, raporlar."""
from __future__ import annotations

import json
import re
import secrets
import sqlite3
import unicodedata
from collections import Counter
from statistics import mean


from .db import studio_exists
from . import rules
from .db import assign_blind_codes, criteria, log, term_key, term_key_sql, unit_key

HASH = "pbkdf2:sha256:600000"


def slug(name: str) -> str:
    tr = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    s = unicodedata.normalize("NFKD", name.translate(tr)).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", ".", s.lower()).strip(".")
    return s or "hoca"


def new_password() -> str:
    return secrets.token_urlsafe(9)


def parse_ident(token: str) -> dict:
    """'Ad Soyad <eposta>', 'eposta', 'Ad Soyad [personel no]' ya da 'Ad Soyad' → {name, email, staff_no}."""
    token = " ".join(token.split())
    email = staff = ""
    m = re.search(r"<\s*([^<>\s]+@[^<>\s]+)\s*>", token)
    if m:
        email, token = m.group(1), (token[:m.start()] + token[m.end():]).strip()
    elif re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", token):
        email, token = token, ""
    m = re.search(r"\[\s*([A-Za-z0-9._-]{2,32})\s*\]", token)
    if m:
        staff, token = m.group(1), (token[:m.start()] + token[m.end():]).strip()
    email = email.lower()
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ValueError(f"E-posta geçersiz: {email}")
    name = token or (email.split("@")[0].replace(".", " ").title() if email else "")
    return {"name": name[:100], "email": email, "staff_no": staff}


def find_account(d: sqlite3.Connection, email: str = "", staff_no: str = "") -> sqlite3.Row | None:
    """Hesabı kimliğiyle bulur: kurumsal e-posta ya da personel numarası. Ad soyadla eşleştirme yapılmaz."""
    mail = d.execute("select * from users where lower(email)=lower(?)", (email,)).fetchone() if email else None
    staff = d.execute("select * from users where staff_no=?", (staff_no,)).fetchone() if staff_no else None
    row = mail or staff
    if row and ((mail and staff and mail["id"] != staff["id"])
                or (email and row["email"] and email.casefold() != row["email"].casefold())
                or (staff_no and row["staff_no"] and staff_no != row["staff_no"])):
        raise ValueError("Çelişkili kimlik bilgileri. E-posta ve personel numarasını kontrol edin. Görev eklenmedi.")
    return row


# ------------------------------------------------------------------ benzer adlı hesaplar
# Ad kimlik değildir: benzer ad yalnızca uyarı üretir, hesaplar kendiliğinden bağlanmaz ya da birleştirilmez.
TITLES = {"prof", "dr", "doc", "docent", "yrd", "ogr", "gor", "uyesi", "uye", "ars", "arastirma", "gorevlisi",
          "mim", "mimar", "y", "yuksek", "muh", "phd", "msc", "ma", "hoca", "ogretim"}


def name_tokens(text: str) -> tuple[str, ...]:
    """Ad, kullanıcı adı ya da e-posta yerel kısmı → unvansız, Türkçe karaktersiz küçük harfli parçalar."""
    s = slug(text.split("@")[0] if "@" in text else text)
    return tuple(t for t in re.split(r"[^a-z0-9]+", s) if t and t not in TITLES)


def _similar(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    if not a or not b:
        return False
    sa, sb = set(a), set(b)
    if sa <= sb or sb <= sa or len(sa & sb) >= 2:
        return True
    # Ad baş harfi ve soyadından oluşan kullanıcı adlarını da karşılaştır.
    for x, y in ((a, b), (b, a)):
        if len(x) == 1 and len(y) >= 2 and x[0] in (y[0][0] + y[-1], y[0] + y[-1][0], y[0] + y[-1]):
            return True
    return False


def similar_accounts(d: sqlite3.Connection, name: str, email: str = "", exclude: tuple = ()) -> list[sqlite3.Row]:
    """Adı, kullanıcı adı ya da e-postası verilen ada/e-postaya benzeyen etkin hoca hesapları (öneri, kimlik değil)."""
    probes = [p for p in (name_tokens(name), name_tokens(email) if email else ()) if p]
    if not probes:
        return []
    out = []
    for u in d.execute("select * from users where role='teacher' and active=1 order by name").fetchall():
        if u["id"] in exclude:
            continue
        theirs = [name_tokens(u["name"]), name_tokens(u["username"])] + ([name_tokens(u["email"])] if u["email"] else [])
        if any(_similar(p, t) for p in probes for t in theirs):
            out.append(u)
    return out


def account_label(u: sqlite3.Row) -> str:
    return f"{u['name']} (kullanıcı adı: {u['username']}{', ' + u['email'] if u['email'] else ''})"


def possible_duplicates(d: sqlite3.Connection) -> list[tuple[sqlite3.Row, sqlite3.Row]]:
    """Yönetici için: adı/kullanıcı adı birbirine benzeyen etkin hoca hesabı çiftleri."""
    users = d.execute("select * from users where role='teacher' and active=1 order by id").fetchall()
    toks = {u["id"]: [name_tokens(u["name"]), name_tokens(u["username"])] +
            ([name_tokens(u["email"])] if u["email"] else []) for u in users}
    pairs = []
    for i, a in enumerate(users):
        for b in users[i + 1:]:
            if a["email"] and b["email"] and a["email"].lower() != b["email"].lower() and \
                    a["email"].split("@")[0].lower() != b["email"].split("@")[0].lower() and \
                    not _similar(name_tokens(a["name"]), name_tokens(b["name"])):
                continue
            if any(_similar(x, y) for x in toks[a["id"]] for y in toks[b["id"]]):
                pairs.append((a, b))
    return pairs


def account_usage(d: sqlite3.Connection, uid: int) -> dict:
    """Bir hesabın bağlı olduğu görevlerin özeti (birleştirme ön izlemesi ve listeler için)."""
    q = lambda sql: d.execute(sql, (uid,)).fetchone()[0]
    return {
        "groups": q("select count(*) from group_teachers where user_id=?"),
        "reviews": q("select count(*) from reviews where user_id=?"),
        "locked": q("select count(*) from reviews where user_id=? and locked_at is not null"),
        "moderator": q("select count(*) from moderators where user_id=?"),
        "pool": q("select count(*) from external_raters where user_id=?"),
        "coord": q("select count(*) from studio_coordinators where user_id=?"),
        "drafts": q("select count(*) from score_drafts where user_id=?"),
    }


def merge_accounts(d: sqlite3.Connection, keep: int, drop: int, actor: int, dry: bool = False) -> dict:
    """İki hesabı tek kişide toplar (yalnızca sistem yöneticisi). Fazla hesabın (drop) dönem görevleri, bağımsız
    jüri ve hakem görevleri, koordinatörlükleri, taslakları ve kayıtlardaki yazar bilgisi asıl hesaba (keep) geçer;
    fazla hesap silinmez, kapatılır. Puanlar, kilitler ve kararlar değişmez.

    Aynı stüdyoda iki ayrı grupta yürütücülük, aynı öğrencide iki görev ya da kilitli bir görevin kendi birimine
    düşmesi birleştirmeyi durdurur. Asıl hesabın kendi birimine düşen kilitsiz bağımsız görevler serbest bırakılır.
    dry=True: aynı işlemi dener, hiçbir şey kaydetmeden sonucu döndürür. Dönüş: {moved, released, conflicts}."""
    if keep == drop:
        raise ValueError("Aynı hesap iki kez seçildi.")
    k = d.execute("select * from users where id=? and role='teacher'", (keep,)).fetchone()
    x = d.execute("select * from users where id=? and role='teacher'", (drop,)).fetchone()
    if not k or not x:
        raise ValueError("İki hoca hesabı seçin.")
    if not k["active"]:
        raise ValueError("Asıl hesap kapalı; önce etkinleştirin.")
    conflicts = []
    for r in d.execute("select c.term, c.studio, g1.code a, g2.code b from group_teachers t1 join groups g1 on "
                       "g1.id=t1.group_id join group_teachers t2 join groups g2 on g2.id=t2.group_id join courses c "
                       "on c.id=g1.course_id where t1.user_id=? and t2.user_id=? and g1.course_id=g2.course_id "
                       "and g1.id<>g2.id", (keep, drop)):
        conflicts.append(f"{r['term']} Stüdyo {r['studio']}: iki hesap ayrı gruplarda yürütücü ({r['a']}, {r['b']}).")
    for r in d.execute("select s.number, c.term, c.studio from reviews r1 join reviews r2 on r2.enrollment_id="
                       "r1.enrollment_id join active_enrollments e on e.id=r1.enrollment_id join students s on "
                       "s.id=e.student_id join courses c on c.id=e.course_id where r1.user_id=? and r2.user_id=?",
                       (keep, drop)):
        conflicts.append(f"{r['term']} Stüdyo {r['studio']}, {r['number']}: iki hesabın aynı öğrencide görevi var.")
    usage = account_usage(d, drop)
    d.execute("savepoint merge_acc")
    try:
        # Dönem görevleri (aynı grupta ikisi birden varsa tek kayıt kalır)
        d.execute("insert or ignore into group_teachers select group_id, ? from group_teachers where user_id=?",
                  (keep, drop))
        d.execute("delete from group_teachers where user_id=?", (drop,))
        for t in ("moderators", "external_raters"):
            cols = "course_id, ?, added_by" if t == "external_raters" else "course_id, ?"
            d.execute(f"insert or ignore into {t} select {cols} from {t} where user_id=?", (keep, drop))
            d.execute(f"delete from {t} where user_id=?", (drop,))
        # Yürütücü olduğu stüdyoda havuz kaydı gereksiz
        d.execute("delete from external_raters where user_id=? and course_id in (select g.course_id from "
                  "group_teachers gt join groups g on g.id=gt.group_id where gt.user_id=?)", (keep, keep))
        d.execute("update reviews set user_id=? where user_id=?", (keep, drop))
        d.execute("update studio_coordinators set user_id=? where user_id=?", (keep, drop))
        if general_coordinator(d) == drop:
            d.execute("update meta set value=? where key='genel_koordinator'", (str(keep),))
        # Geçmişteki kararın sahibi korunur. Birleştirilen hesabın bekleyen başvurusu
        # asıl hesapla onaylanmasın diye başvuruyu yeni kimlikle tekrar kaydet.
        for row in d.execute("select * from miak_current where action='submit' and actor_id=?", (drop,)).fetchall():
            d.execute("insert into miak_history(course_id,action,actor_id,actor_name,actor_mode,reason,criteria) "
                      "values(?,'submit',?,?,?,?,?)", (row["course_id"], keep, k["name"], row["actor_mode"],
                      "Hesap birleştirmesi ile devralındı.", row["criteria"]))
        d.execute("insert or ignore into score_drafts select ?, review_id, guest_id, data, updated_at from score_drafts "
                  "where user_id=?", (keep, drop))
        d.execute("delete from score_drafts where user_id=?", (drop,))
        for t, col in (("decisions", "user_id"), ("files", "uploaded_by"), ("jury_guests", "invited_by"),
                       ("review_reopens", "opened_by"), ("review_reopens", "relocked_by"),
                       ("improvement_notes", "user_id"), ("guest_entries", "updated_by"),
                       ("external_raters", "added_by"), ("users", "created_by")):
            d.execute(f"update {t} set {col}=? where {col}=?", (keep, drop))
        # Kimlik bilgisi: asıl hesapta yoksa fazla hesaptan gelir
        email = k["email"] or x["email"]
        staff = k["staff_no"] or x["staff_no"]
        d.execute("update users set active=0, email='', staff_no='', version=version+1 where id=?", (drop,))
        d.execute("update users set email=?, staff_no=? where id=?", (email, staff, keep))
        released = 0
        courses = [r[0] for r in d.execute(
            "select distinct e.course_id from reviews r join active_enrollments e on e.id=r.enrollment_id where r.user_id=? "
            "union select g.course_id from group_teachers gt join groups g on g.id=gt.group_id where gt.user_id=?",
            (keep, keep))]
        for cid in courses:
            # Kilitli görev asıl hesabın kendi birimine düşüyorsa birleştirme yapılamaz
            unit = d.execute("select case when g.unit<>'' then g.unit else g.code end from group_teachers gt join "
                             "groups g on g.id=gt.group_id where g.course_id=? and gt.user_id=?", (cid, keep)).fetchone()
            if unit:
                for r in d.execute("select s.number from reviews r join active_enrollments e on e.id=r.enrollment_id join "
                                   "groups g on g.id=e.group_id join students s on s.id=e.student_id where "
                                   "e.course_id=? and r.user_id=? and r.role in ('Dış 1','Dış 2') and r.locked_at is "
                                   "not null and (case when g.unit<>'' then g.unit else g.code end)=?",
                                   (cid, keep, unit[0])):
                    conflicts.append(f"{r['number']}: kilitli bağımsız görev asıl hesabın kendi birimine düşüyor.")
            released += release_invalid(d, cid)
        if conflicts:
            raise ValueError("Birleştirme yapılamadı: " + " ".join(conflicts[:6]) +
                             (" …" if len(conflicts) > 6 else "") + " Önce koordinatör bu görevleri düzenlemeli.")
        from .karne import merge_identity
        merge_identity(d, keep, drop)
        if dry:
            d.execute("rollback to merge_acc")
        else:
            log(d, actor, "hesaplar birleştirildi",
                f"{x['username']} → {k['username']}: {usage['groups']} grup, {usage['reviews']} görev "
                f"({usage['locked']} kilitli), {usage['coord']} koordinatörlük, {released} görev serbest bırakıldı")
        d.execute("release merge_acc")
    except Exception:
        d.execute("rollback to merge_acc")
        d.execute("release merge_acc")
        raise
    return {"moved": usage, "released": released, "keep": k, "drop": x}


def _insert_user(d, name, email, staff_no, kind, actor, demo) -> tuple[int, str, str | None]:
    from werkzeug.security import generate_password_hash  # Django tarafı Werkzeug olmadan içe aktarabilsin
    base = slug(email.split("@")[0] if email else name)
    username, n = base, 1
    while d.execute("select 1 from users where username=?", (username,)).fetchone():
        n += 1
        username = f"{base}{n}"
    pw = None if demo else new_password()
    d.execute("insert into users(username,name,role,pw_hash,kind,created_by,email,staff_no) values(?,?,'teacher',?,?,?,?,?)",
              (username, name, generate_password_hash(pw, method=HASH) if pw else None, kind, actor, email, staff_no))
    return d.execute("select last_insert_rowid()").fetchone()[0], username, pw


def resolve_teacher(d: sqlite3.Connection, token: str, demo: bool, actor: int | None = None) -> tuple[int, str | None]:
    """Hoca listesindeki bir girdiyi hesaba bağlar ya da yeni yürütücü hesabı açar.

    E-posta ya da personel numarası verilmişse mevcut hesap onunla bulunur. Yalnızca ad yazılmışsa ve bu adda bir
    hesap zaten varsa işlem durur: aynı adlı iki kişi otomatik birleştirilmez; e-posta/personel no istenir.
    Dönüş: (kimlik, yeni hesapsa parola)."""
    ident = parse_ident(token)
    if len(ident["name"]) < 2:
        raise ValueError(f"'{token}': ad soyad ya da e-posta yazın.")
    row = find_account(d, ident["email"], ident["staff_no"])
    if row:
        if row["role"] != "teacher" or not row["active"]:
            raise ValueError(f"'{token}' hesabı kapalı ya da hoca hesabı değil.")
        return row["id"], None
    if not ident["email"] and not ident["staff_no"]:
        same = d.execute("select username, email, staff_no from users where lower(name)=lower(?) and role='teacher'",
                         (ident["name"],)).fetchall()
        if same:
            ids = ", ".join(r["email"] or r["staff_no"] or r["username"] for r in same)
            raise ValueError(f"'{ident['name']}' adında hesap var ({ids}). Aynı kişiyse e-postasını ya da personel "
                             f"numarasını yazın (ör. 'Ad Soyad <ad.soyad@kurum.edu.tr>'); farklı kişiyse de "
                             f"yeni kişinin e-postasını ekleyin.")
        near = similar_accounts(d, ident["name"])
        if near:
            raise ValueError(f"'{ident['name']}': benzer adlı hesap var: " +
                             "; ".join(account_label(u) for u in near[:3]) + ". Aynı kişiyse e-postasını ya da "
                             "personel numarasını yazın; farklı kişiyse yeni kişinin e-postasını ekleyin.")
    uid, _, pw = _insert_user(d, ident["name"], ident["email"], ident["staff_no"], "yurutucu", actor, demo)
    return uid, pw


def ensure_teacher(d: sqlite3.Connection, name: str, demo: bool) -> tuple[int, str | None]:
    """Geriye uyumluluk: resolve_teacher ile aynı (ad kimlik sayılmaz)."""
    return resolve_teacher(d, name, demo)


def term_projects(d, term, number=None):
    """Dönem içinde kayıtlı öğrenci numaraları. Excel aktarımında tek sorgu kullanılır."""
    sql = "select number,term,studio,course_id from term_projects where term_key=" + term_key_sql("?")
    params = [term]
    if number is not None:
        sql += " and number=?"
        params.append(number)
    return {r["number"].casefold(): r for r in d.execute(sql, params)}


def project_error(number, previous):
    return (f"{number} numaralı öğrenci {previous['term']} döneminde Stüdyo {previous['studio']} "
            "için kayıtlı. Aynı dönemde yalnızca bir proje alabilir.")


def create_course(d: sqlite3.Connection, *, term: str, studio: str, crit: dict, pass_mark: float,
                  diff_threshold: float, people: str, students: str, actor: int,
                  submission_url: str = '', vize_weight: float = 40, final_min: float = 35,
                  demo: bool = False, seed: int | None = None, distribute_now: bool = True,
                  calc: str = rules.CALC_CURRENT, people_rows: list[dict] | None = None,
                  student_rows: list[dict] | None = None, academic_only: bool = False) -> tuple[int, list[tuple[str, str, str]]]:
    """Yeni dönem-stüdyo oluşturur. Dönüş: (course_id, [(ad, kullanıcı adı, parola), ...]).

    Kurulum bağımsız jüri atamasından ayrıdır: dış değerlendirici bulunmasa da stüdyo kurulur. distribute_now ise
    uygun yürütücülerle hemen dağıtım denenir; eksik kalan görevler koordinatöre gösterilir."""
    term = " ".join(term.split())[:60]
    if not term:
        raise ValueError("Dönemi yazın.")
    if not 0 < pass_mark < 100:
        raise ValueError("Geçme notu 1–99 arasında olmalı.")
    if diff_threshold < 0 or not 0 <= vize_weight <= 100 or not 0 <= final_min <= 100:
        raise ValueError("Fark eşiği 0 ya da üstü, vize ağırlığı ve final barajı 0–100 olmalı.")
    crit = rules.validate_criteria(crit)
    if academic_only:
        if people or students or people_rows or student_rows:
            raise ValueError("Gruplar ve öğrenci listeleri Karne bölümünden yönetilir.")
        plan = []
    elif people_rows is not None:
        # Tablodan gelen satırlar: [{group, name, email}]; aynı gruba birden fazla yürütücü satır satır yazılır.
        plan, where = [], {}
        for n, r in enumerate(people_rows, 1):
            code = " ".join(str(r.get("group", "")).split())[:20]
            name, email = " ".join(str(r.get("name", "")).split()), str(r.get("email", "")).strip().lower()
            if not code or not (name or email):
                raise ValueError(f"Gruplar tablosu {n}. satır: grup ve yürütücü adı gerekli.")
            key = (email or name).casefold()
            if key in where and where[key] != code.casefold():
                raise ValueError(f"Gruplar tablosu {n}. satır: {name or email} iki grupta yer alıyor.")
            where[key] = code.casefold()
            grp = next((x for x in plan if x[0].casefold() == code.casefold()), None)
            if grp is None:
                grp = (code, [])
                plan.append(grp)
            grp[1].append((name, email))
        if not plan:
            raise ValueError("En az bir grup ve bir yürütücü yazın.")
    else:
        plan = rules.parse_people(people)
    if academic_only:
        roster = []
    elif student_rows is not None:
        from . import sheet
        codes = {g for g, _ in plan}
        checks = sheet.validate(student_rows, "students_group", codes)
        bad = [f"{n}. satır: {'; '.join(c['errors'].values())}" for n, c in enumerate(checks, 1) if c["errors"]]
        if bad:
            raise ValueError("Öğrenci tablosunda hata var: " + " · ".join(bad[:5]) + (" …" if len(bad) > 5 else ""))
        gmap = {g.casefold(): g for g in codes}
        roster = [(sheet.clean(r["number"]), sheet.clean(r.get("name", ""))[:100], gmap[r["group"].strip().casefold()], "")
                  for r in student_rows]
    else:
        roster = rules.parse_students(students, {g for g, _ in plan})
    if not d.in_transaction:
        d.execute("begin immediate")
    if studio_exists(d, studio, term):
        raise ValueError(f"{term} için Stüdyo {studio} zaten var.")
    if roster:
        prior = term_projects(d, term)
        for no, *_ in roster:
            if no.casefold() in prior:
                raise ValueError(project_error(no, prior[no.casefold()]))
    d.execute("insert into courses(term,studio,criteria,pass_mark,diff_threshold,submission_url,vize_weight,final_min,calc) "
              "values(?,?,?,?,?,?,?,?,?)",
              (term, studio, json.dumps(crit, ensure_ascii=False), pass_mark, diff_threshold,
               rules.safe_url(submission_url), vize_weight, final_min, calc))
    cid = d.execute("select last_insert_rowid()").fetchone()[0]
    creds, gid_by_code = [], {}
    for code, names in plan:
        d.execute("insert into groups(course_id,code) values(?,?)", (cid, code))
        gid = d.execute("select last_insert_rowid()").fetchone()[0]
        gid_by_code[code] = gid
        for name in names:
            if isinstance(name, tuple):  # tablodan: (ad, e-posta)
                try:
                    uid, cred, _ = _teacher_account(d, name[0] or name[1].split("@")[0], name[1], actor, demo)
                except ValueError as ex:
                    raise ValueError(f"Gruplar tablosu, {code} grubu, {name[0] or name[1]}: {ex}") from None
                pw, name = (cred[2] if cred else None), name[0] or name[1]
            else:
                uid, pw = resolve_teacher(d, name, demo, actor)
            if d.execute("select 1 from group_teachers gt join groups g on g.id=gt.group_id "
                         "where g.course_id=? and gt.user_id=?", (cid, uid)).fetchone():
                raise ValueError(f"{name} bu stüdyoda iki grupta yer alıyor.")
            d.execute("insert into group_teachers values(?,?)", (gid, uid))
            if pw:
                u = d.execute("select name, username from users where id=?", (uid,)).fetchone()
                creds.append((u["name"], u["username"], pw))
    for k, (no, name, code, link) in enumerate(roster, 1):
        sid = _student_id(d, no, name)
        d.execute("insert into enrollments(course_id,student_id,group_id,label,project_url) values(?,?,?,?,?)",
                  (cid, sid, gid_by_code[code], f"Öğrenci {k}", link))
        _create_review_slots(d, d.execute("select last_insert_rowid()").fetchone()[0])
    assign_blind_codes(d, cid)
    log(d, actor, "stüdyo kuruldu", f"{term} Stüdyo {studio}: {len(roster)} öğrenci, {len(plan)} grup")
    if distribute_now:
        distribute(d, cid, actor, seed=seed)
    return cid, creds


def _student_id(d: sqlite3.Connection, no: str, name: str) -> int:
    """Öğrenci numarası kimliktir. Ad yalnızca boşsa tamamlanır: başka dönemin kaydı başka kişiye bağlanmaz."""
    row = d.execute("select id,name from students where number=?", (no,)).fetchone()
    if row:
        if name and not row["name"]:
            d.execute("update students set name=? where id=?", (name, row["id"]))
        return row["id"]
    d.execute("insert into students(number,name) values(?,?)", (no, name))
    return d.execute("select last_insert_rowid()").fetchone()[0]


def name_conflicts(d: sqlite3.Connection, pairs) -> list[str]:
    """Kayıtlı numara farklı bir adla yazılmışsa uyarı metinleri. pairs: [(numara, yazılan ad)].
    Kayıtlı ad korunur; numara kimliktir, ikinci hesap açılmaz."""
    from .sheet import norm
    out = []
    for no, name in pairs:
        if not no or not name:
            continue
        row = d.execute("select name from students where number=?", (no,)).fetchone()
        if row and row["name"] and norm(row["name"]) != norm(name):
            out.append(f"{no}: kayıtlı ad '{row['name']}' korundu (listede '{name}' yazıyor)")
    return out


def _create_review_slots(d: sqlite3.Connection, eid: int) -> None:
    for role in ("Ekip", "Dış 1", "Dış 2"):
        d.execute("insert or ignore into reviews(enrollment_id,role) values(?,?)", (eid, role))


def as_opinion(r: sqlite3.Row | None) -> dict:
    if r is None or r["locked_at"] is None:
        return {"score": None, "levels": None}
    return {"score": r["score"], "levels": json.loads(r["levels"])}


def course_results(d: sqlite3.Connection, course: sqlite3.Row) -> list[dict]:
    c = criteria(course)
    calc = course["calc"] if "calc" in course.keys() else "v1"
    panels = panel_for_course(d, course["id"])
    out = []
    rows = d.execute(
        "select e.*, s.number, s.name as student_name, g.code as group_code from active_enrollments e "
        "join students s on s.id=e.student_id join groups g on g.id=e.group_id "
        "where e.course_id=? order by e.id", (course["id"],)).fetchall()
    reviews = {}
    for r in d.execute(
            "select r.*, u.name as rater from reviews r join active_enrollments e on e.id=r.enrollment_id "
            "left join users u on u.id=r.user_id where e.course_id=? order by r.enrollment_id, r.role",
            (course["id"],)):
        reviews.setdefault(r["enrollment_id"], {})[r["role"]] = r
    decisions = {r["enrollment_id"]: r for r in d.execute(
        "select d.*, u.name as moderator from decisions d join users u on u.id=d.user_id "
        "join active_enrollments e on e.id=d.enrollment_id where e.course_id=?", (course["id"],))}
    for e in rows:
        ops = reviews.get(e["id"], {})
        dec = decisions.get(e["id"])
        three = [as_opinion(ops.get(k)) for k in ("Ekip", "Dış 1", "Dış 2")]
        exams = [rules.vize_exam(e["vize1"], e["vize1_absent"]), rules.vize_exam(e["vize2"], e["vize2_absent"])]
        vz = rules.vize(exams[0]["value"], exams[1]["value"], calc)
        if e["absent"]:
            res = {"status": "Devamsız", "mean": None, "final": None, "flags": [], "done": 0}
        else:
            res = rules.project_result(three, {"final": dec["final"]} if dec else None, c["critical"],
                                       c["labels"], course["pass_mark"], course["diff_threshold"],
                                       bool(e["manual_flag"]), vz, course["vize_weight"], course["final_min"], calc,
                                       e["manual_reason"] if "manual_reason" in e.keys() else "")
        tg = rules.term_grade(vz, res["final"], course["vize_weight"], course["final_min"], calc)
        unassigned = sum(1 for k in ("Dış 1", "Dış 2") if k not in ops or ops[k]["user_id"] is None)
        out.append({"e": e, "ops": ops, "decision": dec, "opinions": three, **res,
                    "vize": vz, "exams": exams, "term": tg["grade"], "below_min": tg["below_min"],
                    "success": "–" if e["absent"] else rules.success(res["final"], tg["grade"], tg["below_min"],
                                                                     course["pass_mark"]),
                    "unassigned": 0 if e["absent"] else unassigned,
                    "panel": panels.get(e["id"], [])})
    return out


# ------------------------------------------------------------------ fiziksel jüri
def panel_for_course(d: sqlite3.Connection, course_id: int) -> dict[int, list[dict]]:
    """Kayıt id → fiziksel jüri dökümü [{"guest_id", "name", "levels", "score"}, ...]; yürütücü ilk sırada."""
    out: dict[int, list[dict]] = {}
    for r in d.execute("select p.*, jg.name, jg.institution from panel_scores p "
                       "join active_enrollments e on e.id=p.enrollment_id left join jury_guests jg on jg.id=p.guest_id "
                       "where e.course_id=? order by p.enrollment_id, p.guest_id", (course_id,)):
        out.setdefault(r["enrollment_id"], []).append(
            {"guest_id": r["guest_id"], "name": "Yürütücü" if r["guest_id"] == 0 else r["name"],
             "institution": r["institution"] or "", "levels": json.loads(r["levels"]), "score": r["score"]})
    return out


def lock_panel(d: sqlite3.Connection, review_id: int, crit: dict, own: list[int],
               guests: dict[int, list[int]], note: str, user_id: int) -> float:
    """Fiziksel jüri görüşünü kilitler.

    own: yürütücü ekibin tek ortak düzeyleri; guests: {konuk id: düzeyler} (yalnızca puan veren konuklar).
    Fiziksel jüri notu, yürütücü ekip puanı ile her konuğun puanının eşit aritmetik ortalamasıdır (konuk yoksa
    yürütücü ekip puanı). Ölçüt düzeyleri de aynı biçimde ortalanır. Ara yuvarlama yapılmaz.
    Dönüş: fiziksel jüri notu.
    """
    entries = [(0, own)] + sorted(guests.items())
    scores = [rules.score(lv, crit["weights"]) for _, lv in entries]
    avg_levels = [mean(lv[i] for _, lv in entries) for i in range(len(own))]
    panel = rules.panel_score(scores)
    r = d.execute("select enrollment_id from reviews where id=? and role='Ekip' and locked_at is null",
                  (review_id,)).fetchone()
    if not r:
        raise ValueError("Bu görüş zaten kilitli.")
    d.execute("delete from panel_scores where enrollment_id=?", (r["enrollment_id"],))  # yeniden açılmış görüş
    for (gid, lv), sc in zip(entries, scores):
        d.execute("insert into panel_scores(enrollment_id,guest_id,levels,score) values(?,?,?,?)",
                  (r["enrollment_id"], gid, json.dumps(lv), sc))
    d.execute("update reviews set levels=?, score=?, note=?, user_id=?, locked_at=current_timestamp "
              "where id=? and locked_at is null", (json.dumps(avg_levels), panel, note, user_id, review_id))
    finish_reopen(d, review_id, user_id)
    return panel


def level_counts(results: list[dict], n_criteria: int) -> list[list[int]]:
    """Ölçüt başına 0–4 düzey dağılımı. Fiziksel jüride her üyenin (yürütücü, konuklar) düzeyi ayrı sayılır."""
    cnt = [[0] * 5 for _ in range(n_criteria)]
    for it in results:
        if it["status"] == "Devamsız":
            continue
        sets = [o["levels"] for o in it["opinions"][1:] if o["levels"]]
        if it["panel"]:
            sets += [p["levels"] for p in it["panel"]]
        elif it["opinions"][0]["levels"]:
            sets.append(it["opinions"][0]["levels"])
        for lv in sets:
            for i in range(n_criteria):
                cnt[i][int(round(lv[i]))] += 1
    return cnt


def unit_members(d: sqlite3.Connection, group_id: int) -> set[int]:
    """Grubun birimindeki (ortak yürütülen gruplar dahil) bütün yürütücüler."""
    gr = d.execute("select * from groups where id=?", (group_id,)).fetchone()
    key = unit_key(gr)
    return {r[0] for r in d.execute(
        "select gt.user_id from group_teachers gt join groups g on g.id=gt.group_id "
        "where g.course_id=? and (case when g.unit<>'' then g.unit else g.code end)=?", (gr["course_id"], key))}


def _studio_moderators(d: sqlite3.Connection, course_id: int) -> list[int]:
    """Etkin hakemlerden puanları görebilen koordinatörleri çıkar."""
    mods = [r[0] for r in d.execute("select m.user_id from moderators m join users u on u.id=m.user_id "
                                    "where m.course_id=? and u.active=1 order by m.user_id", (course_id,))]
    seers = {r[0] for r in d.execute("select sc.user_id from studio_coordinators sc join courses c "
                                     "on c.studio=sc.studio where c.id=?", (course_id,))}
    g = general_coordinator(d)
    if g:
        seers.add(g)
    return [m for m in mods if m not in seers]


def _independent_moderators(candidates: list[int], item: dict) -> list[int]:
    raters = {r["user_id"] for k, r in item["ops"].items() if k != "Moderatör"}
    return [m for m in candidates if m not in raters]


def eligible_moderators(d: sqlite3.Connection, course_id: int, item: dict) -> list[int]:
    """Hakem öğrencinin biriminde bulunamaz ve projeye daha önce görüş vermiş olamaz."""
    members = unit_members(d, item["e"]["group_id"])
    return _independent_moderators([m for m in _studio_moderators(d, course_id) if m not in members], item)


def assign_moderators(d: sqlite3.Connection, course: sqlite3.Row, results: list[dict] | None = None) -> list[int]:
    """Hakemde bekleyen her projeyi uygun hakemler arasında yükü dengeleyerek bir hakeme atar.

    Ataması geçersizleşen (hakem listeden çıkarıldı, hesabı kapandı, artık uygun değil) ve henüz kör görüşü
    kilitlenmemiş atamalar kaldırılıp yeniden yapılır. Dönüş: uygun hakem bulunamayan kayıtlar."""
    results = results if results is not None else course_results(d, course)
    load = Counter(r[0] for r in d.execute(
        "select r.user_id from reviews r join active_enrollments e on e.id=r.enrollment_id "
        "where e.course_id=? and r.role='Moderatör'", (course["id"],)))
    none = []
    moderators = None
    by_group = {}
    for it in results:
        mod = it["ops"].get("Moderatör")
        if it["status"] != "Hakemde":
            continue
        if moderators is None:
            moderators = _studio_moderators(d, course["id"])
        gid = it["e"]["group_id"]
        if gid not in by_group:
            members = unit_members(d, gid)
            by_group[gid] = [m for m in moderators if m not in members]
        ok = _independent_moderators(by_group[gid], it)
        if mod and (mod["locked_at"] or mod["user_id"] in ok):
            continue
        if mod:  # geçersiz, kilitsiz atama
            d.execute("delete from reviews where id=?", (mod["id"],))
            load[mod["user_id"]] -= 1
        if not ok:
            none.append(it["e"]["id"])
            continue
        pick = min(ok, key=lambda u: (load[u], u))
        d.execute("insert into reviews(enrollment_id,role,user_id) values(?, 'Moderatör', ?)", (it["e"]["id"], pick))
        load[pick] += 1
    return none


def moderated_results(d: sqlite3.Connection, course: sqlite3.Row) -> list[dict]:
    """Hakem ataması değişirse yeni görüş satırlarını da içeren sonuçları döndür."""
    results = course_results(d, course)
    before = d.total_changes
    assign_moderators(d, course, results)
    return results if d.total_changes == before else course_results(d, course)


def moderation_items(d: sqlite3.Connection, course: sqlite3.Row, user_id: int) -> list[dict]:
    """Hakeme atanan projeler (yalnızca ona atananlar)."""
    items = []
    for it in moderated_results(d, course):
        mod = it["ops"].get("Moderatör")
        if it["status"] not in ("Hakemde", "Hakem kararı") or not mod or mod["user_id"] != user_id:
            continue
        items.append({**it, "mine": mod if mod["locked_at"] else None, "assigned": mod})
    items.sort(key=lambda x: (x["status"] != "Hakemde", x["e"]["id"]))
    return items


def rater_rows(results: list[dict]) -> list[dict]:
    rows = []
    for it in results:
        if it["status"] in ("Eksik", "Devamsız"):
            continue
        ops = it["ops"]
        rows.append({
            "group": it["e"]["group_code"],
            "team": ops["Ekip"]["score"],
            "ext": [ops["Dış 1"]["score"], ops["Dış 2"]["score"]],
            "raters": [(ops[k]["user_id"], ops[k]["score"]) for k in ("Ekip", "Dış 1", "Dış 2")],
        })
    return rows


def summary(results: list[dict], pass_mark: float) -> dict:
    count = {k: 0 for k in ("Eksik", "Hakemde", "Hakem kararı", "Tamam", "Devamsız")}
    for it in results:
        count[it["status"]] += 1
    finals = [it["final"] for it in results if it["final"] is not None]
    terms = [it for it in results if it["term"] is not None]
    changed = sum(1 for it in results if it["decision"] is not None and it["mean"] is not None
                  and abs(it["mean"] - it["decision"]["final"]) >= 0.05)
    return {"count": count, "n": len(results), "avg": round(mean(finals), 1) if finals else None,
            "passed": sum(1 for it in terms if it["term"] >= pass_mark and not it["below_min"]),
            "with_term": len(terms), "graded": len(finals),
            "changed": changed}


def student_history(d: sqlite3.Connection, number: str) -> tuple[sqlite3.Row | None, list[dict]]:
    st = d.execute("select * from students where number=?", (number,)).fetchone()
    if not st:
        return None, []
    hist = []
    for e in d.execute("select e.*, c.term, c.studio, c.id as cid from active_enrollments e "
                       "join courses c on c.id=e.course_id where e.student_id=? "
                       "order by c.created_at, c.id", (st["id"],)):
        course = d.execute("select * from courses where id=?", (e["cid"],)).fetchone()
        item = next(x for x in course_results(d, course) if x["e"]["id"] == e["id"])
        c = criteria(course)
        done = [o for o in item["opinions"] if o["levels"]]
        per = [round(mean(o["levels"][i] for o in done), 1) if done else None for i in range(len(c["labels"]))]
        hist.append({"course": course, "item": item, "labels": c["labels"], "per": per})
    return st, hist


def add_student(d: sqlite3.Connection, course: sqlite3.Row, number: str, name: str, group_code: str,
                actor: int, link: str = "", distribute_now: bool = True) -> int:
    """Kurulumdan sonra öğrenci ekler; bağımsız jüri görevleri hemen, uygun hocalara dengeli dağıtılır
    (uygun hoca yoksa görev eksik kalır, ekleme engellenmez)."""
    gid_row = d.execute("select id from groups where course_id=? and lower(code)=lower(?)",
                        (course["id"], group_code.strip())).fetchone()
    if not gid_row:
        raise ValueError(f"'{group_code}' adlı grup yok.")
    rows = rules.parse_students(f"{number};{name};{group_code}" + (f";{link}" if link else ""),
                                {group_code.strip()})
    no, name, _, link = rows[0]
    if not d.in_transaction:
        d.execute("begin immediate")
    previous = term_projects(d, course["term"], no).get(no.casefold())
    if previous:
        if previous["course_id"] == course["id"]:
            raise ValueError(f"{no} bu stüdyoda zaten kayıtlı.")
        raise ValueError(project_error(no, previous))
    sid = _student_id(d, no, name)
    k = d.execute("select count(*) from enrollments where course_id=?", (course["id"],)).fetchone()[0] + 1
    d.execute("insert into enrollments(course_id,student_id,group_id,label,project_url) values(?,?,?,?,?)",
              (course["id"], sid, gid_row["id"], f"Öğrenci {k}", link))
    eid = d.execute("select last_insert_rowid()").fetchone()[0]
    _create_review_slots(d, eid)
    assign_blind_codes(d, course["id"])
    if distribute_now:
        distribute(d, course["id"], actor, only=[eid])
    log(d, actor, "öğrenci eklendi", f"{course['id']}: {no}")
    return eid


def import_group_roster(d: sqlite3.Connection, course: sqlite3.Row, group_id: int, text: str, actor: int) -> tuple[int, int]:
    """Yürütücü kendi grubunun listesini Excel'den aktarır: 'Numara;Ad Soyad' satırları.
    Yeni numara gruba eklenir; grupta zaten olan numaranın boş adı tamamlanır. Başka gruptaki numara hata verir.
    Numara kimliktir: değiştirilemez, böylece eski dönem sonuçları başka kişiye bağlanmaz.
    Dönüş: (eklenen, güncellenen)."""
    gr = d.execute("select * from groups where id=? and course_id=?", (group_id, course["id"])).fetchone()
    lines = []
    for line in text.strip().splitlines():
        parts = [x.strip() for x in line.replace("\t", ";").split(";")]
        if not parts or not parts[0]:
            continue
        lines.append(";".join([parts[0], parts[1] if len(parts) > 1 else "", gr["code"]] + parts[2:3]))
    roster = rules.parse_students("\n".join(lines), {gr["code"]})
    added = updated = 0
    for no, name, _, link in roster:
        st = d.execute("select * from students where number=?", (no,)).fetchone()
        e = d.execute("select e.* from active_enrollments e where e.course_id=? and e.student_id=?",
                      (course["id"], st["id"])).fetchone() if st else None
        if e and e["group_id"] != group_id:
            raise ValueError(f"{no} bu stüdyoda başka bir grupta kayıtlı; koordinatöre başvurun.")
        if e:
            if name and not st["name"]:
                d.execute("update students set name=? where id=?", (name, st["id"]))
                updated += 1
            continue
        add_student(d, course, no, name, gr["code"], actor, link)
        added += 1
    log(d, actor, "grup listesi aktarıldı", f"{course['id']}/{gr['code']}: {added} eklendi, {updated} tamamlandı")
    return added, updated


# ------------------------------------------------------------------ v0.10 önceki dönemden kopyalama
COPY_PARTS = {
    "tanim": "Ders tanımı ve ders dosyası bilgileri",
    "yeterlilik": "Asgari yeterlilik",
    "olcutler": "Ölçütler, ağırlıklar ve kritik ölçütler",
    "duzeyler": "0–4 düzey açıklamaları",
    "kanitlar": "Kanıt tanımları",
    "kurallar": "Değerlendirme kuralları (geçme sınırı, vize ağırlığı, final barajı, hakem fark eşiği)",
    "miak": "MiAK eşlemeleri (yeni dönemde taslak olarak)",
    "gruplar": "Grup yapısı",
    "birimler": "Ortak jüri birimleri",
    "hocalar": "Yürütücü hesap bağlantıları",
    "konu": "Proje konusu",
}
COPY_DEFAULT = [k for k in COPY_PARTS if k != "konu"]
# Hiçbir koşulda kopyalanmayanlar (belgelemek ve test etmek için): öğrenci kayıtları, notlar, devam, teslimler,
# taslak puanlar, proje kodları, teslim tarihleri, konuklar, bağımsız jüri ve hakem atamaları, onaylar, kararlar,
# MiAK örnekleri, yayın seçimleri ve kapanış durumu.
NEVER_COPIED = ("enrollments", "reviews", "decisions", "panel_scores", "guest_entries", "score_drafts", "submissions",
                "deadlines", "extensions", "jury_guests", "external_raters", "moderators", "miak_history",
                "miak_choices", "files", "showcase", "exhibition_items", "review_reopens", "improvement_notes")


def copy_course(d: sqlite3.Connection, src: sqlite3.Row, term: str, parts, actor: int,
                base: dict, new_groups: str = "", academic_only: bool = False) -> tuple[int, list[str]]:
    """Önceki dönemin yapısından yeni stüdyo-dönem kurar. base: stüdyonun şablon ölçütleri (seçilmeyen başlıklar
    buradan gelir). Öğrenciye ve döneme ait hiçbir kayıt kopyalanmaz; kalıcı kişi hesapları değişmez, pasif hesap
    yeniden açılmaz. Eski dönem yalnızca okunur. Dönüş: (yeni kimlik, yapılacak işler)."""
    parts = set(parts) & set(COPY_PARTS)
    term = " ".join((term or "").split())[:60]
    if not term:
        raise ValueError("Hedef dönemi yazın.")
    if academic_only:
        groups = []
        parts.difference_update(("gruplar", "hocalar", "birimler"))
    elif "gruplar" in parts:
        groups = d.execute("select * from groups where course_id=? order by id", (src["id"],)).fetchall()
    else:
        codes = [x.strip() for x in new_groups.split(",") if x.strip()]
        if not codes or any(len(x) > 20 or any(ch in x for ch in "+;/\\") for x in codes):
            raise ValueError("Yeni grup kodlarını virgülle ayırarak yazın. Her kod en fazla 20 karakter olabilir.")
        if len({x.casefold() for x in codes}) != len(codes):
            raise ValueError("Yeni grup kodları farklı olmalıdır.")
        groups = [{"code": x, "unit": ""} for x in codes]
        parts.difference_update(("hocalar", "birimler"))
    if not d.in_transaction:
        d.execute("begin immediate")
    if studio_exists(d, src["studio"], term):
        raise ValueError(f"{term} için Stüdyo {src['studio']} zaten var.")
    old = json.loads(src["criteria"])
    crit = {k: base.get(k) for k in ("topic", "labels", "weights", "desc", "critical", "minimum", "rubric",
                                     "evidence", "miak")}
    crit["topic"] = old.get("topic", "") if "konu" in parts else ""
    if "olcutler" in parts:
        crit.update(labels=old["labels"], weights=old["weights"], critical=old.get("critical", []))
        n = len(old["labels"])
        crit["desc"] = (old.get("desc") or [""] * n) if "duzeyler" in parts else [""] * n
        crit["rubric"] = old.get("rubric") if "duzeyler" in parts else None
        crit["evidence"] = old.get("evidence") if "kanitlar" in parts else [""] * n
        crit["miak"] = old.get("miak") if "miak" in parts else None
    else:
        # Şablon ölçütlerine dönüldüğünde farklı ölçütlerin açıklamalarını ya
        # da eşlemelerini sıra numarası üzerinden birbirine bağlama.
        indices = {label: i for i, label in enumerate(old["labels"])}
        for field, part, empty in (("desc", "duzeyler", ""), ("rubric", "duzeyler", []),
                                   ("evidence", "kanitlar", ""), ("miak", "miak", [])):
            previous = old.get(field) or []
            defaults = base.get(field) or []
            crit[field] = [
                previous[indices[label]] if part in parts and indices.get(label, len(previous)) < len(previous)
                else defaults[i] if field != "miak" and i < len(defaults) else empty
                for i, label in enumerate(crit["labels"])]
    crit["minimum"] = old.get("minimum", "") if "yeterlilik" in parts else (base.get("minimum") or "")
    crit = rules.validate_criteria(crit)
    rule = ({k: src[k] for k in ("pass_mark", "diff_threshold", "vize_weight", "final_min")} if "kurallar" in parts
            else {"pass_mark": 50, "diff_threshold": rules.DEFAULT_DIFF, "vize_weight": 40, "final_min": 35})
    d.execute("insert into courses(term,studio,criteria,pass_mark,diff_threshold,submission_url,vize_weight,"
              "final_min,calc) values(?,?,?,?,?,'',?,?,?)",
              (term, src["studio"], json.dumps(crit, ensure_ascii=False), rule["pass_mark"], rule["diff_threshold"],
               rule["vize_weight"], rule["final_min"], rules.CALC_CURRENT))
    cid = d.execute("select last_insert_rowid()").fetchone()[0]
    todo = []
    for gr in groups:
        unit = gr["unit"] if "birimler" in parts else ""
        d.execute("insert into groups(course_id,code,unit) values(?,?,?)", (cid, gr["code"], unit))
        gid = d.execute("select last_insert_rowid()").fetchone()[0]
        linked = 0
        if "hocalar" in parts:
            for u in d.execute("select u.* from group_teachers gt join users u on u.id=gt.user_id "
                               "where gt.group_id=? order by u.name", (gr["id"],)).fetchall():
                if not u["active"] or u["role"] != "teacher":
                    todo.append(f"{u['name']} hesabı pasif. Grup {gr['code']} için yürütücüleri kontrol edin.")
                    continue
                d.execute("insert into group_teachers values(?,?)", (gid, u["id"]))
                linked += 1
        if not linked:
            todo.append(f"Grup {gr['code']} için yürütücü atayın.")
    if "tanim" in parts:
        row = d.execute("select fields from miak_dossier where course_id=?", (src["id"],)).fetchone()
        if row:
            fields = {k: v for k, v in json.loads(row[0]).items() if k != "feedback"}  # geri bildirim döneme aittir
            d.execute("insert into miak_dossier(course_id, fields) values(?,?)",
                      (cid, json.dumps(fields, ensure_ascii=False)))
    todo += ["Grup ve öğrenci dağıtımını Karne ve Dönem Planlama üzerinden tamamlayın.",
             "Teslim tarihlerini belirleyin.",
             "Öğrenciler eklendikten sonra bağımsız jüri dağıtımını onaylayın ve hakemleri seçin."]
    if crit.get("miak") and any(crit["miak"]):
        todo.append("MiAK eşlemesi taslak olarak geldi: gözden geçirip onaya gönderin.")
    else:
        todo.append("MiAK eşlemesini yapın.")
    if not crit["topic"]:
        todo.append("Bu dönemin proje konusunu yazın.")
    log(d, actor, "stüdyo önceki dönemden kopyalandı",
        f"{src['term']} → {term} Stüdyo {src['studio']}: {', '.join(sorted(parts))}")
    return cid, todo


def removable_enrollments(d, course, group_id=None):
    """Satır menüsü, Excel listesi ve silme işlemi için ortak koruma."""
    if course["closed"]:
        return set()
    return {r[0] for r in d.execute(
        "select e.id from active_enrollments e where e.course_id=? and (? is null or e.group_id=?) "
        "and e.vize1 is null and e.vize2 is null and e.vize1_absent=0 and e.vize2_absent=0 "
        "and not exists(select 1 from reviews r where r.enrollment_id=e.id and r.locked_at is not null) "
        "and not exists(select 1 from score_drafts s join reviews r on r.id=s.review_id where r.enrollment_id=e.id) "
        "and not exists(select 1 from review_reopens o where o.enrollment_id=e.id) "
        "and not exists(select 1 from guest_entries ge where ge.enrollment_id=e.id) "
        "and not exists(select 1 from files f where f.enrollment_id=e.id) "
        "and not exists(select 1 from submissions s where s.enrollment_id=e.id)",
        (course["id"], group_id, group_id))}


def remove_enrollment(d: sqlite3.Connection, course: sqlite3.Row, eid: int, group_id: int | None, actor: int) -> None:
    """Hiç puanı ve vizesi olmayan kaydı stüdyodan çıkarır (yanlış eklenen öğrenci). Öğrencinin kimliği ve başka
    dönemlerdeki kayıtları etkilenmez."""
    if not d.in_transaction:
        d.execute("begin immediate")
    e = d.execute("select e.*, s.number from active_enrollments e join students s on s.id=e.student_id "
                  "where e.id=? and e.course_id=?", (eid, course["id"])).fetchone()
    if not e or (group_id is not None and e["group_id"] != group_id):
        raise ValueError("Kayıt bulunamadı.")
    if eid not in removable_enrollments(d, course, group_id):
        raise ValueError("Notu, taslağı, katılım kaydı, dosyası ya da proje teslimi olan öğrenci çıkarılamaz.")
    d.execute("delete from extensions where enrollment_id=?", (eid,))
    for t in ("panel_scores", "reviews", "decisions"):
        d.execute(f"delete from {t} where enrollment_id=?", (eid,))
    d.execute("delete from enrollments where id=?", (eid,))
    log(d, actor, "öğrenci çıkarıldı", f"{course['id']}: {e['number']}")


def set_absent(d: sqlite3.Connection, course: sqlite3.Row, eid: int, absent: bool, actor: int,
               group_id: int | None = None) -> bool:
    """Devamsızlık: işaretlenince kilitsiz bağımsız jüri görevleri serbest kalır; kaldırılınca var olan puanlar
    korunur ve eksik görevler yeniden dağıtılır."""
    sql = "update enrollments set absent=? where id=? and course_id=?" + (" and group_id=?" if group_id else "")
    n = d.execute(sql, (1 if absent else 0, eid, course["id"], *([group_id] if group_id else []))).rowcount
    if not n:
        return False
    if absent:
        d.execute("update reviews set user_id=null where enrollment_id=? and role in ('Dış 1','Dış 2') "
                  "and locked_at is null", (eid,))
    else:
        distribute(d, course["id"], actor, only=[eid])
    log(d, actor, "devam durumu", f"{eid}={1 if absent else 0}")
    return True


def units(d: sqlite3.Connection, course_id: int) -> dict[str, list[sqlite3.Row]]:
    """Birim anahtarı → gruplar. Birim, ortak yürüyen grupların birleşimidir."""
    out: dict[str, list[sqlite3.Row]] = {}
    for gr in d.execute("select * from groups where course_id=? order by id", (course_id,)):
        out.setdefault(unit_key(gr), []).append(gr)
    return out


def set_units(d: sqlite3.Connection, course_id: int, text: str, actor: int) -> None:
    """'A,B' biçiminde satırlar: her satır ortak yürüyen grupları tanımlar."""
    codes = {r["code"].casefold(): r["code"] for r in d.execute("select code from groups where course_id=?", (course_id,))}
    seen, plan = set(), []
    for line in text.strip().splitlines():
        parts = [p.strip() for p in line.replace("+", ",").replace(";", ",").split(",") if p.strip()]
        if not parts:
            continue
        if len(parts) < 2:
            raise ValueError(f"'{line.strip()}': ortak birim en az iki grup içermeli.")
        real = []
        for p in parts:
            if p.casefold() not in codes:
                raise ValueError(f"'{p}' adlı grup yok.")
            if p.casefold() in seen:
                raise ValueError(f"'{p}' grubu iki ortak birimde yer alıyor.")
            seen.add(p.casefold())
            real.append(codes[p.casefold()])
        plan.append(sorted(real))
    d.execute("update groups set unit='' where course_id=?", (course_id,))
    for members in plan:
        key = "+".join(members)
        for code in members:
            d.execute("update groups set unit=? where course_id=? and code=?", (key, course_id, code))
    log(d, actor, "ortak birimler", f"{course_id}: " + (" | ".join("+".join(m) for m in plan) or "yok"))




MIAK_LEVELS = ("Yüksek", "Orta", "Sınırda geçer")


def passes(item: dict, pass_mark: float) -> bool:
    """Dönem notu varsa ona (ve final barajına), yoksa final notuna göre geçiyor mu."""
    if item["term"] is not None:
        return item["term"] >= pass_mark and not item["below_min"]
    return item["final"] is not None and item["final"] >= pass_mark


def miak_selection(d: sqlite3.Connection, course: sqlite3.Row, results: list[dict] | None = None) -> dict:
    """v0.6 deneme verisi için eski seçim. Güncel raporlar evidence.inspect kullanır.

    Her birim için en çok üç MiAK örnek projesi seçer: Yüksek, Orta, Sınırda geçer.

    Seçim geçen projeler arasından yapılır (dönem notu varsa ona ve final barajına, yoksa final notuna göre):
      * Yüksek: en yüksek not,
      * Orta: geçenlerin ortancası,
      * Sınırda geçer: geçenler içinde en düşük not (MiAK Akreditasyon Koşulları 2025, EK 3: bir "geçer"
        düzeydeki ve bir "en yüksek not" almış öğrenci örneği).
    Birimde geçen proje yoksa yalnızca Yüksek ve Orta seçilir. Aynı proje birden fazla düzeye denk gelirse
    tek kez seçilir ve düzeyleri birlikte yazılır (ör. "Orta / Sınırda geçer"). Devamsızlar dışarıda kalır.
    Dönüş: {birim: [{"level": "Yüksek", "levels": ["Yüksek"], "item": ...}, ...]} (yüksekten düşüğe)
    """
    results = results if results is not None else course_results(d, course)
    by_unit: dict[str, list[dict]] = {}
    gmap = {gr["id"]: gr for gr in d.execute("select * from groups where course_id=?", (course["id"],))}
    for it in results:
        if it["final"] is None:
            continue
        by_unit.setdefault(unit_key(gmap[it["e"]["group_id"]]), []).append(it)
    out = {}
    for u, items in units(d, course["id"]).items():
        cand = sorted(by_unit.get(u, []), key=lambda x: (x["term"] if x["term"] is not None else x["final"], x["e"]["id"]))
        picks = []
        if cand:
            pool = [i for i, it in enumerate(cand) if passes(it, course["pass_mark"])]
            idx = {}
            if pool:
                idx = {"Yüksek": pool[-1], "Orta": pool[(len(pool) - 1) // 2], "Sınırda geçer": pool[0]}
            else:
                idx = {"Yüksek": len(cand) - 1, "Orta": (len(cand) - 1) // 2}
            by_index: dict[int, list[str]] = {}
            for lv in MIAK_LEVELS:
                if lv in idx:
                    by_index.setdefault(idx[lv], []).append(lv)
            for i in sorted(by_index, reverse=True):
                picks.append({"level": " / ".join(by_index[i]), "levels": by_index[i], "item": cand[i]})
        out[u] = picks
    return out


# ------------------------------------------------------------------ konuk jüri
def add_guest(d: sqlite3.Connection, course_id: int, group_id: int, name: str, institution: str, actor: int) -> int:
    """Grubun yürütücüsünün davet ettiği konuk jüri üyesini ekler. Konuğun hesabı yoktur; notunu yürütücü girer."""
    name = " ".join(name.split())[:100]
    if len(name) < 3:
        raise ValueError("Konuk jüri üyesinin adını ve soyadını yazın.")
    institution = " ".join(institution.split())[:150]
    if d.execute("select 1 from jury_guests where group_id=? and lower(name)=lower(?) and active=1",
                 (group_id, name)).fetchone():
        raise ValueError(f"{name} bu grubun konuk jürisinde zaten var.")
    d.execute("insert into jury_guests(course_id,group_id,name,institution,invited_by) values(?,?,?,?,?)",
              (course_id, group_id, name, institution, actor))
    log(d, actor, "konuk jüri eklendi", f"{course_id}/{group_id}: {name} ({institution})")
    return d.execute("select last_insert_rowid()").fetchone()[0]


def guests(d: sqlite3.Connection, course_id: int, group_id: int | None = None,
           active_only: bool = False) -> list[sqlite3.Row]:
    sql = ("select jg.*, gr.code as group_code, inv.name as inviter, "
           "(select count(*) from panel_scores p where p.guest_id=jg.id) as n_scores, "
           "(select round(avg(score),1) from panel_scores p where p.guest_id=jg.id) as avg_score "
           "from jury_guests jg join groups gr on gr.id=jg.group_id left join users inv on inv.id=jg.invited_by "
           "where jg.course_id=?")
    args: list = [course_id]
    if group_id is not None:
        sql += " and jg.group_id=?"
        args.append(group_id)
    if active_only:
        sql += " and jg.active=1"
    return d.execute(sql + " order by gr.code, jg.id", args).fetchall()


def guest_report(d: sqlite3.Connection, course: sqlite3.Row, results: list[dict]) -> list[dict]:
    """Konuk jüri katkısı (MiAK 1.7.1 g): kim, hangi grup, kaç proje, aynı projelerde yürütücüyle farkı."""
    own = {it["e"]["id"]: p["score"] for it in results for p in it["panel"] if p["guest_id"] == 0}
    rows = []
    for g in guests(d, course["id"]):
        diffs = [r["score"] - own[r["enrollment_id"]] for r in
                 d.execute("select * from panel_scores where guest_id=?", (g["id"],)) if r["enrollment_id"] in own]
        rows.append({"g": g, "diff": round(mean(diffs), 1) if diffs else None})
    return rows


# ------------------------------------------------------------------ koordinatörler
def coordinators(d: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    """Stüdyo → koordinatör (kullanıcı satırı)."""
    return {r["studio"]: r for r in d.execute(
        "select sc.studio, u.* from studio_coordinators sc join users u on u.id=sc.user_id")}


def coordinated_studios(d: sqlite3.Connection, user_id: int) -> set[str]:
    return {r[0] for r in d.execute("select studio from studio_coordinators sc join users u on u.id=sc.user_id "
                                    "where sc.user_id=? and u.active=1", (user_id,))}


def pending_own_reviews(d: sqlite3.Connection, course_id: int, user_id: int) -> int:
    """Kullanıcının bu stüdyoda henüz kilitlemediği bağımsız (dış) görüş sayısı."""
    return d.execute("select count(*) from reviews r join active_enrollments e on e.id=r.enrollment_id "
                     "where e.course_id=? and e.absent=0 and r.user_id=? and r.role in ('Dış 1','Dış 2') "
                     "and r.locked_at is null", (course_id, user_id)).fetchone()[0]


# ------------------------------------------------------------------ hesaplar ve giriş türleri
KINDS = {"yurutucu": "Yürütücü", "hakem": "Hakem"}
ACCOUNT_TYPES = {"genel": "Genel koordinatör", "koordinator": "Stüdyo koordinatörü", **KINDS}


def create_account(d: sqlite3.Connection, name: str, kind: str, actor: int, demo: bool,
                   studio: str | None = None, email: str = "", staff_no: str = "") -> tuple[int, str, str | None]:
    """Yeni hoca hesabı açar. Kimlik kurumsal e-posta ya da personel numarasıdır (en az biri zorunlu).
    kind: 'yurutucu', 'hakem', 'koordinator' (studio ile) ya da 'genel'. Koordinatör ve genel koordinatör
    yürütücü hesabıdır; görev ayrıca kaydedilir. Dönüş: (kimlik, kullanıcı adı, parola; deneme kipinde None)."""
    name = " ".join(name.split())[:100]
    email, staff_no = email.strip().lower()[:120], staff_no.strip()[:32]
    if len(name) < 3:
        raise ValueError("Ad soyad yazın.")
    if kind not in ACCOUNT_TYPES:
        raise ValueError("Hesap türü geçersiz.")
    if kind == "koordinator" and not studio:
        raise ValueError("Koordinatör hesabı için stüdyo seçin.")
    if not email and not staff_no:
        raise ValueError("Kurumsal e-posta ya da personel numarası yazın; ad soyad kimlik olarak kullanılmaz.")
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ValueError("E-posta geçersiz.")
    if staff_no and not re.fullmatch(r"[A-Za-z0-9._-]{2,32}", staff_no):
        raise ValueError("Personel numarası geçersiz.")
    row = find_account(d, email, staff_no)
    if row:
        # v0.10: aynı kişiye ikinci hesap açılmaz. Koordinatörlük ve genel koordinatörlük görevi mevcut hesaba
        # eklenir; parola ve diğer görevler değişmez. Kapalı hesap kendiliğinden yeniden açılmaz.
        if row["role"] != "teacher" or not row["active"]:
            raise ValueError(f"Bu kimlikle kapalı ya da hoca olmayan bir hesap var ({row['username']}). "
                             "Kapalı hesap kendiliğinden açılmaz; yöneticiye başvurun.")
        if kind == "koordinator":
            d.execute("insert or replace into studio_coordinators values(?,?)", (studio, row["id"]))
            log(d, actor, "koordinatör atandı", f"Stüdyo {studio}: {row['id']} (mevcut hesap)")
            return row["id"], row["username"], None
        if kind == "genel":
            set_general_coordinator(d, row["id"], actor)
            return row["id"], row["username"], None
        raise ValueError(f"Bu e-posta ya da personel numarasıyla zaten bir hesap var: {row['name']} "
                         f"({row['username']}). Yeni hesap açılmadı, parolası değişmedi. Yürütücülük, bağımsız "
                         f"jüri ve hakemlik görevlerini stüdyo sayfasından bu hesaba atayın.")
    uid, username, pw = _insert_user(d, name, email, staff_no, "hakem" if kind == "hakem" else "yurutucu", actor, demo)
    label = f"Stüdyo {studio} koordinatörü" if kind == "koordinator" else ACCOUNT_TYPES[kind]
    log(d, actor, "hesap açıldı", f"{username}: {label}")
    if kind == "koordinator":
        d.execute("insert or replace into studio_coordinators values(?,?)", (studio, uid))
        log(d, actor, "koordinatör atandı", f"Stüdyo {studio}: {uid}")
    if kind == "genel":
        set_general_coordinator(d, uid, actor)
    return uid, username, pw


def update_identity(d: sqlite3.Connection, user_id: int, email: str, staff_no: str, actor: int) -> None:
    """Eski hesaplarda eksik kimlik bilgisini tamamlar. Başka hesaba ait e-posta/numara kabul edilmez."""
    email, staff_no = email.strip().lower(), staff_no.strip()
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ValueError("E-posta geçersiz.")
    for col, val in (("lower(email)", email), ("staff_no", staff_no)):
        if val and d.execute(f"select 1 from users where {col}=? and id<>?", (val, user_id)).fetchone():
            raise ValueError(f"{val} başka bir hesaba ait. Aynı kişiyse hesapları birleştirmek için yöneticiye başvurun.")
    d.execute("update users set email=?, staff_no=? where id=?", (email, staff_no, user_id))
    log(d, actor, "kimlik bilgisi güncellendi", f"{user_id}: {email} {staff_no}")


def login_modes(d: sqlite3.Connection, user: sqlite3.Row) -> list[str]:
    """Kullanıcının seçebileceği giriş türleri: 'admin', 'genel', 'coord:<stüdyo>', 'yurutucu', 'hakem'.

    Yürütücü girişi: yürütücü hesabı, bir grupta yürütücü ya da başka stüdyoya bağımsız jüri olan herkes.
    Hakem girişi: hakem hesabı ya da bir stüdyoda hakem olarak atanmış herkes. Koordinatör girişi: koordinatörü
    olduğu her stüdyo için ayrı. Genel koordinatör girişi: genel koordinatör olarak atanan hesap.
    """
    if user["role"] == "admin":
        return ["admin"]
    if user["role"] != "teacher":
        return []
    uid = user["id"]
    out = ["genel"] if general_coordinator(d) == uid else []
    if karne_coordinator(d) == uid:
        out.append("karne")
    out += [f"coord:{s}" for s in sorted(coordinated_studios(d, uid), key=_roman_key)]
    kind = user["kind"] if "kind" in user.keys() else "yurutucu"
    if kind != "hakem" or d.execute("select 1 from group_teachers where user_id=? union select 1 from reviews "
                                    "where user_id=? and role in ('Dış 1','Dış 2') limit 1", (uid, uid)).fetchone():
        out.append("yurutucu")
    if kind == "hakem" or d.execute("select 1 from moderators where user_id=? limit 1", (uid,)).fetchone():
        out.append("hakem")
    return out


def default_mode(d: sqlite3.Connection, user: sqlite3.Row) -> str | None:
    """Giriş türü seçilmediyse: yönetici > genel > koordinatör > grubu olan yürütücü > hakem > yürütücü."""
    modes = login_modes(d, user)
    if not modes:
        return None
    if modes[0] in ("yurutucu",) and "hakem" in modes and not d.execute(
            "select 1 from group_teachers where user_id=? limit 1", (user["id"],)).fetchone():
        return "hakem"
    return modes[0]


def mode_label(mode: str | None) -> str:
    if mode == "karne":
        return "Karne Koordinatörü"
    if mode == "admin":
        return "Yönetici"
    if mode == "genel":
        return "Genel koordinatör"
    if mode and mode.startswith("coord:"):
        return f"Stüdyo {mode[6:]} koordinatörü"
    return {"yurutucu": "Yürütücü", "hakem": "Hakem"}.get(mode or "", "")


def _roman_key(s: str):
    from .miak import _roman
    return _roman(s)


# ------------------------------------------------------------------ bağımsız jüri dağıtımı
def external_pool(d: sqlite3.Connection, course_id: int) -> list[sqlite3.Row]:
    """Koordinatörün başka stüdyolardan seçtiği bağımsız jüri hocaları."""
    return d.execute("select u.* from external_raters x join users u on u.id=x.user_id where x.course_id=? "
                     "order by u.name", (course_id,)).fetchall()


def _distribution_state(d: sqlite3.Connection, course_id: int, only: list[int] | None = None):
    internal = {}
    for r in d.execute("select gt.user_id, case when g.unit<>'' then g.unit else g.code end as unit "
                       "from group_teachers gt join groups g on g.id=gt.group_id join users u on u.id=gt.user_id "
                       "where g.course_id=? and u.active=1", (course_id,)):
        internal[r["user_id"]] = r["unit"]
    all_internal = {r[0] for r in d.execute("select gt.user_id from group_teachers gt join groups g "
                                            "on g.id=gt.group_id where g.course_id=?", (course_id,))}
    external = [r["id"] for r in external_pool(d, course_id) if r["active"] and r["id"] not in all_internal]
    load = Counter(r[0] for r in d.execute(
        "select r.user_id from reviews r join active_enrollments e on e.id=r.enrollment_id where e.course_id=? "
        "and r.role in ('Dış 1','Dış 2') and r.user_id is not null", (course_id,)))
    students = []
    for e in d.execute("select e.id, case when g.unit<>'' then g.unit else g.code end as unit from active_enrollments e "
                       "join groups g on g.id=e.group_id where e.course_id=? and e.absent=0 order by e.id", (course_id,)):
        if only is not None and e["id"] not in only:
            continue
        rv = d.execute("select user_id from reviews where enrollment_id=? and role in ('Dış 1','Dış 2')",
                       (e["id"],)).fetchall()
        have = [r[0] for r in rv if r[0] is not None]
        students.append({"id": e["id"], "unit": e["unit"], "have": have, "need": 2 - len(have)})
    return students, internal, external, load


def release_invalid(d: sqlite3.Connection, course_id: int) -> int:
    """Kilitsiz ve artık geçersiz bağımsız jüri görevlerini serbest bırakır: kapalı hesap, devamsız öğrenci,
    stüdyodan/havuzdan çıkarılan hoca, öğrencinin birimine geçmiş hoca. Kilitli görüşlere dokunulmaz."""
    internal = {}
    for r in d.execute("select gt.user_id, case when g.unit<>'' then g.unit else g.code end as unit "
                       "from group_teachers gt join groups g on g.id=gt.group_id where g.course_id=?", (course_id,)):
        internal[r["user_id"]] = r["unit"]
    pool = {r[0] for r in d.execute("select user_id from external_raters where course_id=?", (course_id,))}
    n = 0
    for r in d.execute("select r.id, r.user_id, e.absent, u.active, case when g.unit<>'' then g.unit else g.code end as unit "
                       "from reviews r join active_enrollments e on e.id=r.enrollment_id join groups g on g.id=e.group_id "
                       "join users u on u.id=r.user_id where e.course_id=? and r.role in ('Dış 1','Dış 2') "
                       "and r.locked_at is null", (course_id,)).fetchall():
        uid = r["user_id"]
        valid = r["active"] and not r["absent"] and (
            (uid in internal and internal[uid] != r["unit"]) or (uid not in internal and uid in pool))
        if not valid:
            d.execute("update reviews set user_id=null where id=?", (r["id"],))
            n += 1
    return n


def distribute(d: sqlite3.Connection, course_id: int, actor: int | None, seed: int | None = None,
               only: list[int] | None = None, dry: bool = False) -> dict:
    """Eksik bağımsız jüri görevlerini dağıtır. Kilitli görevler yeniden dağıtılmaz.

    dry=True: hiçbir şey kaydetmeden aynı planı döndürür (koordinatörün ön izlemesi). Tohum stüdyo kimliğinden
    gelir; böylece ön izleme ile gerçek dağıtım aynıdır.
    Dönüş: {"assigned": n, "missing": {kayıt: (eksik, neden)}, "load": {hoca: yük}}"""
    seed = course_id if seed is None else seed
    d.execute("savepoint dist")
    try:
        released = release_invalid(d, course_id)
        students, internal, external, load = _distribution_state(d, course_id, only)
        plan, missing = rules.plan_external(students, internal, external, load, seed=seed)
        n = 0
        for st in students:
            new = plan.get(st["id"], [])
            for uid in new:
                slot = d.execute("select id from reviews where enrollment_id=? and role in ('Dış 1','Dış 2') "
                                 "and user_id is null order by role limit 1", (st["id"],)).fetchone()
                d.execute("update reviews set user_id=? where id=?", (uid, slot["id"]))
                n += 1
        final_load = Counter(r[0] for r in d.execute(
            "select r.user_id from reviews r join active_enrollments e on e.id=r.enrollment_id where e.course_id=? "
            "and e.absent=0 and r.role in ('Dış 1','Dış 2') and r.user_id is not null", (course_id,)))
        for t in list(internal) + external:
            final_load.setdefault(t, 0)
    except Exception:
        d.execute("rollback to dist")
        d.execute("release dist")
        raise
    if dry:
        d.execute("rollback to dist")
    elif n or released:
        log(d, actor, "bağımsız jüri dağıtıldı", f"{course_id}: {n} görev, {released} serbest bırakıldı, "
                                               f"{sum(v[0] for v in missing.values())} eksik")
    d.execute("release dist")
    return {"assigned": n, "missing": missing, "load": dict(final_load),
            "internal": internal, "external": external}


def add_external_rater(d: sqlite3.Connection, course: sqlite3.Row, user_id: int, actor: int) -> None:
    u = d.execute("select * from users where id=? and role='teacher' and active=1", (user_id,)).fetchone()
    if not u or u["kind"] == "hakem":
        raise ValueError("Bağımsız jüri için etkin bir yürütücü hesabı seçin.")
    if d.execute("select 1 from group_teachers gt join groups g on g.id=gt.group_id where g.course_id=? "
                 "and gt.user_id=?", (course["id"], user_id)).fetchone():
        raise ValueError(f"{u['name']} bu stüdyoda yürütücü; zaten dağıtıma katılıyor.")
    d.execute("insert or ignore into external_raters(course_id,user_id,added_by) values(?,?,?)",
              (course["id"], user_id, actor))
    log(d, actor, "bağımsız jüri havuzuna eklendi", f"{course['id']}: {u['username']}")


def remove_external_rater(d: sqlite3.Connection, course: sqlite3.Row, user_id: int, actor: int) -> None:
    d.execute("delete from external_raters where course_id=? and user_id=?", (course["id"], user_id))
    release_invalid(d, course["id"])
    log(d, actor, "bağımsız jüri havuzundan çıkarıldı", f"{course['id']}: {user_id}")


def add_group_teacher(d: sqlite3.Connection, course: sqlite3.Row, group_id: int, user_id: int, actor: int) -> None:
    """Dönemlik görev ataması: var olan hesabı bir gruba yürütücü olarak ekler (hesap açma ayrı işlemdir)."""
    gr = d.execute("select * from groups where id=? and course_id=?", (group_id, course["id"])).fetchone()
    u = d.execute("select * from users where id=? and role='teacher' and active=1", (user_id,)).fetchone()
    if not gr or not u:
        raise ValueError("Grup ya da etkin hoca hesabı bulunamadı.")
    if d.execute("select 1 from group_teachers gt join groups g on g.id=gt.group_id where g.course_id=? "
                 "and gt.user_id=?", (course["id"], user_id)).fetchone():
        raise ValueError(f"{u['name']} bu stüdyoda zaten bir grupta.")
    d.execute("delete from external_raters where course_id=? and user_id=?", (course["id"], user_id))
    d.execute("insert into group_teachers values(?,?)", (group_id, user_id))
    release_invalid(d, course["id"])  # artık kendi birimine dış görev düşmesin
    log(d, actor, "yürütücü göreve eklendi", f"{course['id']}/{gr['code']}: {u['username']}")


def remove_group_teacher(d: sqlite3.Connection, course: sqlite3.Row, group_id: int, user_id: int, actor: int) -> None:
    """Görevden çıkarma yalnızca bu stüdyo-dönemi etkiler: hesap, diğer stüdyolar ve kilitli görüşler korunur."""
    left = d.execute("select count(*) from group_teachers where group_id=?", (group_id,)).fetchone()[0]
    if left <= 1:
        raise ValueError("Grubun son yürütücüsü çıkarılamaz; önce başka bir yürütücü ekleyin.")
    d.execute("delete from group_teachers where group_id=? and user_id=? and group_id in "
              "(select id from groups where course_id=?)", (group_id, user_id, course["id"]))
    release_invalid(d, course["id"])
    log(d, actor, "yürütücü görevden çıkarıldı", f"{course['id']}/{group_id}: {user_id}")


# ------------------------------------------------------------------ dönem kapatma
def close_issues(d: sqlite3.Connection, course: sqlite3.Row, results: list[dict] | None = None) -> list[str]:
    """Dönemi kapatmayı engelleyen eksikler (devamsızlar hariç), tek liste."""
    results = results if results is not None else course_results(d, course)
    out = []
    for it in results:
        e = it["e"]
        if e["absent"]:
            continue
        who = f"{e['number']} {e['student_name'] or e['label']} (Grup {e['group_code']})"
        if course["vize_weight"] > 0:
            for k, ex in enumerate(it["exams"], 1):
                if ex["value"] is None:
                    out.append(f"{who}: {k}. vize notu eksik ({rules.VIZE_CLOSE_REASON[ex['code']]})")
        if it["unassigned"]:
            out.append(f"{who}: {it['unassigned']} bağımsız jüri atanmadı")
        missing = []
        for k in ("Ekip", "Dış 1", "Dış 2"):
            row = it["ops"].get(k)
            if row is not None and row["locked_at"]:
                continue
            if k != "Ekip" and (row is None or row["user_id"] is None):
                continue  # atanmamış görev yukarıda sayıldı
            missing.append(ROLE_NAMES[k])
        if missing:
            out.append(f"{who}: kilitlenmemiş görüş ({', '.join(missing)})")
        if it["status"] == "Hakemde":
            mod = it["ops"].get("Moderatör")
            out.append(f"{who}: hakem kararı bekleniyor" + ("" if mod else " (uygun hakem atanmadı)"))
    return out


ROLE_NAMES = {"Ekip": "Fiziksel jüri", "Dış 1": "Bağımsız jüri 1", "Dış 2": "Bağımsız jüri 2", "Moderatör": "Hakem"}


# ------------------------------------------------------------------ kilitli görüşü yeniden açma
def reopen_review(d: sqlite3.Connection, review_id: int, reason: str, actor: int) -> None:
    """Yetkili kişi kilitli görüşü gerekçeyle yeniden açar; notu kendisi değiştiremez. Eski değerler saklanır,
    görüş ilgili değerlendiriciye (fiziksel jüride grubun yürütücülerine) düzeltme için açılır."""
    reason = " ".join(reason.split())[:600]
    if len(reason) < 5:
        raise ValueError("Yeniden açma gerekçesini yazın.")
    r = d.execute("select * from reviews where id=?", (review_id,)).fetchone()
    if not r or not r["locked_at"]:
        raise ValueError("Yalnızca kilitli görüş yeniden açılabilir.")
    if r["role"] == "Moderatör" or d.execute("select 1 from decisions where enrollment_id=?",
                                             (r["enrollment_id"],)).fetchone():
        raise ValueError("Hakem kararı verilmiş projede görüş yeniden açılamaz.")
    panel = [dict(x) for x in d.execute("select guest_id, levels, score from panel_scores where enrollment_id=?",
                                        (r["enrollment_id"],))] if r["role"] == "Ekip" else None
    d.execute("insert into review_reopens(review_id,enrollment_id,role,old_levels,old_score,old_note,old_panel,reason,"
              "opened_by) values(?,?,?,?,?,?,?,?,?)",
              (review_id, r["enrollment_id"], r["role"], r["levels"], r["score"], r["note"],
               json.dumps(panel) if panel is not None else None, reason, actor))
    # Hakeme atanmış ama henüz kör görüş verilmemişse atama kalkar (proje yeniden eksik durumuna düşer).
    d.execute("delete from reviews where enrollment_id=? and role='Moderatör' and locked_at is null", (r["enrollment_id"],))
    if r["role"] == "Ekip":
        # Konuk jüri ekranı kilitli değerlerle açılsın: eski sürümlerde konuk kaydı yoksa kilitli dökümden oluşur;
        # o sırada etkin olup puan vermemiş konuk "katılmadı" sayılmıştı.
        e = d.execute("select group_id from enrollments where id=?", (r["enrollment_id"],)).fetchone()
        have = {x[0] for x in d.execute("select guest_id from guest_entries where enrollment_id=?", (r["enrollment_id"],))}
        for x in panel or []:
            if x["guest_id"] and x["guest_id"] not in have:
                d.execute("insert into guest_entries(enrollment_id,guest_id,status,levels,updated_by) values(?,?,'puan',?,?)",
                          (r["enrollment_id"], x["guest_id"], x["levels"], actor))
                have.add(x["guest_id"])
        for (gid,) in d.execute("select id from jury_guests where group_id=? and active=1", (e["group_id"],)).fetchall():
            if gid not in have:
                d.execute("insert into guest_entries(enrollment_id,guest_id,status,updated_by) values(?,?,'katilmadi',?)",
                          (r["enrollment_id"], gid, actor))
    d.execute("update reviews set levels=null, score=null, locked_at=null where id=?", (review_id,))
    log(d, actor, "görüş düzeltme için yeniden açıldı", f"{review_id} ({r['role']}): {reason}")


def finish_reopen(d: sqlite3.Connection, review_id: int, user_id: int) -> None:
    """Yeniden açılmış görüş tekrar kilitlenince yeni değerleri düzeltme kaydına yazar."""
    op = d.execute("select id from review_reopens where review_id=? and relocked_at is null", (review_id,)).fetchone()
    if not op:
        return
    r = d.execute("select levels, score from reviews where id=?", (review_id,)).fetchone()
    d.execute("update review_reopens set new_levels=?, new_score=?, relocked_by=?, relocked_at=current_timestamp "
              "where id=?", (r["levels"], r["score"], user_id, op["id"]))


def reopen_history(d: sqlite3.Connection, course_id: int) -> list[sqlite3.Row]:
    return d.execute("select o.*, s.number, a.name as opener, b.name as fixer from review_reopens o "
                     "join active_enrollments e on e.id=o.enrollment_id join students s on s.id=e.student_id "
                     "join users a on a.id=o.opened_by left join users b on b.id=o.relocked_by "
                     "where e.course_id=? order by o.id desc", (course_id,)).fetchall()


def open_reopen(d: sqlite3.Connection, review_id: int) -> sqlite3.Row | None:
    return d.execute("select o.*, u.name as opener from review_reopens o join users u on u.id=o.opened_by "
                     "where review_id=? and relocked_at is null", (review_id,)).fetchone()


# ------------------------------------------------------------------ genel koordinatör
def karne_coordinator(d):
    row = d.execute("select u.id from users u join meta m on m.key='karne_coordinator' "
                    "and m.value=cast(u.id as text) where u.role='teacher' and u.active=1").fetchone()
    return row[0] if row else None


def general_coordinator(d: sqlite3.Connection) -> int | None:
    r = d.execute("select m.value from meta m join users u on u.id=cast(m.value as integer) "
                  "where m.key='genel_koordinator' and u.active=1").fetchone()
    return int(r[0]) if r else None


def set_general_coordinator(d: sqlite3.Connection, user_id: int | None, actor: int) -> None:
    if user_id is None:
        d.execute("delete from meta where key='genel_koordinator'")
    else:
        d.execute("insert or replace into meta values('genel_koordinator', ?)", (str(user_id),))
    log(d, actor, "genel koordinatör atandı", str(user_id or "—"))


def pending_summary(d: sqlite3.Connection, user_id: int, modes: list[str]) -> list[tuple[str, str, int]]:
    """Giriş sonrası görev listesi: [(giriş türü, açıklama, bekleyen işlem sayısı), ...]."""
    out = []
    for m in modes:
        if m.startswith("coord:"):
            n = sum(1 for c in d.execute("select * from courses where studio=? and closed=0", (m[6:],)).fetchall()
                    for it in course_results(d, c) if it["status"] in ("Hakemde",) or it["unassigned"])
            out.append((m, "Hakemdeki ya da bağımsız jürisi eksik proje", n))
        elif m == "yurutucu":
            n = d.execute(
                "select count(*) from reviews r join active_enrollments e on e.id=r.enrollment_id join courses c on "
                "c.id=e.course_id where c.closed=0 and e.absent=0 and r.locked_at is null and "
                "((r.role in ('Dış 1','Dış 2') and r.user_id=?) or (r.role='Ekip' and e.group_id in "
                "(select group_id from group_teachers where user_id=?)))", (user_id, user_id)).fetchone()[0]
            out.append((m, "Kilitlenmemiş görüş", n))
        elif m == "hakem":
            n = d.execute("select count(*) from reviews r join active_enrollments e on e.id=r.enrollment_id join courses c "
                          "on c.id=e.course_id where c.closed=0 and r.role='Moderatör' and r.user_id=? and "
                          "not exists(select 1 from decisions x where x.enrollment_id=e.id)", (user_id,)).fetchone()[0]
            out.append((m, "Karar bekleyen hakem görevi", n))
        elif m == "genel":
            n = d.execute("select count(*) from courses where closed=0").fetchone()[0]
            out.append((m, "Açık stüdyo-dönem", n))
        if m == "genel":
            n = d.execute("select count(*) from miak_current where action='submit' and actor_id<>?",
                          (user_id,)).fetchone()[0]
            out.append((m, "Onay bekleyen MiAK eşlemesi", n))
    return out


# ------------------------------------------------------------------ MiAK iyileştirme notları
def improvement_notes(d: sqlite3.Connection, course: sqlite3.Row) -> tuple[dict, dict]:
    """(bu dönemin notları {kod: satır}, aynı stüdyonun önceki döneminden gelen notlar {kod: satır})."""
    own = {r["code"]: r for r in d.execute("select n.*, u.name from improvement_notes n left join users u "
                                           "on u.id=n.user_id where course_id=?", (course["id"],))}
    prev = d.execute("select id, term from courses where studio=? and (created_at<? or (created_at=? and id<?)) "
                     "order by created_at desc, id desc limit 1",
                     (course["studio"], course["created_at"], course["created_at"], course["id"])).fetchone()
    old = {}
    if prev:
        old = {r["code"]: r for r in d.execute("select n.*, u.name, ? as term from improvement_notes n left join users u "
                                               "on u.id=n.user_id where course_id=?", (prev["term"], prev["id"]))}
    return own, old


# ------------------------------------------------------------------ Excel mantığında toplu liste girişi
def _row(status: str, msg: str, errors: dict | None = None) -> dict:
    """Tablo satırının sonucu. status: yeni, kayitli, tamam, uyari, hata, cikar."""
    return {"status": status, "msg": msg, "errors": errors or {}}


class _Rows:
    """Satır satır işlem: her satır kendi geri alma noktasında; hatalı satır diğerlerini etkilemez.
    dry=True (önizleme) ise sonunda hiçbir şey kaydedilmez."""

    def __init__(self, d: sqlite3.Connection, dry: bool):
        self.d, self.dry = d, dry

    def __enter__(self):
        self.d.execute("savepoint sheet")
        return self

    def __exit__(self, et, ev, tb):
        if et is not None or self.dry:
            self.d.execute("rollback to sheet")
        self.d.execute("release sheet")
        return False

    def one(self, fn):
        self.d.execute("savepoint sheet_row")
        try:
            out = fn()
        except ValueError as ex:
            self.d.execute("rollback to sheet_row")
            self.d.execute("release sheet_row")
            return _row("hata", str(ex))
        self.d.execute("release sheet_row")
        return out


def group_roster_rows(d: sqlite3.Connection, course: sqlite3.Row, group_id: int) -> list[dict]:
    """Yürütücünün tablosunda gösterilen kayıtlı öğrenciler (numara kimliktir, değiştirilemez)."""
    out = []
    removable = removable_enrollments(d, course, group_id)
    for e in d.execute("select e.id, s.number, s.name from active_enrollments e join students s "
                       "on s.id=e.student_id where e.course_id=? and e.group_id=? order by e.id",
                       (course["id"], group_id)).fetchall():
        out.append({"id": e["id"], "number": e["number"], "name": e["name"], "locked": e["id"] not in removable})
    return out


def apply_group_roster(d: sqlite3.Connection, course: sqlite3.Row, group_id: int, rows: list[dict], actor: int,
                       dry: bool = False) -> list[dict]:
    """Yürütücünün öğrenci tablosu. rows: [{id?, number, name, remove?}]. Grup otomatik atanır.
    Yeni numara eklenir; kayıtlı öğrencinin boş adı tamamlanır, dolu adı değiştirilmez (numara kimliktir);
    silinmek istenen kayıt yalnızca notu/dosyası yoksa çıkarılır. Dönüş: satır başına sonuç."""
    from . import sheet
    gr = d.execute("select * from groups where id=? and course_id=?", (group_id, course["id"])).fetchone()
    if not gr:
        raise ValueError("Grup bulunamadı.")
    rows = [{"id": int(r["id"]) if str(r.get("id") or "").isdigit() else None,
             "number": sheet.clean(r.get("number", "")), "name": sheet.clean(r.get("name", ""))[:100],
             "remove": bool(r.get("remove"))} for r in rows]
    if len(rows) > sheet.MAX_ROWS:
        raise ValueError(f"Tek seferde en çok {sheet.MAX_ROWS} satır aktarılabilir.")
    checks = sheet.validate(rows, "students")
    mine = {r["id"]: r for r in group_roster_rows(d, course, group_id)}
    out, new = [], []
    with _Rows(d, dry) as tx:
        for r, chk in zip(rows, checks):
            if r["id"] is not None:
                cur = mine.get(r["id"])
                if not cur:
                    out.append(_row("hata", "Bu kayıt grubunuzda değil."))
                elif r["remove"]:
                    def rm(eid=r["id"], no=cur["number"]):
                        remove_enrollment(d, course, eid, group_id, actor)
                        return _row("cikar", f"{no} listeden {'çıkarılacak' if dry else 'çıkarıldı'}.")
                    out.append(tx.one(rm))
                elif r["number"] and r["number"] != cur["number"]:
                    out.append(_row("hata", f"Kayıtlı numara değiştirilemez ({cur['number']}). Yanlışsa satırı "
                                           "silip doğru numarayı yeni satır olarak ekleyin.", {"number": "değiştirilemez"}))
                elif r["name"] and not cur["name"]:
                    d.execute("update students set name=? where number=?", (r["name"], cur["number"]))
                    out.append(_row("tamam", "Ad " + ("tamamlanacak." if dry else "tamamlandı.")))
                elif r["name"] and sheet.norm(r["name"]) != sheet.norm(cur["name"]):
                    out.append(_row("uyari", f"Kayıtlı ad korunur: {cur['name']}. Ad düzeltmesi için koordinatöre "
                                            "başvurun.", {"name": "kayıtlı ad korunur"}))
                else:
                    out.append(_row("kayitli", "Kayıtlı"))
                continue
            if r["remove"]:
                out.append(_row("cikar", "Kaydedilmeyecek."))
                continue
            if chk["errors"]:
                out.append(_row("hata", "; ".join(chk["errors"].values()), chk["errors"]))
                continue

            def add(r=r):
                st = d.execute("select * from students where number=?", (r["number"],)).fetchone()
                e = d.execute("select e.group_id, g.code from active_enrollments e join groups g on g.id=e.group_id "
                              "where e.course_id=? and e.student_id=?", (course["id"], st["id"])).fetchone() if st else None
                if e and e["group_id"] == group_id:
                    return _row("kayitli", "Zaten listenizde.")
                if e:
                    return _row("hata", f"Grup {e['code']} listesinde kayıtlı; koordinatöre başvurun.",
                                {"number": f"Grup {e['code']}'de"})
                eid = add_student(d, course, r["number"], r["name"], gr["code"], actor, distribute_now=False)
                new.append(eid)
                if st and st["name"] and r["name"] and sheet.norm(st["name"]) != sheet.norm(r["name"]):
                    return _row("uyari", f"{'Eklenecek' if dry else 'Eklendi'}; öğrencinin kayıtlı adı korunur: "
                                         f"{st['name']}.", {"name": "kayıtlı ad korunur"})
                return _row("yeni", "Eklenecek" if dry else "Eklendi")
            out.append(tx.one(add))
        if new and not dry:
            distribute(d, course["id"], actor, only=new)
        if not dry and out:
            n = Counter(x["status"] for x in out)
            log(d, actor, "grup listesi kaydedildi", f"{course['id']}/{gr['code']}: {n['yeni'] + n['uyari']} eklendi, "
                                                    f"{n['cikar']} çıkarıldı, {n['hata']} hatalı")
    return out


def _teacher_account(d: sqlite3.Connection, name: str, email: str, actor: int, demo: bool, kind: str = "yurutucu"):
    """Tablodaki bir hoca satırını hesaba bağlar: e-postayla kayıtlı hesap varsa onu kullanır (yeni hesap açılmaz).
    Yalnızca ad yazılmışsa ve bu adda hesap varsa durur: aynı adlı kişiler birleştirilmez.
    E-posta sütununa var olan bir hesabın kullanıcı adı da yazılabilir: o hesap bağlanır. E-postasız yazılan ad var
    olan bir hesabın adına benziyorsa (unvan, büyük/küçük harf ve Türkçe karakter farkı yok sayılır) işlem durur:
    aynı kişiyse kullanıcı adı/e-posta, farklı kişiyse yeni kişinin e-postası istenir.
    Dönüş: (kimlik, yeni hesapsa (ad, kullanıcı adı, parola), uyarı)."""
    email = (email or "").strip().lower()
    if email and "@" not in email:
        row = d.execute("select * from users where username=?", (email,)).fetchone()
        if not row:
            raise ValueError(f"'{email}' kullanıcı adında hesap yok. Kurumsal e-posta ya da kayıtlı bir kullanıcı adı "
                             f"yazın.")
        if row["role"] != "teacher" or not row["active"]:
            raise ValueError("Bu kullanıcı adının hesabı kapalı.")
        return row["id"], None, ""
    if email:
        row = find_account(d, email)
        if row:
            if row["role"] != "teacher" or not row["active"]:
                raise ValueError("Bu e-postanın hesabı kapalı.")
            return row["id"], None, ""
    elif d.execute("select 1 from users where lower(name)=lower(?) and role='teacher'", (name,)).fetchone():
        raise ValueError("Bu adda hesap var. Aynı kişiyse e-posta sütununa kullanıcı adını ya da e-postasını yazın; "
                         "farklı kişiyse yeni kişinin kurumsal e-postasını yazın (ad tek başına kimlik sayılmaz).")
    near = similar_accounts(d, name, email)
    if near and not email:
        raise ValueError("Benzer adlı hesap var: " + "; ".join(account_label(u) for u in near[:3]) +
                         ". Aynı kişiyse e-posta sütununa kullanıcı adını yazın; farklı kişiyse yeni kişinin kurumsal "
                         "e-postasını yazın.")
    uid, username, pw = _insert_user(d, " ".join(name.split())[:100], email, "", kind, actor, demo)
    log(d, actor, "hesap açıldı", f"{username}: {KINDS.get(kind, kind)}")
    warn = "" if email else "Yeni hesap e-postasız açıldı; sistem yöneticisi sonradan tamamlayabilir."
    if near:
        warn = ("Benzer adlı hesap var: " + "; ".join(account_label(u) for u in near[:3]) +
                ". Aynı kişiyse bu satırı silip kullanıcı adını yazın; yanlışlıkla açılırsa yönetici birleştirebilir.")
    return uid, (name, username, pw), warn


def apply_group_teachers(d: sqlite3.Connection, course: sqlite3.Row, group_id: int, rows: list[dict], actor: int,
                         demo: bool, dry: bool = False) -> tuple[list[dict], list[tuple[str, str, str]]]:
    """Koordinatörün yürütücü tablosu: rows [{name, email}]. Hesabı olan kişi yeniden hesap açılmadan gruba atanır;
    olmayan için hesap açılır. Dönüş: (satır sonuçları, yeni hesap bilgileri)."""
    from . import sheet
    rows = [{"name": sheet.clean(r.get("name", "")), "email": sheet.clean(r.get("email", "")).lower()} for r in rows]
    checks = sheet.validate(rows, "teachers")
    out, creds = [], []
    with _Rows(d, dry) as tx:
        for r, chk in zip(rows, checks):
            if chk["errors"]:
                out.append(_row("hata", "; ".join(chk["errors"].values()), chk["errors"]))
                continue

            def add(r=r):
                uid, cred, warn = _teacher_account(d, r["name"], r["email"], actor, demo)
                add_group_teacher(d, course, group_id, uid, actor)
                if cred and cred[2]:
                    creds.append(cred)
                verb = "atanacak" if dry else "atandı"
                if cred:
                    return _row("uyari" if warn else "yeni", f"Yeni hesap {'açılacak' if dry else 'açıldı'} ve {verb}."
                                + (f" {warn}" if warn else ""))
                return _row("yeni", f"Kayıtlı hesap; gruba {verb} (yeni hesap açılmaz).")
            out.append(tx.one(add))
    return out, ([] if dry else creds)


def create_accounts_bulk(d: sqlite3.Connection, rows: list[dict], kind: str, actor: int, demo: bool,
                         studio: str | None = None, dry: bool = False) -> tuple[list[dict], list[tuple[str, str, str]]]:
    """Hesaplar sayfasındaki tablo: rows [{name, email, staff_no}]. Kayıtlı kişi için yeni hesap açılmaz."""
    from . import sheet
    rows = [{"name": sheet.clean(r.get("name", "")), "email": sheet.clean(r.get("email", "")).lower(),
             "staff_no": sheet.clean(r.get("staff_no", ""))} for r in rows]
    if kind in ("koordinator", "genel") and len(rows) > 1:
        raise ValueError("Koordinatör ve genel koordinatör hesabı tek tek açılır (tabloda tek satır olmalı).")
    checks = sheet.validate(rows, "accounts")
    out, creds = [], []
    with _Rows(d, dry) as tx:
        for r, chk in zip(rows, checks):
            errs = dict(chk["errors"])
            if not r["email"] and not r["staff_no"] and not errs:
                errs["email"] = "E-posta ya da personel no gerekli"
            if errs:
                out.append(_row("hata", "; ".join(errs.values()), errs))
                continue
            def add(r=r):
                row = find_account(d, r["email"], r["staff_no"])
                if row and kind not in ("koordinator", "genel"):
                    return _row("kayitli", f"Hesabı zaten var: {row['username']}. Yeni hesap açılmaz.")
                near = similar_accounts(d, r["name"], r["email"])
                _, username, pw = create_account(d, r["name"], kind, actor, demo, studio, r["email"], r["staff_no"])
                if row:
                    return _row("tamam", f"{username} hesabına görev {'eklenecek' if dry else 'eklendi'}. "
                                "Parola değişmez.")
                if pw:
                    creds.append((r["name"], username, pw))
                if near:  # e-posta/personel no yeni kimlik; benzer ad yalnızca uyarıdır
                    return _row("uyari", f"{'Açılacak' if dry else 'Açıldı'}: {username}. Benzer adlı hesap var: "
                                + "; ".join(account_label(u) for u in near[:3]) + ". Aynı kişiyse bu satırı silin "
                                "(yanlışlıkla açılırsa yönetici birleştirebilir).")
                return _row("yeni", f"{'Açılacak' if dry else 'Açıldı'}: {username}")
            out.append(tx.one(add))
    return out, ([] if dry else creds)
