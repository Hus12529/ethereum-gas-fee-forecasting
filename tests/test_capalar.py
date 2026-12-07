import unittest
from dataclasses import replace
from fractions import Fraction

import numpy as np

from src.modeller.capalar import beta_kestir, capa_M, capa_M_dizi, haftalik_betalar
from src.modeller.temel import slot_sayisi
from src.veri.isle import INT64_UST
from src.walk_forward import GUN_SN, PROTOKOL_YOLU, wf_ayarlari_oku


class BetaTesti(unittest.TestCase):
    def setUp(self):
        self.ayarlar = replace(wf_ayarlari_oku(PROTOKOL_YOLU), bilgi_gecikmesi_sn=12)
        self.T = self.ayarlar.dogrulama_bas

    def test_elle_hesaplanan_negatif_ve_pozitif_beta(self):
        ayarlar = replace(self.ayarlar, beta_sayisi=2)
        oran = np.array([1, 0, 1, 0.5, 0])
        beta, durum = beta_kestir(self.T - np.arange(60, 0, -12), oran, self.T, ayarlar)
        # j=1: (-1/4 - 1/4 + 0 + 0) / (3/4); j=2: (1/4 + 0 - 1/4) / (3/4).
        np.testing.assert_allclose(beta, [-2 / 3, 0])
        self.assertEqual(durum, "tamam")
        beta, _ = beta_kestir(self.T - np.arange(60, 0, -12), [1, 0, 1, 0, 1], self.T, ayarlar)
        np.testing.assert_array_equal(beta, [-1, 1])

    def test_alt_sinir_ve_bilgi_kesimi_dahil_sonrasi_sizmaz(self):
        ayarlar = replace(self.ayarlar, pencere_gun=7, beta_sayisi=2)
        alt = self.T - 7 * GUN_SN
        ts = np.array([alt - 1, alt, alt + 12, self.T - 24, self.T - 12, self.T - 11, self.T + 1])
        oran = np.array([0, 1, 0, 1, 0, 1, 0], dtype=np.float64)
        beta, durum = beta_kestir(ts, oran, self.T, ayarlar)
        np.testing.assert_array_equal(beta, [-1, 1])
        self.assertEqual(durum, "tamam")
        degisen = oran.copy()
        degisen[ts > self.T - 12] = 1 - degisen[ts > self.T - 12]
        np.testing.assert_array_equal(beta_kestir(ts, degisen, self.T, ayarlar)[0], beta)
        degisen = oran.copy()
        degisen[0] = 1
        np.testing.assert_array_equal(beta_kestir(ts, degisen, self.T, ayarlar)[0], beta)
        for i in (1, 4):
            degisen = oran.copy()
            degisen[i] = 1 - degisen[i]
            self.assertFalse(np.array_equal(beta_kestir(ts, degisen, self.T, ayarlar)[0], beta))

    def test_gecmis_suresi_ilk_blok_yerine_veri_baslangicindan(self):
        bas = self.ayarlar.veri_bas
        ts = bas + 6 * GUN_SN + np.arange(5) * 12
        oran = [1, 0, 1, 0, 1]
        haftalar = [bas, bas + 6 * GUN_SN, bas + 7 * GUN_SN]
        sonuclar = haftalik_betalar(ts, oran, haftalar, self.ayarlar)
        self.assertEqual(list(sonuclar), haftalar)
        for T in haftalar[:2]:
            beta, durum = sonuclar[T]
            np.testing.assert_array_equal(beta, np.zeros(4))
            self.assertEqual(durum, "yetersiz_gecmis")
        beta, durum = sonuclar[haftalar[-1]]
        np.testing.assert_array_equal(beta, [-1, 1, -1, 1])
        self.assertEqual(durum, "tamam")

    def test_sifir_varyans_ve_bazi_jler_icin_eksik_cift(self):
        ts = self.T - np.array([48, 36, 24, 12])
        beta, durum = beta_kestir(ts, [0.5] * 4, self.T, self.ayarlar)
        np.testing.assert_array_equal(beta, np.zeros(4))
        self.assertEqual(durum, "sifir_varyans")
        beta, durum = beta_kestir(ts, [0.5, 0.5, 1, 0], self.T, self.ayarlar)
        np.testing.assert_array_equal(beta, [-1, 0, 0, 0])
        self.assertEqual(durum, "tamam")


class CapaMTesti(unittest.TestCase):
    def test_bos_carpim_sifir_beta_ve_kirpma(self):
        A = 1_000_000_000
        beklenen = round(A * Fraction(9, 8)**4)
        self.assertEqual(capa_M(A, 1, np.zeros(4), 5), A)
        self.assertEqual(capa_M(A, 1, np.ones(4), 5), beklenen)
        self.assertEqual(capa_M(A, 0.9, np.full(4, 3), 5), beklenen)
        self.assertEqual(capa_M(A, 0.1, np.full(4, 3), 5), round(A * Fraction(7, 8)**4))
        self.assertEqual(capa_M(INT64_UST, 1, np.ones(4), 1), INT64_UST)
        self.assertEqual(capa_M(INT64_UST, 1, np.zeros(4), 5), INT64_UST)

    def test_yariya_cifte_yuvarlama_ve_int64_tasmasi(self):
        self.assertEqual(capa_M(4, 1, [1], 2), 4)   # 4,5
        self.assertEqual(capa_M(12, 1, [1], 2), 14)  # 13,5
        with self.assertRaisesRegex(OverflowError, "int64"):
            capa_M(INT64_UST, 1, [1], 2)
        with self.assertRaises(OverflowError):
            capa_M_dizi([12, INT64_UST], [1, 1], [1], [2, 2])

    def test_dizi_skalere_esit_ve_5_15_50_ufuklari_ayni(self):
        A = [10**9, 2 * 10**9, 3 * 10**9]
        oran = [0.6, 0.2, 0.9]
        beta = [[1, -1, 1, 1], [2, 0, -1, 1], [-1, -1, -1, -1]]
        N = [1, 3, 5]
        np.testing.assert_array_equal(capa_M_dizi(A, oran, beta, N),
                                      [capa_M(a, r, b, n) for a, r, b, n in zip(A, oran, beta, N, strict=True)])
        slotlar = [slot_sayisi(60, h, 47) for h in (5, 15, 50)]
        self.assertTrue(all(n - 1 >= 4 for n in slotlar))
        sonuc = capa_M_dizi(A[0], oran[0], beta[0], slotlar)
        self.assertEqual(len(set(sonuc)), 1)
        self.assertNotEqual(sonuc[0], A[0])
