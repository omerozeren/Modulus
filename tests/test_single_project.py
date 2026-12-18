"""Öğrenci başına aynı dönemde tek stüdyo projesi."""
import json
import sqlite3
import unittest

from test_mock import Mock, CRIT
from modulus import db, service


class SingleProject(unittest.TestCase):
    def setUp(self):
        self.m = m = Mock(self)
        self.e = m.enrollments()[0]
        self.no = self.e["number"]
        self.admin = m.client(m.admin)

    def course(self, term="2027 Güz", number="91000"):
        m = self.m
        cid, _ = service.create_course(m.d, term=term, studio="IV", crit=CRIT, pass_mark=50, diff_threshold=0,
                                       people="A;Başka Hoca", students=f"{number};Öğrenci;A", actor=m.admin,
                                       demo=True, distribute_now=False)
        m.d.commit()
        return m.course(cid)

    def test_creation_conflict_before_any_write(self):
        with self.assertRaisesRegex(ValueError, "Stüdyo III"):
            self.course(" 2027   GÜZ ", self.no)
        self.assertEqual(self.m.d.execute("select count(*) from courses").fetchone()[0], 1)
        self.assertEqual(len(self.m.enrollments()), 16)

    def test_excel_form_keeps_bad_row(self):
        m = self.m
        form = {"term":"2027 Güz", "studio":"IV", "n":"7",
                "people_rows":json.dumps([dict(name="Hoca",group="A")]),
                "students_rows":json.dumps([dict(number=self.no,name="Başka ad",group="A")])}
        r = m.post(self.admin, "/yeni", form, page="/yeni")
        self.assertEqual(r.status_code, 422)
        self.assertIn("Stüdyo III", r.text)
        self.assertIn(self.no, r.text)

    def test_table_preview_and_save(self):
        m, c = self.m, self.course()
        group = m.enrollments(cid=c["id"])[0]["group_id"]
        for dry in (True, False):
            result = service.apply_group_roster(m.d, c, group, [{"number":self.no},{"number":"0099"}],
                                                m.admin, dry=dry)
            self.assertEqual([r["status"] for r in result], ["hata","yeni"])
            self.assertIn("yalnızca bir proje", result[0]["msg"])
            self.assertEqual(len(m.enrollments(cid=c["id"])), 1 if dry else 2)

    def test_enrollment_closed_or_absent_and_legacy_import(self):
        m, c = self.m, self.course()
        m.d.execute("update courses set closed=1 where id=?", (m.cid,))
        m.d.execute("update enrollments set absent=1 where id=?", (self.e["id"],))
        m.d.commit()
        with self.assertRaisesRegex(ValueError, "yalnızca bir proje"):
            service.add_student(m.d, c, self.no, "", "A", m.admin)
        group = m.enrollments(cid=c["id"])[0]["group_id"]
        with self.assertRaisesRegex(ValueError, "yalnızca bir proje"):
            service.import_group_roster(m.d, c, group, f"{self.no};Kişi", m.admin)
        self.assertEqual(len(m.enrollments(cid=c["id"])), 1)

    def test_other_term_and_database_guards(self):
        m = self.m
        c = self.course("2028 Bahar", self.no)
        self.assertEqual(len(service.student_history(m.d,self.no)[1]),2)
        with self.assertRaises(sqlite3.IntegrityError):
            m.d.execute("update courses set term='2027 güz' where id=?", (c["id"],))
        m.d.rollback()
        m.d.execute("update courses set term='2026–2027 Bahar' where id=?", (m.cid,))
        with self.assertRaises(sqlite3.IntegrityError):
            m.d.execute("update courses set term='2026 - 2027 BAHAR' where id=?", (c["id"],))
        m.d.rollback()

    def test_database_insert_move_and_old_conflict(self):
        m, c = self.m, self.course()
        e = m.enrollments(cid=c["id"])[0]
        args = (c["id"],self.e["student_id"],e["group_id"])
        insert = "insert into enrollments(course_id,student_id,group_id,label) values(?,?,?,'Eski')"
        with self.assertRaises(sqlite3.IntegrityError):
            m.d.execute(insert, args)
        with self.assertRaises(sqlite3.IntegrityError):
            m.d.execute("update enrollments set student_id=? where id=?", (self.e["student_id"], e["id"]))
        m.d.rollback()
        m.d.execute("drop trigger one_project_insert")
        m.d.execute(insert, args)
        m.d.commit()
        db.init(m.app.config["DB"])
        view = self.admin.get("/genel").text
        self.assertIn("birden fazla proje kaydı",view)
        self.assertIn(self.no,view)
        self.assertEqual(len(m.enrollments(cid=c["id"])),2)
