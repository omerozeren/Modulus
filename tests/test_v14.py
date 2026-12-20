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
        self.assertEqual(page.count("MİAK arşivini indir (ZIP)") + page.count(">MiAK arşivi<"), 1)

    def test_report_hides_unmeasured_outcomes(self):
        page = self.admin.get("/miak").text
        self.assertIn("Stüdyolarda ölçülen yeterlilikler · 0", page)
        self.assertIn("Stüdyolarda ölçülmeyen yeterlilikler · 30", page)
        self.assertNotIn("Onaylı stüdyo eşlemesi yok", page)


if __name__ == "__main__":
    unittest.main()
