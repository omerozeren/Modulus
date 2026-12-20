"""v0.12 kabul kontrolleri, yalnız geçici kurulumlarda."""
import re
import unittest
from unittest.mock import patch

from test_mock import tok
from test_v10 import V10
import test_v11 as prior
from modulus import karne as k, jury


class Isolation(unittest.TestCase):
    def test_eight_studios_440(self):
        prior.example(before_publish=self.exercise)

    def exercise(self,app,d,original):
        app.testing=True
        pid=original["id"]
        c=app.test_client()
        d.execute("update users set must_change=0 where id=1")
        d.commit()
        with c.session_transaction() as session:
            session.update(uid=1,ver=d.execute("select version from users where id=1").fetchone()[0],mode="admin")
        csrf=tok(c.get("/karne").text)
        def plan():
            return k.get(d,pid)
        def post(act,s="",status=302,**fields):
            payload=dict(csrf=csrf,pid=pid,rev=plan()["rev"],studio=s,act=act)
            payload.update(fields)
            res=c.post(f"/karne?tab=kesin&plan={pid}&studio={s}",data=payload)
            self.assertEqual(res.status_code,status,re.findall(r'role="status">([^<]+)',res.text))
        def snapshot(p,s):
            return k.fingerprint([p["groups"][s],k.active(p,s),k.limits_for(p,s),
                                  p["planned"].get(s),s in p["locked"],s in p["distributed"],p["pending"].get(s)])
        def unchanged(excluded):
            new=plan()
            for s in k.STUDIOS:
                if s not in excluded:
                    self.assertEqual(snapshot(new,s),snapshot(original,s),s)
        def config(s):
            fields=dict(low=10,target=11,high=12)
            for i,gr in enumerate(k.planned_groups(plan(),s)):
                key=f"g_{s}_{i}"
                fields[key+"_seen"]=1
                fields[key]=gr["teachers"]
            return fields
        self.assertEqual(len(original["rows"]),440)
        for tab in ("ogrenciler","plan","dagitim","kesin"):
            view=f"/karne?tab={tab}&plan={pid}"
            brief=c.get(view).text
            self.assertEqual(brief.count('class="k-click'),8)
            self.assertNotIn("data-searchtext=",brief)
            detail=c.get(view+"&studio=III").text
            self.assertEqual(detail.count('class="k-click'),8)
            self.assertNotIn("Öğrenci 0080000",detail)
            if tab!="plan":
                self.assertEqual(detail.count("data-searchtext="),55)
        self.assertIn("<b>1</b> stüdyo · <b>4</b> grup · <b>55</b> öğrenci",detail)
        self.assertIn("<b>8</b> stüdyo · <b>39</b> grup · <b>440</b> öğrenci",detail)
        post("configure","III",**config("III"))
        unchanged(set())
        params=config("III")
        params["g_III_0_max"]=23
        post("configure","III",**params)
        self.assertEqual(k.active(original,"III"),k.active(plan(),"III"))
        unchanged({"III"})
        post("again","III",422)
        post("publish","III",422,confirm="all")
        self.assertEqual(d.execute("select count(*) from courses").fetchone()[0],0)
        pinned=k.active(plan(),"III")[0]
        post("pin","III",sid=pinned["sid"])
        with patch.object(k.secrets,"randbits",return_value=879):
            post("again","III",confirm="III")
        self.assertEqual(k.find(plan(),pinned["sid"])["group"],pinned["group"])
        self.assertTrue(any(a["group"]!=b["group"] for a,b in zip(k.active(plan(),"III"),k.active(original,"III"))))
        unchanged({"III"})
        post("publish","III",confirm="III")
        locked=plan()
        self.assertEqual(locked["locked"],["III"])
        self.assertFalse(locked["final"])
        self.assertEqual(d.execute("select count(*) from enrollments").fetchone()[0],55)
        unchanged({"III"})
        def actual():
            cid=locked["groups"]["III"][0]["cid"]
            return [[tuple(row) for row in d.execute(sql,(cid,))] for sql in (
                "select * from courses where id=?",
                "select * from groups where course_id=? order by id",
                "select * from group_teachers where group_id in (select id from groups where course_id=?) order by group_id,user_id",
                "select * from enrollments where course_id=? order by id",
                "select * from reviews where enrollment_id in (select id from enrollments where course_id=?) order by id")]
        frozen=actual()
        post("publish","III",confirm="III")
        post("again","III",422,confirm="III")
        post("configure","III",422,**config("III"))
        post("override","III",422,sid=pinned["sid"],desired="V")
        post("configure","IV",**config("IV"))
        post("again","IV",confirm="IV")
        post("refresh")
        unchanged({"III","IV"})
        post("again",confirm="all")
        self.assertEqual(snapshot(plan(),"III"),snapshot(locked,"III"))
        summary=c.get("/karne?tab=kesin").text
        self.assertIn("<b>7</b> stüdyo · <b>35</b> grup · <b>385</b> öğrenci",summary)
        with patch.object(k,"enroll",side_effect=ValueError("kesinti")):
            post("publish",status=422,confirm="all")
        self.assertEqual(d.execute("select count(*) from courses").fetchone()[0],1)
        post("publish",confirm="all")
        post("publish",confirm="all")
        self.assertEqual(actual(),frozen)
        self.assertEqual(snapshot(plan(),"III"),snapshot(locked,"III"))
        self.assertTrue(plan()["final"])
        self.assertEqual(len(plan()["locked"]),8)
        for table,n in (("courses",8),("groups",39),("enrollments",440),("reviews",1320)):
            self.assertEqual(d.execute(f"select count(*) from {table}").fetchone()[0],n)


