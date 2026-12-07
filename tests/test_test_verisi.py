import hashlib
import io
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from src import cekirdek_deney, ml_calistir as ml, tip_calistir
from src.hedef import hedefleri_kur
from src.modeller.tip import tip_ewma
from src.ozellikler import ozellikleri_yaz
from src.test_verisi import HIBRIT_YOLU, birlesik_tablolari_oku, secimleri_oku
from src.veri.isle import IslemeAyarlari
from src.walk_forward import DAKIKA_SN, GUN_SN, HAFTA_SN, PROTOKOL_YOLU, pazartesi_tabani, wf_ayarlari_oku


class SentetikDonem:
    def __init__(self, kok, *, test_gun=8):
        self.kok = kok
        T = wf_ayarlari_oku(PROTOKOL_YOLU).dogrulama_bas
        self.T = T + 2 * HAFTA_SN
        self.bas, self.test_bas = T - HAFTA_SN, T + HAFTA_SN + GUN_SN
        self.bit = self.test_bas + test_gun * GUN_SN
        self.ufuklar = (5, 15, 50)
        protokol = yaml.safe_load(PROTOKOL_YOLU.read_text(encoding="utf-8"))
        protokol["donemler"] = {f"{ad}_utc": cekirdek_deney._utc(an) for ad, an in (
            ("veri_bas", self.bas), ("dogrulama_bas", T), ("ayar_bit", T + HAFTA_SN),
            ("test_bas", self.test_bas), ("test_bit", self.bit),
        )}
        protokol["bootstrap"].update(blok_dk=60, duyarlilik_blok_dk=[120, 180], tekrar=24)
        protokol["dm_bant_dk"] = 5
        protokol["walk_forward"].update(pencere_gun=14, erken_durdurma_gun=2)
        self.protokol = protokol
        self.protokol_yolu = kok / "protokol.yaml"
        self.protokol_yolu.write_text(yaml.safe_dump(protokol), encoding="utf-8")
        self.wf = replace(wf_ayarlari_oku(self.protokol_yolu), bilgi_gecikmesi_sn=12)
        tam = SimpleNamespace(hedef_ts={
            "ilk_blok": self.bas, "test_ilk_blok": self.test_bas, "bitis_blok": self.bit,
        }.__getitem__)
        self.ayarlar = IslemeAyarlari(tam, kok / "islenmis", kok / "sonuc", self.ufuklar, 12, 36, (1, 5), True)
        dakikalar = np.arange(self.bas, self.bit, DAKIKA_SN)
        i = np.arange(len(dakikalar))
        test = dakikalar >= self.test_bas
        ucret = 1_000_000_000 + i % 61 * 13_019_393
        ucret[dakikalar == self.test_bas] *= 20
        tip = np.where(test, 6_000_000, 600_000_000).astype(np.int64)
        bloklar = pa.table(dict(blok=i + 123, ts=dakikalar + 47, base_fee=ucret,
                                next_base_fee=ucret + i % 7 * 290_467,
                                tip_blok_p50=tip, gas_used_ratio=0.53 + i % 17 / 60))
        dakika_tablosu = pa.table(dict(dakika=dakikalar, base_fee_son=ucret))
        for donem, maske, anlar in (("gelistirme", ~test, (self.bas, self.test_bas)),
                                    ("test", test, (self.test_bas, self.bit))):
            dizin = self.ayarlar.islenmis / donem
            dizin.mkdir(parents=True)
            hedefler = hedefleri_kur(bloklar if donem == "test" else bloklar.filter(~test),
                                     self.ufuklar, self.bas, *anlar, 12, 36)
            for ad, tablo in (("bloklar", bloklar.filter(maske)), ("dakikalar", dakika_tablosu.filter(maske)),
                              ("hedefler", hedefler)):
                pq.write_table(tablo, dizin / f"{ad}.parquet")
            ozellikleri_yaz(self.ayarlar, donem, protokol_yolu=self.protokol_yolu)

    def secimler(self):
        return secimleri_oku(self.ufuklar)

    def tahmin_yolu(self, model, h):
        return cekirdek_deney._tahmin_yolu(self.ayarlar.sonuc / "asama7", model, h)


