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

from src import ml_calistir as ml, tip_calistir as kosu
from src.cekirdek_deney import _utc
from src.hedef import hedefleri_kur
from src.modeller.temel import TAHMIN_TIP, WEI_GWEI, persistence
from src.modeller.tip import tip_ewma, tip_gecmisi, tip_geri_cevir, tip_hedefi, tip_persistence, tip_weiye_yuvarla
from src.temel_calistir import tahmin_girdisi
from src.veri.isle import DAKIKA_SN, INT64_UST, IslemeAyarlari
from src.walk_forward import GUN_SN, HAFTA_SN, PROTOKOL_YOLU, pazartesi_tabani, wf_ayarlari_oku


class Asama6Verisi:
    """Üç Aşama 6 koşucusu için yalnız geçici dizinde oluşturulan girdiler."""

    def setUp(self):
        self.kok = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(redirect_stdout(io.StringIO()))
        protokol = kosu._yaml_oku(PROTOKOL_YOLU)
        self.T = wf_ayarlari_oku(PROTOKOL_YOLU).dogrulama_bas
        self.h = 5
        self.bas, self.bit = self.T - 10 * GUN_SN, self.T + HAFTA_SN + GUN_SN
        protokol["donemler"] = {f"{ad}_utc": _utc(an) for ad, an in (
            ("veri_bas", self.bas), ("dogrulama_bas", self.T), ("ayar_bit", self.T + HAFTA_SN),
            ("test_bas", self.bit), ("test_bit", self.bit + GUN_SN),
        )}
        self.protokol_yolu = self.kok / "protokol.yaml"
        self.protokol_yolu.write_text(yaml.safe_dump(protokol), encoding="utf-8")
        self.ayarlar = IslemeAyarlari(None, self.kok / "islenmis", self.kok / "sonuc", (self.h,), 12, 36, ())
        self.wf = replace(wf_ayarlari_oku(self.protokol_yolu), bilgi_gecikmesi_sn=self.ayarlar.bilgi_gecikmesi_sn)
        self.gelistirme = self.ayarlar.islenmis / "gelistirme"
        self.gelistirme.mkdir(parents=True)
        self.cikti = self.ayarlar.sonuc / "asama6"
        self.tip_ayar = kosu._yaml_oku(kosu.TIP_AYAR_YOLU)
        self.c = self.tip_ayar["tip_c_gwei"]
        self.lgb, self.sabitler = kosu._lgb_ayarlari(ml.LGB_AYAR_YOLU)
        self.sabitler = {**self.sabitler, "num_threads": 1, "num_boost_round_en_cok": 6}

        dakika = np.arange(self.bas, self.bit, DAKIKA_SN)
        sira = np.arange(len(dakika))
        self.bos_blok = self.T + DAKIKA_SN
        self.bos_dakika = self.T + 2 * DAKIKA_SN
        self.sifir_tip = self.T + 3 * DAKIKA_SN
        base = WEI_GWEI + sira % 45 * 22_103_000
        base[dakika == self.T + 10 * DAKIKA_SN] = 9 * WEI_GWEI
        tip = sira % 33 * 1_000_000
        tip[dakika == self.sifir_tip] = 0
        blk = dakika != self.bos_dakika
        bloklar = pa.table({
            "blok": np.arange(blk.sum()) + 100, "ts": dakika[blk] + 48, "base_fee": base[blk],
            "next_base_fee": base[blk] + 10_000_000, "tip_blok_p50": tip[blk],
            "gas_used_ratio": np.where(dakika[blk] == self.bos_blok, 0., .6),
        })
        hedef = hedefleri_kur(bloklar, (self.h,), self.bas, self.bas, self.bit, 12, 36)
        self.hedef_yolu = self.gelistirme / "hedefler.parquet"
        self.hedefler = hedef
        pq.write_table(hedef, self.hedef_yolu)
        pq.write_table(bloklar, self.gelistirme / "bloklar.parquet")
        pq.write_table(pa.table(dict(dakika=dakika, base_fee_son=pa.array(base, mask=~blk))),
                       self.gelistirme / "dakikalar.parquet")
        t = hedef["t"].to_numpy()
        gruplar = ml._ozellik_gruplari(self.wf)
        adlar = (ad for grup in ml.ANA_GRUPLAR for ad in gruplar[grup])
        sira = np.arange(len(t))
        ozellikler = {ml._ozellik_sutunu(ad, self.h): np.sin(sira / 10 + j) for j, ad in enumerate(adlar)}
        ozellikler["t"] = t
        pq.write_table(pa.table(ozellikler), self.gelistirme / "ozellikler.parquet")