class Workflow(unittest.TestCase):
    setUp=prior.Flow.setUp
    post=prior.Flow.post
    plan=prior.Flow.plan
    import_data=prior.Flow.import_data

    def test_one_studio_while_another_waits(self):
        self.import_data(text="00101\tAda\tII\tAA\tGeçti\n00102\tEce\tIII\tBB\tGeçti")
        self.post("create",term="2028 Bahar")
        self.pid=self.d.execute("select id from karne_plans").fetchone()[0]
        self.post("configure",studio="III",low=10,target=11,high=12,g_III_0_seen=1,g_III_0=self.us[0])
        self.post("again",studio="III")
        self.post("publish",422,confirm="all")
        self.post("publish",studio="III")
        p=k.get(self.d,self.pid)
        self.assertFalse(p["final"])
        self.assertEqual(p["locked"],["III"])
        self.assertFalse(k.active(p,"IV")[0]["group"])
        self.post("add",studio="III",code="A",number="00222",name="Yeni Öğrenci")
        self.post("configure",studio="IV",low=10,target=11,high=12,g_IV_0_seen=1,g_IV_0=self.us[1])
        self.post("again",studio="IV")
        self.post("publish",studio="IV")
        self.assertTrue(k.get(self.d,self.pid)["final"])

    def test_pending_capacity(self):
        p=self.plan()
        self.post("configure",studio="I",count_I=1,low=10,target=11,high=12,
                  g_I_0_seen=1,g_I_0=self.us[0],g_I_1_seen=1,g_I_1=self.us[1])
        changed=k.get(self.d,self.pid)
        self.assertEqual(p["rows"],changed["rows"])
        self.assertEqual(p["groups"],changed["groups"])
        self.assertIn("I",changed["pending"])
        self.post("publish",422,studio="I")
        self.post("again",422,studio="I",confirm="")
        self.post("again",studio="I")
        self.assertEqual(k.summary(k.get(self.d,self.pid))["I"]["unplaced"],8)

    def test_cursor_and_draft(self):
        p=self.plan()
        self.c.get("/karne?tab=plan&studio=I")
        from modulus.karne_web import draft_base
        self.post("draft",204,studio="I",base=draft_base(p,"I"),count_I=3)
        self.assertEqual(k.get(self.d,self.pid),p)
        other=self.m.client(self.actor,mode="karne")
        restored=other.get("/karne").text
        self.assertIn('id="planning"',restored)
        self.assertIn('"count_I": ["3"]',restored)
        self.assertNotIn('"count_I": ["3"]',self.admin.get("/karne?tab=plan&studio=I").text)
        self.post("publish",422,studio="I")
        self.post("discard",studio="I")
        self.post("publish",studio="I")

    def test_old_plan_shape(self):
        import json
        p=self.plan()
        for final in (False,True):
            if final:
                self.post("publish")
            raw=json.loads(self.d.execute("select data from karne_plans where id=?",(self.pid,)).fetchone()[0])
            for key in ("distributed","locked","pending","studio_limits"):
                raw.pop(key,None)
            self.d.execute("update karne_plans set data=? where id=?",(k.encode(raw),self.pid))
            self.d.commit()
            loaded=k.get(self.d,self.pid)
            self.assertEqual("I" in loaded["locked"],final)
            self.assertIn("I",loaded["distributed"])
            self.assertEqual([r["group"] for r in loaded["rows"]],[r["group"] for r in p["rows"]])


class Landing(V10):
    def test_sidebar_and_account_scope(self):
        home=self.admin().get("/").text
        self.assertIn('id="admin-menu"',home)
        for name in ("Ana sayfa","Stüdyolar","Karne","Raporlar","Yayınlar","Ayarlar"):
            self.assertIn(f'title="{name}"',home)
        tasks=self.staff(self.m.uid("Cem Doğan"),"yurutucu").get("/gorevlerim").text
        self.assertNotIn('id="admin-menu"',tasks)
        self.assertIn('id="side-menu"',tasks)
        for name in ("Stüdyolar","Görevlerim","Parola"):
            self.assertIn(f'title="{name}"',tasks)
        for name in ("Ayarlar","Yayınlar","Hesaplar","Raporlar","Karne"):
            self.assertNotIn(f'title="{name}"',tasks)

    def test_resume_and_counts(self):
        uid=self.m.uid("Cem Doğan")
        client=self.staff(uid,"yurutucu")
        path=f"/studyo/{self.cid}/grubum"
        first=client.get(path).text
        self.assertNotIn("Değerlendirmeye devam et",first)
        self.assertEqual(first.split('id="group-overview"')[1].split("</table>")[0].count(">0/4<"),4)
        self.open_all()
        self.assertEqual(self.up(self.ready(self.B[0]["number"]),self.B[0]["id"],"vize1").status_code,200)
        eid=self.B[1]["id"]
        self.m.d.execute("update enrollments set vize1=75 where id=?",(eid,))
        self.m.d.commit()
        after=client.get(path).text
        self.assertIn(">1/4<",after)
        self.assertIn('/vize">Değerlendirmeye devam et',after)
        jury.save_draft(self.m.d,uid,jury.team_review(self.m.d,eid),0,{"note":"örnek"},7)
        self.m.d.commit()
        self.assertIn(f'/final?e={eid}">Değerlendirmeye devam et',client.get(path).text)
