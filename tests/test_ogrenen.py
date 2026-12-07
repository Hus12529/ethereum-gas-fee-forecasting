import unittest

import numpy as np
import pandas as pd

from src.modeller.ogrenen import (
    MODELLER, log_hedef, model_capasi, modeli_egit, tahmin_et, tahmini_geri_cevir, weiye_yuvarla,
)
from src.modeller.temel import WEI_GWEI
from src.veri.isle import INT64_UST


class OgrenenTesti(unittest.TestCase):
    def test_sifir_duzeltme_ve_log_hedef_tum_modeller(self):
        P = np.array([100, 200], dtype=np.int64)
        A = np.array([140, 290], dtype=np.int64)
        M_oran = np.log([1.5, 2.5])
        y = np.array([611, 703], dtype=np.int64)
        beklenenler = (P, A, [150, 500], [WEI_GWEI, WEI_GWEI], P)
        for model, beklenen in zip(MODELLER, beklenenler, strict=True):
            with self.subTest(model=model):
                capa = model_capasi(model, P, A, M_oran)
                tahmin, yedek = tahmini_geri_cevir(np.zeros(2), capa, P)
                np.testing.assert_array_equal(tahmin, beklenen)
                self.assertFalse(yedek.any())
                np.testing.assert_allclose(log_hedef(y, capa), np.log(y / beklenen))

    def test_yariya_cifte_yuvarlama_ve_gecersiz_tahminde_yedek(self):
        P = np.full(8, 91, dtype=np.int64)
        ham = np.array([1.5, 2.5, 3.5, 0.5, -1., np.nan, np.inf, float(INT64_UST + 1)])
        tahmin, yedek = weiye_yuvarla(ham, P)
        self.assertEqual(tahmin.dtype, np.int64)
        self.assertEqual(tahmin.tolist(), [2, 2, 4, 91, 91, 91, 91, 91])
        self.assertEqual(yedek.tolist(), [False, False, False, True, True, True, True, True])

    def test_birim_carpanda_buyuk_tam_capa_hassasiyeti(self):
        P = np.array([7, 11], dtype=np.int64)
        capa = np.array([INT64_UST, 2**53 + 1], dtype=np.int64)
        tahmin, yedek = tahmini_geri_cevir(np.zeros(2), capa, P)
        np.testing.assert_array_equal(tahmin, capa)
        self.assertFalse(yedek.any())

    def test_ridge_egitim_istatistikleri_ve_sabit_takvim_semasi(self):
        egitim = pd.DataFrame({
            "degisen": [1., np.nan, 5.], "eksik": [np.nan] * 3, "sabit": [4.] * 3,
            "hedef_saat": [0, 1, 1], "hedef_haftagunu": [1, 2, 2],
        })
        model = modeli_egit("Ridge", egitim, np.array([1., 2., 3.]), None, None, {"alpha": 1.})
        d = model.ridge_donusumu
        np.testing.assert_array_equal(d.ortanca, [3, 0, 4])
        np.testing.assert_array_equal(d.ortalama, [3, 0, 4])
        np.testing.assert_allclose(d.std, [np.sqrt(8 / 3), 1, 1])
        tahmin = pd.DataFrame({"degisen": [np.nan], "eksik": [np.nan], "sabit": [4.],
                               "hedef_saat": [23], "hedef_haftagunu": [6]})
        donusmus = d.donustur(tahmin)
        self.assertEqual(donusmus.shape, (1, 34))
        self.assertEqual(np.flatnonzero(donusmus[0]).tolist(), [3 + 23, 3 + 24 + 6])
        ilk = tuple(a.copy() for a in (d.ortanca, d.ortalama, d.std))
        tahmin.loc[0, ["degisen", "eksik", "sabit"]] = [100., -200., 300.]
        tahmin_et(model, tahmin)
        for beklenen, kalan in zip(ilk, (d.ortanca, d.ortalama, d.std), strict=True):
            np.testing.assert_array_equal(kalan, beklenen)


    def test_amac_alfa_istege_bagli_ve_varsayilan_l1_ayni(self):
        X = pd.DataFrame({"x": np.arange(120)})
        z = np.sin(X["x"].to_numpy()) + X["x"].to_numpy() / 30
        ayar = {"num_leaves": 7, "min_data_in_leaf": 4, "learning_rate": .15, "bagging_fraction": 1.}
        sabitler = {"objective": "l1", "deterministic": True, "num_threads": 1, "seed": 42,
                    "num_boost_round_en_cok": 12}
        args = ("ML-saf", X.iloc[:90], z[:90], X.iloc[90:], z[90:], ayar)
        varsayilan = modeli_egit(*args, lgb_sabitleri=sabitler)
        acik = modeli_egit(*args, lgb_sabitleri=sabitler, amac=None, alfa=None)
        self.assertEqual(varsayilan.model.model_to_string(), acik.model.model_to_string())
        self.assertEqual(varsayilan.model.params["objective"], "l1")
        self.assertNotIn("alpha", varsayilan.model.params)
        np.testing.assert_array_equal(tahmin_et(varsayilan, X), tahmin_et(acik, X))
        alt = modeli_egit(*args, lgb_sabitleri=sabitler, amac="quantile", alfa=.1)
        ust = modeli_egit(*args, lgb_sabitleri=sabitler, amac="quantile", alfa=.9)
        self.assertEqual((alt.model.params["objective"], alt.model.params["alpha"]), ("quantile", .1))
        self.assertEqual((ust.model.params["objective"], ust.model.params["alpha"]), ("quantile", .9))
        self.assertIn("quantile", alt.model.best_score["valid_0"])
        self.assertTrue(np.any(tahmin_et(alt, X) != tahmin_et(ust, X)))


if __name__ == "__main__":
    unittest.main()
