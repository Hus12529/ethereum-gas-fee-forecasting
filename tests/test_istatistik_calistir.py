import io
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from src import istatistik_calistir as kosu, ml_calistir as ml
from src.modeller import istatistik as ist
from src.veri.isle import DAKIKA_SN, IslemeAyarlari
from src.walk_forward import GUN_SN, HAFTA_SN, PROTOKOL_YOLU, wf_ayarlari_oku


AYAR = "ayar_denemeleri_arima_ets.csv"
SECIM = "secilen_ayarlar_arima_ets.csv"
DOGRULAMA = "dogrulama_sonuclari_arima_ets.csv"
PARAMETRE = "arima_ets_parametreler.csv"


class DenemeListesiTesti(unittest.TestCase):
    def test_dondurulmus_listenin_kimlikleri_ve_sirasi(self):
        denemeler = kosu.denemeleri_oku()
        self.assertEqual(list(denemeler), [*(f"A{i:02d}" for i in range(1, 13)), "E01", "E02"])
        self.assertEqual([d.arima for d in denemeler.values() if d.arima is not None],
                         [(p, 1, q) for p, q in product(range(4), range(3))])
        self.assertEqual([denemeler[ad].ets for ad in ("E01", "E02")], ["basit_ustel_duzeltme", "sonumlu_trend"])

    def test_yaml_siralamasi_eksik_alan_ve_bilinmeyen_ets(self):
        yol = Path(self.enterContext(TemporaryDirectory())) / "denemeler.yaml"
        arima = "arima_ets:\n  denemeler:\n    arima: {p: [3, 0], q: [2]}\n"
        yol.write_text(arima + "    ets: [sonumlu_trend, basit_ustel_duzeltme]\n", encoding="utf-8")
        denemeler = kosu.denemeleri_oku(yol)
        self.assertEqual(denemeler["A01"].arima, (3, 1, 2))
        self.assertEqual(denemeler["A02"].arima, (0, 1, 2))
        self.assertEqual(denemeler["E01"].ets, "sonumlu_trend")
        for metin in (arima, arima + "    ets: [bilinmeyen]\n", "arima_ets: {}\n",
                      arima.replace(", q: [2]", "") + "    ets: [sonumlu_trend]\n"):
            with self.subTest(metin=metin), self.assertRaises(ValueError):
                yol.write_text(metin, encoding="utf-8")
                kosu.denemeleri_oku(yol)


