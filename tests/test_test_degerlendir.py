import io
import json
import unittest
from contextlib import redirect_stdout
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pyarrow.parquet as pq
import yaml

from src import aralik_calistir, cekirdek_deney, istatistik_calistir, maliyet, ml_calistir, tip_calistir
from src import test_degerlendir as deger
from src.test_verisi import SECILEN_AYAR_YOLU, TAKVIMSIZ
from tests.test_test_verisi import SentetikDonem


class NihaiOlcutTesti(unittest.TestCase):
    def test_yon_dogrulugu_elle_ve_persistence_yatay(self):
        y, p = [94, 95, 105, 106], [100] * 4
        bant = Fraction("0.05")
        sonuc = deger._yon(y, p, p, bant)
        self.assertEqual(sonuc["yon_dogrulugu"], 0.5)
        self.assertEqual((sonuc["gercek_azalis"], sonuc["gercek_yatay"], sonuc["gercek_artis"]), (1, 2, 1))
        self.assertEqual((sonuc["tahmin_azalis"], sonuc["tahmin_yatay"], sonuc["tahmin_artis"]), (0, 4, 0))
        self.assertEqual(deger._yon(y, [99, 100, 99, 107], p, bant)["yon_dogrulugu"], 0.75)

    def test_ortak_bloklar_dakikali_dm_holm_ve_basari_hukmu_json(self):
        ufuklar = (5, 15, 50)
        ana = deger.ana_ufuklari_oku(ufuklar)
        hibrit = {"secilen": "H0", "capa": "A"}
        karsilastirmalar = cekirdek_deney._karsilastirmalar(hibrit)
        protokol = {"seed": 42, "dm_bant_dk": 1, "bootstrap": {
            "blok_dk": 2, "duyarlilik_blok_dk": [3], "tekrar": 16, "alfa": 0.05,
        }}
        cikti = Path(self.enterContext(TemporaryDirectory())) / "basari_hukmu.json"
        for kayip in (False, True):
            with self.subTest(kayip=kayip):
                veriler = {}
                for h in ufuklar:
                    hata = {m: np.full(6, e, dtype=float) for m, e in (
                        ("P", 20), ("A", 18), ("ML-saf", 15), ("H0", 10), ("M_h", 17), ("H1", 12),
                    )}
                    if kayip and h == ana[1]:
                        hata["A"][:] = hata["H0"]
                    dakika = np.array([0, 1, 3, 4, 6, 7])
                    veriler[h] = deger.Eslesme(dakika * 60, dakika, None, {}, hata, {}, None, None, {})
                p = [0.001, 0.006, 0.009, 0.017, 0.027, 0.4]
                tum_p = p[:3] + [0.8] * 2 + p[3:] + [0.8] * 7
                with (patch.object(deger, "bootstrap_delta_skill", wraps=deger.bootstrap_delta_skill) as boot,
                      patch.object(deger, "dm_testi", side_effect=[
                          {"istatistik": 1., "p_tek_yonlu": x} for x in tum_p]) as dm):
                    _, ana_satirlar = deger._bootstrap_satirlari(veriler, karsilastirmalar, protokol, ana, 8, "test")
                for blok in (2, 3):
                    cekilis = [c.args[4] for c in boot.call_args_list if c.args[5] == blok]
                    self.assertEqual(len(cekilis), len(ufuklar) * len(karsilastirmalar))
                    self.assertTrue(all(a is cekilis[0] for a in cekilis))
                self.assertTrue(all(np.array_equal(c.kwargs["dakika"], dakika) for c in dm.call_args_list))
                self.assertEqual([s["holm_red"] for s in ana_satirlar], [True, True, True, False, False, False])
                deger._json_yaz(cikti, deger._hukum(ana_satirlar, ana, hibrit, 0.01, "test"))
                hukum = json.loads(cikti.read_text(encoding="utf-8"))
                self.assertIs(hukum["ortak_ustunluk"], not kayip)
                self.assertIs(hukum["pratik_ustunluk"], not kayip)
                self.assertEqual(len(hukum["acik_bilesenler"]), int(kayip))
                if kayip:
                    s, = hukum["acik_bilesenler"]
                    self.assertEqual((s["ufuk_dk"], s["referans"], s["alt_sinir"]), (ana[1], "A", 0.))

    def test_sentetik_kosucular_ve_nihai_tablolar_belirlenimci(self):
        self.enterContext(redirect_stdout(io.StringIO()))
        kok = Path(self.enterContext(TemporaryDirectory()))
        veri = SentetikDonem(kok, test_gun=1)
        y = veri.ayarlar
        lgb = yaml.safe_load(ml_calistir.LGB_AYAR_YOLU.read_text(encoding="utf-8"))
        lgb["sabitler"].update(num_boost_round_en_cok=3, num_threads=1)
        lgb_yolu = kok / "lgb.yaml"
        lgb_yolu.write_text(yaml.safe_dump(lgb), encoding="utf-8")
        secimler = yaml.safe_load(SECILEN_AYAR_YOLU.read_text(encoding="utf-8"))
        for s in secimler["modeller"]["ARIMA-ETS"].values():
            s["ayar"] = "A01"
        secilen_yolu = kok / "secilen.yaml"
        secilen_yolu.write_text(yaml.safe_dump(secimler), encoding="utf-8")
        secim = dict(protokol_yolu=veri.protokol_yolu, secilen_yolu=secilen_yolu)
        cekirdek_deney.test_capalarini_yaz(y, protokol_yolu=veri.protokol_yolu)
        ml_calistir.calistir(y, "test", lgb_yolu=lgb_yolu, **secim)
        istatistik_calistir.calistir(y, "test", **secim)
        tip_calistir.calistir(y, "test", lgb_yolu=lgb_yolu, **secim)
        aralik_calistir.calistir(y, donem="test", lgb_yolu=lgb_yolu, **secim)
        maliyet.calistir(y, donem="test", **secim)
        ozet = deger.calistir(y, "test", **secim)
        self.assertEqual(ozet["dakika_izgarasi"], (veri.bit - veri.test_bas) // 60)
        cikti = y.sonuc / "asama7"
        dosyalar = {ad: (cikti / ad).read_bytes() for ad in deger.RAPORLAR}
        self.assertEqual(deger.calistir(y, "test", **secim), ozet)
        self.assertEqual({ad: (cikti / ad).read_bytes() for ad in deger.RAPORLAR}, dosyalar)
        self.assertEqual(len(ml_calistir._csv_oku(cikti / "yon_dogrulugu.csv")),
                         len(deger.MODELLER) * len(veri.ufuklar) * 4)
        self.assertEqual(istatistik_calistir.calistir(y, "test", **secim), 0)
        self.assertEqual(tip_calistir.calistir(y, "test", lgb_yolu=lgb_yolu, **secim), 0)
        self.assertEqual(aralik_calistir.calistir(y, donem="test", lgb_yolu=lgb_yolu, **secim), 0)
        self.assertEqual(maliyet.calistir(y, donem="test", **secim), 0)

    def test_gelistirme_tablolari_kesif_ve_test_dizinlerine_bakmaz(self):
        self.enterContext(redirect_stdout(io.StringIO()))
        kok = Path(self.enterContext(TemporaryDirectory()))
        veri = SentetikDonem(kok, test_gun=1)
        y = veri.ayarlar
        veri.protokol["bootstrap"].update(tekrar=4)
        veri.protokol_yolu.write_text(yaml.safe_dump(veri.protokol), encoding="utf-8")
        for (m, h), tablo in cekirdek_deney._capa_tablolari(y, veri.wf, veri.ufuklar):
            if m == "P":
                for model in deger.MODELLER:
                    if model not in cekirdek_deney.CAPALAR:
                        dizin = "asama7_gelistirme" if model == TAKVIMSIZ else "asama4"
                        ml_calistir._tahminleri_yaz(cekirdek_deney._tahmin_yolu(y.sonuc / dizin, model, h), tablo)
        asama6 = y.sonuc / "asama6"
        asama6.mkdir()
        for ad in ("tip_dogrulama.csv", "aralik_sonuclari.csv", "maliyet.csv"):
            ml_calistir._csv_yaz(asama6 / ad, [dict(bolum="dogrulama_tumu", satir_sayisi=5)])

        oku = pq.read_table

        def yalniz_gelistirme(yol, *a, **kw):
            self.assertNotIn("test", Path(yol).parts)
            return oku(yol, *a, **kw)

        with patch.object(pq, "read_table", side_effect=yalniz_gelistirme):
            ozet = deger.calistir(y, "gelistirme", protokol_yolu=veri.protokol_yolu)
        self.assertEqual(ozet["yorum"], "keşif")
        cikti = y.sonuc / "asama7_gelistirme"
        self.assertTrue(all((cikti / ad).is_file() for ad in deger.RAPORLAR))
        self.assertEqual({s["yorum"] for s in ml_calistir._csv_oku(cikti / "bootstrap.csv")}, {"keşif"})


if __name__ == "__main__":
    unittest.main()
