import unittest
import warnings
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from statsmodels.tools.sm_exceptions import ConvergenceWarning

from src.istatistik_calistir import denemeleri_oku
from src.modeller import istatistik as ist
from src.veri.isle import DAKIKA_SN, INT64_UST
from src.walk_forward import GUN_SN, PROTOKOL_YOLU, wf_ayarlari_oku


class IstatistikTesti(unittest.TestCase):
    def setUp(self):
        self.haklar = denemeleri_oku()
        rng = np.random.default_rng(42)
        self.x = 20 + np.cumsum(rng.normal(0, .04, 240))
        self.x[[0, 5, 80, 126, 127, 151]] = np.nan

    def test_vektorel_tahmin_statsmodels_ile_ayni(self):
        indis = np.array([99, 126, 164])
        for ad in ("A05", "E01", "E02"):
            with self.subTest(deneme=ad):
                deneme = self.haklar[ad]
                k = ist.kestir(deneme, self.x[:90], 0)
                self.assertIsNotNone(k.parametreler)
                filtre = ist.filtrele(deneme, self.x, k.parametreler)
                beklenen = {h: [] for h in (5, 15, 50)}
                for i in indis:
                    kesik = deneme.model(self.x[:i + 1]).filter(k.parametreler, cov_type="none")
                    for h in beklenen:
                        beklenen[h].append(kesik.get_forecast(h).predicted_mean[-1])
                for h, tahmin in beklenen.items():
                    np.testing.assert_allclose(ist.log_tahmin(filtre, indis, h), tahmin, rtol=1e-12, atol=1e-12)

    def test_tahmin_gelecekteki_gozlemlerden_etkilenmez(self):
        i = np.array([153])
        sonrasi = self.x.copy()
        sonrasi[i[0] + 1:] += 30
        for ad in ("A05", "E01", "E02"):
            with self.subTest(deneme=ad):
                deneme = self.haklar[ad]
                k = ist.kestir(deneme, self.x[:90], 0)
                self.assertIsNotNone(k.parametreler)
                ilk = ist.filtrele(deneme, self.x, k.parametreler)
                degisen = ist.filtrele(deneme, sonrasi, k.parametreler)
                np.testing.assert_array_equal(ist.log_tahmin(ilk, i, 15), ist.log_tahmin(degisen, i, 15))
                self.assertNotEqual(ist.log_tahmin(ilk, i + 1, 15).item(),
                                    ist.log_tahmin(degisen, i + 1, 15).item())

    def test_kestirim_t_anini_ve_sonrasini_gormez(self):
        wf = wf_ayarlari_oku(PROTOKOL_YOLU)
        T = wf.dogrulama_bas
        wf = replace(wf, veri_bas=T - 2 * GUN_SN, pencere_gun=1, en_az_gecmis_gun=0)
        bas = T - 1450 * DAKIKA_SN
        x = np.resize(self.x, 1670)
        degisen = x.copy()
        degisen[:10] += 20  # Pencerenin sol sınırından önce.
        degisen[1450:] -= 22  # T de eğitim penceresinin dışında.
        filtre_bas, egitim, hafta = ist.DakikaSerisi(bas, x).hafta(T, wf)
        _, yeni_egitim, _ = ist.DakikaSerisi(bas, degisen).hafta(T, wf)
        self.assertEqual(filtre_bas, T - GUN_SN)
        np.testing.assert_array_equal(egitim, x[10:1450])
        np.testing.assert_array_equal(hafta, x[10:])
        for ad in ("A05", "E02"):
            with self.subTest(deneme=ad):
                k = ist.kestir(self.haklar[ad], egitim, wf.en_az_gecmis_gun)
                yeni = ist.kestir(self.haklar[ad], yeni_egitim, wf.en_az_gecmis_gun)
                self.assertIsNotNone(k.parametreler)
                self.assertEqual(tuple(p.hex() for p in k.parametreler), tuple(p.hex() for p in yeni.parametreler))

    def test_gozlem_esigi_ve_kestirim_hatalari(self):
        x = np.full(GUN_SN // DAKIKA_SN, 20.)
        deneme = self.haklar["E01"]
        eksik = x.copy()
        eksik[1] = np.nan
        with patch.object(ist, "_uydur", side_effect=RuntimeError("sentetik hata")) as uydur:
            self.assertEqual(ist.kestir(deneme, eksik, 1), ist.Kestirim(None, None, False, len(x) - 1))
            uydur.assert_not_called()
            self.assertEqual(ist.kestir(deneme, x, 1), ist.Kestirim(None, None, True, len(x)))
            uydur.assert_called_once()
        with patch.object(ist, "_uydur", return_value=SimpleNamespace(params=[np.inf])):
            self.assertEqual(ist.kestir(deneme, x, 1), ist.Kestirim(None, None, True, len(x)))

    def test_yakinsamayan_sonlu_parametreler_kullanilir_uyari_basilmaz(self):
        def uydur(*args):
            warnings.warn("sentetik yakınsama uyarısı", ConvergenceWarning)
            warnings.warn("diğer uyarı", RuntimeWarning)
            return SimpleNamespace(params=[.2, 20], mle_retvals={"converged": True})

        deneme = self.haklar["E01"]
        with warnings.catch_warnings(record=True) as uyari:
            with patch.object(ist, "_uydur", side_effect=uydur):
                self.assertEqual(ist.kestir(deneme, np.array([20., 21.]), 0),
                                 ist.Kestirim((.2, 20.), False, False, 2))
            self.assertEqual(uyari, [])
        with patch.object(ist, "_uydur", return_value=SimpleNamespace(params=[.2, 20],
                                                                     mle_retvals={"converged": False})):
            self.assertIs(ist.kestir(deneme, np.array([20., 21.]), 0).converged, False)

    def test_gecersiz_wei_yedegi_ve_a01_tam_wei(self):
        int64_ustu = np.nextafter(np.log(2.**63), np.inf)
        log_wei = np.array([np.nan, np.inf, -np.inf, -1000., 1000., int64_ustu, 0.])
        P = np.full(len(log_wei), 91, dtype=np.int64)
        tahmin, yedek = ist.wei_tahmin(log_wei, P, self.haklar["E01"], P > 0)
        self.assertEqual(tahmin.tolist(), [91] * 6 + [1])
        self.assertEqual(tahmin.dtype, np.int64)
        self.assertEqual(yedek.tolist(), [True] * 6 + [False])

        P = np.array([17, 2**53 + 1, INT64_UST], dtype=np.int64)
        tahmin, yedek = ist.wei_tahmin(np.log(P), P, self.haklar["A01"], P > 0)
        np.testing.assert_array_equal(tahmin, P)
        self.assertFalse(yedek.any())
        tahmin, yedek = ist.wei_tahmin(np.full(len(P), np.nan), P, self.haklar["A01"], P > 0)
        np.testing.assert_array_equal(tahmin, P)
        self.assertTrue(yedek.all())

    def test_izgara_eksik_dakika_ve_capasiz_satiri_nan_tutar(self):
        t = np.array([0, 1, 3, 4], dtype=np.int64) * DAKIKA_SN
        P = np.array([0, 13, 7, 19], dtype=np.int64)
        seri = ist.DakikaSerisi.olustur(t, P, P > 0)
        np.testing.assert_array_equal(seri.log_wei, [np.nan, np.log(13.), np.nan, np.log(7.), np.log(19.)])


if __name__ == "__main__":
    unittest.main()
