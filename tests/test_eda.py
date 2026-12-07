import unittest

import numpy as np
import pandas as pd

from src.eda import acf, sicramalari_bul, test_oncesi_mi

TEST_BAS = pd.Timestamp("2026-10-06T00:00:00Z")


class TestEdaKilit(unittest.TestCase):
    def test_test_donemi_zamani_durdurur(self):
        son_gelistirme = int(TEST_BAS.timestamp()) - 1
        test_oncesi_mi(pd.Series([son_gelistirme]), TEST_BAS, "x")  # hata yok
        with self.assertRaises(ValueError):
            test_oncesi_mi(pd.Series([son_gelistirme, int(TEST_BAS.timestamp())]), TEST_BAS, "x")


class TestEdaYardimcilar(unittest.TestCase):
    def test_acf_alternatif_seri(self):
        x = np.tile([1.0, -1.0], 50)
        self.assertAlmostEqual(acf(x, [1])[0], -0.99, places=2)

    def test_sicrama_yalniz_gecmise_bakar_ve_birlestirir(self):
        an = pd.date_range("2026-01-01", periods=400, freq="min", tz="UTC")
        bf = np.ones(400)
        bf[300:303] = 5.0   # olay 1
        bf[310] = 5.0       # 7 dk ara: aynı olay
        bf[350] = 5.0       # 39 dk ara: yeni olay
        d = pd.DataFrame({"bf": bf}, index=an)
        olaylar, isaret, _ = sicramalari_bul(d)
        self.assertEqual(len(olaylar), 2)
        self.assertEqual(int(isaret.sum()), 5)
        self.assertEqual(olaylar.iloc[0]["sure_dk"], 11)
        self.assertFalse(bool(isaret.iloc[:300].any()))


if __name__ == "__main__":
    unittest.main()
