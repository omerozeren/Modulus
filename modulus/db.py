"""SQLite veri katmanı. Öğrenciler numarayla kalıcıdır: aynı öğrenci tüm stüdyolarda aynı kayıttır."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

USERS = """
create table if not exists {name}(
  id integer primary key,
  username text unique not null,
  name text not null,
  role text not null check(role in ('admin','teacher','guest')),
  pw_hash text,
  version integer not null default 0,
  active integer not null default 1
);
"""

SCHEMA = USERS.format(name="users") + """
create table if not exists courses(
  id integer primary key,
  term text not null,
  studio text not null,
  criteria text not null,
  pass_mark real not null default 50,
  diff_threshold real not null default 0,
  submission_url text not null default '',
  vize_weight real not null default 40,
  final_min real not null default 35,
  created_at text not null default current_timestamp,
  closed integer not null default 0,
  unique(term, studio)
);
create table if not exists groups(
  id integer primary key,
  course_id integer not null references courses(id),
  code text not null,
  unit text not null default '',
  unique(course_id, code)
);
create table if not exists group_teachers(
  group_id integer not null references groups(id),
  user_id integer not null references users(id),
  primary key(group_id, user_id)
);
create table if not exists moderators(
  course_id integer not null references courses(id),
  user_id integer not null references users(id),
  primary key(course_id, user_id)
);
create table if not exists students(
  id integer primary key,
  number text unique not null,
  name text not null default ''
);
create table if not exists enrollments(
  id integer primary key,
  course_id integer not null references courses(id),
  student_id integer not null references students(id),
  group_id integer not null references groups(id),
  label text not null,
  absent integer not null default 0,
  manual_flag integer not null default 0,
  project_url text not null default '',
  vize1 real,
  vize2 real,
  unique(course_id, student_id)
);
create table if not exists reviews(
  id integer primary key,
  enrollment_id integer not null references enrollments(id),
  role text not null check(role in ('Ekip','Dış 1','Dış 2','Moderatör')),
  user_id integer references users(id),
  levels text,
  score real,
  note text not null default '',
  locked_at text,
  unique(enrollment_id, role)
);
create table if not exists decisions(
  enrollment_id integer primary key references enrollments(id),
  user_id integer not null references users(id),
  final real not null,
  reason text not null,
  decided_at text not null default current_timestamp
);
-- Karne planları onaya kadar canlı öğrenci ve jüri kayıtlarından ayrıdır.
create table if not exists karne_pool(
  student_id integer primary key references students(id),
  status text not null
);
create table if not exists karne_history(
  student_id integer not null references students(id), period text not null, term text not null,
  studio text not null, grade text not null, result text not null, score real,
  teachers text not null, unresolved text not null, primary key(student_id,period)
);
create table if not exists karne_plans(
  id integer primary key, term text not null, period text not null unique, revision integer not null default 1,
  final integer not null default 0, data text not null
);
create table if not exists audit(
  id integer primary key,
  at text not null default current_timestamp,
  user_id integer,
  action text not null,
  detail text not null default ''
);
create table if not exists files(
  id integer primary key,
  course_id integer not null references courses(id),
  unit text not null,
  group_id integer references groups(id),
  enrollment_id integer references enrollments(id),
  category text not null check(category in ('kaynak','surec','miak')),
  title text not null default '',
  filename text not null,
  stored text not null,
  size integer not null,
  uploaded_by integer references users(id),
  uploaded_at text not null default current_timestamp
);
create table if not exists miak_choices(
  group_id integer not null references groups(id) on delete cascade,
  exam text not null, slot text not null,
  enrollment_id integer not null references enrollments(id) on delete cascade,
  reason text not null, primary key(group_id, exam, slot)
);
create table if not exists miak_dossier(
  course_id integer primary key references courses(id) on delete cascade,
  fields text not null
);
create table if not exists miak_curriculum(
  term text not null, code text not null, title text not null, kind text not null,
  outcomes text not null, contribution text not null, primary key(term,code)
);
create table if not exists meta(key text primary key, value text);
-- Konuk jüri: grubun yürütücüsü davet eder; fiziksel jürinin üyesidir. Hesabı yoktur, notunu yürütücü girer.
create table if not exists jury_guests(
  id integer primary key,
  course_id integer not null references courses(id),
  group_id integer not null references groups(id),
  name text not null,
  institution text not null default '',
  invited_by integer references users(id),
  active integer not null default 1,
  created_at text not null default current_timestamp
);
-- Fiziksel jüri dökümü: 'Ekip' görüşünü oluşturan tek tek notlar. guest_id 0 = yürütücü.
-- Ekip görüşü (fiziksel jüri) = yürütücü ekip puanı ve puan veren her konuğun puanının eşit ortalaması.
create table if not exists panel_scores(
  id integer primary key,
  enrollment_id integer not null references enrollments(id),
  guest_id integer not null default 0,
  levels text not null,
  score real not null,
  unique(enrollment_id, guest_id)
);
-- Stüdyo koordinatörü: sistem yöneticisinin atadığı hoca, o stüdyonun bütün dönemlerini yönetir.
create table if not exists studio_coordinators(
  studio text primary key,
  user_id integer not null references users(id)
);
-- Başka stüdyolardan bağımsız jüri: koordinatör stüdyo için bir kez seçer, sistem projeleri dağıtır.
create table if not exists external_raters(
  course_id integer not null references courses(id),
  user_id integer not null references users(id),
  added_by integer references users(id),
  primary key(course_id, user_id)
);
-- Kilitli görüşün yetkili kişice yeniden açılması ve değerlendiricinin düzeltmesi (eski/yeni değer, gerekçe, kim, ne zaman).
create table if not exists review_reopens(
  id integer primary key,
  review_id integer not null references reviews(id),
  enrollment_id integer not null references enrollments(id),
  role text not null,
  old_levels text, old_score real, old_note text not null default '', old_panel text,
  reason text not null,
  opened_by integer not null references users(id),
  opened_at text not null default current_timestamp,
  new_levels text, new_score real,
  relocked_by integer references users(id),
  relocked_at text
);
-- MiAK: hedef altındaki yeterlilik için kısa iyileştirme notu; aynı stüdyonun sonraki döneminde gösterilir.
create table if not exists improvement_notes(
  id integer primary key,
  course_id integer not null references courses(id),
  code text not null,
  note text not null,
  user_id integer references users(id),
  at text not null default current_timestamp,
  unique(course_id, code)
);
-- Her satır bir dönem için yapılan işlemi ve o andaki ölçütleri saklar.
-- Geçmişi olmayan eski dönemler ve yeni kurulumlar taslak olarak başlar.
create table if not exists miak_history(
  id integer primary key,
  course_id integer not null references courses(id),
  action text not null check(action in ('edit','save','submit','withdraw','return','approve')),
  actor_id integer not null references users(id),
  actor_name text not null,
  actor_mode text not null,
  reason text not null default '',
  criteria text not null,
  at text not null default current_timestamp
);
create index if not exists ix_miak_course on miak_history(course_id, id desc);
create view if not exists miak_current as
  select * from miak_history h where h.id=(select max(id) from miak_history where course_id=h.course_id);
