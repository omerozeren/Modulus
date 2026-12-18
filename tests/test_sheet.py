"""Excel'den kolay veri aktarımı (tablo girişi) testleri.

Kapsam: yapıştırılan metnin çözümlenmesi (başlık, sütun sırası, ad+soyad, tek sütun, baştaki sıfırlar, boş satırlar,
mükerrerler), .xlsx/.csv okuma, /tablo/cozumle, 80 öğrencilik listenin tek seferde yapıştırılıp düzenlenmesi ve
kaydedilmesi (hatalı satır diğerlerini kaybettirmez), kayıtlı öğrenci ve notların korunması, yürütücü tablosu
(kayıtlı hesaba yeni hesap açılmaz, gruba birden çok yürütücü), toplu hesap açma, ortak birim seçimi, koordinatör
kutuları ve yeni stüdyonun tablolarla kurulması.
"""
import csv
import io
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "vendor"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_mock import ADMIN_PW, CRIT, L, Mock, tok  # noqa: E402

from modulus import service  # noqa: E402
from modulus import sheet  # noqa: E402
from modulus import xlsx  # noqa: E402


def rows_of(kind, text):
    return sheet.from_grid(sheet.parse_text(text), kind)


# ============================================================================ çözümleme
class Parsing(unittest.TestCase):
    def test_obs_style_with_header_and_split_names(self):
        text = ("Sıra No\tÖğrenci No\tAdı\tSoyadı\n"
                "1\t022010001\tAyşe\tYılmaz\n"
                "\t\t\t\n"  # boş satır
                "2\t022010002\tMehmet Ali\tKaya\n")
        r = rows_of("students", text)
        self.assertTrue(r["header"])
        self.assertEqual(r["roles"], ["skip", "number", "first", "last"])
        self.assertEqual(r["rows"], [{"number": "022010001", "name": "Ayşe Yılmaz"},
                                     {"number": "022010002", "name": "Mehmet Ali Kaya"}])

    def test_headerless_and_reversed_columns(self):
        r = rows_of("students", "Elif Şahin\t0230045\nCan Öztürk\t0230046\n")
        self.assertFalse(r["header"])
        self.assertEqual(r["rows"][0], {"number": "0230045", "name": "Elif Şahin"})  # baştaki sıfır korunur

    def test_single_column_numbers(self):
        r = rows_of("students", "2023001\n2023002\n\n2023003\n")
        self.assertEqual([x["number"] for x in r["rows"]], ["2023001", "2023002", "2023003"])
        self.assertEqual({x["name"] for x in r["rows"]}, {""})  # ad sonradan tamamlanabilir

    def test_teachers_email_first_and_group_fill_down(self):
        r = rows_of("teachers_group", "Grup\tE-posta\tAd Soyad\nA\tay@k.edu.tr\tAyşe Y\n\tmk@k.edu.tr\tMehmet K\n"
                                      "B\tal@k.edu.tr\tAli D\n")
        self.assertEqual([(x["group"], x["name"], x["email"]) for x in r["rows"]],
                         [("A", "Ayşe Y", "ay@k.edu.tr"), ("A", "Mehmet K", "mk@k.edu.tr"), ("B", "Ali D", "al@k.edu.tr")])

    def test_quoted_multiline_cell_and_semicolon_csv(self):
        r = rows_of("students", '2023001\t"Ayşe\nYılmaz"\n2023002\tCan\n')
        self.assertEqual(r["rows"][0]["name"], "Ayşe Yılmaz")
        r = rows_of("students", "2023001;Ayşe Yılmaz\n2023002;Can Kaya\n")  # eski noktalı virgüllü metin de çalışır
        self.assertEqual(len(r["rows"]), 2)

    def test_manual_mapping_overrides_guess(self):
        grid = sheet.parse_text("x\ty\n100\tAda\n")
        r = sheet.from_grid(grid, "students", ["number", "name"], True)
        self.assertEqual(r["rows"], [{"number": "100", "name": "Ada"}])

    def test_validation_marks_cells_and_duplicates(self):
        rows = [{"number": "2023001", "name": "A"}, {"number": "2023001", "name": "B"},
                {"number": "20 23", "name": "C"}, {"number": "", "name": "D"}]
        chk = sheet.validate(rows, "students")
        self.assertIn("number", chk[0]["errors"])  # mükerrer iki tarafta da işaretlenir
        self.assertIn("number", chk[1]["errors"])
        self.assertIn("number", chk[2]["errors"])
        self.assertIn("number", chk[3]["errors"])
        chk = sheet.validate([{"name": "X", "email": "bozuk@"}, {"name": "Y", "email": "y@k.edu.tr"},
                              {"name": "Z", "email": "Y@K.edu.tr"}, {"name": "W", "email": "testuser"}], "teachers")
        self.assertIn("email", chk[0]["errors"])
        self.assertNotIn("email", chk[3]["errors"])  # hoca tablosunda kullanıcı adı da yazılabilir
        self.assertIn("email", sheet.validate([{"name": "W", "email": "testuser"}], "accounts")[0]["errors"])
        self.assertIn("email", chk[2]["errors"])  # büyük/küçük harf farkı mükerrerdir
        chk = sheet.validate([{"group": "Z", "name": "Q", "email": ""}], "teachers_group", {"A", "B"})
        self.assertIn("group", chk[0]["errors"])


