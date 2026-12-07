import unittest
from dataclasses import replace
from unittest.mock import patch

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from src import aralik_calistir as aralik, ml_calistir as ml
from src.veri.isle import DAKIKA_SN
from src.walk_forward import GUN_SN, pazartesi_tabani
from tests.test_tip import Asama6Verisi


class AralikTesti(Asama6Verisi, unittest.TestCase):
    def oku(self):
        return ml._veriyi_oku(self.ayarlar, self.wf, (self.h,))[self.h]

    def kos(self, **kwargs):
        return aralik.calistir(self.ayarlar, protokol_yolu=self.protokol_yolu, **kwargs)

    def test_persistence_formulu_tam_pencere_ve_bilinen_etiketler(self):
        veri = self.oku()
        t = np.array([self.T - 8 * GUN_SN, self.T - 7 * GUN_SN, self.T - 2 * GUN_SN,
                      self.T - GUN_SN, self.T - DAKIKA_SN, self.T])
        P = np.full(len(t), 1000, dtype=np.int64)
        y = np.array([1000, 4000, 16000, 64000, 100_000, 200_000])
        minik = replace(veri, t=t, P=P, y=pa.chunked_array([y]), gecerli=np.ones(len(t), dtype=bool),
                        etiket=pa.chunked_array([t + self.h * DAKIKA_SN + 12]), capa_var=np.ones(len(t), dtype=bool))
        # İlk dört etiket bilinir, erken durdurma son iki bilinen örneği dışarıda bırakmamalı.
        beklenen = np.rint(1000 * np.exp([.3 * np.log(4), np.log(16) + .7 * np.log(4)]))
        secim = np.array([5])
        q = self.tip_ayar["aralik"]["kuantiller"]
        ilk = aralik.persistence_sinirlari(minik, secim, q, self.wf, self.ayarlar)
        degisen = replace(minik, y=pa.chunked_array([np.r_[y[:4], 7, 9]]))
        np.testing.assert_array_equal(ilk[:, 0], beklenen)
        np.testing.assert_array_equal(aralik.persistence_sinirlari(degisen, secim, q, self.wf, self.ayarlar), ilk)

    def test_kuantil_sizinti_ve_belirlenimcilik(self):
        veri = self.oku()
        secim = np.flatnonzero((pazartesi_tabani(veri.t) == self.T) & (veri.t < self.T + 3 * 3600))
        etiket = veri.etiket.to_numpy()
        self.assertTrue(np.any((veri.t < self.T) & (etiket > self.T) & veri.gecerli))
        y = pa.chunked_array([pa.array(np.where(etiket > self.T, 500 * ml.WEI_GWEI, ml._tam_dizi(veri.y)),
                                       mask=veri.y.is_null().to_numpy())])
        for model in self.tip_ayar["aralik"]["modeller"]:
            with self.subTest(model=model):
                kimlik = aralik._yaml_oku(aralik.SECILEN_AYAR_YOLU)["modeller"][model][self.h]["ayar"]

                def sinir(veri):
                    return aralik._kuantil_sinirlari(veri, secim, model, self.h, kimlik, self.lgb[kimlik],
                                                      self.sabitler, self.tip_ayar["aralik"], self.wf, self.ayarlar)
                ilk = sinir(veri)
                self.assertTrue(np.all(ilk > 0))
                self.assertTrue(np.any(ilk[0] != ilk[1]))
                np.testing.assert_array_equal(ilk, sinir(veri))
                np.testing.assert_array_equal(ilk, sinir(replace(veri, y=y)))

    def test_yedek_yer_degistirme_ve_kapali_kapsama(self):
        veri = replace(self.oku(), y=pa.chunked_array([[10, 20, 30, 40, 50]]),
                       capa_var=np.ones(5, dtype=bool), gecerli=np.ones(5, dtype=bool))
        pers = np.array([[10, 10, 10, 0, 10], [20, 20, 30, 60, 20]], dtype=np.int64)
        aday = np.array([[0, 25, 20, 0, 10], [0, 20, 0, 0, 20]], dtype=np.int64)
        tablo = aralik._aralik_tablosu(veri, np.arange(5), pers, aday)
        self.assertEqual(tablo["alt_wei"].to_pylist(), [10, 20, 20, None, 10])
        self.assertEqual(tablo["ust_wei"].to_pylist(), [20, 25, 30, 60, 20])
        self.assertEqual(tablo["alt_yedek"].to_pylist(), [True, False, False, True, False])
        self.assertEqual(tablo["ust_yedek"].to_pylist(), [True, False, True, True, False])
        self.assertEqual(tablo["yer_degisti"].to_pylist(), [False, True, False, False, False])
        ozet = aralik._aralik_olc(tablo, np.ones(5, dtype=bool), np.array([0, 0, 1, 2, -1]), veri.gecerli)
        self.assertEqual(ozet["kapsama_orani"], .75)
        self.assertEqual(ozet["ortalama_genislik_gwei"], 8.75 / ml.WEI_GWEI)
        self.assertEqual((ozet["gecersiz_aralik_sayisi"], ozet["yedek_sayisi"],
                          ozet["yer_degistirme_sayisi"], ozet["olay_sayisi"]), (1, 3, 1, 2))
        np.testing.assert_array_equal(aralik._sinir(np.array([np.nan, -np.inf, 100., 0.]), np.full(4, 10)),
                                      [0, 0, 0, 10])

    def test_kuantil_egitilemeyen_hafta_ve_persistence_bos_pencere(self):
        veri = self.oku()
        secim = np.flatnonzero((veri.t >= self.T) & veri.gecerli)[:3]
        dar = replace(self.wf, pencere_gun=7)
        q = self.tip_ayar["aralik"]["kuantiller"]
        pers = aralik.persistence_sinirlari(veri, secim, q, dar, self.ayarlar)
        self.assertTrue(np.all(pers > 0))
        aday = aralik._kuantil_sinirlari(veri, secim, "H0", self.h, "L01", self.lgb["L01"], self.sabitler,
                                         self.tip_ayar["aralik"], dar, self.ayarlar)
        tablo = aralik._aralik_tablosu(veri, secim, pers, aday)
        np.testing.assert_array_equal(tablo["alt_wei"].to_numpy(), pers[0])
        np.testing.assert_array_equal(tablo["ust_wei"].to_numpy(), pers[1])
        self.assertTrue(tablo["alt_yedek"].to_numpy().all())
        self.assertTrue(tablo["ust_yedek"].to_numpy().all())
        bos = replace(veri, gecerli=np.zeros_like(veri.gecerli))
        bos_pers = aralik.persistence_sinirlari(bos, secim, q, dar, self.ayarlar)
        self.assertEqual(aralik._aralik_tablosu(veri, secim, bos_pers, aday)["gecerli"].to_pylist(),
                         [False] * 3)

    def test_yalniz_egitilemeyen_kuantil_yedege_duser(self):
        veri = self.oku()
        secim = np.flatnonzero((veri.t >= self.T) & veri.gecerli)[:3]
        q = self.tip_ayar["aralik"]["kuantiller"]
        pers = aralik.persistence_sinirlari(veri, secim, q, self.wf, self.ayarlar)
        with (patch.object(aralik, "modeli_egit", side_effect=[aralik.LightGBMError("sentetik hata"), None]),
              patch.object(aralik, "tahmin_et", return_value=np.full(len(secim), 2.))):
            aday = aralik._kuantil_sinirlari(veri, secim, "H0", self.h, "L01", self.lgb["L01"], self.sabitler,
                                             self.tip_ayar["aralik"], self.wf, self.ayarlar)
        tablo = aralik._aralik_tablosu(veri, secim, pers, aday)
        np.testing.assert_array_equal(tablo["alt_wei"].to_numpy(), pers[0])
        self.assertEqual(tablo["alt_yedek"].to_pylist(), [True] * 3)
        self.assertEqual(tablo["ust_yedek"].to_pylist(), [False] * 3)
        self.assertEqual(tablo["gecerli"].to_pylist(), [True] * 3)

    def test_kilit_ve_kuantil_uyusmazligi_veriden_once(self):
        with patch.object(aralik, "_veriyi_oku") as oku:
            with self.assertRaisesRegex(ValueError, "Test kilitli"):
                self.kos(donem="test")
            self.tip_ayar["aralik"]["kuantiller"] = [.2, .8]
            yol = self.kok / "tip.yaml"
            yol.write_text(yaml.safe_dump(self.tip_ayar), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "kuantilleri uyuşmuyor"):
                self.kos(tip_yolu=yol)
            oku.assert_not_called()

    def test_dogrulama_dosyalari_ve_kaldigi_yerden_surme(self):
        with (patch.object(aralik, "modeli_egit", return_value=None) as egit,
              patch.object(aralik, "tahmin_et", side_effect=lambda _, X: np.zeros(len(X)))):
            self.assertEqual(self.kos(), 3)
            self.assertEqual({c.kwargs["alfa"] for c in egit.call_args_list}, set(self.tip_ayar["aralik"]["kuantiller"]))
            self.assertEqual({c.kwargs["amac"] for c in egit.call_args_list}, {self.tip_ayar["aralik"]["amac"]})
        yol = self.cikti / "aralik_sonuclari.csv"
        onceki = yol.read_bytes()
        with patch.object(aralik, "_veriyi_oku") as oku:
            self.assertEqual(self.kos(), 0)
        self.assertEqual(yol.read_bytes(), onceki)
        oku.assert_not_called()
        tablo = pq.read_table(self.cikti / "aralik_tahminler" / "H0_5.parquet")
        self.assertEqual(tablo.column_names, ["t", "hedef_dakika_bas", "y_wei", "P_wei", "alt_wei", "ust_wei",
                                              "alt_yedek", "ust_yedek", "yer_degisti", "gecerli"])
        self.assertEqual(tablo["hedef_dakika_bas"][0].as_py(), self.T)