create trigger if not exists miak_lock before update of criteria on courses
when new.criteria <> old.criteria and
     (select action from miak_history where course_id=old.id order by id desc limit 1) in ('submit','approve')
begin
  select raise(abort, 'MiAK eşlemesi kilitli.');
end;
-- Konuk jüri kaydı (v0.5): yürütücünün bir öğrenci için onayladığı konuk değerlendirmesi. Ekip kaydıdır; aynı
-- grubun bütün yürütücüleri görür. status 'puan' (bütün ölçütler) ya da 'katilmadi' (bu projeye not vermedi,
-- ortalamaya girmez). Fiziksel jüri kilitlenince panel_scores'a yazılır ve değiştirilemez. version: eşzamanlı
-- düzenlemede eski ekranın yeni kaydı ezmemesi için.
create table if not exists guest_entries(
  enrollment_id integer not null references enrollments(id),
  guest_id integer not null references jury_guests(id),
  status text not null check(status in ('puan','katilmadi')),
  levels text,
  note text not null default '',
  version integer not null default 1,
  updated_by integer references users(id),
  updated_at text not null default current_timestamp,
  primary key(enrollment_id, guest_id)
);
-- Kişisel taslak (v0.5): onaylanmamış seçimler. Kullanıcıya, göreve (görüş), öğrenciye (görüşün kaydı) ve
-- gerekirse konuğa göre ayrıdır; başka kullanıcı göremez. guest_id 0 = kendi görüşü.
create table if not exists score_drafts(
  user_id integer not null references users(id),
  review_id integer not null references reviews(id),
  guest_id integer not null default 0,
  data text not null,
  updated_at text not null default (strftime('%Y-%m-%d %H:%M:%f','now')),
  primary key(user_id, review_id, guest_id)
);
-- v0.8 öğrenci teslimleri. PDF'in kendisi veritabanında değil, depolama klasöründedir (storage.py).
-- Her kayıt (öğrenci × stüdyo-dönem) için her türde tek güncel dosya; değiştirilince satır güncellenir, eski dosya
-- ancak yenisi başarıyla kaydedildikten sonra silinir. Öğrenci ve stüdyo-dönem ileride analiz için ayrıca tutulur.
create table if not exists submissions(
  id integer primary key,
  enrollment_id integer not null references enrollments(id),
  course_id integer not null references courses(id),
  student_id integer not null references students(id),
  kind text not null check(kind in ('vize1','vize2','final','surec')),
  storage text not null default 'yerel',
  stored text not null,
  size integer not null,
  sha256 text not null,
  original text not null default '',
  uploaded_at text not null,
  version integer not null default 1,
  late integer not null default 0,
  unique(enrollment_id, kind)
);
-- Teslim işlemleri günlüğü: başarılı yükleme, değiştirme ve reddedilen denemeler (Türkiye saatiyle).
create table if not exists submission_log(
  id integer primary key,
  at text not null,
  enrollment_id integer,
  kind text not null default '',
  student_id integer,
  user_id integer,
  action text not null,
  detail text not null default '',
  size integer,
  sha256 text not null default '',
  ip text not null default ''
);
-- Stüdyo koordinatörünün belirlediği teslim tarihleri (bütün gruplar için). Türkiye saati: 'YYYY-MM-DDTHH:MM'.
create table if not exists deadlines(
  course_id integer not null references courses(id),
  kind text not null check(kind in ('vize1','vize2','final','surec')),
  opens_at text not null default '',
  due_at text not null default '',
  updated_by integer references users(id),
  updated_at text not null default '',
  primary key(course_id, kind)
);
-- Yürütücünün gerekçeyle verdiği bireysel ek süre.
create table if not exists extensions(
  enrollment_id integer not null references enrollments(id),
  kind text not null check(kind in ('vize1','vize2','final','surec')),
  due_at text not null,
  reason text not null,
  user_id integer not null references users(id),
  at text not null,
  primary key(enrollment_id, kind)
);
-- v0.9 · Sergi ve bülten seçkisi: proje başına tek satır (mükerrer kayıt olamaz). İki seçim birbirinden bağımsızdır.
-- token: kamuya açık sergide kullanılan tahmin edilemez kimlik (kayıt numarası adreste görünmez).
create table if not exists showcase(
  enrollment_id integer primary key references enrollments(id),
  exhibit integer not null default 0,
  exhibit_by integer references users(id),
  exhibit_at text not null default '',
  bulletin integer not null default 0,
  bulletin_by integer references users(id),
  bulletin_at text not null default '',
  cover integer not null default 1,
  bulletin_order integer not null default 0,
  token text not null unique
);
-- Final PDF'inden üretilen önizleme görselleri (k = galeri küçük, b = büyük görüntüleme). Orijinal PDF kopyalanmaz;
-- görseller PDF'in SHA-256 özetine bağlıdır: öğrenci dosyayı değiştirirse yenileri üretilir.
create table if not exists previews(
  enrollment_id integer not null references enrollments(id),
  sha256 text not null,
  page integer not null,
  size text not null check(size in ('k','b')),
  stored text not null,
  width integer not null,
  height integer not null,
  bytes integer not null,
  created_at text not null,
  primary key(enrollment_id, sha256, page, size)
);
create table if not exists preview_state(
  enrollment_id integer primary key references enrollments(id),
  sha256 text not null,
  pages integer not null default 0,
  status text not null check(status in ('hazir','hata')),
  error text not null default '',
  warning text not null default '',
  by_user integer references users(id),
  at text not null
);
-- Dönem sergisi. Varsayılan taslak: kurulumda ya da seçimle hiçbir şey kendiliğinden yayımlanmaz.
create table if not exists exhibitions(
  term_key text primary key,
  term text not null,
  status text not null default 'taslak' check(status in ('taslak','yayinda','kaldirildi')),
  published_at text not null default '',
  published_by integer references users(id),
  updated_at text not null default '',
  confirmation text not null default ''
);
-- Yayımlanan seçkinin anlık görüntüsü: seçimdeki sonraki değişiklikler "Sergiyi güncelle" ile yayına girer.
create table if not exists exhibition_items(
  term_key text not null,
  enrollment_id integer not null references enrollments(id),
  position integer not null,
  cover integer not null default 1,
  sha256 text not null,
  pages integer not null,
  primary key(term_key, enrollment_id)
);
create index if not exists ix_sub_course on submissions(course_id);
create index if not exists ix_sub_student on submissions(student_id);
create index if not exists ix_sublog_enr on submission_log(enrollment_id);
create index if not exists ix_jury_guests on jury_guests(course_id, group_id);
create index if not exists ix_panel on panel_scores(enrollment_id);
create index if not exists ix_rev_user on reviews(user_id);
create index if not exists ix_files_course on files(course_id);
create index if not exists ix_enr_course on enrollments(course_id);
"""


def connect(path: Path) -> sqlite3.Connection:
    d = sqlite3.connect(path, timeout=15)
    d.row_factory = sqlite3.Row
    d.execute("pragma foreign_keys=on")
    return d


MIGRATIONS = {
    "files": {"exam": "text not null default 'final'", "evidence_code": "text not null default ''"},
    "improvement_notes": {"owner": "text not null default ''", "due": "text not null default ''",
                          "proof": "text not null default ''"},
    "enrollments": {"project_url": "text not null default ''", "vize1": "real", "vize2": "real"},
    "groups": {"unit": "text not null default ''"},
    # Hesap türü: 'yurutucu' ya da 'hakem'. Koordinatörlük studio_coordinators, genel koordinatörlük meta tablosundan.
    # Kimlik: kurumsal e-posta ya da personel numarası (ad soyad kimlik değildir).
    "users": {"kind": "text not null default 'yurutucu'", "created_by": "integer", "email": "text not null default ''",
              "staff_no": "text not null default ''", "must_change": "integer not null default 0",
              # Son başarılı giriş: koordinatör, hiç kullanılmayan (büyük olasılıkla mükerrer) hesabı görür.
              "last_login": "text", "miak_member": "integer not null default 0"},
    # Hesap kuralı: v0.5 öncesi dönemler 'v1' (eşit ortalama) kalır; yeni dönemler 'v2' ile kurulur.
    "courses": {"submission_url": "text not null default ''", "vize_weight": "real not null default 40",
                "final_min": "real not null default 35", "calc": "text not null default 'v1'"},
}
MIGRATIONS["enrollments"]["manual_reason"] = "text not null default ''"
# Vizeye katılmadı (1. ve 2. vize ayrı): yalnızca o sınavın katılım durumu; puan üretmez, dönem devamsızlığı değildir.
MIGRATIONS["enrollments"]["vize1_absent"] = "integer not null default 0"
MIGRATIONS["enrollments"]["vize2_absent"] = "integer not null default 0"
# v0.10: bağımsız jüri ve hakem için dönemlik, rastgele, sabit ve stüdyo-dönem içinde benzersiz proje kodu (K-047).
MIGRATIONS["enrollments"]["blind_code"] = "text"
# v0.8 öğrenci hesabı: öğrenci satırının kendisi kalıcı hesaptır (numara kimliktir). pw_hash boşsa ilk giriş
# yöntemine göre ad soyad ya da yürütücünün verdiği geçici şifre kullanılır; ilk girişte şifre değiştirilir.
MIGRATIONS["students"] = {"pw_hash": "text", "must_change": "integer not null default 1",
                          "active": "integer not null default 1", "version": "integer not null default 0",
                          "last_login": "text", "pw_set_at": "text"}

MIGRATIONS["enrollments"]["inactive"] = "integer not null default 0"


def term_key(term: str) -> str:
    """term_key_sql ile birebir aynı (SQLite lower() yalnızca ASCII harfleri küçültür)."""
    s = "".join(ch.lower() if ch.isascii() else ch for ch in (term or ""))
    for old, new in (("Ü", "ü"), ("İ", "i"), (" ", ""), ("–", "-"), ("—", "-"), ("/", "-")):
        s = s.replace(old, new)
    return s


SEASONS = {"güz": ("Güz", 0), "guz": ("Güz", 0), "bahar": ("Bahar", 1), "yaz": ("Yaz", 2)}


def term_parts(term: str) -> dict:
    """'2026–2027 Güz' / '2027 Güz' / '2027 Bahar' → akademik yıl, dönem ve sıralama anahtarı.
    Tek yıl yazılmışsa Güz o yılla başlayan, Bahar ve Yaz önceki yılla başlayan akademik yıl sayılır."""
    import re
    low = "".join(ch.lower() if ch.isascii() else ch for ch in (term or "")).replace("Ü", "ü")
    season, order = next((v for k, v in SEASONS.items() if k in low), ("", 3))
    years = [int(y) for y in re.findall(r"(\d{4})", term or "")]
    if len(years) >= 2:
        start = years[0]
    elif years:
        start = years[0] if order in (0, 3) else years[0] - 1
    else:
        start = 0
    year = f"{start}–{start + 1}" if start else ""
    return {"year": year, "season": season, "sort": (start, order, term_key(term)), "key": term_key(term)}


def academic_key(term):
    """2027 Bahar ve 2026–2027 Bahar aynı kayıt dönemidir."""
    parts = term_parts(term)
    if parts["year"] and parts["season"]:
        return parts["year"] + " " + parts["season"]
    return parts["key"]


def studio_exists(d, studio, term):
    return any(academic_key(r[0]) == academic_key(term)
               for r in d.execute("select term from courses where studio=?", (studio,)))


# Serbest yazılan dönem adında boşluk, tire, eğik çizgi ve büyük harf farklarını yok say.
# Aynı SQL ifadesi kayıt öncesi kontrolde ve SQLite kısıtlarında kullanılır.
def term_key_sql(column):
    expr = f"lower({column})"
    for old, new in (("Ü", "ü"), ("İ", "i"), (" ", ""), ("–", "-"), ("—", "-"), ("/", "-")):
        expr = f"replace({expr}, '{old}', '{new}')"
    return expr


INDEXES = f"""
create view if not exists active_enrollments as select * from enrollments where inactive=0;
create index if not exists ix_enr_student on enrollments(student_id);
create index if not exists ix_student_number_nocase on students(number collate nocase);
create view if not exists term_projects as
  select e.id as enrollment_id, e.course_id, s.number collate nocase as number,
         c.term, {term_key_sql("c.term")} as term_key, c.studio
    from enrollments e join courses c on c.id=e.course_id join students s on s.id=e.student_id;