class TipModelTesti(unittest.TestCase):
    def test_ewma_bilgi_kesimi_bos_blok_ve_ilk_deger(self):
        c = .001
        bloklar = {"ts": np.array([11, 23, 35, 48, 59]), "tip_blok_p50": np.array([0, 999, 3, 8, 99]) * WEI_GWEI,
                   "gas_used_ratio": np.array([.5, 0, .9, .5, .4])}
        t = np.array([23, 47, 60])
        tip, i = tip_gecmisi(bloklar, t, 12)
        tahmin, yedek = tip_ewma(tip, i, 1, c)
        s0 = np.log(c)
        s1 = (s0 + np.log(3 + c)) / 2
        s2 = (s1 + np.log(8 + c)) / 2
        beklenen = np.rint(np.maximum(np.exp([s0, s1, s2]) - c, 0) * WEI_GWEI)
        np.testing.assert_array_equal(tahmin, beklenen)
        self.assertFalse(yedek.any())
        bloklar["tip_blok_p50"][[1, 4]] = 8 * INT64_UST // 10
        tip, i = tip_gecmisi(bloklar, t, 12)
        np.testing.assert_array_equal(tip_ewma(tip, i, 1, c)[0], beklenen)

    def test_tip_persistence_temel_modelle_birebir(self):
        bloklar = {"blok": np.arange(4), "ts": np.array([11, 23, 35, 47]),
                   "gas_used_ratio": np.array([0., .5, 0., .6]), "tip_blok_p50": np.array([99, 0, 7, 123]),
                   "base_fee": np.full(4, 100), "next_base_fee": np.full(4, 120)}
        t = np.array([12, 23, 35, 47, 59])
        tip, i = tip_gecmisi(bloklar, t, 12)
        sonuc = pa.array(tip_persistence(tip, i), mask=i < 0)
        beklenen = [persistence(tahmin_girdisi(an, bloklar, 12, 1)[1], 5, "son_base_fee")[TAHMIN_TIP] for an in t]
        self.assertEqual(sonuc.to_pylist(), beklenen)
        self.assertEqual(beklenen, [None, None, 0, 0, 123])

    def test_olcek_geri_donusumu_yuvarlama_ve_yedek(self):
        P = np.array([INT64_UST, 0, 24], dtype=np.int64)
        for olcek, beklenen in (("a", P), ("b", [0, 0, 0])):
            tahmin, yedek = tip_geri_cevir(np.zeros(3), P, olcek, .001)
            np.testing.assert_array_equal(tahmin, beklenen)
            self.assertFalse(yedek.any())
            z = tip_hedefi(np.array([1, 157, 0]), P, olcek, .001)
            np.testing.assert_array_equal(tip_geri_cevir(z, P, olcek, .001)[0], [1, 157, 0])
        tahmin, yedek = tip_weiye_yuvarla(np.array([.5, 1.5, 2.5, -1, np.nan, 2.**63, np.inf]),
                                         np.full(7, 77, dtype=np.int64))
        self.assertEqual(tahmin.tolist(), [0, 2, 2, 77, 77, 77, 77])
        self.assertEqual(yedek.tolist(), [False, False, False, True, True, True, True])