class BirlesikVeriTesti(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(io.StringIO()))
        self.veri = SentetikDonem(Path(self.enterContext(TemporaryDirectory())))
        self.ayarlar, self.wf = self.veri.ayarlar, self.veri.wf

    def test_sinirda_ufuklar_kendi_doneminden_ve_girdiler_esit(self):
        hedefler, ozellikler = birlesik_tablolari_oku(self.ayarlar, self.wf)
        i = np.searchsorted(hedefler["t"].to_numpy(), self.wf.test_bas - 5 * DAKIKA_SN)
        self.assertEqual(hedefler["hedef_dakika_bas_5"][i].as_py(), self.wf.test_bas - DAKIKA_SN)
        self.assertEqual(hedefler["hedef_dakika_bas_15"][i].as_py(), self.wf.test_bas + 9 * DAKIKA_SN)
        self.assertEqual(hedefler["hedef_dakika_bas_50"][i].as_py(), self.wf.test_bas + 44 * DAKIKA_SN)
        self.assertEqual(len(hedefler), len(ozellikler))
        yol = self.ayarlar.islenmis / "test" / "ozellikler.parquet"
        tablo = pq.read_table(yol)
        y = tablo["log_P"].to_numpy().copy()
        y[0] += 1
        pq.write_table(tablo.set_column(tablo.schema.get_field_index("log_P"), "log_P", pa.array(y)), yol)
        with self.assertRaisesRegex(ValueError, "Çakışan t.*log_P"):
            birlesik_tablolari_oku(self.ayarlar, self.wf)

    def test_kilit_parquet_okunmadan_denetlenir(self):
        with patch.object(pq, "read_table") as oku, self.assertRaisesRegex(ValueError, "Test kilitli"):
            birlesik_tablolari_oku(replace(self.ayarlar, test_acik=False), self.wf)
        oku.assert_not_called()

    def test_gelecek_test_etiketi_tahmini_degistirmez_bilinen_test_egitime_girer(self):
        T, h = self.veri.T, self.veri.ufuklar[0]
        veri = ml._veriyi_oku(self.ayarlar, self.wf, (h,), donem="test")[h]
        secim = np.flatnonzero((veri.bolum == "test") & (pazartesi_tabani(veri.t) == T))[:31]
        haklar, sabitler, _ = ml.deney_ayarlari_oku()
        sabitler = {**sabitler, "num_boost_round_en_cok": 4, "num_threads": 1}
        ayarlar = self.veri.secimler().base
        etiket = veri.etiket.to_numpy()
        degisenler = (etiket > T) & (veri.bolum == "test")
        self.assertTrue(np.any(degisenler & (veri.t < T)))
        y = ml._tam_dizi(veri.y)
        guncel = pa.chunked_array([pa.array(np.where(degisenler, y * 11, y), mask=veri.y.is_null().to_numpy())])
        for model in ("Ridge", "ML-saf"):
            with self.subTest(model=model):
                ayar = ayarlar[model, h]

                def kos(v):
                    return ml.haftalik_tahmin(v, secim, model, h, ayar, haklar[model][ayar], sabitler,
                                              self.wf, self.ayarlar).tablo["tahmin_wei"]

                with patch.object(ml, "modeli_egit", wraps=ml.modeli_egit) as egit:
                    ilk = kos(veri)
                egitim = egit.call_args.args[1].index.to_numpy()
                self.assertIn("test", veri.bolum[egitim])
                self.assertIn("dogrulama_kalan", veri.bolum[egitim])
                self.assertTrue(np.all(veri.etiket.take(egitim).to_numpy() <= T))
                erken = egit.call_args.args[3]
                if erken is not None:
                    self.assertTrue(np.all(veri.etiket.take(erken.index.to_numpy()).to_numpy() <= T))
                self.assertTrue(ilk.equals(kos(replace(veri, y=guncel))))
                self.assertTrue(ilk.equals(kos(veri)))

    def test_secimler_yaml_uyusmazlik_ve_gelistirme_csvden_bagimsizlik(self):
        aa = self.ayarlar.sonuc / "asama4"
        aa.mkdir()
        csv = aa / "secilen_ayarlar.csv"
        csv.write_text("geçersiz geliştirme seçimi", encoding="utf-8")
        h = self.veri.ufuklar[0]
        ml.calistir(self.ayarlar, "test", model="Ridge", ufuk=h, protokol_yolu=self.veri.protokol_yolu)
        tahmin = self.veri.tahmin_yolu("Ridge", h)
        onceki = tahmin.read_bytes()
        with patch.object(ml, "_veriyi_oku", side_effect=AssertionError("Biten çift yeniden açıldı")):
            self.assertEqual(ml.calistir(self.ayarlar, "test", model="Ridge", ufuk=h,
                                        protokol_yolu=self.veri.protokol_yolu), 0)
        csv.unlink()
        tahmin.unlink()
        ml.calistir(self.ayarlar, "test", model="Ridge", ufuk=h, protokol_yolu=self.veri.protokol_yolu)
        self.assertEqual(tahmin.read_bytes(), onceki)
        hibrit = yaml.safe_load(HIBRIT_YOLU.read_text(encoding="utf-8"))
        hibrit["ayarlar"][h] = "L99"
        yol = self.veri.kok / "uyusmayan.yaml"
        yol.write_text(yaml.safe_dump(hibrit), encoding="utf-8")
        with patch.object(pq, "read_table") as oku, self.assertRaisesRegex(ValueError, "hibrit.*uyuşmuyor"):
            ml.calistir(self.ayarlar, "test", protokol_yolu=self.veri.protokol_yolu, hibrit_yolu=yol)
        oku.assert_not_called()

    def test_sicrama_gecmisi_ve_tip_ewma_donem_sinirinda_suruyor(self):
        olay = cekirdek_deney._olaylari_oku(self.ayarlar, self.wf, self.veri.protokol["sicrama"], "test")
        self.assertTrue(olay.isaret[np.searchsorted(olay.dakika, self.wf.test_bas)])
        veriler, tipler, konum = tip_calistir._tip_verisini_oku(self.ayarlar, self.wf, self.veri.ufuklar, "test")
        i = np.searchsorted(veriler[self.veri.ufuklar[0]].t, self.wf.test_bas + DAKIKA_SN)
        deger, _ = tip_ewma(tipler, konum, 30, 0.001)
        self.assertGreater(deger[i], 6_000_000)
        self.assertLess(deger[i], 600_000_000)


