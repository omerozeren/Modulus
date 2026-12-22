"""Sadeleştirme: boş stüdyolar gizli, tek İndir menüsü, MİAK özetinde grup kaynakları, ölçülen yeterlilikler."""
import unittest

import test_v11 as prior
from test_mock import Mock


class KarneScreens(unittest.TestCase):
    setUp = prior.Flow.setUp
    post = prior.Flow.post
    import_data = prior.Flow.import_data
    plan = prior.Flow.plan

    def test_empty_studios_hidden_and_single_download_menu(self):
        self.plan()
        page = self.c.get(f"/karne?tab=dagitim&plan={self.pid}&studio=I").text
        self.assertIn("Öğrencisi olmayan 7 stüdyoyu da göster", page)
        self.assertEqual(page.count('k-empty" data-href'), 7)
        self.assertEqual(page.count("İndir ▾"), 1)
        menu = page.split('class="k-menu"')[1].split("</details>")[0]
        for label in ("Sınıf listesi · Excel", "Grup A · PDF", "Komisyon listesi · Excel", "Denge raporu · PDF"):
            self.assertIn(label, menu)
        self.assertNotIn("Dönem çıktıları", page)
        self.assertNotIn("Eksik geçmiş", page)

    def test_next_step_follows_the_studio(self):
        self.import_data(text="Öğrenci numarası\tAd soyad\n"+"\n".join(f"00{i:04}\tÖğrenci {i}" for i in range(20)))
        self.post("create", term="2028 Bahar")
        self.pid = self.d.execute("select id from karne_plans").fetchone()[0]
        page = self.c.get(f"/karne?tab=plan&plan={self.pid}&studio=I").text
        self.assertIn("Öğrencileri gruplara dağıtın", page)
        self.assertIn(f'href="/karne?tab=dagitim&amp;plan={self.pid}&amp;studio=I#details">Dağıtıma geç →', page)
        self.assertIn("STD I</b></a> · Öğrencileri gruplara dağıtın", self.c.get(f"/karne?tab=plan&plan={self.pid}").text)
        self.post("distribute", low=10, target=11, high=12, g_I_0_seen=1, g_I_1_seen=1)
        page = self.c.get(f"/karne?tab=dagitim&plan={self.pid}&studio=I").text
        self.assertIn("Yürütücüsüz grup var", page)
        self.assertIn("Yürütücüleri seç →", page)
        self.post("configure", path="/karne?tab=plan&studio=I", studio="I", back_s="I", low=10, target=11, high=12,
                  g_I_0_seen=1, g_I_0=self.us[0], g_I_1_seen=1, g_I_1=self.us[1])
        page = self.c.get(f"/karne?tab=dagitim&plan={self.pid}&studio=I").text
        self.assertIn("Dağılım hazır", page)
        self.assertIn("Kesinleştirmeye geç →", page)
        self.assertEqual(page.count('class=" done"') + page.count('class="on done"'), 3)
        self.post("publish", path="/karne?tab=kesin&studio=I", studio="I", back_s="I")
        page = self.c.get(f"/karne?tab=kesin&plan={self.pid}&studio=I").text
        self.assertIn("STD I kesinleşti", page)
        self.assertIn("k-next ok", page)

    def test_all_studios_shown_before_any_student(self):
        page = self.c.get("/karne").text
        self.assertNotIn("data-show-empty", page)
        self.assertNotIn("k-empty", page)


class MiakScreens(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self)
        self.admin = self.m.client(self.m.admin)

    def test_summary_lists_group_resources(self):
        page = self.admin.get(f"/studyo/{self.m.cid}?sekme=miak").text
        self.assertIn("Grup kaynakları", page)
        self.assertIn("Ara jüri ve süreç notları", page)
        self.assertEqual(page.count("Arşivi indir (ZIP)"), 1)
        self.assertNotIn(">MiAK arşivi<", page)
        self.assertIn("MİAK dosyası · 0/4 tamam", page)
        for title in ("Yeterlilik eşlemesi", "Ders dosyası", "Örnek projeler ve grup kaynakları", "MİAK arşivini indir"):
            self.assertIn(title, page)

    def test_waiting_mapping_has_no_action_for_sender(self):
        from modulus import miak
        from modulus.web import STUDIOS
        user = self.m.d.execute("select * from users where id=?", (self.m.admin,)).fetchone()
        miak.change(self.m.d, self.m.course(), user, "admin", "submit", 0,
                    mapping=STUDIOS["III"]["miak"])
        self.m.d.commit()
        sender = self.admin.get(f"/studyo/{self.m.cid}?sekme=miak").text.split('id="miak-esleme"')[0]
        self.assertIn("Onay bekliyor · yönetici veya genel koordinatör karar verecek", sender)
        self.assertNotIn(">Eşlemeyi aç<", sender)

    def test_report_hides_unmeasured_outcomes(self):
        page = self.admin.get("/miak").text
        self.assertIn("Stüdyolarda ölçülen yeterlilikler · 0", page)
        self.assertIn("Stüdyolarda ölçülmeyen yeterlilikler · 30", page)
        self.assertNotIn("Onaylı stüdyo eşlemesi yok", page)


if __name__ == "__main__":
    unittest.main()
