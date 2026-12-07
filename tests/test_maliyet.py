import unittest
from unittest.mock import patch

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from src import maliyet, tip_calistir as tip
from src.cekirdek_deney import _capa_tablolari
from src.degerlendirme import olcutler
from src.veri.isle import DAKIKA_SN, INT64_UST
from tests.test_tip import Asama6Verisi


class MaliyetTesti(Asama6Verisi, unittest.TestCase):
    def girdileri_yaz(self):
        self.asama4 = self.ayarlar.sonuc / "asama4" / "tahminler"
        self.asama4.mkdir(parents=True)
        yol = self.cikti / "tip_tahminler"
        yol.mkdir(parents=True)
        h = self.h
        capalar = dict(_capa_tablolari(self.ayarlar, self.wf, (h,)))
        P = capalar["P", h]
        sira = np.arange(len(P))
        for model, fark in (("H0", 1_000_000), ("ML-saf", 2_000_000)):
            deger = tip._tam_dizi(P["y_wei"]) + fark
            tahmin = pa.array(deger, mask=(sira == 15) & (model == "H0"))
            pq.write_table(P.set_column(4, "tahmin_wei", tahmin), self.asama4 / f"{model}_{h}.parquet")

        veri = tip._tip_verisini_oku(self.ayarlar, self.wf, (h,))[0][h]
        secim = np.flatnonzero(np.isin(veri.bolum, ("ayar", "dogrulama_kalan")))
        pers = tip._tip_tahmin_tablosu(veri, secim, veri.tip_son[secim], np.zeros(len(secim), dtype=bool))
        pq.write_table(pers, yol / f"tip-pers_{h}.parquet")
        for model, fark in (("tip-EWMA", 200_000), ("tip-LGB", 100_000)):
            deger = tip._tam_dizi(pers["y_wei"]) + fark
            tahmin = pa.array(deger, mask=(sira == 16) & (model == "tip-EWMA"))
            pq.write_table(pers.set_column(4, "tahmin_wei", tahmin), yol / f"{model}_{h}.parquet")
        self.tip_raporu = [
            dict(model=model, ufuk_dk=h, bolum=bolum, alt_kume=kume, mae_wei=mae)
            for model, bolum, kume, mae in (
                ("tip-EWMA", "ayar", "tumu", 100), ("tip-LGB", "ayar", "tumu", 50),
                ("tip-EWMA", "dogrulama_kalan", "tumu", 0), ("tip-LGB", "dogrulama_kalan", "tumu", 500),
                ("tip-EWMA", "ayar", "sakin", 0), ("tip-LGB", "ayar", "sakin", 500),
            )]
        tip._csv_yaz(self.cikti / "tip_dogrulama.csv", self.tip_raporu)

    def kos(self, **kwargs):
        return maliyet.calistir(self.ayarlar, protokol_yolu=self.protokol_yolu, **kwargs)

    def test_ortak_kume_senaryo_skill_ve_dogrulama_ciktisi(self):
        self.girdileri_yaz()
        self.assertEqual(self.kos(), 1)
        yol = self.cikti / "maliyet.csv"
        onceki = yol.read_bytes()
        rapor = tip._csv_oku(yol)
        self.assertEqual(len(rapor), 54)
        self.assertEqual({s["tip_secilen"] for s in rapor}, {"tip-LGB"})
        tumu = [s for s in rapor if (s["bolum"], s["alt_kume"]) == ("dogrulama_tumu", "tumu")]
        senaryolar = self.tip_ayar["maliyet_senaryolari_gas"]
        ref = next(s for s in tumu if s["base_model"] == "P")
        n_dakika = (self.bit - self.T) // DAKIKA_SN
        for satir in tumu:
            self.assertEqual(int(satir["ortak_satir_sayisi"]), n_dakika - 3)
            self.assertEqual(int(satir["gecersiz_hedef_sayisi"]), 2)
            self.assertEqual(int(satir["eksik_tahmin_sayisi"]), 1)
            self.assertEqual(int(satir["dusen_satir_sayisi"]), 3)
            self.assertEqual(int(satir["olculen_satir_sayisi"]), n_dakika - (3 if satir["rol"] == "ana" else 4))
            for ad, gas in senaryolar.items():
                eth = float(satir[f"mae_eth_{ad}"])
                self.assertAlmostEqual(eth, gas * float(satir["mae_wei"]) / maliyet.WEI_ETH)
                if satir["rol"] == "ana":
                    ref_eth = float(ref[f"mae_eth_{ad}"])
                    self.assertAlmostEqual(float(satir["skill"]), olcutler.skill(eth, ref_eth))
        h0 = next(s for s in tumu if (s["base_model"], s["rol"]) == ("H0", "ana"))
        self.assertEqual(float(h0["mae_wei"]), 1_100_000)
        with patch.object(maliyet, "_capa_tablolari") as capalar:
            self.assertEqual(self.kos(), 0)
        capalar.assert_not_called()
        self.assertEqual(yol.read_bytes(), onceki)

    def test_ayar_seciminde_yalniz_tumu_ve_esitlikte_ewma(self):
        self.girdileri_yaz()
        self.assertEqual(maliyet._tip_sec(self.tip_raporu, self.h, "ayar"), "tip-LGB")
        self.tip_raporu[0]["mae_wei"] = self.tip_raporu[1]["mae_wei"]
        self.assertEqual(maliyet._tip_sec(self.tip_raporu, self.h, "ayar"), "tip-EWMA")

    def test_p_ve_t_hizalamasi_uyusmazliklari(self):
        self.girdileri_yaz()
        yol = self.asama4 / f"ML-saf_{self.h}.parquet"
        tablo = pq.read_table(yol)
        dizi = tip._tam_dizi(tablo["P_wei"]).copy()
        dizi[0] += 1
        pq.write_table(tablo.set_column(3, "P_wei", pa.array(dizi)), yol)
        with self.assertRaisesRegex(ValueError, "P_wei hizalaması"):
            self.kos()
        pq.write_table(tablo, yol)
        tip_yolu = self.cikti / "tip_tahminler" / f"tip-LGB_{self.h}.parquet"
        tip_tablo = pq.read_table(tip_yolu)
        # Her dosyanın kendi içinde ufuk doğru kalır, fakat iki anahtar kümesi eşleşmez.
        pq.write_table(tip_tablo.slice(1), tip_yolu)
        with self.assertRaisesRegex(ValueError, "t hizalaması"):
            self.kos()
        dakika = tip_tablo["hedef_dakika_bas"].to_numpy().copy()
        dakika[0] += DAKIKA_SN
        pq.write_table(tip_tablo.set_column(1, "hedef_dakika_bas", pa.array(dakika)), tip_yolu)
        with self.assertRaisesRegex(ValueError, "hedef_dakika_bas"):
            self.kos()

    def test_tam_wei_toplami_ve_kilit(self):
        toplam = maliyet._toplam_wei(np.array([INT64_UST]), np.array([INT64_UST]))
        self.assertEqual(toplam.tolist(), [2 * INT64_UST])
        with patch.object(maliyet.pq, "read_table") as oku, self.assertRaisesRegex(ValueError, "Test kilitli"):
            self.kos(donem="test")
        oku.assert_not_called()
        self.assertFalse(self.cikti.exists())
