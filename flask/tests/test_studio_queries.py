import unittest
from unittest.mock import patch

from test_mock import Mock, levels
from modulus import jury, service


class StudioQueries(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self)

    def test_course_results_queries_do_not_grow_per_student(self):
        m = self.m
        course = m.course()
        statements = []
        m.d.set_trace_callback(statements.append)
        results = service.course_results(m.d, course)
        m.d.set_trace_callback(None)
        self.assertEqual(len(results), 16)
        self.assertLessEqual(len(statements), 4)

    def test_assignment_visible_immediately_and_stable_on_refresh(self):
        m = self.m
        eid = m.enrollments()[0]["id"]
        m.score(eid, levels(3), levels(1), levels(1))
        client = m.client(m.admin)
        url = f"/studyo/{m.cid}?sekme=degerlendirme"
        page = client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertNotIn("uygun hakemi yok", page.text)
        self.assertEqual(m.reviews(eid)["Moderatör"]["user_id"], m.mod)
        with patch.object(service, "course_results", wraps=service.course_results) as calculate:
            self.assertEqual(client.get(url).data, page.data)
            self.assertEqual(calculate.call_count, 1)

    def test_moderator_change_and_removal(self):
        m = self.m
        eid = m.enrollments()[0]["id"]
        m.score(eid, levels(3), levels(1), levels(1))
        course = m.course()
        self.assertEqual(service.moderation_items(m.d, course, m.mod)[0]["e"]["id"], eid)
        m.d.execute("update moderators set user_id=?", (m.outsider,))
        self.assertEqual(service.moderation_items(m.d, course, m.outsider)[0]["assigned"]["user_id"], m.outsider)
        m.d.execute("delete from moderators")
        self.assertEqual(service.moderation_items(m.d, course, m.outsider), [])
        with patch.object(service, "course_results", wraps=service.course_results) as calculate:
            self.assertEqual(service.moderation_items(m.d, course, m.mod), [])
            self.assertEqual(calculate.call_count, 1)

    def test_teacher_progress_skips_absent_and_inactive_and_links_next(self):
        m = self.m
        uid = m.uid("Ayşe Kaya")
        group = m.enrollments("A")
        m.score(group[0]["id"], levels(3), None, None)
        m.d.execute("update enrollments set absent=1 where id=?", (group[1]["id"],))
        m.d.execute("update enrollments set inactive=1 where id=?", (group[2]["id"],))
        ext = m.d.execute("select r.id from reviews r join enrollments e on e.id=r.enrollment_id "
                          "where r.user_id=? and r.role like 'Dış %' order by e.blind_code,r.role", (uid,)).fetchall()
        m.lock(ext[0]["id"], levels(2))
        client = m.client(uid, mode="yurutucu")
        with patch("modulus.jury.team_rows", wraps=jury.team_rows) as detail:
            page = client.get("/").text
            self.assertIn("Grubum 1/2", page)
            self.assertIn(f"göreviniz var (1/{len(ext)})", page)
            tasks = client.get("/gorevlerim").text
            self.assertIn(f"<b>1/{len(ext)}</b>", tasks)
            redirect = m.post(client, "/gorev", {"key": f"ext:{m.cid}"}, page="/gorevlerim")
            self.assertTrue(redirect.location.endswith(f'?r={ext[1]["id"]}'))
            self.assertEqual(detail.call_count, 0)

    def test_same_group_reuses_candidates_but_excludes_each_projects_raters(self):
        m = self.m
        first, second = [e["id"] for e in m.enrollments("A")[:2]]
        for eid in (first, second):
            m.score(eid, levels(3), levels(1), levels(1))
        m.d.execute("update reviews set user_id=? where enrollment_id=? and role='Dış 1'", (m.mod, first))
        course = m.course()
        results = m.results()
        statements = []
        m.d.set_trace_callback(statements.append)
        missing = service.assign_moderators(m.d, course, results)
        m.d.set_trace_callback(None)
        self.assertEqual(missing, [first])
        self.assertEqual(m.reviews(second)["Moderatör"]["user_id"], m.mod)
        self.assertEqual(sum("from moderators" in sql for sql in statements), 1)

    def test_closed_studio_only_in_teacher_archive(self):
        m = self.m
        uid = m.uid("Ayşe Kaya")
        m.d.execute("update courses set closed=1")
        m.d.commit()
        client = m.client(uid, mode="yurutucu")
        self.assertIn("2027 Güz", client.get("/").text)
        self.assertNotIn("2027 Güz", client.get("/gorevlerim").text)
