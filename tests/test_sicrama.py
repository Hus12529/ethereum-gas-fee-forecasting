import unittest
from pathlib import Path

import numpy as np

from src.degerlendirme.belirsizlik import protokol_ayarlari_oku
from src.degerlendirme.sicrama import olay_agirlikli_mae, sicrama_isaretle


AYAR_YOLU = Path(__file__).resolve().parents[1] / "config" / "protokol.yaml"


class SicramaTesti(unittest.TestCase):
    def setUp(self):
        self.ayarlar = protokol_ayarlari_oku(AYAR_YOLU)["sicrama"]

    def test_mevcut_dakika_kendi_medyanina_girmez(self):
        ayarlar = dict(self.ayarlar, en_az_gecerli_dk=1)
        isaret, olay = sicrama_isaretle([0, 60], [50_000_000, 150_000_000], ayarlar)
        np.testing.assert_array_equal(isaret, [False, True])
        np.testing.assert_array_equal(olay, [-1, 0])

    def test_uc_kat_olsa_da_mutlak_artis_esigini_karsilamak_gerekir(self):
        isaret, olay = sicrama_isaretle(
            range(0, 181 * 60, 60), [25_000_000] * 180 + [75_000_000], self.ayarlar,
        )
        self.assertFalse(isaret.any())
        self.assertTrue((olay == -1).all())

    def test_en_az_180_gecerli_gecmis_dakika_gerekir(self):
        ucretler = [50_000_000] * 179 + [np.nan, 150_000_000, 150_000_000]
        isaret, _ = sicrama_isaretle(range(0, 182 * 60, 60), ucretler, self.ayarlar)
        np.testing.assert_array_equal(np.flatnonzero(isaret), [181])

    def test_on_dakika_ayni_olay_on_bir_dakika_yeni_olay(self):
        ucretler = np.full(212, 50_000_000, dtype=np.int64)
        ucretler[[180, 190, 200, 211]] = 150_000_000
        isaret, olay = sicrama_isaretle(np.arange(212) * 60, ucretler, self.ayarlar)
        np.testing.assert_array_equal(np.flatnonzero(isaret), [180, 190, 200, 211])
        np.testing.assert_array_equal(olay[isaret], [0, 0, 0, 1])
        self.assertTrue((olay[~isaret] == -1).all())

    def test_zaman_penceresi_sol_sinir_dahil_ve_eksik_dakikalar(self):
        ayarlar = dict(self.ayarlar, pencere_dk=4, en_az_gecerli_dk=2)
        dakikalar = [0, 60, 120, 180, 240, 300, 600]
        ucretler = [50_000_000, 50_000_000, None, np.nan, 50_000_000, 150_000_000, 150_000_000]
        isaret, _ = sicrama_isaretle(dakikalar, ucretler, ayarlar)
        np.testing.assert_array_equal(isaret, [False, False, False, False, False, True, False])

    def test_yarim_wei_medyan_buyuk_degerlerde_tam_karsilastirilir(self):
        ayarlar = dict(self.ayarlar, en_az_gecerli_dk=2)
        taban = 3_000_000_000_000_000_000
        for son, beklenen in ((taban * 3 + 1, False), (taban * 3 + 2, True)):
            with self.subTest(son=son):
                ucretler = np.array([taban, taban + 1, son], dtype=np.int64)
                isaret, _ = sicrama_isaretle([0, 60, 120], ucretler, ayarlar)
                np.testing.assert_array_equal(isaret, [False, False, beklenen])

    def test_olay_agirlikli_mae_her_olayi_esit_agirliklandirir(self):
        self.assertEqual(olay_agirlikli_mae([2, 4, 15, np.nan], [0, 0, 5, -1]), 9.0)
        self.assertIsNone(olay_agirlikli_mae([12], [-1]))
