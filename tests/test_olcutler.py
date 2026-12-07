import unittest
from fractions import Fraction

import numpy as np

from src.degerlendirme.olcutler import (
    anlari_eslestir, delta_skill, kapsama, mae, rmse, skill, yon_dogrulugu, yon_sinifi,
)


class OlcutlerTesti(unittest.TestCase):
    def test_mae_rmse_skill_wei_uzerinden(self):
        gercek = [1, 8]
        tahmin = [3, 12]
        self.assertEqual(mae(gercek, tahmin), 3)
        self.assertAlmostEqual(rmse(gercek, tahmin), 10**0.5)
        self.assertEqual(skill(3, 6), 0.5)
        self.assertEqual(skill(6, 3), -1)
        self.assertIsNone(skill(0, 0))
        self.assertIsNone(skill(2, 0))

    def test_buyuk_wei_degerlerinde_tasmasiz_fark_ve_kare(self):
        gercek = np.array([2**63 - 1], dtype=np.int64)
        self.assertEqual(mae(gercek, [2**63 - 2]), 1)
        self.assertEqual(rmse(gercek, [0]), float(2**63 - 1))

    def test_delta_skill_elle_hesap_ve_sifir_payda(self):
        self.assertEqual(delta_skill(7, 3, 8), 0.5)
        self.assertEqual(delta_skill(3, 7, 8), -0.5)
        self.assertIsNone(delta_skill(7, 3, 0))
        self.assertEqual(delta_skill(np.uint64(3), np.uint64(7), np.uint64(8)), -0.5)

    def test_kapsama_sinirlar_dahil_ve_genislik_wei(self):
        self.assertEqual(kapsama([3, 8, 10], [3, 5, 7], [5, 8, 8]), (2 / 3, 2))
        ust = np.int64(2**63 - 1)
        self.assertEqual(kapsama([ust], [int(ust) - 1], [ust]), (1, 1))
        self.assertEqual(kapsama([0], [np.int64(-1)], [ust]), (1, float(2**63)))

    def test_kapsama_ters_sinir_ve_uyusmayan_uzunluk(self):
        with self.assertRaisesRegex(ValueError, "alt sınırı"):
            kapsama([2], [3], [1])
        with self.assertRaises(ValueError):
            kapsama([2], [1, 2], [3])

    def test_yon_sinifi_tam_sinir_ve_buyuk_wei(self):
        bant = Fraction("0.05")
        for referans in (100, np.int64(8_000_000_000_000_000_000)):
            artis = int(referans) * 21 // 20
            azalis = int(referans) * 19 // 20
            with self.subTest(referans=referans):
                self.assertEqual(yon_sinifi(np.int64(artis), referans, bant), 0)
                self.assertEqual(yon_sinifi(np.int64(artis + 1), referans, bant), 1)
                self.assertEqual(yon_sinifi(np.int64(azalis), referans, bant), 0)
                self.assertEqual(yon_sinifi(np.int64(azalis - 1), referans, bant), -1)
        self.assertEqual(yon_sinifi(np.float32(105), 100, bant), 0)

    def test_yon_sinifi_pozitif_referans_ister(self):
        for referans in (0, -1):
            with self.subTest(referans=referans), self.assertRaises(ValueError):
                yon_sinifi(1, referans, Fraction("0.05"))

    def test_yon_dogrulugu_dokuz_hucre_ve_gercek_tahmin_sirasi(self):
        sonuc = yon_dogrulugu([90, 100, 110, 110], [90, 105, 90, 90],
                              [100] * 4, Fraction("0.05"))
        self.assertEqual(sonuc, {"dogruluk": 0.5, "karisiklik": {
            (-1, -1): 1, (-1, 0): 0, (-1, 1): 0,
            (0, -1): 0, (0, 0): 1, (0, 1): 0,
            (1, -1): 2, (1, 0): 0, (1, 1): 0,
        }})

    def test_tahmin_anlari_eslestirme_ve_uyusmazlik(self):
        self.assertEqual(anlari_eslestir(([120, 60], [12, 6]), ([60, 120], [7, 13])),
                         ([12, 6], [13, 7]))
        with self.assertRaisesRegex(ValueError, "uyuşmuyor"):
            anlari_eslestir(([60, 120], [1, 2]), ([60, 180], [1, 2]))
        with self.assertRaisesRegex(ValueError, "tekrarlı"):
            anlari_eslestir(([60, 120], [1, 2]), ([60, 60], [1, 2]))
        with self.assertRaises(ValueError):
            mae([1], [1, 2])
        with self.assertRaisesRegex(ValueError, "en az bir"):
            rmse([], [])
