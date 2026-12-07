import csv
import io
import json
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

from src import cekirdek_deney as deney
from src.hedef import bilinen_indeksler, hedefleri_kur
from src.temel_calistir import TAHMIN_BASE_FEE, ufuk_tahminleri
from src.veri.isle import DAKIKA_SN, IslemeAyarlari
from src.walk_forward import GUN_SN, HAFTA_SN, PROTOKOL_YOLU, pazartesi_tabani, wf_ayarlari_oku


class CekirdekDeneyTesti(unittest.TestCase):
    def setUp(self):
        self.kok = Path(self.enterContext(TemporaryDirectory()))
        self.stdout = self.enterContext(redirect_stdout(io.StringIO()))
        protokol = yaml.safe_load(PROTOKOL_YOLU.read_text(encoding="utf-8"))
        self.T = wf_ayarlari_oku(PROTOKOL_YOLU).dogrulama_bas
        self.bas, self.bit = self.T - 2 * GUN_SN, self.T + 9 * GUN_SN
        protokol["donemler"] = {f"{ad}_utc": deney._utc(an) for ad, an in (
            ("veri_bas", self.bas), ("dogrulama_bas", self.T), ("ayar_bit", self.T + HAFTA_SN),
            ("test_bas", self.bit), ("test_bit", self.bit + 2 * GUN_SN),
        )}
        protokol["bootstrap"].update(blok_dk=720, duyarlilik_blok_dk=[1440, 2160], tekrar=9)
        protokol["capa"]["en_az_gecmis_gun"] = 1
        protokol["dm_bant_dk"] = 8
        self.protokol = protokol
        self.protokol_yolu = self.kok / "protokol.yaml"
        self.protokol_yolu.write_text(yaml.safe_dump(protokol), encoding="utf-8")
        self.hibrit = {"secilen": "H0", "capa": "A"}
        self.hibrit_yolu = self.kok / "hibrit.yaml"
        self.hibrit_yolu.write_text(yaml.safe_dump(self.hibrit), encoding="utf-8")
        self.wf = wf_ayarlari_oku(self.protokol_yolu)
        tam = SimpleNamespace(hedef_ts={"ilk_blok": self.bas, "test_ilk_blok": self.bit}.__getitem__)
        self.ayarlar = IslemeAyarlari(tam, self.kok / "islenmis", self.kok / "sonuc", (5, 15, 50), 12, 36, (1,))
        self.gelistirme = self.ayarlar.islenmis / "gelistirme"
        self.gelistirme.mkdir(parents=True)
        self.asama4 = self.ayarlar.sonuc / "asama4"
        self.asama5 = self.ayarlar.sonuc / "asama5"
        (self.asama4 / "tahminler").mkdir(parents=True)
        self.enterContext(patch.object(deney, "GUC_PENCERE_GUN", 2))

        dakika = np.arange(self.bas, self.bit, DAKIKA_SN, dtype=np.int64)
        sira = np.arange(len(dakika))
        base_fee = 1_000_000_000 + sira % 71 * 100_003
        A = np.where(dakika == self.T - DAKIKA_SN, 0, base_fee + sira % 113 * 190_013)
        bloklar = pa.table(dict(blok=sira + 100, ts=dakika + 48, base_fee=base_fee, next_base_fee=A,
                                gas_used_ratio=0.55 + (sira % 13) / 80, tip_blok_p50=np.ones_like(sira)))
        hedefler = hedefleri_kur(bloklar, self.ayarlar.ufuklar, self.bas, self.bas, self.bit, 12, 36)
        pq.write_table(bloklar, self.gelistirme / "bloklar.parquet")
        pq.write_table(hedefler, self.gelistirme / "hedefler.parquet")
        pq.write_table(pa.table(dict(dakika=dakika, base_fee_son=base_fee)), self.gelistirme / "dakikalar.parquet")
        for h in self.ayarlar.ufuklar:
            secim = np.flatnonzero(dakika >= self.T)
            hedef_dk = dakika[secim]
            t = hedef_dk - (h - 1) * DAKIKA_SN
            P, y = base_fee[secim - h], base_fee[secim]
            for m, model in enumerate(deney.MODELLER[3:], start=1):
                tahmin = y - (m + secim % (11 + m)) * 100_901
                tablo = pa.table(dict(t=t, hedef_dakika_bas=hedef_dk, y_wei=y, P_wei=P, tahmin_wei=tahmin,
                                      yedek=np.zeros_like(t, dtype=bool), gecerli=np.ones_like(t, dtype=bool)))
                pq.write_table(tablo, self.yol(model, h))

    def yol(self, model, h=5):
        dizin = self.asama5 if model in deney.CAPALAR else self.asama4
        return deney._tahmin_yolu(dizin, model, h)

    def kos(self, **secenekler):
        return deney.calistir(self.ayarlar, protokol_yolu=self.protokol_yolu,
                             hibrit_yolu=self.hibrit_yolu, **secenekler)

    def csv(self, ad):
        with (self.asama5 / f"{ad}.csv").open(encoding="utf-8", newline="") as dosya:
            return list(csv.DictReader(dosya))

    def degistir(self, model, ad, deger, h=5, satir=0):
        yol = self.yol(model, h)
        tablo = pq.read_table(yol)
        dizi = tablo[ad].to_numpy().copy()
        dizi[satir] = deger(dizi[satir])
        tablo = tablo.set_column(tablo.schema.get_field_index(ad), ad, pa.array(dizi))
        pq.write_table(tablo, yol)

    def test_dosyalardaki_t_hedef_y_p_ve_p_tahmini_hizalamasi(self):
        self.kos()
        for model, ad, hata in (("Ridge", "y_wei", "y_wei"), ("Ridge", "P_wei", "P_wei"),
                                ("Ridge", "hedef_dakika_bas", "hedef_dakika_bas"),
                                ("Ridge", "t", "t hizalaması"), ("P", "tahmin_wei", "P_wei")):
            with self.subTest(model=model, sutun=ad):
                yol = self.yol(model)
                onceki = yol.read_bytes()
                self.degistir(model, ad, lambda x: x - DAKIKA_SN)
                if ad == "t":
                    self.degistir(model, "hedef_dakika_bas", lambda x: x - DAKIKA_SN)
                with self.assertRaisesRegex(ValueError, hata):
                    self.kos()
                yol.write_bytes(onceki)

    def test_sira_farki_gecerli_tekrar_gecersiz(self):
        self.kos()
        yol = self.yol("Ridge")
        tablo = pq.read_table(yol)
        ters = np.arange(len(tablo) - 1, -1, -1)
        pq.write_table(tablo.take(ters), yol)
        self.kos()
        ters[0] = ters[1]
        pq.write_table(tablo.take(ters), yol)
        with self.assertRaisesRegex(ValueError, "tekrarlı"):
            self.kos()

    def test_y_degeri_dakika_tablosuyla_dogrulanir(self):
        yol = self.gelistirme / "dakikalar.parquet"
        tablo = pq.read_table(yol)
        dizi = tablo["base_fee_son"].to_numpy().copy()
        dizi[tablo["dakika"].to_numpy() == self.T] += 1
        pq.write_table(tablo.set_column(1, "base_fee_son", pa.array(dizi)), yol)
        with self.assertRaisesRegex(ValueError, "base_fee_son"):
            self.kos()

    def test_ortak_kume_butun_modellerden_satiri_cikarir_ve_sayar(self):
        self.degistir("Ridge", "gecerli", lambda _: False, satir=12)
        ozet = self.kos()
        adet = (self.bit - self.T) // DAKIKA_SN - 1
        sayilar = ozet["ufuklar"][5]
        self.assertEqual(sayilar["ortak_satir"], adet)
        self.assertEqual(sayilar["modeller"]["Ridge"], dict(
            ortak_kumeden_dusen=1, kendi_gecersiz=1, baska_model_nedeniyle_dusen=0))
        for model in deney.MODELLER:
            self.assertEqual(sayilar["modeller"][model]["ortak_kumeden_dusen"], 1)
        satirlar = [s for s in self.csv("uclu_karsilastirma") if (
            s["bolum"], s["ufuk_dk"], s["alt_kume"]) == ("dogrulama_tumu", "5", "tumu")]
        self.assertEqual([s["model"] for s in satirlar], list(deney.MODELLER))
        for satir in satirlar:
            self.assertEqual(int(satir["dakika_sayisi"]), adet)
            tablo = pq.read_table(self.yol(satir["model"]))
            hata = np.abs(tablo["y_wei"].to_numpy() - tablo["tahmin_wei"].to_numpy())
            self.assertAlmostEqual(float(satir["mae_gwei"]), np.delete(hata, 12).mean() / 1e9)
            self.assertAlmostEqual(float(satir["rmse_gwei"]), np.sqrt(np.square(np.delete(hata, 12)).mean()) / 1e9)

    def test_sakin_sicrama_olay_agirligi_ve_onceden_baslangic_siniri(self):
        dakikalar = np.arange(-8, 15)
        dakika = self.T + dakikalar * DAKIKA_SN
        ucret = np.where(np.isin(dakikalar, [-1, 1, 3, 5, 11, 12]), 400_000_000, 100_000_000)
        pq.write_table(pa.table(dict(dakika=dakika, base_fee_son=ucret)), self.gelistirme / "dakikalar.parquet")
        ayar = dict(self.protokol["sicrama"], en_az_gecerli_dk=1, birlestir_dk=5)
        olaylar = deney._olaylari_oku(self.ayarlar, self.wf, ayar)
        np.testing.assert_array_equal(olaylar.olay_baslari, self.T + np.array([-1, 11]) * DAKIKA_SN)
        # Isınmadaki olay başlangıcı 1 için t'den sonra, 3 için t'ye eşit, 5 için t'den önce.
        dakika, y = dakika[dakikalar >= 0], ucret[dakikalar >= 0]
        secim = np.array([0, 1, 3, 5, 6, 11, 12])
        dakika, y = dakika[secim], y[secim]
        P = y + 800_000_000
        tahmin = y + np.array([1, 2, 4, 12, 1, 6, 12]) * 100_000_000
        tablolar = {model: pa.table(dict(t=dakika - 4 * DAKIKA_SN, hedef_dakika_bas=dakika, y_wei=y,
                                        P_wei=P, tahmin_wei=P if model == "P" else tahmin,
                                        yedek=[False] * len(y), gecerli=[True] * len(y)))
                    for model in deney.MODELLER}
        veri, _ = deney._ortak_veri(deney._hizala(tablolar, 5, self.wf), olaylar, self.wf)
        np.testing.assert_array_equal(veri.sicrama_onceden, [False, True, True, False, False, True, True])
        satirlar = {s["alt_kume"]: s for s in deney._uclu_satirlar({5: veri}, "H0")
                    if s["model"] == "H0" and s["bolum"] == "dogrulama_tumu"}
        for alt, adet, olay, mae in (("tumu", 7, 2, None), ("sakin", 2, 2, None),
                                     ("sicrama", 5, 2, 0.75), ("sicrama_onceden", 4, 2, 0.6)):
            with self.subTest(alt=alt):
                satir = satirlar[alt]
                self.assertEqual((satir["dakika_sayisi"], satir["olay_sayisi"]), (adet, olay))
                self.assertEqual(satir["olay_agirlikli_mae_gwei"], mae)

    def test_delta_s_ve_skill_elle_hesapla_ayni(self):
        hatalar = np.array([[8, 12], [4, 6], [2, 4], [2, 6], [1, 3], [3, 3], [6, 4], [8, 8], [1, 2]])
        veri = deney.OrtakVeri(np.array([self.T, self.T + DAKIKA_SN]), np.array(["ayar", "ayar"]),
                              hatalar.astype(float), np.zeros_like(hatalar, dtype=bool), np.array([-1, -1]),
                              np.zeros(2, dtype=bool), np.array([0, 1]))
        kars = deney._karsilastirmalar(self.hibrit)[:3]
        protokol = dict(self.protokol, bootstrap=dict(self.protokol["bootstrap"], blok_dk=1, duyarlilik_blok_dk=[2]))
        satirlar = deney._kesif_satirlari({5: veri}, deney._izgaralara_yay({5: veri}, 2), kars, protokol, 9, [])
        self.assertEqual([r["delta_s"] for r in satirlar[:3]], [0.8, 0.2, 0.3])
        self.assertEqual([r["delta_s_gwei_fark"] for r in satirlar[:3]], [8 / 1e9, 2 / 1e9, 3 / 1e9])
        skill = next(s["skill"] for s in deney._uclu_satirlar({5: veri}, "H0")
                     if s["model"] == "H0" and s["alt_kume"] == "tumu")
        self.assertEqual(satirlar[0]["delta_s"], skill)

    def test_bootstrap_ortak_cekilis_ve_dm_dakika_bosluklari(self):
        self.degistir("H0", "gecerli", lambda _: False, satir=12)
        with (patch.object(deney, "blok_baslangiclari", wraps=deney.blok_baslangiclari) as cek,
              patch.object(deney, "bootstrap_delta_skill", wraps=deney.bootstrap_delta_skill) as hesapla,
              patch.object(deney, "dm_testi", wraps=deney.dm_testi) as dm):
            self.kos()
        n = (self.bit - self.T) // DAKIKA_SN
        self.assertEqual([c.args for c in cek.call_args_list], [(n, 720, 9, 42), (n, 1440, 9, 42),
                                                               (n, 2160, 9, 42), (2880, 720, 9, 42)])
        self.assertEqual(hesapla.call_count, 45 + 12)
        for bas, bit in ((0, 15), (15, 30), (30, 45), (45, 57)):
            secimler = [c.args[4] for c in hesapla.call_args_list[bas:bit]]
            self.assertTrue(all(s is secimler[0] for s in secimler))
        self.assertEqual(dm.call_count, 15)
        args, kwargs = dm.call_args_list[0]
        np.testing.assert_array_equal(kwargs["dakika"], np.delete(np.arange(n), 12))
        seri = deney.dm_testi(*args)
        gercek_dakika = deney.dm_testi(*args, **kwargs)
        self.assertNotAlmostEqual(seri["istatistik"], gercek_dakika["istatistik"])
        self.assertTrue(all("dakika" in c.kwargs for c in dm.call_args_list))

    def test_holm_ve_pratik_esik_yalniz_tanimli_satirlarda(self):
        self.kos()
        satirlar = self.csv("bootstrap_kesif")
        aile = [s for s in satirlar if s["tur"] == "ana" and s["ufuk_dk"] in ("5", "15")
                and s["blok_dk"] == "720"]
        self.assertEqual(len(aile), 6)
        retler = deney.holm([float(s["dm_p_tek_yonlu"]) for s in aile], 0.05)
        self.assertEqual([s["holm_red_%5"] for s in aile], list(map(str, retler)))
        self.assertTrue(all(s["holm_red_%5"] == "" for s in satirlar if s not in aile))
        for s in satirlar:
            if s["blok_dk"] != "720":
                self.assertEqual((s["dm_istatistik"], s["dm_p_tek_yonlu"]), ("", ""))
            if s["karsilastirma"] == "H0 vs ML-saf" and s["ufuk_dk"] in ("5", "15"):
                self.assertEqual(s["pratik_esik_gecti"], str(float(s["alt_sinir_%5"]) >= 0.01))
            else:
                self.assertEqual(s["pratik_esik_gecti"], "")

    def test_secilen_hibrit_ve_capasi_yamldan_degisebilir(self):
        self.hibrit_yolu.write_text(yaml.safe_dump({"secilen": "H1", "capa": "M_h"}), encoding="utf-8")
        self.kos()
        tumu = [s for s in self.csv("uclu_karsilastirma") if (
            s["bolum"], s["ufuk_dk"], s["alt_kume"]) == ("dogrulama_tumu", "5", "tumu")]
        roller = {s["model"]: s["rol"] for s in tumu}
        self.assertEqual((roller["H1"], roller["H0"]), ("hibrit_secilen", "hibrit_aday"))
        self.assertEqual({s["karsilastirma"] for s in self.csv("bootstrap_kesif") if s["tur"] == "ana"},
                         {"H1 vs P", "H1 vs ML-saf", "H1 vs M_h"})
        haftalik = self.csv("haftalik_farklar")[0]
        self.assertIn("ds_H_vs_M_h", haftalik)
        self.assertNotIn("ds_H_vs_A", haftalik)

    def test_guc_penceresi_baslangiclari_medyan_ve_saptanabilir_fark(self):
        self.kos()
        satirlar = self.csv("guc_notu")
        self.assertEqual(len(satirlar), 6 * 3)
        for ozet in (s for s in satirlar if s["pencere_bas_utc"] == "medyan"):
            pencereler = [s for s in satirlar if s["pencere_bas_utc"] != "medyan" and all(
                s[ad] == ozet[ad] for ad in ("ufuk_dk", "karsilastirma"))]
            self.assertEqual([s["pencere_bas_utc"] for s in pencereler],
                             [deney._utc(self.T), deney._utc(self.T + HAFTA_SN)])
            self.assertEqual(ozet["pencere_sayisi"], "2")
            se = np.median([float(s["bootstrap_se"]) for s in pencereler])
            self.assertEqual(float(ozet["SE_56"]), se)
            self.assertEqual(float(ozet["saptanabilir_fark"]), deney.saptanabilir_fark(se, 0.05, 0.8))

    def test_haftalar_t_ile_ve_hafta_disarida_geriye_kalan_dakikalarla_hesaplanir(self):
        self.kos()
        haftalik = [s for s in self.csv("haftalik_farklar") if s["ufuk_dk"] == "5"]
        disarida = [s for s in self.csv("hafta_disarida") if s["ufuk_dk"] == "5"]
        self.assertEqual([s["hafta_bas_utc"] for s in haftalik],
                         [deney._utc(self.T + k * HAFTA_SN) for k in (-1, 0, 1)])
        self.assertEqual(int(haftalik[0]["dakika_sayisi"]), 4)
        toplam = (self.bit - self.T) // DAKIKA_SN
        tablo = pq.read_table(self.yol("H0"))
        hafta = pazartesi_tabani(tablo["t"].to_numpy())
        y, P, tahmin = (tablo[ad].to_numpy() for ad in ("y_wei", "P_wei", "tahmin_wei"))
        haftalik_mae = sum(int(s["dakika_sayisi"]) * float(s["mae_H0_gwei"]) for s in haftalik) / toplam
        self.assertAlmostEqual(haftalik_mae, np.abs(y - tahmin).mean() / 1e9)
        for i, (s, kalan) in enumerate(zip(haftalik, disarida[:3], strict=True)):
            maske = hafta != self.T + (i - 1) * HAFTA_SN
            skill = 1 - np.abs(y[maske] - tahmin[maske]).mean() / np.abs(y[maske] - P[maske]).mean()
            self.assertEqual(s["hafta_bas_utc"], kalan["hafta_bas_utc"])
            self.assertEqual(int(kalan["dakika_sayisi"]), toplam - int(s["dakika_sayisi"]))
            self.assertAlmostEqual(float(kalan["skill_H0"]), skill)
            self.assertEqual(kalan["ds_H_vs_P"], kalan["skill_H0"])
        self.assertEqual([s["hafta_bas_utc"] for s in disarida[-2:]], ["min", "max"])
        skill = [float(s["skill_H0"]) for s in disarida[:3]]
        self.assertEqual([float(s["skill_H0"]) for s in disarida[-2:]], [min(skill), max(skill)])

    def test_test_kilidi_veri_okumadan_once_ve_test_yolu_hic_acilmaz(self):
        self.ayarlar = replace(self.ayarlar, test_acik=True)
        with patch.object(deney.pq, "read_table") as oku:
            with self.assertRaisesRegex(ValueError, "Test kilitli"):
                self.kos(donem="test")
            with (patch.object(deney, "_takvim_kilidi", side_effect=ValueError("Test kilitli")) as kilit,
                  self.assertRaisesRegex(ValueError, "Test kilitli")):
                self.kos()
            oku.assert_not_called()
            self.assertFalse(kilit.call_args.args[0].test_acik)

        gercek_oku = pq.read_table

        def test_yolunu_reddet(yol, *args, **kwargs):
            self.assertNotIn("test", Path(yol).parts)
            return gercek_oku(yol, *args, **kwargs)

        with patch.object(deney.pq, "read_table", side_effect=test_yolunu_reddet):
            self.kos()
            self.degistir("Ridge", "hedef_dakika_bas", lambda _: self.bit, satir=-1)
            with self.assertRaisesRegex(ValueError, "Test kilitli"):
                self.kos()

    def test_belirlenimcilik_onbellek_ve_cli_tekrar_uyarisi(self):
        self.assertEqual(self.kos()["uretilen_capa_dosyasi"], 9)
        ilk = {p.name: p.read_bytes() for p in self.asama5.glob("*.csv")}
        self.assertEqual(len(ilk), 5)
        with patch.object(deney, "_capa_tablolari", side_effect=AssertionError("Çapalar yeniden üretildi")):
            self.assertEqual(self.kos()["uretilen_capa_dosyasi"], 0)
        self.assertEqual({p.name: p.read_bytes() for p in self.asama5.glob("*.csv")}, ilk)
        with patch.object(deney, "ayarlari_oku", return_value=self.ayarlar) as oku:
            self.assertEqual(deney.main(["--config", str(self.kok / "isleme.yaml"), "--protokol",
                                        str(self.protokol_yolu), "--hibrit", str(self.hibrit_yolu),
                                        "--tekrar", "1", "--capalari-yeniden-uret"]), 0)
            self.assertEqual(oku.call_args.kwargs, dict(donem="gelistirme", kilidi_kontrol_et=True))
        ozet = json.loads((self.asama5 / "ozet.json").read_text(encoding="utf-8"))
        self.assertEqual((ozet["tekrar"], ozet["uretilen_capa_dosyasi"]), (1, 9))
        self.assertEqual(ozet["protokol"]["bootstrap"]["tekrar"], 9)
        self.assertIn("protokol dışı tekrar sayısı", self.stdout.getvalue())
        self.assertIn("protokol dışı tekrar sayısı", ozet["uyari"])

    def test_capa_dosyalari_sema_ve_temel_kosuyla_ayni_yedek(self):
        self.kos()
        hedefler = pq.read_table(self.gelistirme / "hedefler.parquet")
        tablo = pq.read_table(self.gelistirme / "bloklar.parquet")
        bloklar = {ad: sutun.to_numpy() for ad, sutun in zip(
            tablo.column_names, tablo.columns, strict=True)}
        wf = replace(self.wf, bilgi_gecikmesi_sn=12)
        for h in self.ayarlar.ufuklar:
            with self.subTest(h=h):
                t = np.array([self.T - DAKIKA_SN, self.T, self.T + DAKIKA_SN])
                secim = np.searchsorted(hedefler["t"].to_numpy(), t)
                bilinen = bilinen_indeksler(bloklar["ts"], t, 12)
                betalar = deney.haftalik_betalar(bloklar["ts"], bloklar["gas_used_ratio"],
                                                [self.T - HAFTA_SN, self.T], wf)
                beta, _ = deney.haftalik_beta_dizileri(t, betalar, wf.beta_sayisi)
                _, _, tahminler, yedek = ufuk_tahminleri(hedefler.take(secim), bloklar, h, self.ayarlar,
                                                       "gelistirme", bilinen, bilinen, beta)
                for model, ad in zip(deney.CAPALAR, ("son_base_fee", "next_base_fee", "capa_M"), strict=True):
                    tablo = pq.read_table(self.yol(model, h))
                    self.assertEqual(tablo.schema, pq.read_schema(self.yol("H0", h)))
                    satirlar = tablo.take(np.searchsorted(tablo["t"].to_numpy(), t))
                    np.testing.assert_array_equal(satirlar["tahmin_wei"].to_numpy(), tahminler[TAHMIN_BASE_FEE][ad])
                    if model == "P":
                        self.assertTrue(tablo["tahmin_wei"].equals(tablo["P_wei"]))
                    if model == "M_h":
                        self.assertTrue(yedek["capa_M"][1])
                        np.testing.assert_array_equal(satirlar["yedek"].to_numpy(), yedek["capa_M"])


if __name__ == "__main__":
    unittest.main()