def gelistirme_cikti_ozetleri(test):
    """219 testteki sentetik girdileriyle her eski koşucunun çıktısını sabitler."""
    from src import istatistik_calistir as ist
    from src.modeller.istatistik import Kestirim
    from tests import test_aralik, test_cekirdek_deney, test_istatistik_calistir, test_maliyet
    from tests import test_ml_calistir, test_tip

    def ornek(sinif, ad=None):
        nesne = sinif(ad or "runTest")
        test.addCleanup(nesne.doCleanups)
        nesne.setUp()
        if ad:
            getattr(nesne, ad)()
        return nesne

    def imza(dizin, *desenler):
        dosyalar = sorted({yol for desen in desenler for yol in dizin.glob(desen)})
        test.assertTrue(dosyalar)
        toplam = hashlib.sha256()
        for yol in dosyalar:
            toplam.update(yol.relative_to(dizin).as_posix().encode())
            toplam.update(b"\0")
            toplam.update(yol.read_bytes())
        return toplam.hexdigest()

    ml_ornek = ornek(test_ml_calistir.MlCalistirTesti, "test_dogrulama_ciktilari_ilk_pazar_gecersizler_ve_yeniden_baslatma")
    ist_ornek = ornek(test_istatistik_calistir.IstatistikCalistirTesti)
    ist_ornek.cikti.mkdir(parents=True)
    ml._csv_yaz(ist_ornek.cikti / "secilen_ayarlar_arima_ets.csv", [dict(ufuk_dk=ist_ornek.h, ayar="A01")])
    with patch.object(ist, "kestir", return_value=Kestirim((1.,), True, False, 1400)):
        test.assertEqual(ist_ornek.asama("dogrulama", donem="gelistirme", ufuk=ist_ornek.h), 1)
    tip_ornek = ornek(test_tip.TipKosuTesti)
    tip_ornek.cikti.mkdir(parents=True)
    adaylar = tip_calistir._tip_adaylari(tip_ornek.tip_ayar, tip_ornek.lgb)
    ml._csv_yaz(tip_ornek.cikti / "tip_secilen.csv", [
        dict(model=model, ufuk_dk=tip_ornek.h, deneme=next(iter(denemeler))) for model, denemeler in adaylar.items()
    ])
    with (patch.object(tip_calistir, "modeli_egit", return_value=SimpleNamespace(tur=3)),
          patch.object(tip_calistir, "tahmin_et", side_effect=lambda _, X: np.zeros(len(X)))):
        test.assertEqual(tip_ornek.kos("dogrulama", donem="gelistirme"), 3)
    aralik = ornek(test_aralik.AralikTesti)
    with (patch.object(test_aralik.aralik, "modeli_egit", return_value=None),
          patch.object(test_aralik.aralik, "tahmin_et", side_effect=lambda _, X: np.zeros(len(X)))):
        test.assertEqual(aralik.kos(donem="gelistirme"), 3)
    maliyet = ornek(test_maliyet.MaliyetTesti)
    maliyet.girdileri_yaz()
    test.assertEqual(maliyet.kos(donem="gelistirme"), 1)
    cekirdek = ornek(test_cekirdek_deney.CekirdekDeneyTesti)
    cekirdek.kos(donem="gelistirme")
    return {
        "ml": imza(ml_ornek.cikti, "dogrulama_sonuclari.csv", "tahminler/*.parquet"),
        "istatistik": imza(ist_ornek.cikti, "dogrulama_sonuclari_arima_ets.csv", "arima_ets_parametreler.csv",
                          "tahminler/*.parquet"),
        "tip": imza(tip_ornek.cikti, "tip_dogrulama.csv", "tip_tahminler/*.parquet"),
        "aralik": imza(aralik.cikti, "aralik_sonuclari.csv", "aralik_tahminler/*.parquet"),
        "maliyet": imza(maliyet.cikti, "maliyet.csv"),
        "cekirdek": imza(cekirdek.asama5, "*.csv", "tahminler/*.parquet"),
    }


class GelistirmeRegresyonTesti(unittest.TestCase):
    def test_alti_kosucunun_gelistirme_ciktilari_bayt_duzeyinde_ayni(self):
        # Kaynak: 316c221, aynı sentetik girdiler ve Python paket kilidi.
        # Çekirdek özetinin çalışma süresi ve geçici dizin yolları her koşuda değişir.
        self.assertEqual(gelistirme_cikti_ozetleri(self), {
            "aralik": "76248f71f007b285c72d475a2f3fb269d4728e44e4f1d3e4df336c8c807a71fb",
            "cekirdek": "927d31e9fb7060516ed36e98730e5b04110190ff20b12e9f3ccdaa10c3257101",
            "istatistik": "b9cef928a4cfc1e8639ac8b907e5419628fa8a9969a84255df38e43d890ca6f3",
            "maliyet": "61030e24c200a36134c536a5eabc78e43802514683604a0ed02feb6a80c488f3",
            "ml": "6d8da0fc560e06459a3dabb42c7ba356d709852e0292ac959b44b83bdb8fcca0",
            "tip": "c26dd5530625cc211bdafe8031d39a7bc0b8fc53005f6bcf8392faf369592b63",
        })


if __name__ == "__main__":
    unittest.main()
