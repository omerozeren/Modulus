"""v0.11 kabul senaryoları. Gerçek uygulama klasörleri yerine yalnızca geçici dizinler."""
import html
import io
import json
from pathlib import Path
import re
import tempfile
import time
import unittest
import zipfile
from unittest.mock import patch

from test_mock import Mock, tok, levels
from modulus import balance, db, karne as k, karne_pool as pool, karne_reports as reports, submissions, xlsx
from modulus.web import create_app


def pupil(i,grade="",past=(),repeat=False,score=None):
    return dict(sid=i,number=str(i),group="",pin=False,grade=grade,past=list(past),failed=list(past) if repeat else [],
                last=list(past[-1:]),repeat=repeat,fails=int(repeat),score=score)


class Balance(unittest.TestCase):
    def test_ranges(self):
        for n,count in [(0,0),(1,1),(13,2),(22,2),(25,3),(30,3),(35,3),(38,4),(50,5),(66,6),(75,7),(80,7)]:
            self.assertEqual(balance.recommend(n),count)
            gr = [k.group(str(i),k.DEFAULTS,[i]) for i in range(count)]
            rows = [pupil(i) for i in range(n)]
            balance.distribute(rows,gr,17)
            sizes = sorted([sum(r["group"]==g["code"] for r in rows) for g in gr],reverse=True)
            self.assertEqual(sizes,balance.size_pattern(n,count))

    def test_avoid_prior_teachers_including_joint_and_repeated_failure(self):
        a,b = k.group("A",k.DEFAULTS,[1,2]),k.group("B",k.DEFAULTS,[3])
        a["max"]=b["max"]=1
        for i in range(6):
            rows=[pupil(1),pupil(2,past=(2,2,5),repeat=True)]
            balance.distribute(rows,[a,b],i)
            self.assertEqual([r["group"] for r in rows],["A","B"])
        rows=[pupil(3,past=(1,3),repeat=True)]
        balance.distribute(rows,[a,b],17)
        self.assertEqual(rows[0]["group"],"A")
        self.assertIn("Tüm gruplarda",k.explain({"groups":{"I":[a,b]}},dict(rows[0],studio="I"),{}))

    def test_repeat_grade_and_average(self):
        groups=[k.group(str(i),k.DEFAULTS,[i]) for i in range(6)]
        rows=[pupil(i,["AA","BA","BB","CB","FF"][i%5],repeat=i%5==4,score=90-10*(i%5)+i//10)
              for i in range(60)]
        balance.distribute(rows,groups,17)
        for g in groups:
            batch=[r for r in rows if r["group"]==g["code"]]
            self.assertEqual(len(batch),10)
            self.assertEqual(sum(r["repeat"] for r in batch),2)
            for grade in ("AA","BA","BB","CB","FF"):
                self.assertEqual(sum(x["grade"]==grade for x in batch),2)
            self.assertLess(abs(sum(r["score"] for r in batch)/10 - 72.5),1)

    def test_eight_groups_and_joint_capacities(self):
        for sizes,teachers in [([10]*8,[[i] for i in range(8)]),([33,22,11],[[1,2,3],[4,5],[6]])]:
            rows=[pupil(i) for i in range(sum(sizes))]
            groups=[k.group(str(i),k.DEFAULTS,ids) for i,ids in enumerate(teachers)]
            balance.distribute(rows,groups,43)
            self.assertEqual([sum(r["group"]==g["code"] for r in rows) for g in groups],sizes)
            self.assertEqual([g["max"] for g in groups],[12*len(ids) for ids in teachers])

    def test_shortage_and_pins(self):
        rows=[pupil(i) for i in range(13)]
        gr=k.group("A",k.DEFAULTS,[1])
        balance.distribute(rows,[gr],1)
        self.assertEqual(sum(not r["group"] for r in rows),1)
        for r in rows:
            r.update(group="A",pin=True)
        with self.assertRaises(ValueError):
            balance.distribute(rows,[gr],2)


class Flow(unittest.TestCase):
    def setUp(self):
        self.m=m=Mock(self)
        self.d=m.d
        self.admin=m.client(m.admin)
        self.actor=m.uid("Cem Doğan")
        self.admin.post("/koordinatorler",data=dict(csrf=tok(self.admin.get("/koordinatorler").text),
                                                    act="karne",karne_id=self.actor))
        self.c=m.client(self.actor,mode="karne")
        self.csrf=tok(self.c.get("/karne").text)
        self.us=[self.actor,m.uid("Deniz Ekin")]
        self.m.app.testing=True

    def post(self,act,status=302,path="/karne?tab=plan",**fields):
        if hasattr(self,"pid"):
            fields.setdefault("pid",self.pid)
            fields.setdefault("rev",k.get(self.d,self.pid)["rev"])
        if act in ("publish","again"):
            fields.setdefault("confirm",fields.get("studio") or "all")
        r=self.c.post(path,data=dict(fields,act=act,csrf=self.csrf))
        self.assertEqual(r.status_code,status,r.text[1150:1800])
        return r

    def import_data(self,kind="pool",text=None):
        fields=dict(text=text) if text else {"file":(io.BytesIO(reports.template(kind)),"ornek.xlsx")}
        response=self.post("preview",200,kind=kind,**fields)
        data=html.unescape(re.search(r'name="data" value="([^"]*)"',response.text)[1])
        choices={key:str(self.us[i%2]) for i,key in enumerate(re.findall(r'name="(match_\d+_\d+)"',response.text))}
        self.post("import",kind=kind,data=data,**choices)

    def plan(self,n=20):
        self.import_data(text="Öğrenci numarası\tAd soyad\n"+"\n".join(f"00{i:04}\tÖğrenci {i}" for i in range(n)))
        self.post("create",term="2028 Bahar")
        self.pid=self.d.execute("select id from karne_plans").fetchone()[0]
        self.post("distribute",low=10,target=11,high=12,g_I_0_seen=1,g_I_0=self.us[0],
                  g_I_1_seen=1,g_I_1=self.us[1])
        return k.get(self.d,self.pid)

    def test_rights_and_revocation(self):
        m=self.m
        self.assertIn("Karne ve Dönem Planlama",self.c.get("/gorevlerim").text)
        self.assertEqual(self.c.get(f"/studyo/{m.cid}/vize").status_code,403)
        self.assertEqual(self.c.get("/yeni").status_code,403)
        self.assertEqual(self.c.get("/koordinatorler").status_code,403)
        self.d.execute("insert into studio_coordinators values('III',?)",(self.actor,))
        self.d.commit()
        for mode in ["coord:III","yurutucu"]:
            c=m.client(self.actor,mode=mode)
            self.assertEqual(c.get("/karne").status_code,403)
            self.assertEqual(c.get("/karne/1/indir/excel").status_code,403)
            self.assertEqual(c.get("/karne/sablon/obs.xlsx").status_code,403)
            token=tok(c.get("/gorevlerim").text)
            self.assertEqual(c.post("/karne",data=dict(csrf=token,act="create",term="2029 Güz")).status_code,403)
            for act in ("gt_add","gt_sheet","gt_remove","add_student"):
                self.assertEqual(c.post(f"/studyo/{m.cid}/islem",data=dict(csrf=token,act=act)).status_code,403)
        self.d.execute("delete from meta where key='karne_coordinator'")
        self.d.commit()
        self.assertEqual(self.c.get("/karne").status_code,403)

    def test_ambiguous_name_requires_explicit_identity(self):
        self.d.execute("insert into users(username,name,role) values('cem2','Cem Doğan','teacher')")
        row=pool.parse([["240001","2025 Güz","STD I","Cem Doğan","BB","Geçti"]],"history")
        result=pool.preview(self.d,row,"history",{})[0]
        self.assertTrue(result["errors"])
        self.assertEqual(len(result["pick"][0][2]),2)
        self.assertFalse(result["teachers"])
        fixed=pool.preview(self.d,row,"history",{"match_0_0":str(self.actor)})[0]
        self.assertEqual(fixed["teachers"],[self.actor])

    def test_import_templates_preview_duplicates_and_matching(self):
        resp=self.post("preview",200,kind="pool",text="001\tAda\n001\tAda\n00 4\tEce")
        self.assertIn("Mükerrer",resp.text)
        self.assertIsNone(self.d.execute("select 1 from students where number='001'").fetchone())
        for kind in pool.HEADERS:
            self.import_data(kind)
        rows={r["number"]:r for r in pool.population(self.d)}
        self.assertEqual(rows["00231001"]["studio"],"IV")
        self.assertEqual(len(rows["00231001"]["history"]),3)
        self.assertEqual(set(rows["00231001"]["history"][0]["teachers"]),set(self.us))
        self.assertTrue(rows["00231002"]["repeat"])
        self.assertEqual(rows["00231003"]["studio"],"I")
        self.assertEqual(self.d.execute("select count(*) from enrollments").fetchone()[0],16)

    def test_progression_and_obs(self):
        e=self.m.enrollments("B")[0]
        self.m.score(e["id"],levels(3),levels(3),levels(3))
        self.d.execute("update enrollments set vize1=72,vize2=78 where id=?",(e["id"],))
        self.d.commit()
        r=next(r for r in pool.population(self.d) if r["number"]==e["number"])
        self.assertEqual((r["studio"],r["grade"],r["score"]),("IV","",75))
        self.assertEqual(r["past"],[self.actor])
        self.import_data("obs",e["number"]+"\t2027 Güz\tIII\tFF\tKaldı\t42")
        r=next(r for r in pool.population(self.d) if r["number"]==e["number"])
        self.assertTrue(r["repeat"])
        self.assertEqual(r["studio"],"III")
        self.assertEqual(self.m.item(e["id"])["term"],75)
        self.import_data(text="001\tAli\tVIII\tAA\tGeçti\n002\tEla\tVIII\tFF\tKaldı\n003\tOya\tII\tBA\t\n004\tAda\tI\tAA\tGeçti\tKayıt dondurmuş")
        rows={r["number"]:r for r in pool.population(self.d)}
        self.assertEqual(rows["001"]["reason"],pool.STATUSES["complete"])
        self.assertNotEqual(rows["001"]["status"],"graduate")
        self.assertEqual(rows["002"]["studio"],"VIII")
        self.assertFalse(rows["003"]["studio"])
        self.assertFalse(rows["004"]["studio"])

    def test_previous_groups_manual_studio_refresh_and_conflict(self):
        self.import_data(text="00098\tÖrnek\tII\tAB\tGeçti")
        self.post("create",term="2028 Bahar")
        self.pid=self.d.execute("select id from karne_plans").fetchone()[0]
        self.post("previous",previous="2027 Güz")
        p=k.get(self.d,self.pid)
        self.assertEqual(len(p["groups"]["III"]),4)
        self.assertEqual(len(p["groups"]["III"][0]["teachers"]),2)
        only=next(x for x in p["rows"] if x["number"]=="00098")
        self.assertFalse(only["group"])
        self.post("override",sid=only["sid"],desired="IV")
        self.post("refresh")
        self.assertEqual(k.find(k.get(self.d,self.pid),only["sid"])["studio"],"IV")
        self.assertEqual(len(self.m.enrollments()),16)

    def test_finalization_keeps_password_and_refuses_stale_source(self):
        sid=self.d.execute("select id from students where number='240001'").fetchone()[0]
        self.d.execute("update students set pw_hash='unchanged', must_change=0 where id=?",(sid,))
        self.d.commit()
        p=self.plan()
        self.post("override",sid=sid,desired="I")
        self.post("again")
        self.d.execute("update students set name='Örnek' where id=?",(sid,))
        self.d.commit()
        self.post("publish",422)
        self.post("refresh")
        self.post("again")
        self.post("publish")
        self.assertEqual(self.d.execute("select pw_hash from students where id=?",(sid,)).fetchone()[0],"unchanged")
        self.assertEqual(self.d.execute("select count(*) from enrollments where student_id=?",(sid,)).fetchone()[0],2)

    def test_shortage_and_stale_form(self):
        p=self.plan(13)
        self.post("again",422,rev=1)
        self.post("configure",low=10,target=11,high=12,count_I=1,g_I_0_seen=1,g_I_0=self.us[0],g_I_1_seen=1)
        self.post("again")
        self.post("publish",422)
        self.assertEqual(k.summary(k.get(self.d,self.pid))["I"]["deficit"],1)
        self.post("create",422,term="2027–2028 Bahar")
        self.assertFalse(k.get(self.d,p["id"])["final"])

    def test_swap_pin_atomic_publish_and_changes(self):
        p=self.plan()
        a,b=[next(r for r in p["rows"] if r["group"]==code) for code in ("A","B")]
        self.post("swap",sid=a["sid"],other=b["number"])
        self.post("pin",sid=a["sid"])
        self.post("again")
        self.assertEqual(k.find(k.get(self.d,self.pid),a["sid"])["group"],"B")
        self.post("move",422,sid=a["sid"],code="A")
        self.post("pin",sid=a["sid"])
        with patch.object(k,"enroll",side_effect=ValueError("test kesintisi")):
            self.post("publish",422)
        self.assertFalse(self.d.execute("select 1 from courses where studio='I'").fetchone())
        self.post("publish")
        self.post("publish",rev=p["rev"])
        p=k.get(self.d,self.pid)
        self.assertTrue(p["final"])
        self.assertEqual(self.d.execute("select count(*) from enrollments").fetchone()[0],36)
        self.assertEqual(self.d.execute("select count(*) from reviews where enrollment_id>16 and user_id is not null").fetchone()[0],0)
        for suffix in ("","&edit="+str(a["sid"]),"&studio=I&group=A"):
            self.assertEqual(self.c.get("/karne?tab=kesin"+suffix).status_code,200)
        self.post("add",number="0099999",name="Yeni Öğrenci",studio="I",code="A")
        self.post("add",422,number="0099999",name="Yeni Öğrenci",studio="I",code="B")
        eid=k.find(p,a["sid"])["eid"]
        e=self.d.execute("select * from enrollments where id=?",(eid,)).fetchone()
        store=self.m.app.config["STORAGE"]
        saved=store.save_pdf(io.BytesIO(b"%PDF-1.4\n% Test\n%%EOF\n"),f"{e['course_id']}/{eid}","final",1024)
        submissions.record(self.d,e,"final",saved,"son.pdf",False)
        self.d.commit()
        self.post("move",sid=a["sid"],code="A")
        self.post("disable",sid=a["sid"])
        self.assertFalse(submissions.student_enrollments(self.d,a["sid"]))
        self.post("enable",sid=a["sid"])
        item=submissions.student_enrollments(self.d,a["sid"])[0]
        self.assertEqual(len(submissions.slots(self.d,item)),4)
        self.assertEqual(item["subs"]["final"]["stored"],saved["key"])
        self.d.execute("update enrollments set vize1=88 where id=?",(eid,))
        self.d.commit()
        self.post("move",422,sid=a["sid"],code="B")
        self.post("disable",422,sid=a["sid"])
        self.post("correct_group",422,studio="I",code="A",teacher=self.m.mod,maximum=14)
        self.post("correct_group",studio="I",code="B",teacher=self.m.mod,maximum=14)
        self.assertEqual(self.d.execute("select vize1 from enrollments where id=?",(eid,)).fetchone()[0],88)

    def test_exports_and_draft_merge(self):
        p=self.plan()
        self.assertEqual(self.c.get("/karne?tab=dagitim").status_code,200)
        self.assertEqual(self.c.get("/karne?tab=plan&studio=I").status_code,200)
        self.d.execute("insert into courses(term,studio,criteria) values(?,?,?)",
                       ("2027–2028 Bahar","I",self.m.course()["criteria"]))
        self.d.commit()
        self.post("publish")
        self.assertEqual(self.d.execute("select count(*) from courses where studio='I'").fetchone()[0],1)
        for kind in ("class","excel","plan","staff","lists","balance"):
            with self.c.get(f"/karne/{p['id']}/indir/{kind}") as r:
                self.assertEqual(r.status_code,200)
                if kind in ("class","excel"):
                    z=zipfile.ZipFile(io.BytesIO(r.data))
                    self.assertIsNone(z.testzip())
                    if kind=="class":
                        self.assertEqual(len(z.namelist()),6)
                        self.assertEqual(xlsx.read_xlsx(r.data)[0],
                                         ["Stüdyo","Grup","Öğrenci numarası","Ad soyad","Yürütücüler"])
                        self.assertNotIn("Tekrar",z.read("xl/worksheets/sheet1.xml").decode())
                else:
                    self.assertTrue(r.data.startswith(b"%PDF"))


def example(directory=None, constrained=False, before_publish=None):
    """8 stüdyo, 40 yürütücü, 440 kurgusal öğrenci ve dönemlik yürütücü geçmişleri."""
    from contextlib import closing
    with tempfile.TemporaryDirectory() as td:
        app=create_app(Path(td),pilot=True)
        with closing(db.connect(app.config["DB"])) as d:
            d.executemany("insert into users(name,username,role) values(?,?,'teacher')",
                          [(f"Deneme Hoca {i+1}",f"h{i+1}") for i in range(40)])
            numbers,history=[],[]
            for level,s in enumerate(balance.STUDIOS):
                for j in range(55):
                    no=f"00{level+1}{j:04}"
                    repeat=j%11<2
                    numbers.append([no,"Öğrenci "+no])
                    for z in range(level+int(repeat)):
                        fail=repeat and z==level
                        letter,score=("FF",37+j%8) if fail else (("AA","BA","BB","CB","CC")[j%5],94-8*(j%5)-j%4)
                        # Dar senaryoda öğrenci her dönem aynı beş kişilik kadroyla karşılaşır.
                        teacher = (level*5+(j+z)%5+1 if constrained else
                                   (7*z + 3*level + 13*(j//5) + (j%5)*11) % 40 + 1)
                        if not constrained and repeat and z==level:
                            teacher=level*5+(j//11)%5+1
                        history.append([no,f"{2017+z} Güz",balance.STUDIOS[z],f"h{teacher}",
                                        letter,"Kaldı" if fail else "Geçti",score])
            for kind,rows in [("pool",numbers),("history",history)]:
                recs=pool.preview(d,pool.parse(rows,kind),kind)
                pool.apply_import(d,recs,kind,1)
            p=k.get(d,k.create(d,"2026–2027 Bahar",1))
            p["planned"]["III"]=4
            k.resize(p)
            uid=2
            for s,groups in p["groups"].items():
                for i,g in enumerate(groups):
                    count=2 if s=="III" and not i else 1
                    k.capacity(g,list(range(uid,uid+count)),p["limits"])
                    uid+=count
            start=time.perf_counter()
            with patch.object(k.secrets,"randbits",side_effect=range(8)):
                k.run(d,p)
            elapsed=time.perf_counter()-start
            if before_publish:
                k.save(d,p,1,"İlk dağıtım")
                d.commit()
                before_publish(app,d,p)
                p = k.get(d,p["id"])
            k.publish(d,p,1)
            k.save(d,p,1,"örnek")
            summary=k.summary(p)
            assert not d.execute("pragma foreign_key_check").fetchall()
            assert d.execute("select count(distinct student_id) from enrollments").fetchone()[0]==440
            assert d.execute("select count(distinct user_id) from group_teachers").fetchone()[0]==40
            assert d.execute("select count(*) from reviews where user_id is not null").fetchone()[0]==0
            assert d.execute("select count(*) from reviews").fetchone()[0]==1320
            if directory:
                out=Path(directory)
                names=dict(d.execute("select id,name from users"))
                for typ,ext in (("excel","xlsx"),("balance","pdf")):
                    (out/("Ornek_dagilim."+ext)).write_bytes(reports.export(p,names,typ))
                (out/"sonuc.json").write_text(json.dumps(dict(seconds=elapsed,summary=summary),ensure_ascii=False),
                                               encoding="utf8")
            return summary


class Department(unittest.TestCase):
    def test_440_restricted_staff(self):
        summary=example(constrained=True)
        self.assertEqual(sum(x["overlaps"] for x in summary.values()),175)
        self.assertFalse(sum(x["unplaced"] for x in summary.values()))

    def test_440_students(self):
        summary=example()
        for x in summary.values():
            self.assertTrue(x["grades_ok"] and x["size_ok"] and x["repeats_ok"])
            self.assertEqual(x["overlaps"],0)
            self.assertEqual(x["n"],55)
            self.assertEqual(x["unplaced"],0)
            self.assertFalse(x["deficit"])
            self.assertEqual(x["repeat"],10)
            self.assertTrue(all(g["n"]<=g["max"] for g in x["groups"]))

class Migration(unittest.TestCase):
    def test_v10_example_kept(self):
        import sys
        import shutil
        import subprocess
        from contextlib import closing
        src=Path(__file__).resolve().parents[1]/"MODULUS_v0.10.zip"
        if not src.exists():
            self.skipTest("v0.10 dağıtımı bulunamadı")
        with tempfile.TemporaryDirectory() as folder:
            t=Path(folder)
            with zipfile.ZipFile(src) as z:
                z.extractall(t)
            script="""import sys
sys.path.insert(0,"vendor")
from pathlib import Path
from modulus import demo
from modulus.web import create_app
data=Path(sys.argv[1])
app=create_app(data,demo=True,storage=data/"teslimler")
demo.seed(app.config["DB"],data)
"""
            subprocess.run([sys.executable,"-B","-c",script,str(t/"veri")],cwd=t/"Modulus",check=True)
            shutil.copytree(t/"veri",t/"yedek")
            for _ in range(2):
                create_app(t/"veri",demo=True)
            with closing(db.connect(t/"yedek"/"modulus.db")) as old,closing(db.connect(t/"veri"/"modulus.db")) as new:
                self.assertEqual(new.execute("pragma integrity_check").fetchone()[0],"ok")
                self.assertFalse(new.execute("pragma foreign_key_check").fetchall())
                for name, in old.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'"):
                    prior=list(map(tuple,old.execute(f"select * from {name} order by rowid")))
                    cols=[r[1] for r in old.execute(f"pragma table_info({name})")]
                    self.assertEqual(list(map(tuple,new.execute(f"select {','.join(cols)} from {name} order by rowid"))),
                                     prior,name)
                self.assertEqual(len(pool.population(new)),170)
                self.assertEqual(new.execute("select count(*) from active_enrollments").fetchone()[0],250)
                self.assertEqual(new.execute("select count(*) from karne_plans").fetchone()[0],0)