class IstatistikCalistirTesti(unittest.TestCase):
    def setUp(self):
        kok = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(redirect_stdout(io.StringIO()))
        wf = wf_ayarlari_oku(PROTOKOL_YOLU)
        self.T = T = wf.dogrulama_bas
        self.h = 5
        self.wf = replace(wf, veri_bas=T - 2 * HAFTA_SN, ayar_bit=T + HAFTA_SN, test_bas=T + HAFTA_SN + GUN_SN,
                          pencere_gun=2, en_az_gecmis_gun=1, erken_durdurma_gun=1)
        self.ayarlar = IslemeAyarlari(None, kok / "islenmis", kok / "sonuc", (5, 15, 50), 12, 36, ())
        dizin = self.ayarlar.islenmis / "gelistirme"
        dizin.mkdir(parents=True)
        self.cikti = self.ayarlar.sonuc / "asama4"
        self.hedef_yolu = dizin / "hedefler.parquet"

        t = np.concatenate([np.arange(p - 2 * GUN_SN, p + 90 * DAKIKA_SN, DAKIKA_SN)
                            for p in (T - HAFTA_SN, T, T + HAFTA_SN)])
        self.bosluk = T + 3 * DAKIKA_SN
        self.t = t = t[t != self.bosluk]
        sira = np.arange(len(t))
        blok = 123 + sira
        self.P = P = np.rint(7.0e9 + 1.0e9 * np.sin(sira / 23) + 7.0e7 * np.cos(sira / 9)).astype(np.int64)
        gecmis_yok = sira == 0
        gecersiz = (sira % 101 == 0) | (t == T + 2 * DAKIKA_SN)
        sutunlar = dict(t=t, bilinen_blok=pa.array(blok, mask=gecmis_yok), gecmis_yok=gecmis_yok.astype(np.int8))
        ozellikler = {"t": t}
        for h in self.ayarlar.ufuklar:
            sutunlar.update({f"hedef_dakika_bas_{h}": t + (h - 1) * DAKIKA_SN,
                             f"hedef_base_fee_{h}": pa.array(P + 123_456, mask=gecersiz),
                             f"etiket_zamani_{h}": pa.array(t + h * DAKIKA_SN + 12, mask=gecersiz)})
            ozellikler.update({ml._ozellik_sutunu(ad, h): np.full(len(t), 99.)
                              for adlar in ml._ozellik_gruplari(self.wf).values() for ad in adlar})
        self.hedefler = pa.table(sutunlar)
        pq.write_table(self.hedefler, self.hedef_yolu)
        pq.write_table(pa.table(ozellikler), dizin / "ozellikler.parquet")
        pq.write_table(pa.table(dict(blok=blok[1:], ts=t[1:] - 12, base_fee=P[1:], next_base_fee=P[1:] + 1)),
                       dizin / "bloklar.parquet")

    def asama(self, asama, *, ayarlar=None, **kwargs):
        with patch.object(kosu, "wf_ayarlari_oku", return_value=self.wf):
            return kosu.calistir(ayarlar or self.ayarlar, asama, **kwargs)

    def test_test_kilidi_veriden_once(self):
        with (patch.object(kosu, "_veriyi_oku") as oku, patch.object(kosu, "kestir") as kestir,
              self.assertRaisesRegex(ValueError, "Test kilitli")):
            self.asama("dogrulama", donem="test")
        oku.assert_not_called()
        kestir.assert_not_called()
        self.assertFalse(self.cikti.exists())

        with (patch.object(ml, "test_kilidi", side_effect=ValueError("Test kilitli")) as kilit,
              patch.object(kosu, "_veriyi_oku") as oku, self.assertRaisesRegex(ValueError, "Test kilitli")):
            self.asama("ayar")
        oku.assert_not_called()
        kilit.assert_called_once()
        self.assertEqual(kilit.call_args.args[0], [self.T - HAFTA_SN, self.T])
        self.assertIs(kilit.call_args.kwargs["test_acik"], False)

    def test_secim_yalniz_gecerli_ayar_satirlarina_bakar_ve_esitlikte_a01(self):
        with patch.object(kosu, "kestir", return_value=ist.Kestirim(None, None, False, 0)):
            self.assertEqual(self.asama("ayar", ufuk=self.h), 14)
            onceki = (self.cikti / SECIM).read_bytes()
            ad = f"hedef_base_fee_{self.h}"
            dakika = self.hedefler[f"hedef_dakika_bas_{self.h}"].to_numpy()
            y = pa.array(np.where(dakika >= self.wf.ayar_bit, self.P * 3, self.P + 123_456),
                         mask=self.hedefler[ad].is_null().to_numpy())
            pq.write_table(self.hedefler.set_column(self.hedefler.schema.get_field_index(ad), ad, y), self.hedef_yolu)
            ikinci = replace(self.ayarlar, sonuc=self.ayarlar.sonuc.with_name("ikinci"))
            self.assertEqual(self.asama("ayar", ayarlar=ikinci, ufuk=self.h), 14)
        self.assertEqual((ikinci.sonuc / "asama4" / SECIM).read_bytes(), onceki)
        self.assertEqual((ikinci.sonuc / "asama4" / AYAR).read_bytes(), (self.cikti / AYAR).read_bytes())
        secim, = ml._csv_oku(self.cikti / SECIM)
        self.assertEqual(list(secim), ["model", "ufuk_dk", "ayar", "mae_gwei"])
        self.assertEqual(secim["ayar"], "A01")
        satir = ml._csv_oku(self.cikti / AYAR)[0]
        self.assertEqual(satir["ortalama_tur_sayisi"], "")
        self.assertEqual(list(satir)[-3:], ["mae_wei", "kestirim_hatasi_hafta", "yakinsamayan_hafta"])
        veri = ml._veriyi_oku(self.ayarlar, self.wf, (self.h,))[self.h]
        self.assertTrue(np.any((veri.bolum == "ayar") & ~veri.gecerli))
        self.assertEqual(int(satir["satir_sayisi"]), np.count_nonzero((veri.bolum == "ayar") & veri.gecerli))

    def test_a01_persistence_ve_tekrarlanabilirlik(self):
        haklar = kosu.denemeleri_oku()
        ikinci = replace(self.ayarlar, sonuc=self.ayarlar.sonuc.with_name("ikinci"))
        for ayarlar in (self.ayarlar, ikinci):
            with patch.object(kosu, "denemeleri_oku", return_value={"A01": haklar["A01"]}):
                self.assertEqual(self.asama("ayar", ayarlar=ayarlar), 3)
                self.assertEqual(self.asama("dogrulama", ayarlar=ayarlar), 3)
        for h in self.ayarlar.ufuklar:
            yol = Path("tahminler") / f"ARIMA-ETS_{h}.parquet"
            ilk = pq.read_table(self.cikti / yol)
            self.assertTrue(ilk.equals(pq.read_table(ikinci.sonuc / "asama4" / yol)))
            self.assertTrue(ilk["P_wei"].equals(ilk["tahmin_wei"]))
            self.assertFalse(ilk["yedek"].to_numpy().any())
        self.assertEqual({s["skill"] for s in ml._csv_oku(self.cikti / DOGRULAMA)}, {"0.0"})

    def test_ayar_kesintisinde_biten_cift_ve_kestirimler_tekrarlanmaz(self):
        gercek_rapor = kosu._rapor
        rapor_uzunluklari = []

        def rapor(tablo, *args, **kwargs):
            rapor_uzunluklari.append(len(tablo))
            if len(rapor_uzunluklari) == 3:
                raise KeyboardInterrupt
            return gercek_rapor(tablo, *args, **kwargs)

        with (patch.object(kosu, "_rapor", side_effect=rapor),
              patch.object(kosu, "kestir", wraps=ist.kestir) as kestir):
            with self.assertRaises(KeyboardInterrupt):
                self.asama("ayar", deneme="A01")
            ilk = ml._csv_oku(self.cikti / AYAR)
            self.assertEqual([s["ufuk_dk"] for s in ilk], ["5", "15"])
            self.assertEqual(kestir.call_count, 2)
            self.assertEqual(self.asama("ayar", deneme="A01"), 1)
            self.assertEqual(self.asama("ayar", deneme="A01"), 0)
            self.assertEqual(kestir.call_count, 2)
            self.assertEqual(len(rapor_uzunluklari), 4)
        tumu = ml._csv_oku(self.cikti / AYAR)
        self.assertEqual(tumu[:2], ilk)
        self.assertEqual([(s["ayar"], s["ufuk_dk"]) for s in tumu], [("A01", str(h)) for h in self.ayarlar.ufuklar])
        self.assertEqual(len(ml._csv_oku(self.cikti / PARAMETRE)), 2)
        self.assertFalse((self.cikti / SECIM).exists())

    def test_dogrulamada_bit_duzeyinde_onbellek_ve_bosluk_hizasi(self):
        deneme = kosu.denemeleri_oku()["E01"]
        ayarda_kestirilenler = []

        def kestir(*args):
            k = ist.kestir(*args)
            ayarda_kestirilenler.append(k)
            return k

        self.cikti.mkdir(parents=True)
        ml_yolu = self.cikti / "dogrulama_sonuclari.csv"
        ml_yolu.write_text("ML çıktısı", encoding="utf-8")
        with patch.object(kosu, "denemeleri_oku", return_value={"E01": deneme}):
            with patch.object(kosu, "kestir", side_effect=kestir):
                self.assertEqual(self.asama("ayar"), 3)
            with (patch.object(kosu, "filtrele", wraps=ist.filtrele) as filtrele,
                  patch.object(kosu, "kestir", wraps=ist.kestir) as yeniden):
                self.assertEqual(self.asama("dogrulama"), 3)
                self.assertEqual(filtrele.call_count, 3)  # Üç ufuk için haftada bir filtre.
                yeniden.assert_called_once()  # Yalnız ayar sonrasındaki üçüncü hafta.
            for k, cagri in zip(ayarda_kestirilenler, filtrele.call_args_list[:2], strict=True):
                p = cagri.args[2]
                self.assertIsNotNone(k.parametreler)
                self.assertEqual(np.asarray(p).tobytes(), np.asarray(k.parametreler).tobytes())
                i = np.array([len(cagri.args[1]) - 1])
                self.assertEqual(ist.log_tahmin(ist.filtrele(deneme, cagri.args[1], p), i, 15).tobytes(),
                                 ist.log_tahmin(ist.filtrele(deneme, cagri.args[1], k.parametreler), i, 15).tobytes())
            with patch.object(kosu, "_veriyi_oku", side_effect=AssertionError("Biten ufuk tekrar okundu")):
                self.assertEqual(self.asama("dogrulama"), 0)

        parametreler = ml._csv_oku(self.cikti / PARAMETRE)
        self.assertEqual(len({(s["ayar"], s["T"]) for s in parametreler}), len(parametreler))
        self.assertEqual([int(s["T"]) for s in parametreler], [self.T - HAFTA_SN, self.T, self.T + HAFTA_SN])
        self.assertEqual(ml_yolu.read_text(encoding="utf-8"), "ML çıktısı")
        tablo = pq.read_table(self.cikti / "tahminler" / "ARIMA-ETS_5.parquet")
        self.assertEqual(tablo.column_names, ["t", "hedef_dakika_bas", "y_wei", "P_wei", "tahmin_wei", "yedek", "gecerli"])
        self.assertEqual(tablo.schema.types, [pa.int64()] * 5 + [pa.bool_()] * 2)
        t = tablo["t"].to_numpy()
        self.assertEqual(t[0], self.T - 4 * DAKIKA_SN)
        self.assertEqual(tablo["hedef_dakika_bas"][0].as_py(), self.T)
        self.assertEqual(tablo["y_wei"].null_count, np.count_nonzero(~tablo["gecerli"].to_numpy()))
        self.assertNotIn(self.bosluk, t)
        veri = ml._veriyi_oku(self.ayarlar, self.wf, (self.h,))[self.h]
        np.testing.assert_array_equal(t, veri.t[np.isin(veri.bolum, ml.DOGRULAMA_BOLUMLERI[:2])])
        np.testing.assert_array_equal(tablo["P_wei"].to_numpy(), self.P[np.searchsorted(self.t, t)])

        # Boşluğun iki yanındaki tahminleri, o dakikada kesilen statsmodels serisiyle doğrula.
        bas = self.T - self.wf.pencere_gun * GUN_SN
        tam_wei = dict(zip(self.t, self.P, strict=True))
        for an in (self.bosluk - DAKIKA_SN, self.bosluk + DAKIKA_SN):
            x = np.log([tam_wei.get(i, np.nan) for i in range(bas, an + DAKIKA_SN, DAKIKA_SN)])
            sm = deneme.model(x).filter(ayarda_kestirilenler[1].parametreler, cov_type="none")
            beklenen = int(np.rint(np.exp(sm.get_forecast(self.h).predicted_mean[-1])))
            self.assertEqual(tablo["tahmin_wei"][int(np.searchsorted(t, an))].as_py(), beklenen)
        raporlar = ml._csv_oku(self.cikti / DOGRULAMA)
        self.assertEqual([s["bolum"] for s in raporlar[:3]], list(ml.DOGRULAMA_BOLUMLERI))
        self.assertEqual(int(raporlar[2]["satir_sayisi"]), len(tablo))
        self.assertEqual(int(raporlar[2]["egitim_sayisi"]), 3)

    def test_haftalik_ve_sayisal_yedek_raporlanir(self):
        for durum in ("kestirim hatası", "yetersiz gözlem", "geçersiz tahmin", "yakınsamayan kestirim"):
            with self.subTest(durum=durum):
                ayarlar = replace(self.ayarlar, sonuc=self.ayarlar.sonuc / durum)
                if durum == "kestirim hatası":
                    baglam = patch.object(ist, "_uydur", side_effect=RuntimeError("sentetik"))
                elif durum == "yetersiz gözlem":
                    baglam = patch.object(self, "wf", replace(self.wf, en_az_gecmis_gun=3))
                elif durum == "geçersiz tahmin":
                    baglam = patch.object(kosu, "log_tahmin", side_effect=lambda f, i, h: np.where(i % 2, np.nan, -1000.))
                else:
                    baglam = patch.object(kosu, "kestir", return_value=ist.Kestirim((.3, 20.), False, False, 1440))
                with baglam:
                    self.assertEqual(self.asama("ayar", ayarlar=ayarlar, deneme="E01", ufuk=self.h), 1)
                rapor, = ml._csv_oku(ayarlar.sonuc / "asama4" / AYAR)
                self.assertGreater(int(rapor["satir_sayisi"]), 0)
                if durum == "yakınsamayan kestirim":
                    self.assertEqual(rapor["yedek_sayisi"], "0")
                    self.assertEqual(rapor["yakinsamayan_hafta"], "2")
                else:
                    self.assertEqual(rapor["satir_sayisi"], rapor["yedek_sayisi"])
                    self.assertEqual(float(rapor["skill"]), 0.)
                    self.assertEqual(rapor["yakinsamayan_hafta"], "0")
                self.assertEqual(int(rapor["kestirim_hatasi_hafta"]), 2 if durum == "kestirim hatası" else 0)
                self.assertEqual(int(rapor["egitim_sayisi"]), 2 if durum in ("geçersiz tahmin", "yakınsamayan kestirim") else 0)


if __name__ == "__main__":
    unittest.main()