create trigger if not exists one_project_insert before insert on enrollments
when exists(select 1 from term_projects
            where number=(select number from students where id=new.student_id)
              and term_key=(select {term_key_sql("term")} from courses where id=new.course_id))
begin
  select raise(abort, 'Öğrenci aynı dönemde yalnızca bir proje alabilir.');
end;
create trigger if not exists one_project_move before update of student_id, course_id on enrollments
when exists(select 1 from term_projects
            where enrollment_id<>old.id and number=(select number from students where id=new.student_id)
              and term_key=(select {term_key_sql("term")} from courses where id=new.course_id))
begin
  select raise(abort, 'Öğrenci aynı dönemde yalnızca bir proje alabilir.');
end;
create trigger if not exists one_project_term after update of term on courses
when exists(select 1 from term_projects a join term_projects b
            on a.number=b.number and a.term_key=b.term_key
            where a.course_id=new.id and b.course_id<>new.id)
begin
  select raise(abort, 'Dönem değişikliği aynı öğrenciye ikinci proje oluşturuyor.');
end;
-- Öğrencinin sekiz stüdyo boyunca gelişimini analiz etmek için tek satır = bir stüdyo-dönem kaydı.
create view if not exists ogrenci_gelisimi as
  select s.id as student_id, s.number, e.id as enrollment_id, c.id as course_id, c.term, c.studio,
         c.created_at, c.closed, g.code as group_code, e.absent, e.vize1, e.vize2,
         (select count(*) from submissions x where x.enrollment_id=e.id) as teslim_sayisi
    from enrollments e join students s on s.id=e.student_id join courses c on c.id=e.course_id
    join groups g on g.id=e.group_id;
