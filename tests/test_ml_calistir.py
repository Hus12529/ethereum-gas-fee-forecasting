import csv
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

from src import ml_calistir as ml
from src.modeller.temel import WEI_GWEI
from src.veri.isle import DAKIKA_SN, IslemeAyarlari
from src.walk_forward import GUN_SN, HAFTA_SN, PROTOKOL_YOLU, pazartesi_tabani, wf_ayarlari_oku


class MlCalistirTesti(unittest.TestCase):
    def setUp(self):
        kok = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(redirect_stdout(io.StringIO()))
        wf = wf_ayarlari_oku(PROTOKOL_YOLU)
        self.T = wf.dogrulama_bas
        self.h = 5
        self.wf = replace(wf, veri_bas=self.T - 3 * HAFTA_SN, ayar_bit=self.T + HAFTA_SN,
                          test_bas=self.T + 2 * HAFTA_SN + GUN_SN, bilgi_gecikmesi_sn=12)
        self.ayarlar = IslemeAyarlari(None, kok / "islenmis", kok / "sonuc", (self.h,), 12, 36, ())
        self.dizin = self.ayarlar.islenmis / "gelistirme"
        self.cikti = self.ayarlar.sonuc / "asama4"
        self.dizin.mkdir(parents=True)
        self.haklar, self.sabitler, self.ablasyon = ml.deney_ayarlari_oku()

        sinir = np.arange(self.wf.veri_bas, self.wf.test_bas, GUN_SN // 4)
        gce = np.arange(-20, 20, dtype=np.int64) * DAKIKA_SN
        t = np.unique((sinir[:, None] + gce).ravel())
        dakika = t + (self.h - 1) * DAKIKA_SN
        self.t = t[(dakika >= self.wf.veri_bas) & (dakika < self.wf.test_bas)]
        dakika = self.t + (self.h - 1) * DAKIKA_SN
        sira = np.arange(len(self.t))
        blok = 123 + sira
        self.P = np.full(len(sira), 7 * WEI_GWEI + 13, dtype=np.int64)
        self.A = self.P + 123_456_789
        self.y = self.P + (sira % 19 + 1) * 100_000_000
        self.hedefler = pa.table({
            "t": self.t, "bilinen_blok": pa.array(blok, mask=sira == 0), "gecmis_yok": (sira == 0).astype(np.int8),
            f"hedef_dakika_bas_{self.h}": dakika, f"hedef_base_fee_{self.h}": pa.array(self.y, mask=sira % 101 == 0),
            f"etiket_zamani_{self.h}": pa.array(self.t + self.h * DAKIKA_SN + 12, mask=sira % 101 == 0),
        })
        pq.write_table(self.hedefler, self.dizin / "hedefler.parquet")
        pq.write_table(pa.table({"blok": blok[1:], "ts": self.t[1:] - 12,
                                 "base_fee": self.P[1:], "next_base_fee": self.A[1:]}), self.dizin / "bloklar.parquet")
        gruplar = ml._ozellik_gruplari(self.wf)
        sutunlar = {ml._ozellik_sutunu(ad, self.h): np.where(sira % 17 == 0, np.nan, np.sin(sira / 10 + j))
                    for j, ad in enumerate(ad for grup in ml.ANA_GRUPLAR for ad in gruplar[grup])}
        sutunlar.update(t=self.t, log_P=np.full(len(self.t), 99.),
                       hedef_saat_5=dakika % GUN_SN // 3600, hedef_haftagunu_5=(dakika // GUN_SN + 3) % 7)
        self.ozellikler = pa.table(sutunlar)
        pq.write_table(self.ozellikler, self.dizin / "ozellikler.parquet")
        self.d_ozellikleri = pa.table({"t": self.t, **{ad: np.cos(sira) for ad in gruplar["D"]}})
        pq.write_table(self.d_ozellikleri, self.dizin / "ozellikler_d.parquet")

    def oku(self):
        return ml._veriyi_oku(self.ayarlar, self.wf, (self.h,))[self.h]

    def asama(self, asama, *, model="ML-saf", ayarlar=None, donem="gelistirme"):
        with patch.object(ml, "wf_ayarlari_oku", return_value=self.wf):
            return ml.calistir(ayarlar or self.ayarlar, asama, model=model, ufuk=self.h, donem=donem)

    def rapor(self, ad, *, cikti=None):
        with ((cikti or self.cikti) / f"{ad}.csv").open(encoding="utf-8", newline="") as dosya:
            return list(csv.DictReader(dosya))

    def haftalik(self, veri, secim, model):
        kimlik, ayar = next(iter(self.haklar[model].items()))
        if model != "Ridge":
            ayar = {**ayar, "min_data_in_leaf": 5}
        sabitler = {**self.sabitler, "num_boost_round_en_cok": 10, "num_threads": 1}
        return ml.haftalik_tahmin(veri, secim, model, self.h, kimlik, ayar, sabitler, self.wf, self.ayarlar)

    def test_sizinti_ve_belirlenimcilik_lightgbm_ve_ridge(self):
        veri = self.oku()
        secim = np.flatnonzero(pazartesi_tabani(veri.t) == self.T)
        etiket = veri.etiket.to_numpy()
        degisecek = (veri.t < self.T) & (etiket > self.T)
        self.assertGreater(degisecek.sum(), 0)
        y = pa.array(np.where(etiket > self.T, self.y * 50, self.y), mask=veri.y.is_null().to_numpy())
        degisen = replace(veri, y=pa.chunked_array([y]))
        for model in ("ML-saf", "Ridge"):
            with self.subTest(model=model):
                ilk = self.haftalik(veri, secim, model)
                self.assertIn(self.T, ilk.turlar)
                self.assertGreater(np.count_nonzero(ilk.tablo["tahmin_wei"].to_numpy() != veri.P[secim]), 0)
                for tekrar in (self.haftalik(veri, secim, model), self.haftalik(degisen, secim, model)):
                    self.assertTrue(ilk.tablo["tahmin_wei"].equals(tekrar.tablo["tahmin_wei"]))
                    self.assertEqual(ilk.turlar, tekrar.turlar)

    def test_egitim_maskesinden_sonra_erken_durdurma_ve_ridge_son_gunleri(self):
        veri = self.oku()
        secim = np.flatnonzero(pazartesi_tabani(veri.t) == self.T)
        for model in ("ML-saf", "Ridge"):
            with self.subTest(model=model), patch.object(ml, "modeli_egit", wraps=ml.modeli_egit) as egit:
                self.haftalik(veri, secim, model)
                _, ana, _, erken, _, _ = egit.call_args.args
                etiket = veri.etiket.to_numpy()
                beklenen = np.flatnonzero(veri.gecerli & (etiket <= self.T))
                sinir = self.T - self.wf.erken_durdurma_gun * GUN_SN
                if model == "Ridge":
                    np.testing.assert_array_equal(ana.index, beklenen)
                    self.assertIsNone(erken)
                else:
                    np.testing.assert_array_equal(ana.index, beklenen[veri.t[beklenen] < sinir])
                    np.testing.assert_array_equal(erken.index, beklenen[veri.t[beklenen] >= sinir])
                    self.assertTrue(np.any(etiket[ana.index] > sinir))

    def test_yedek_ve_int64_olcut_cagrilari(self):
        veri = self.oku()
        secim = np.flatnonzero((pazartesi_tabani(veri.t) == self.T) & veri.gecerli)[:3]
        for model in ("ML-saf", "Ridge"):
            with self.subTest(model=model), patch.object(ml, "tahmin_et", return_value=np.array([np.nan, -np.inf, -60.])):
                sonuc = self.haftalik(veri, secim, model)
                np.testing.assert_array_equal(sonuc.tablo["tahmin_wei"].to_numpy(), veri.P[secim])
                with patch.object(ml.olcutler, "mae", wraps=ml.olcutler.mae) as mae:
                    ozet = ml._olc(sonuc, np.ones(3, dtype=bool))
                self.assertEqual(ozet["yedek_sayisi"], 3)
                self.assertEqual(ozet["skill"], 0)
                self.assertEqual(mae.call_count, 2)
                self.assertTrue(all(a.dtype == np.int64 for c in mae.call_args_list for a in c.args))
                bos = replace(veri, gecerli=np.zeros(len(veri.t), dtype=bool))
                bos_sonuc = self.haftalik(bos, secim, model)
                self.assertEqual(bos_sonuc.turlar, {})
                self.assertEqual(bos_sonuc.tablo["yedek"].to_pylist(), [True] * 3)
                self.assertTrue(bos_sonuc.tablo["tahmin_wei"].equals(sonuc.tablo["P_wei"]))

    def test_ridge_tahmin_haftasinin_degerlerinden_istatistik_kestirmez(self):
        veri = self.oku()
        secim = np.flatnonzero(pazartesi_tabani(veri.t) == self.T)
        X = veri.X.copy()
        X.loc[secim, ["log_P", "log_A_P"]] = [np.nan, 1000.]
        egit = ml.modeli_egit
        donusumler = []

        def donusumu_kaydet(*args, **kwargs):
            sonuc = egit(*args, **kwargs)
            donusumler.append(sonuc.ridge_donusumu)
            return sonuc

        with patch.object(ml, "modeli_egit", side_effect=donusumu_kaydet):
            self.haftalik(veri, secim, "Ridge")
            self.haftalik(replace(veri, X=X), secim, "Ridge")
        ilk, ikinci = donusumler
        for ad in ("ortanca", "ortalama", "std"):
            np.testing.assert_array_equal(getattr(ilk, ad), getattr(ikinci, ad))

    def test_kilit_veri_okumadan_ve_egitimden_once(self):
        with (patch.object(ml.pq, "read_table") as oku, patch.object(ml, "modeli_egit") as egit,
              self.assertRaisesRegex(ValueError, "Test kilitli")):
            self.asama("dogrulama", donem="test")
        oku.assert_not_called()
        egit.assert_not_called()
        self.assertFalse(self.cikti.exists())

    def test_kilit_takvimi_veriden_once_denetler(self):
        with (patch.object(ml, "test_kilidi", side_effect=ValueError("Test kilitli")) as kilit,
              patch.object(ml.pq, "read_table") as oku, self.assertRaisesRegex(ValueError, "Test kilitli")):
            self.asama("ayar")
        oku.assert_not_called()
        self.assertEqual(kilit.call_args.args[0], [self.T - HAFTA_SN, self.T])
        self.assertIs(kilit.call_args.kwargs["test_acik"], False)

    def test_ayar_haklari_yaml_sirasiyla(self):
        for model, onek, adet in (("ML-saf", "L", 20), ("LGB-log", "L", 20), ("H0", "L", 10),
                                 ("H1", "L", 10), ("Ridge", "R", 20)):
            self.assertEqual(list(self.haklar[model]), [f"{onek}{i:02d}" for i in range(1, adet + 1)])
        np.testing.assert_array_equal([a["alpha"] for a in self.haklar["Ridge"].values()], np.logspace(-2, 5, 20))

    def test_ayar_secimi_yalniz_ayar_satirlarina_bakar_ve_esitlikte_liste_sirasi(self):
        def tahmin(ayar, X):
            return np.full(len(X), 0.13 if ayar.alpha < 0.1 else 2.)

        def egit(*args, **kwargs):
            return SimpleNamespace(alpha=args[-1]["alpha"], tur=None)

        with (patch.object(ml, "modeli_egit", side_effect=egit), patch.object(ml, "tahmin_et", side_effect=tahmin)):
            self.asama("ayar", model="Ridge")
            onceki = self.rapor("secilen_ayarlar")
            ad = f"hedef_base_fee_{self.h}"
            dakika = self.hedefler[f"hedef_dakika_bas_{self.h}"].to_numpy()
            y = pa.array(np.where(dakika >= self.wf.ayar_bit, self.P * 7, self.y),
                         mask=self.hedefler[ad].is_null().to_numpy())
            tablo = self.hedefler.set_column(self.hedefler.schema.get_field_index(ad), ad, y)
            pq.write_table(tablo, self.dizin / "hedefler.parquet")
            ayarlar = replace(self.ayarlar, sonuc=self.ayarlar.sonuc.with_name("ikinci"))
            self.asama("ayar", model="Ridge", ayarlar=ayarlar)
        self.assertEqual(onceki[0]["ayar"], "R01")
        self.assertEqual(self.rapor("secilen_ayarlar", cikti=ayarlar.sonuc / "asama4"), onceki)
        self.assertEqual(self.rapor("ayar_denemeleri", cikti=ayarlar.sonuc / "asama4"), self.rapor("ayar_denemeleri"))

    def test_ayar_yarida_kesilince_biten_denemeler_tekrarlanmaz(self):
        gercek = ml.haftalik_tahmin
        denenenler = []

        def dene(*args, **kwargs):
            kimlik = args[4]
            denenenler.append(kimlik)
            if denenenler == ["L01", "L02", "L03"]:
                raise KeyboardInterrupt
            return gercek(*args, **kwargs)

        with (patch.object(ml, "haftalik_tahmin", side_effect=dene),
              patch.object(ml, "modeli_egit", return_value=SimpleNamespace(tur=3)),
              patch.object(ml, "tahmin_et", side_effect=lambda _, X: np.zeros(len(X)))):
            with self.assertRaises(KeyboardInterrupt):
                self.asama("ayar", model="H0")
            self.assertEqual([s["ayar"] for s in self.rapor("ayar_denemeleri")], ["L01", "L02"])
            self.assertEqual(self.asama("ayar", model="H0"), 8)
            self.assertEqual(self.asama("ayar", model="H0"), 0)
        kimlikler = list(self.haklar["H0"])
        self.assertEqual(denenenler, kimlikler[:3] + kimlikler[2:])
        self.assertEqual([s["ayar"] for s in self.rapor("ayar_denemeleri")], kimlikler)
        self.assertEqual(self.rapor("secilen_ayarlar")[0]["ayar"], "L01")

    def test_dogrulama_ciktilari_ilk_pazar_gecersizler_ve_yeniden_baslatma(self):
        self.cikti.mkdir(parents=True)
        ml._csv_yaz(self.cikti / "secilen_ayarlar.csv", [dict(model="H0", ufuk_dk=self.h, ayar="L01")])
        with (patch.object(ml, "modeli_egit", return_value=SimpleNamespace(tur=3)),
              patch.object(ml, "tahmin_et", side_effect=lambda _, X: np.zeros(len(X)))):
            self.assertEqual(self.asama("dogrulama", model="H0"), 1)
            yol = self.cikti / "tahminler" / "H0_5.parquet"
            tablo = pq.read_table(yol)
            with patch.object(ml, "haftalik_tahmin", side_effect=AssertionError("Yeniden eğitildi")):
                self.assertEqual(self.asama("dogrulama", model="H0"), 0)
            yol.unlink()
            self.assertEqual(self.asama("dogrulama", model="H0"), 1)
        self.assertTrue(tablo.equals(pq.read_table(yol)))
        self.assertEqual(tablo.column_names, ["t", "hedef_dakika_bas", "y_wei", "P_wei", "tahmin_wei", "yedek", "gecerli"])
        self.assertEqual(tablo["t"][0].as_py(), self.T - 4 * DAKIKA_SN)
        self.assertEqual(tablo["hedef_dakika_bas"][0].as_py(), self.T)
        self.assertEqual(tablo["P_wei"][0].as_py(), int(self.P[0]))
        self.assertEqual(tablo["tahmin_wei"][0].as_py(), int(self.A[0]))
        ayar, kalan, tum = self.rapor("dogrulama_sonuclari")
        self.assertEqual([ayar["bolum"], kalan["bolum"], tum["bolum"]], list(ml.DOGRULAMA_BOLUMLERI))
        self.assertEqual(int(tum["satir_sayisi"]), len(tablo))
        self.assertEqual(int(tum["gecersiz_sayisi"]), tablo["y_wei"].null_count)
        self.assertEqual(int(tum["egitim_sayisi"]), 4)
        self.assertEqual(float(tum["ortalama_tur_sayisi"]), 3.)

    def test_ablasyon_yaml_kumeleri_ve_d_dosyasindan_ozellikler(self):
        self.cikti.mkdir(parents=True)
        ml._csv_yaz(self.cikti / "secilen_ayarlar.csv", [dict(model="ML-saf", ufuk_dk=self.h, ayar="L02")])
        with (patch.object(ml, "modeli_egit", return_value=SimpleNamespace(tur=3)) as egit,
              patch.object(ml, "tahmin_et", side_effect=lambda _, X: np.zeros(len(X)))):
            self.assertEqual(self.asama("ablasyon"), 4)
        gruplar = ml._ozellik_gruplari(self.wf)
        beklenenler = [tuple(ad for g in k["gruplar"] for ad in gruplar[g]) for k in self.ablasyon["kumeler"]]
        self.assertEqual(list(dict.fromkeys(tuple(c.args[1]) for c in egit.call_args_list)), beklenenler)
        rapor = self.rapor("ablasyon")
        self.assertEqual([s["kume"] for s in rapor], [k["ad"] for k in self.ablasyon["kumeler"]])
        self.assertEqual({s["ayar"] for s in rapor}, {"L02"})

    def test_hedef_ve_ozelliklerde_t_ayni_olmali(self):
        for ad, tablo in (("ozellikler", self.ozellikler), ("ozellikler_d", self.d_ozellikleri)):
            with self.subTest(ad=ad):
                yol = self.dizin / f"{ad}.parquet"
                pq.write_table(tablo.set_column(0 if ad == "ozellikler_d" else tablo.schema.get_field_index("t"),
                                                "t", pa.array(self.t + DAKIKA_SN)), yol)
                with self.assertRaisesRegex(ValueError, "t dizileri uyuşmuyor"):
                    ml._veriyi_oku(self.ayarlar, self.wf, (self.h,), d_grubu=True)
                pq.write_table(tablo, yol)


if __name__ == "__main__":
    unittest.main()