class TipKosuTesti(Asama6Verisi, unittest.TestCase):
    def oku(self):
        return kosu._tip_verisini_oku(self.ayarlar, self.wf, (self.h,))[0][self.h]

    def kos(self, asama, **kwargs):
        return kosu.calistir(self.ayarlar, asama, protokol_yolu=self.protokol_yolu, **kwargs)

    def test_sizinti_ve_belirlenimcilik_iki_olcekte(self):
        veri = self.oku()
        secim = np.flatnonzero((pazartesi_tabani(veri.t) == self.T) & (veri.t < self.T + 2 * 3600))
        etiket = veri.etiket.to_numpy()
        self.assertTrue(np.any((veri.t < self.T) & (etiket > self.T) & veri.gecerli))
        y = pa.chunked_array([pa.array(np.where(etiket > self.T, 99 * WEI_GWEI, ml._tam_dizi(veri.y)),
                                       mask=veri.y.is_null().to_numpy())])
        kimlik = next(iter(self.lgb))
        for olcek in self.tip_ayar["tip_lightgbm"]["olcekler"]:
            with self.subTest(olcek=olcek):
                def tahmin(veri):
                    return kosu.haftalik_tip(veri, secim, self.h, kimlik, (olcek, self.lgb[kimlik]),
                                             self.sabitler, self.wf, self.ayarlar, c_gwei=self.c, amac="l1")
                ilk = tahmin(veri)
                self.assertIn(self.T, ilk.turlar)
                self.assertFalse(ilk.tablo["yedek"].to_numpy().any())
                self.assertTrue(ilk.tablo.equals(tahmin(veri).tablo))
                degisen = tahmin(replace(veri, y=y))
                self.assertEqual(ilk.turlar, degisen.turlar)
                self.assertTrue(ilk.tablo["tahmin_wei"].equals(degisen.tablo["tahmin_wei"]))

    def test_bos_egitim_ya_da_erken_bolum_persistence_yedegi(self):
        veri = self.oku()
        secim = np.flatnonzero((veri.t >= self.T) & veri.gecerli)[:3]
        kimlik = next(iter(self.lgb))
        for maske in (veri.t < self.bas, veri.t < self.T - HAFTA_SN, veri.t >= self.T - HAFTA_SN):
            girdi = replace(veri, gecerli=veri.gecerli & (maske | np.isin(veri.t, veri.t[secim])))
            sonuc = kosu.haftalik_tip(girdi, secim, self.h, kimlik, ("a", self.lgb[kimlik]), self.sabitler,
                                      self.wf, self.ayarlar, c_gwei=self.c, amac="l1")
            self.assertEqual(sonuc.turlar, {})
            self.assertEqual(sonuc.tablo["yedek"].to_pylist(), [True] * 3)
            self.assertTrue(sonuc.tablo["tahmin_wei"].equals(sonuc.tablo["tip_son_wei"]))
            self.assertEqual(kosu._tip_olc(sonuc, np.ones(3, dtype=bool))["yedek_sayisi"], 3)

    def test_sifir_hedef_gecerli_bos_blok_ve_dakika_gecersiz(self):
        self.assertEqual(self.kos("dogrulama", model="tip-pers"), 1)
        yol = self.cikti / "tip_tahminler" / f"tip-pers_{self.h}.parquet"
        tablo = pq.read_table(yol)
        self.assertEqual(tablo.column_names, ["t", "hedef_dakika_bas", "y_wei", "tip_son_wei",
                                              "tahmin_wei", "yedek", "gecerli"])
        for dakika, y, gecerli in ((self.bos_blok, None, False), (self.bos_dakika, None, False),
                                   (self.sifir_tip, 0, True)):
            i = np.searchsorted(tablo["hedef_dakika_bas"].to_numpy(), dakika)
            self.assertEqual(tablo["y_wei"][i].as_py(), y)
            self.assertEqual(tablo["gecerli"][i].as_py(), gecerli)
        rapor = kosu._csv_oku(self.cikti / "tip_dogrulama.csv")
        sicrama = next(s for s in rapor if (s["bolum"], s["alt_kume"]) == ("dogrulama_tumu", "sicrama"))
        self.assertEqual((sicrama["sicrama_dakika_sayisi"], sicrama["olay_sayisi"]), ("1", "1"))
        self.assertEqual(self.kos("dogrulama", model="tip-pers"), 0)
        self.assertEqual(kosu._csv_oku(self.cikti / "tip_dogrulama.csv"), rapor)

    def test_ayar_sirasi_yalniz_ayar_ve_kaldigi_yerden_surer(self):
        gercek = kosu.haftalik_tip
        adaylar = list(kosu._tip_adaylari(self.tip_ayar, self.lgb)["tip-LGB"])
        denenen = []

        def kes(*args, **kwargs):
            denenen.append(args[3])
            if len(denenen) == 3:
                raise KeyboardInterrupt
            return gercek(*args, **kwargs)

        # Adayların tahminini eşitle, gerçek haftalık maske ve raporlama çalışsın.
        with (patch.object(kosu, "haftalik_tip", side_effect=kes),
              patch.object(kosu, "modeli_egit", return_value=SimpleNamespace(tur=2)),
              patch.object(kosu, "tahmin_et", side_effect=lambda _, X: np.zeros(len(X))),
              patch.object(kosu, "tip_geri_cevir", side_effect=lambda f, p, *args: (p, np.zeros(len(p), bool)))):
            with self.assertRaises(KeyboardInterrupt):
                self.kos("ayar", model="tip-LGB")
            self.assertEqual(self.kos("ayar", model="tip-LGB"), len(adaylar) - 2)
            self.assertEqual(self.kos("ayar", model="tip-LGB"), 0)
            self.assertEqual(denenen, adaylar[:3] + adaylar[2:])
            secilen = kosu._csv_oku(self.cikti / "tip_secilen.csv")
            denemeler = kosu._csv_oku(self.cikti / "tip_ayar_denemeleri.csv")
            self.assertEqual(secilen[0]["deneme"], adaylar[0])
            self.assertEqual([s["deneme"] for s in denemeler], adaylar)
            ad = f"hedef_tip_blok_p50_{self.h}"
            y = self.hedefler[ad]
            yeni = pa.array(np.where(self.hedefler[f"hedef_dakika_bas_{self.h}"].to_numpy() >= self.wf.ayar_bit,
                                     200 * WEI_GWEI, ml._tam_dizi(y)), mask=y.is_null().to_numpy())
            pq.write_table(self.hedefler.set_column(self.hedefler.schema.get_field_index(ad), ad, yeni), self.hedef_yolu)
            self.ayarlar = replace(self.ayarlar, sonuc=self.kok / "tekrar")
            self.kos("ayar", model="tip-LGB")
            self.assertEqual(kosu._csv_oku(self.ayarlar.sonuc / "asama6" / "tip_secilen.csv"), secilen)
            self.assertEqual(kosu._csv_oku(self.ayarlar.sonuc / "asama6" / "tip_ayar_denemeleri.csv"), denemeler)

    def test_secilen_iki_aileyle_dogrulama_ciktilari_belirlenimci(self):
        dizinler = []
        adaylar = kosu._tip_adaylari(self.tip_ayar, self.lgb)
        for ad in ("ilk", "ikinci"):
            self.ayarlar = replace(self.ayarlar, sonuc=self.kok / ad)
            dizin = self.ayarlar.sonuc / "asama6"
            dizin.mkdir(parents=True)
            kosu._csv_yaz(dizin / "tip_secilen.csv", [
                dict(model=model, ufuk_dk=self.h, deneme=next(iter(denemeler))) for model, denemeler in adaylar.items()
            ])
            with patch.object(kosu, "_lgb_ayarlari", return_value=(self.lgb, self.sabitler)):
                self.assertEqual(self.kos("dogrulama"), 3)
            dizinler.append(dizin)
        ilk, ikinci = dizinler
        self.assertEqual((ilk / "tip_dogrulama.csv").read_bytes(), (ikinci / "tip_dogrulama.csv").read_bytes())
        for model in kosu.TIP_MODELLERI:
            yol = f"tip_tahminler/{model}_{self.h}.parquet"
            self.assertEqual((ilk / yol).read_bytes(), (ikinci / yol).read_bytes())

    def test_kilit_veriden_once(self):
        with patch.object(kosu.pq, "read_table") as oku, self.assertRaisesRegex(ValueError, "Test kilitli"):
            self.kos("ayar", donem="test")
        oku.assert_not_called()
        self.assertFalse(self.cikti.exists())