class Files(unittest.TestCase):
    def test_xlsx_keeps_leading_zeros_and_reads_numbers(self):
        data = xlsx.make_xlsx([["Öğrenci No", "Adı Soyadı"], ["022010001", "Ayşe Yılmaz"], [2023002, "Can Kaya"]],
                              text_cols={0})
        grid = xlsx.read_file("liste.xlsx", data)
        self.assertEqual(grid[1][0], "022010001")
        r = sheet.from_grid(grid, "students")
        self.assertTrue(r["header"])
        self.assertEqual([x["number"] for x in r["rows"]], ["022010001", "2023002"])

    def test_csv_turkish_encoding_and_rejects_xls(self):
        data = "Numara;Ad Soyad\n0001;Şule Çığ\n".encode("cp1254")
        self.assertEqual(xlsx.read_file("a.csv", data)[1], ["0001", "Şule Çığ"])
        with self.assertRaises(ValueError):
            xlsx.read_file("eski.xls", b"\xd0\xcf\x11\xe0")
        with self.assertRaises(ValueError):
            xlsx.read_file("bozuk.xlsx", b"PK not really")


# ============================================================================ web
class Web(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self)
        self.cem = self.m.uid("Cem Doğan")  # Grup B'nin tek yürütücüsü
        self.gb = self.m.d.execute("select id from groups where course_id=? and code='B'", (self.m.cid,)).fetchone()[0]

    def teacher(self):
        return self.m.client(self.cem, mode="yurutucu")

    def roster_post(self, c, rows, dry=False):
        url = f"/studyo/{self.m.cid}/liste"
        return self.m.post(c, url, {"act": "sheet", "rows": json.dumps(rows), **({"dry": "1"} if dry else {})},
                           page=f"/studyo/{self.m.cid}/vize")

    def test_parse_endpoint_text_and_file(self):
        c = self.teacher()
        t = tok(c.get(f"/studyo/{self.m.cid}/vize").text)
        r = c.post("/tablo/cozumle", data={"csrf": t, "kind": "students", "text": "No\tAd\tSoyad\n007\tAda\tLovelace\n"})
        j = r.get_json()
        self.assertEqual(j["rows"], [{"number": "007", "name": "Ada Lovelace"}])
        data = xlsx.make_xlsx([["0042", "Grace Hopper"]], text_cols={0})
        r = c.post("/tablo/cozumle", data={"csrf": t, "kind": "students", "file": (io.BytesIO(data), "l.xlsx")},
                   content_type="multipart/form-data")
        self.assertEqual(r.get_json()["rows"][0]["number"], "0042")
        r = c.post("/tablo/cozumle", data={"csrf": t, "kind": "students", "file": (io.BytesIO(b"x"), "l.xls")},
                   content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        self.assertIn("error", r.get_json())
        self.assertEqual(c.post("/tablo/cozumle", data={"kind": "students", "text": "1"}).status_code, 400)  # CSRF
        self.assertIn(self.m.app.test_client().post("/tablo/cozumle", data={"csrf": t}).status_code, (302, 400))

    def test_vize_page_shows_table_not_textarea(self):
        html = self.teacher().get(f"/studyo/{self.m.cid}/vize").text
        self.assertIn('class="sheet"', html)
        self.assertIn('data-kind="students"', html)
        self.assertNotIn('name="roster"', html)
        self.assertIn("sheet.js", html)

    def test_80_students_pasted_edited_and_saved_at_once(self):
        """Örnek: 80 öğrencilik OBS listesi tek seferde yapıştırılır, düzenlenir, kaydedilir.
        Bir satır hatalıdır: diğer 79 kaydedilir, hatalı satır tabloda kalır; mevcut notlar korunur."""
        m, c = self.m, self.teacher()
        before = {e["id"]: (e["vize1"], e["number"]) for e in m.enrollments("B")}
        eid0 = next(iter(before))
        m.d.execute("update enrollments set vize1=77 where id=?", (eid0,))
        rv = m.reviews(eid0)
        m.lock(rv["Ekip"]["id"], [3] * L)
        n_reviews = m.d.execute("select count(*) from reviews where locked_at is not null").fetchone()[0]
        # 1) Excel'den kopyalanan metin: başlık + sıra no + ayrı ad/soyad sütunları, arada boş satırlar
        lines = ["Sıra No\tÖğrenci No\tAdı\tSoyadı"]
        for i in range(1, 81):
            lines.append(f"{i}\t09{i:05d}\tÖğrenci{i}\tSoyad{i}")
            if i % 20 == 0:
                lines.append("\t\t\t")
        t = tok(c.get(f"/studyo/{m.cid}/vize").text)
        j = c.post("/tablo/cozumle", data={"csrf": t, "kind": "students", "text": "\r\n".join(lines)}).get_json()
        rows = j["rows"]
        self.assertEqual(len(rows), 80)  # boş satırlar atıldı
        self.assertEqual(rows[0], {"number": "0900001", "name": "Öğrenci1 Soyad1"})  # baştaki sıfır korundu
        # 2) tabloda düzenleme: bir hücre düzeltilir, bir satır bozuk numarayla kalır, bir satır mükerrer olur
        rows[4]["name"] = "Düzeltilmiş Ad"
        rows[9]["number"] = "09 00010"  # hatalı: boşluk
        rows.append(dict(rows[20]))  # mükerrer satır (Excel'den iki kez kopyalanmış)
        # 3) kayıtlı satırlar da tablodadır (sayfa öyle açılır)
        existing = service.group_roster_rows(m.d, m.course(), self.gb)
        payload = existing + rows
        # 4) "Kontrol et": hiçbir şey kaydedilmez
        r = self.roster_post(c, payload, dry=True)
        res = r.get_json()["results"]
        self.assertEqual(len(res), len(payload))
        self.assertEqual(len(m.enrollments("B")), len(before))
        bad = [i for i, x in enumerate(res) if x["status"] == "hata"]
        self.assertEqual(len(bad), 3)  # bozuk numara + mükerrer iki satır
        # 5) mükerrer satır silinip kaydedilir; bozuk numara bilerek bırakılır
        payload.pop()
        r = self.roster_post(c, payload)
        self.assertEqual(r.status_code, 422)  # bir satır kaydedilemedi
        html = r.text
        self.assertIn("79 öğrenci eklendi", html)
        self.assertIn("1 satır kaydedilemedi", html)
        self.assertIn("09 00010", html)  # hatalı satır girildiği hâliyle tabloda duruyor
        after = m.enrollments("B")
        self.assertEqual(len(after), len(before) + 79)
        names = dict(m.d.execute("select number, name from students"))
        self.assertEqual(names["0900005"], "Düzeltilmiş Ad")
        self.assertEqual(names["0900080"], "Öğrenci80 Soyad80")
        self.assertNotIn("0900010", names)
        # notlar ve kilitli görüşler korunur
        self.assertEqual(m.d.execute("select vize1 from enrollments where id=?", (eid0,)).fetchone()[0], 77)
        self.assertEqual(m.d.execute("select count(*) from reviews where locked_at is not null").fetchone()[0], n_reviews)
        # yeni öğrencilere bağımsız jüri görevleri dağıtıldı
        new_ids = [e["id"] for e in after if e["id"] not in before]
        self.assertTrue(all(len([k for k in m.reviews(e) if k.startswith("Dış")]) == 2 for e in new_ids[:5]))
        # 6) düzeltilen satır yeniden gönderilir
        r = self.roster_post(c, service.group_roster_rows(m.d, m.course(), self.gb) +
                             [{"number": "0900010", "name": "Öğrenci10 Soyad10"}])
        self.assertEqual(r.status_code, 302)
        self.assertEqual(len(m.enrollments("B")), len(before) + 80)
        # 7) aynı liste ikinci kez yapıştırılırsa çift kayıt olmaz
        r = self.roster_post(c, rows[:30])
        self.assertEqual(len(m.enrollments("B")), len(before) + 80)

    def test_existing_records_are_protected(self):
        m, c = self.m, self.teacher()
        ex = service.group_roster_rows(m.d, m.course(), self.gb)
        first = ex[0]
        m.d.execute("update enrollments set vize1=60 where id=?", (first["id"],))
        m.d.execute("update students set name='' where number=?", (ex[1]["number"],))
        m.d.commit()
        other = m.enrollments("C")[0]
        rows = [{"id": first["id"], "number": first["number"], "name": first["name"], "remove": 1},  # notlu: silinemez
                {"id": ex[1]["id"], "number": ex[1]["number"], "name": "Tamamlanan Ad"},  # boş ad tamamlanır
                {"id": ex[2]["id"], "number": "999", "name": ex[2]["name"]},  # numara değiştirilemez
                {"number": other["number"], "name": "X"},  # başka grupta kayıtlı
                {"id": m.enrollments("C")[1]["id"], "number": "1", "name": "y"}]  # başkasının kaydı
        res = self.roster_post(c, rows, dry=True).get_json()["results"]
        self.assertEqual([x["status"] for x in res], ["hata", "tamam", "hata", "hata", "hata"])
        r = self.roster_post(c, rows)
        self.assertEqual(r.status_code, 422)
        self.assertEqual(m.d.execute("select name from students where number=?", (ex[1]["number"],)).fetchone()[0],
                         "Tamamlanan Ad")
        self.assertTrue(m.d.execute("select 1 from enrollments where id=?", (first["id"],)).fetchone())
        self.assertEqual(m.d.execute("select group_id from enrollments where id=?", (other["id"],)).fetchone()[0],
                         other["group_id"])
        # notsuz kayıt silinebilir
        r = self.roster_post(c, [{"id": ex[3]["id"], "number": ex[3]["number"], "remove": 1}])
        self.assertEqual(r.status_code, 302)
        self.assertFalse(m.d.execute("select 1 from enrollments where id=?", (ex[3]["id"],)).fetchone())

    def test_roster_permission(self):
        m = self.m
        other = m.client(m.uid("Deniz Ekin"), mode="yurutucu")  # Grup C
        r = self.roster_post(other, [{"number": "5555", "name": "Z"}])
        self.assertEqual(r.status_code, 302)
        self.assertEqual(m.d.execute("select g.code from enrollments e join groups g on g.id=e.group_id join students s "
                                     "on s.id=e.student_id where s.number='5555'").fetchone()[0], "C")  # kendi grubu
        hakem = m.client(m.mod)
        self.assertIn(self.roster_post_raw(hakem).status_code, (302, 403))
        self.assertFalse(m.d.execute("select 1 from students where number='6666'").fetchone())

    def roster_post_raw(self, c):
        t = tok(c.get("/").text if c.get("/").status_code == 200 else c.get("/parola").text)
        return c.post(f"/studyo/{self.m.cid}/liste", data={"csrf": t, "act": "sheet",
                                                          "rows": json.dumps([{"number": "6666"}])})

    def test_teacher_sheet_assigns_existing_without_new_account(self):
        m = self.m
        admin = m.client(m.admin)
        url, page = f"/studyo/{m.cid}/islem", f"/studyo/{m.cid}"
        service.create_account(m.d, "Kayıtlı Hoca", "yurutucu", m.admin, True, email="kayitli@mock.edu.tr")
        m.d.commit()
        n_users = m.d.execute("select count(*) from users").fetchone()[0]
        rows = [{"name": "Kayıtlı Hoca", "email": "KAYITLI@mock.edu.tr"},  # kayıtlı: e-postasıyla tanınır
                {"name": "Yeni Hoca", "email": "yeni.hoca@mock.edu.tr"},  # yeni hesap
                {"name": "Burak Çelik", "email": ""},  # aynı adlı hesap var, e-posta yok → durur
                {"name": "", "email": "bozuk"}]
        r = m.post(admin, url, {"act": "gt_sheet", "group_id": self.gb, "rows": json.dumps(rows), "dry": "1"}, page=page)
        st = [x["status"] for x in r.get_json()["results"]]
        self.assertEqual(st, ["yeni", "yeni", "hata", "hata"])
        self.assertEqual(m.d.execute("select count(*) from users").fetchone()[0], n_users)  # ön kontrol kaydetmez
        r = m.post(admin, url, {"act": "gt_sheet", "group_id": self.gb, "rows": json.dumps(rows)}, page=page)
        self.assertEqual(r.status_code, 422)
        self.assertEqual(m.d.execute("select count(*) from users").fetchone()[0], n_users + 1)
        gt = {u for (u,) in m.d.execute("select user_id from group_teachers where group_id=?", (self.gb,))}
        self.assertIn(m.uid("Kayıtlı Hoca"), gt)  # bir gruba birden çok yürütücü
        self.assertIn(m.uid("Yeni Hoca"), gt)
        self.assertIn(self.cem, gt)
        self.assertIn("2 yürütücü eklendi", r.text)  # deneme kipinde parola yok; gerçek kipte bir kez gösterilir
        self.assertIn("Burak Çelik", r.text)  # hatalı satır tabloda kaldı
        # koordinatör olmayan yürütücü atayamaz
        r = m.post(admin, url, {"act": "gt_sheet", "group_id": self.gb, "rows": json.dumps(
            [{"name": "Ayşe Kaya", "email": "ayse.kaya@mock.edu.tr"}])}, page=page)
        self.assertIn("zaten bir grupta", r.text)  # başka gruptaki yürütücü ikinci gruba yazılmaz
        c = m.client(self.cem)
        r = m.post(c, url, {"act": "gt_sheet", "group_id": self.gb, "rows": json.dumps(rows[:1])}, page="/")
        self.assertEqual(r.status_code, 403)

    def test_real_mode_shows_new_passwords_once(self):
        m = Mock(self, demo=False)
        admin = m.client(m.admin, ADMIN_PW)
        gb = m.d.execute("select id from groups where course_id=? and code='B'", (m.cid,)).fetchone()[0]
        r = m.post(admin, f"/studyo/{m.cid}/islem", {"act": "gt_sheet", "group_id": gb, "rows": json.dumps(
            [{"name": "Parolalı Hoca", "email": "parola@mock.edu.tr"}])}, page=f"/studyo/{m.cid}")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Yeni hesaplar", r.text)
        pw = re.findall(r"<td><code>([^<]+)</code></td>", r.text.split("Yeni hesaplar", 1)[1].split("</table>", 1)[0])
        self.assertEqual(len(pw), 2)  # kullanıcı adı + parola
        self.assertNotIn(pw[1], admin.get(f"/studyo/{m.cid}").text)  # yeniden gösterilmez
        r = m.post(admin, "/hesaplar", {"act": "create", "kind": "yurutucu", "rows": json.dumps(
            [{"name": "A Bir", "email": "abir@mock.edu.tr"}, {"name": "B İki", "email": "biki@mock.edu.tr"}])},
            page="/hesaplar")
        box = r.text.split("Yeni hesaplar", 1)[1].split("</table>", 1)[0]
        self.assertEqual(len(re.findall(r"<td><code>([^<]+)</code></td>", box)), 4)

    def test_units_by_selects(self):
        m = self.m
        admin = m.client(m.admin)
        ids = dict(m.d.execute("select code, id from groups where course_id=?", (m.cid,)))
        url, page = f"/studyo/{m.cid}/islem", f"/studyo/{m.cid}"
        r = m.post(admin, url, {"act": "units", f"unit_{ids['A']}": "1", f"unit_{ids['B']}": "1"}, page=page,
                   follow_redirects=True)
        self.assertIn("Ortak yürüyen gruplar kaydedildi", r.text)
        self.assertEqual({r[0] for r in m.d.execute("select unit from groups where course_id=? and code in ('A','B')",
                                                     (m.cid,))}, {"A+B"})
        r = m.post(admin, url, {"act": "units", f"unit_{ids['C']}": "2"}, page=page, follow_redirects=True)
        self.assertIn("en az iki grup", r.text)
        self.assertIn('name="unit_', m.client(m.admin).get(page).text)

    def test_bulk_accounts(self):
        m = self.m
        admin = m.client(m.admin)
        rows = [{"name": "Hoca Bir", "email": "bir@mock.edu.tr", "staff_no": ""},
                {"name": "Hoca İki", "email": "", "staff_no": "P-22"},
                {"name": "Cem Doğan", "email": "cem.dogan@mock.edu.tr", "staff_no": ""},  # kayıtlı
                {"name": "Eksik", "email": "", "staff_no": ""},
                {"name": "Çift", "email": "bir@mock.edu.tr", "staff_no": ""}]
        r = m.post(admin, "/hesaplar", {"act": "create", "kind": "hakem", "rows": json.dumps(rows)}, page="/hesaplar")
        self.assertEqual(r.status_code, 422)
        self.assertIn("Hoca Bir", r.text)
        self.assertEqual(m.d.execute("select kind from users where email='bir@mock.edu.tr'").fetchone(), None)  # çift
        self.assertEqual(m.d.execute("select kind from users where staff_no='P-22'").fetchone()[0], "hakem")
        self.assertEqual(m.d.execute("select count(*) from users where email='cem.dogan@mock.edu.tr'").fetchone()[0], 1)
        # koordinatör hesabı tek satırla
        r = m.post(admin, "/hesaplar", {"act": "create", "kind": "koordinator", "studio": "V",
                                        "rows": json.dumps(rows[:2])}, page="/hesaplar")
        self.assertIn("tek tek", r.text)
        # stüdyo koordinatörü yönetici hesabı açamaz
        coord = m.client(m.uid("Ayşe Kaya"))
        r = m.post(coord, "/hesaplar", {"act": "create", "kind": "genel", "rows": json.dumps(rows[:1])}, page="/")
        self.assertIn(r.status_code, (403,))

    def test_coordinator_new_fields(self):
        m = self.m
        admin = m.client(m.admin)
        r = m.post(admin, "/koordinatorler", {"newname_VI": "Yeni Koordinatör", "newemail_VI": "yk@mock.edu.tr"},
                   page="/koordinatorler")
        self.assertIn(r.status_code, (200, 302))
        uid = m.d.execute("select id from users where email='yk@mock.edu.tr'").fetchone()[0]
        self.assertEqual(service.coordinators(m.d)["VI"]["id"], uid)
        r = m.post(admin, "/koordinatorler", {"newname_VII": "Kimliksiz"}, page="/koordinatorler",
                   follow_redirects=True)
        self.assertIn("e-postasını yazın", r.text)
        self.assertIn("data-search", admin.get("/koordinatorler").text)

    def test_new_course_with_tables(self):
        m = self.m
        admin = m.client(m.admin)
        form = {"term": "2030 Bahar", "studio": "V", "topic": "Konut", "n": str(L), "pass_mark": "50", "diff": "15",
                "vize_weight": "40", "final_min": "35"}
        for i in range(L):
            form.update({f"label{i}": CRIT["labels"][i], f"w{i}": str(CRIT["weights"][i]), f"desc{i}": ""})
        people = [{"group": "A", "name": "Ayşe Kaya", "email": "ayse.kaya@mock.edu.tr"},
                  {"group": "", "name": "Tablo Hoca", "email": "tablo@mock.edu.tr"},
                  {"group": "B", "name": "İkinci", "email": "ikinci@mock.edu.tr"}]
        people[1]["group"] = "A"  # istemci üst satırdan doldurur
        students = [{"number": "0300001", "name": "Bir", "group": "A"}, {"number": "0300002", "name": "İki", "group": "Z"}]
        # hatalı grup: hiçbir şey kaydedilmez, tablolar girildiği gibi geri gelir
        n_courses = m.d.execute("select count(*) from courses").fetchone()[0]
        r = m.post(admin, "/yeni", {**form, "people_rows": json.dumps(people), "students_rows": json.dumps(students)},
                   page="/yeni")
        self.assertEqual(r.status_code, 422)
        self.assertIn("0300002", r.text)
        self.assertEqual(m.d.execute("select count(*) from courses").fetchone()[0], n_courses)
        # öğrenci listesi boş da olabilir
        r = m.post(admin, "/yeni", {**form, "people_rows": json.dumps(people), "students_rows": "[]"}, page="/yeni")
        self.assertIn(r.status_code, (200, 302))
        cid = m.d.execute("select max(id) from courses").fetchone()[0]
        ga = m.d.execute("select id from groups where course_id=? and code='A'", (cid,)).fetchone()[0]
        self.assertEqual(m.d.execute("select count(*) from group_teachers where group_id=?", (ga,)).fetchone()[0], 2)
        self.assertEqual(m.d.execute("select count(*) from users where email='ayse.kaya@mock.edu.tr'").fetchone()[0], 1)
        self.assertEqual(m.d.execute("select count(*) from enrollments where course_id=?", (cid,)).fetchone()[0], 0)
        self.assertIn('data-kind="teachers_group"', admin.get("/yeni").text)


if __name__ == "__main__":
    unittest.main()
