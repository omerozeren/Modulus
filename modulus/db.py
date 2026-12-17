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
-- Ekip görüşünün puanı ve düzeyleri bu notların aritmetik ortalamasıdır.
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
    "courses": {"submission_url": "text not null default ''", "vize_weight": "real not null default 40",
                "final_min": "real not null default 35"},
    "enrollments": {"project_url": "text not null default ''", "vize1": "real", "vize2": "real"},
    "groups": {"unit": "text not null default ''"},
}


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
    d.commit()
    d.close()


# Sabit (hard coded) sistem yöneticisi hesabı. Uygulama her açılışta bu hesabı oluşturur ya da
# parolasını bu değere geri döndürür; veritabanı taşınmasa bile giriş hep bu bilgilerle yapılabilir.
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "123456"
ADMIN_NAME = "Sistem Yöneticisi"


def ensure_admin(path: Path) -> int:
    """Sabit sistem yöneticisi hesabını hazırlar ve kimliğini döndürür."""
    from werkzeug.security import check_password_hash, generate_password_hash
    d = connect(path)
    try:
        u = d.execute("select * from users where username=?", (ADMIN_USERNAME,)).fetchone()
        if u is None:
            pw_hash = generate_password_hash(ADMIN_PASSWORD, method="pbkdf2:sha256:600000")
            d.execute("insert into users(username,name,role,pw_hash) values(?,?,'admin',?)",
                      (ADMIN_USERNAME, ADMIN_NAME, pw_hash))
            log(d, None, "sabit sistem yöneticisi oluşturuldu", ADMIN_USERNAME)
        elif (u["role"] != "admin" or not u["active"] or not u["pw_hash"]
              or not check_password_hash(u["pw_hash"], ADMIN_PASSWORD)):
            pw_hash = generate_password_hash(ADMIN_PASSWORD, method="pbkdf2:sha256:600000")
            # version artar: parola değiştiyse açık oturumlar kapanır.
            d.execute("update users set role='admin', active=1, pw_hash=?, version=version+1 where id=?",
                      (pw_hash, u["id"]))
        d.commit()
        return d.execute("select id from users where username=?", (ADMIN_USERNAME,)).fetchone()[0]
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