create unique index if not exists ux_users_email on users(lower(email)) where email<>'';
create unique index if not exists ux_blind_code on enrollments(course_id, blind_code) where blind_code is not null;
create unique index if not exists ux_users_staff on users(staff_no) where staff_no<>'';
"""


def init(path: Path) -> None:
    d = connect(path)
    d.execute("pragma journal_mode=wal")
    d.executescript(SCHEMA)
    if "'guest'" not in d.execute("select sql from sqlite_master where name='users'").fetchone()[0]:
        # v0.4 öncesi şema: rol kısıtı 'guest' içermiyor. SQLite kısıtı değiştiremediği için tablo yeniden kurulur.
        d.execute("pragma foreign_keys=off")
        d.executescript("begin;" + USERS.format(name="users_new") +
                        "insert into users_new select id,username,name,role,pw_hash,version,active from users;"
                        "drop table users; alter table users_new rename to users; commit;")
        d.execute("pragma foreign_keys=on")
        if d.execute("pragma foreign_key_check").fetchall():  # fetchall: açık kalan imleç kilidi tutmasın
            raise RuntimeError("Veritabanı geçişi sonrası yabancı anahtar hatası.")
    # 0.4.1'deki giriş yapan konuk hesapları kaldırıldı: konuk notunu artık yürütücü girer.
    if d.execute("select 1 from users where role='guest' and active=1").fetchone():  # gereksiz yazma kilidi alma
        d.execute("update users set active=0 where role='guest' and active=1")
    d.commit()
    for table, cols in MIGRATIONS.items():
        have = {r[1] for r in d.execute(f"pragma table_info({table})")}
        for col, decl in cols.items():
            if col not in have:
                d.execute(f"alter table {table} add column {col} {decl}")
    d.executescript(INDEXES)
    d.commit()
    if d.execute("select 1 from enrollments where blind_code is null limit 1").fetchone():
        assign_blind_codes(d)
        d.commit()
    d.close()


def assign_blind_codes(d: sqlite3.Connection, course_id: int | None = None) -> int:
    """Kodu olmayan kayıtlara kör değerlendirme kodu verir (K-047). Kod rastgeledir, kayıt sırası ya da numara
    taşımaz; bir kez verilince değişmez. Dönüş: verilen kod sayısı."""
    import secrets
    rnd = secrets.SystemRandom()
    where, args = ("where course_id=?", (course_id,)) if course_id else ("", ())
    courses = [r[0] for r in d.execute(f"select distinct course_id from enrollments {where}", args)]
    n = 0
    for cid in courses:
        rows = d.execute("select id, blind_code from enrollments where course_id=?", (cid,)).fetchall()
        missing = [r["id"] for r in rows if not r["blind_code"]]
        if not missing:
            continue
        used = {r["blind_code"] for r in rows if r["blind_code"]}
        size = 999 if len(rows) * 3 <= 999 else 9999
        width = 3 if size == 999 else 4
        free = [c for c in (f"K-{i:0{width}d}" for i in range(1, size + 1)) if c not in used]
        for eid, code in zip(missing, rnd.sample(free, len(missing))):
            d.execute("update enrollments set blind_code=? where id=?", (code, eid))
            n += 1
    return n


# Sunucuda tek kullanımlık kurulum kodu, yeni masaüstü pilotunda geçici yönetici parolası kullanılır.
SETUP_FILE = "KURULUM_KODU.txt"
LEGACY_ADMIN_PASSWORD = "123456"


def has_admin(path: Path) -> bool:
    d = connect(path)
    try:
        return d.execute("select 1 from users where role='admin' and active=1").fetchone() is not None
    finally:
        d.close()


def setup_code(data_dir: Path, create: bool = True) -> str | None:
    """Sistem yöneticisi yoksa tek kullanımlık kurulum kodunu döndürür (gerekirse üretir)."""
    import secrets
    f = data_dir / SETUP_FILE
    if f.exists():
        code = f.read_text(encoding="utf-8").split()[-1].strip()
        if code:
            return code
    if not create:
        return None
    code = "-".join(secrets.token_hex(3).upper() for _ in range(3))
    f.write_text(f"MODULUS ilk kurulum kodu (tek kullanımlık): {code}\n", encoding="utf-8")
    try:
        import os
        os.chmod(f, 0o600)
    except OSError:
        pass
    return code


def flag_legacy_admin(path: Path) -> bool:
    """Ortak parolayı işaretle ve ilk girişini tamamlamamış etkin yönetici olup olmadığını bildir."""
    from werkzeug.security import check_password_hash
    d = connect(path)
    try:
        for u in d.execute("select id, pw_hash from users where role='admin' and must_change=0").fetchall():
            if u["pw_hash"] and check_password_hash(u["pw_hash"], LEGACY_ADMIN_PASSWORD):
                d.execute("update users set must_change=1 where id=?", (u["id"],))
        d.commit()
        return d.execute("select 1 from users where role='admin' and active=1 and must_change=1").fetchone() is not None
    finally:
        d.close()


def log(d: sqlite3.Connection, user_id: int | None, action: str, detail: str = "") -> None:
    d.execute("insert into audit(user_id, action, detail) values(?,?,?)", (user_id, action, detail[:2000]))


def criteria(course: sqlite3.Row) -> dict:
    return json.loads(course["criteria"])


def course_has_scores(d: sqlite3.Connection, course_id: int) -> bool:
    return d.execute(
        "select 1 from reviews r join enrollments e on e.id=r.enrollment_id "
        "where e.course_id=? and r.locked_at is not null limit 1", (course_id,)).fetchone() is not None


def teacher_group(d: sqlite3.Connection, course_id: int, user_id: int):
    return d.execute(
        "select g.* from groups g join group_teachers gt on gt.group_id=g.id "
        "where g.course_id=? and gt.user_id=?", (course_id, user_id)).fetchone()


def unit_key(group: sqlite3.Row) -> str:
    """Ortak yürüyen gruplar tek birimdir (ör. 'A+B'); ortak değilse grubun kendi kodu."""
    return group["unit"] or group["code"]
