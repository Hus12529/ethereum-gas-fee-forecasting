import csv
import unittest
from dataclasses import replace
from fractions import Fraction
from functools import partial
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from src.degerlendirme.olcutler import mae
from src.hedef import HEDEF_BLOK_ALANLARI, blok_dizileri, main as hedef_main
from src.modeller.temel import (
    TAHMIN_BASE_FEE, TAHMIN_TIP, TahminGirdisi, mekanistik_yaklasik, persistence, slot_sayisi,
)
from src.temel_calistir import main, tahmin_girdisi
from src.veri.isle import INT64_UST, main as isle_main
from src.veri.pilot_cek import json_oku, json_yaz
from src.veri.tam_cek import parca_yolu
from src.walk_forward import PROTOKOL_YOLU
from tests.test_hedef import sentetik_bloklar
from tests.test_isle import BAS, BIT, TEST_BAS, SentetikIsleme


class TemelModelTesti(unittest.TestCase):
    def setUp(self):
        self.girdi = TahminGirdisi(60, 47, 1_000_000_000, 1_100_000_000, 500, (0.5,) * 5)

    def test_iki_persistence_cesidi_ve_tip(self):
        self.assertEqual(TAHMIN_TIP, "tahmin_q50_tip_blok_p50")
        self.assertEqual(persistence(self.girdi, 5, "son_base_fee"),
                         {TAHMIN_BASE_FEE: 1_000_000_000, TAHMIN_TIP: 500})
        self.assertEqual(persistence(self.girdi, 50, "next_base_fee"),
                         {TAHMIN_BASE_FEE: 1_100_000_000, TAHMIN_TIP: 500})
        with self.assertRaises(ValueError):
            persistence(self.girdi, 5, "bilinmeyen")

    def test_slot_sayisi_bilinen_blok_ve_hedef_son_slotu(self):
        self.assertEqual(slot_sayisi(60, 5, 47), (359 - 47) // 12)
        self.assertEqual(slot_sayisi(60, 5, 11), 29)
        self.assertEqual(slot_sayisi(120, 15, 107), 76)
        with self.assertRaises(ValueError):
            slot_sayisi(60, 5, 59)

    def test_yarim_doluluk_guncellemez_ve_tam_doluluk_slot_sayisi_kadar_buyur(self):
        self.assertEqual(mekanistik_yaklasik(self.girdi, 5, 5),
                         {TAHMIN_BASE_FEE: self.girdi.next_base_fee, TAHMIN_TIP: 500})
        girdi = replace(self.girdi, gas_used_ratio=(0.0, 1.0, 1.0))
        # slot_sayisi(60, 5, 47) = 26; next_base_fee slot 59'da, hedef slot 359: 25 güncelleme.
        beklenen = round(self.girdi.next_base_fee * Fraction(9, 8)**25)
        self.assertEqual(mekanistik_yaklasik(girdi, 5, 2)[TAHMIN_BASE_FEE], beklenen)
        self.assertIsNone(mekanistik_yaklasik(girdi, 5, 5)[TAHMIN_BASE_FEE])

    def test_tek_slot_sonrasi_hedef_next_base_fee_ile_ayni(self):
        # Hedef blok bilinen bloktan tam 1 slot sonraysa ücret protokolce kesindir.
        girdi = replace(self.girdi, t=60, bilinen_ts=47, gas_used_ratio=(1.0,))
        self.assertEqual(slot_sayisi(1, 1, -11), 5)
        from src.modeller import temel
        orijinal = temel.slot_sayisi
        temel.slot_sayisi = lambda *a: 1
        try:
            self.assertEqual(mekanistik_yaklasik(girdi, 5, 1)[TAHMIN_BASE_FEE], girdi.next_base_fee)
        finally:
            temel.slot_sayisi = orijinal

    def test_tahmin_int64_tasmasi(self):
        girdi = replace(self.girdi, next_base_fee=INT64_UST, gas_used_ratio=(1.0,))
        with self.assertRaisesRegex(OverflowError, "int64"):
            mekanistik_yaklasik(girdi, 5, 1)
        esit = replace(girdi, gas_used_ratio=(0.5,))
        self.assertEqual(mekanistik_yaklasik(esit, 5, 1)[TAHMIN_BASE_FEE], INT64_UST)

    def test_tip_son_dolu_bloktan_gelir_ve_gercek_sifir_korunur(self):
        dolu = (11, 100, 101, 17, 0.5)
        bos_1, bos_2 = (23, 101, 90, 0, 0), (35, 90, 80, 0, 0)
        sifir_tip = (47, 80, 81, 0, 0.5)
        for satirlar, beklenen in (
            ((dolu, bos_1), 17), ((dolu, bos_1, bos_2), 17),
            ((bos_1, bos_2), None), ((dolu, bos_1, bos_2, sifir_tip), 0),
        ):
            with self.subTest(satirlar=satirlar):
                bloklar = blok_dizileri(sentetik_bloklar(*satirlar), HEDEF_BLOK_ALANLARI)
                _, girdi = tahmin_girdisi(60, bloklar, 12, 1)
                self.assertEqual(girdi.bilinen_ts, satirlar[-1][0])
                self.assertEqual(girdi.tip_son_dolu_p50, beklenen)
                self.assertEqual(persistence(girdi, 5, "son_base_fee")[TAHMIN_TIP], beklenen)
                self.assertEqual(mekanistik_yaklasik(girdi, 5, 1)[TAHMIN_TIP], beklenen)


class TemelCalistirTesti(unittest.TestCase):
    def setUp(self):
        self.ornek = SentetikIsleme(self)
        protokol = yaml.safe_load(PROTOKOL_YOLU.read_text(encoding="utf-8"))
        utc = self.ornek.tam.utc
        protokol["donemler"] = dict(
            veri_bas_utc=utc(BAS - 60), dogrulama_bas_utc=utc(BAS), ayar_bit_utc=utc(TEST_BAS - 60),
            test_bas_utc=utc(TEST_BAS), test_bit_utc=utc(BIT),
        )
        yol = self.ornek.tam.kok / "protokol.yaml"
        yol.write_text(yaml.safe_dump(protokol), encoding="utf-8")
        self.komut = partial(main, protokol_yolu=yol)

    def hazirla(self, donem):
        for komut in (isle_main, hedef_main):
            kod, _, hata = self.ornek.cli(donem, komut=komut)
            self.assertEqual(kod, 0, hata)

    def rapor(self, donem):
        with (self.ornek.sonuc / f"temel_{donem}.csv").open(encoding="utf-8", newline="") as dosya:
            return list(csv.DictReader(dosya))

    def test_kilit_tam_ayar_veya_veri_dosyasi_acilmadan_durur(self):
        gercek_ac = Path.open
        acilanlar = []

        def sadece_ayar(yol, *args, **kwargs):
            acilanlar.append(yol)
            self.assertEqual(yol, self.ornek.config)
            return gercek_ac(yol, *args, **kwargs)

        with (patch.object(Path, "open", sadece_ayar),
              patch("pyarrow.parquet.read_table", side_effect=AssertionError("Parquet açıldı"))):
            kod, ekran, hata = self.ornek.cli("test", komut=self.komut)
        self.assertEqual(kod, 1)
        self.assertEqual(acilanlar, [self.ornek.config])
        self.assertEqual(ekran, "")
        self.assertIn("Test kilitli", hata)
        self.assertFalse(self.ornek.sonuc.exists())

    def test_gelistirme_raporu_ortak_anlar_ve_yedek_sayisi(self):
        yol = parca_yolu(self.ornek.tam.ayarlar, "gelistirme", "fee", 2)
        veri = json_oku(yol)
        ucretler = veri["result"]["baseFeePerGas"]
        ucretler[-2] = hex(int(ucretler[-2], 16) + 10**9)
        json_yaz(yol, veri, degistir=True)
        self.hazirla("gelistirme")
        with (patch("src.temel_calistir.persistence", wraps=persistence) as referans,
              patch("src.temel_calistir.mekanistik_yaklasik", wraps=mekanistik_yaklasik) as mekanistik,
              patch("src.temel_calistir.mae", wraps=mae) as mae_hesabi):
            kod, _, hata = self.ornek.cli(komut=self.komut)
        self.assertEqual(kod, 0, hata)
        self.assertEqual(mae_hesabi.call_count, 3 * (2 + 4 + 2 + 1))
        for model in (referans, mekanistik):
            self.assertGreater(model.call_count, 0)
            self.assertTrue(all(cagri.args[0].bilinen_ts is not None for cagri in model.call_args_list))
        satirlar = self.rapor("gelistirme")
        self.assertEqual(len(satirlar), 3 * (2 + 4 + 2 + 1) * 3)
        self.assertEqual({s["hedef"] for s in satirlar}, {"base_fee", "tip_blok_p50"})
        self.assertEqual({s["bolum"] for s in satirlar}, {"gelistirme_tumu", "dogrulama", "ayar"})
        for h in ("5", "15", "50"):
            base = [s for s in satirlar if (s["ufuk_dk"], s["hedef"], s["bolum"]) == (h, "base_fee", "dogrulama")]
            self.assertEqual({s["olculen_satir_sayisi"] for s in base}, {"1"})
            self.assertTrue(all(s["gecmis_yok_sayisi"] == "2" for s in base))
            self.assertTrue(all(s["bilgi_eski_sayisi"] == "1" for s in base))
            tam_yedek = next(s for s in base if s["pencere_k"] == "100")
            self.assertEqual(tam_yedek["model"], "mekanistik_yaklasik")
            self.assertEqual(int(tam_yedek["yedek_sayisi"]), int(tam_yedek["satir_sayisi"]) - 2)
            self.assertEqual(tam_yedek["tahmin_eksik_sayisi"], "2")
            self.assertEqual(float(tam_yedek["mae_gwei"]), 1)
            self.assertEqual(float(tam_yedek["rmse_gwei"]), 1)
            self.assertEqual(tam_yedek["skill_son_base_fee"], "0.0")
            self.assertEqual(tam_yedek["skill_next_base_fee"], "0.0")
            capa_A = next(s for s in base if s["cesit"] == "next_base_fee")
            capa_M = next(s for s in base if s["model"] == "capa_M")
            self.assertEqual(capa_A["not"], "capa_A")
            self.assertEqual(capa_M["mae_gwei"], capa_A["mae_gwei"])
            self.assertEqual(capa_M["beta_yetersiz_sayisi"], capa_M["satir_sayisi"])
            ayar = next(s for s in satirlar if (s["ufuk_dk"], s["model"], s["bolum"]) == (h, "capa_M", "ayar"))
            self.assertEqual(int(ayar["satir_sayisi"]), int(capa_M["satir_sayisi"]) - 1)
            self.assertEqual(ayar["olculen_satir_sayisi"], "0")
            self.assertEqual(ayar["mae_gwei"], "")
        for s in satirlar:
            if s["bolum"] == "gelistirme_tumu":
                for ad in ("mae_gwei", "rmse_gwei", "skill_son_base_fee", "skill_next_base_fee"):
                    self.assertEqual(s[ad], "")

    def test_gosterim_sutunlari_okunmaz_ve_raporu_degistirmez(self):
        parca = parca_yolu(self.ornek.tam.ayarlar, "gelistirme", "fee", 2)
        veri = json_oku(parca)
        veri["result"]["gasUsedRatio"][-1] = 0
        json_yaz(parca, veri, degistir=True)
        self.hazirla("gelistirme")
        kod, _, hata = self.ornek.cli(komut=self.komut)
        self.assertEqual(kod, 0, hata)
        ilk_rapor = self.rapor("gelistirme")
        for satir in ilk_rapor:
            tip = satir["hedef"] == "tip_blok_p50"
            hedef_var = satir["bolum"] != "ayar"
            satir_sayisi = int(satir["satir_sayisi"])
            self.assertEqual(int(satir["hedef_eksik_bos_dakika_sayisi"]), satir_sayisi - int(hedef_var))
            self.assertEqual(int(satir["hedef_eksik_tip_bos_blok_sayisi"]), int(tip and hedef_var))
            self.assertEqual(int(satir["hedef_eksik_sayisi"]), satir_sayisi - int(not tip and hedef_var))
            self.assertEqual(int(satir["olculen_satir_sayisi"]), int(not tip and hedef_var))
            self.assertEqual(int(satir["bilgi_eski_sayisi"]), int(not tip and hedef_var))

        yol = self.ornek.islenmis / "gelistirme" / "hedefler.parquet"
        tablo = pq.read_table(yol)
        gosterim_alanlari = {ad for ad in tablo.column_names if ad.startswith("gosterim_")}
        self.assertEqual(len(gosterim_alanlari), 6)
        for ad in gosterim_alanlari:
            yeni_sutun = pa.array([INT64_UST] * len(tablo), type=pa.int64())
            tablo = tablo.set_column(tablo.schema.get_field_index(ad), ad, yeni_sutun)
        pq.write_table(tablo, yol, write_statistics=False)
        with patch("src.temel_calistir.pq.read_table", wraps=pq.read_table) as oku:
            kod, _, hata = self.ornek.cli(komut=self.komut)
        self.assertEqual(kod, 0, hata)
        hedef_okuma, = (c for c in oku.call_args_list if c.args[0] == yol)
        self.assertTrue(gosterim_alanlari.isdisjoint(hedef_okuma.kwargs["columns"]))
        self.assertEqual(self.rapor("gelistirme"), ilk_rapor)

    def test_mekanistik_tasmasinda_son_base_fee_yedegi(self):
        self.hazirla("gelistirme")
        with patch("src.temel_calistir.mekanistik_yaklasik", side_effect=OverflowError):
            kod, _, hata = self.ornek.cli(komut=self.komut)
        self.assertEqual(kod, 0, hata)
        rapor = self.rapor("gelistirme")
        for h in ("5", "15", "50"):
            base = [s for s in rapor if (s["ufuk_dk"], s["hedef"], s["bolum"]) == (h, "base_fee", "dogrulama")]
            yedek = next(s for s in base if s["pencere_k"] == "1")
            persistence_satiri = next(s for s in base if s["cesit"] == "son_base_fee")
            self.assertGreater(int(yedek["olculen_satir_sayisi"]), 0)
            self.assertEqual(int(yedek["yedek_sayisi"]), int(yedek["satir_sayisi"]) - int(yedek["gecmis_yok_sayisi"]))
            self.assertEqual(yedek["mae_gwei"], persistence_satiri["mae_gwei"])
            self.assertEqual(yedek["rmse_gwei"], persistence_satiri["rmse_gwei"])

    def test_mekanistik_sifir_tahmininde_son_base_fee_yedegi(self):
        # D1 bulgu 1: 0 wei'ye yuvarlanan tahmin protokol §8 gereği persistence ile değişir.
        self.hazirla("gelistirme")
        with patch("src.temel_calistir.mekanistik_yaklasik",
                   return_value={TAHMIN_BASE_FEE: 0, TAHMIN_TIP: None}):
            kod, _, hata = self.ornek.cli(komut=self.komut)
        self.assertEqual(kod, 0, hata)
        rapor = self.rapor("gelistirme")
        for h in ("5", "15", "50"):
            base = [s for s in rapor if (s["ufuk_dk"], s["hedef"], s["bolum"]) == (h, "base_fee", "dogrulama")]
            yedek = next(s for s in base if s["pencere_k"] == "1")
            persistence_satiri = next(s for s in base if s["cesit"] == "son_base_fee")
            self.assertEqual(int(yedek["yedek_sayisi"]), int(yedek["satir_sayisi"]) - int(yedek["gecmis_yok_sayisi"]))
            self.assertEqual(yedek["mae_gwei"], persistence_satiri["mae_gwei"])

    def test_dogrudan_cagride_test_kilidi_veri_acmadan_durur(self):
        # D1 bulgu 4: CLI dışından degerlendir/ozellikleri_yaz çağrısı da kilidi denetler.
        from src.ozellikler import ozellikleri_yaz
        from src.temel_calistir import degerlendir
        from src.veri.isle import ayarlari_oku
        ayarlar = ayarlari_oku(self.ornek.config)
        # D1 tekrar denetimi: kilit çağıranın argümanından değil, YAML'dan okunan ayardan gelir.
        self.assertFalse(ayarlar.test_acik)
        with patch("pyarrow.parquet.read_table", side_effect=AssertionError("Parquet açıldı")):
            for fonksiyon in (degerlendir, ozellikleri_yaz):
                with self.assertRaisesRegex(ValueError, "Test kilitli"):
                    fonksiyon(ayarlar, "test")
                with self.assertRaises(TypeError):
                    fonksiyon(ayarlar, "test", test_acik=True)
        self.ornek.veri["test_acik"] = True
        self.ornek.config_yaz()
        self.assertTrue(ayarlari_oku(self.ornek.config).test_acik)

    def test_capa_M_tasmasinda_son_base_fee_yedegi(self):
        kod, _, hata = self.ornek.cli(komut=isle_main)
        self.assertEqual(kod, 0, hata)
        yol = self.ornek.islenmis / "gelistirme" / "bloklar.parquet"
        bloklar = pq.read_table(yol)
        for ad, deger in (("next_base_fee", INT64_UST), ("gas_used_ratio", 1.0)):
            i = bloklar.schema.get_field_index(ad)
            degerler = bloklar[ad].to_pylist()
            degerler[4] = deger  # Doğrulamada hedefin öncesinde bilinen son blok.
            bloklar = bloklar.set_column(i, ad, pa.array(degerler, type=bloklar[ad].type))
        pq.write_table(bloklar, yol, write_statistics=False)
        kod, _, hata = self.ornek.cli(komut=hedef_main)
        self.assertEqual(kod, 0, hata)
        with patch("src.modeller.capalar.beta_kestir", return_value=([1.0] * 4, "tamam")):
            kod, _, hata = self.ornek.cli(komut=self.komut)
        self.assertEqual(kod, 0, hata)
        for h in ("5", "15", "50"):
            base = [s for s in self.rapor("gelistirme")
                    if (s["ufuk_dk"], s["hedef"], s["bolum"]) == (h, "base_fee", "dogrulama")]
            M = next(s for s in base if s["model"] == "capa_M")
            P = next(s for s in base if s["cesit"] == "son_base_fee")
            self.assertGreater(int(M["yedek_sayisi"]), 0)
            self.assertEqual(M["olculen_satir_sayisi"], "1")
            self.assertEqual(M["mae_gwei"], P["mae_gwei"])
            self.assertEqual(M["rmse_gwei"], P["rmse_gwei"])

    def test_acik_test_yalniz_sayac_raporu_uretir(self):
        self.hazirla("gelistirme")
        self.hazirla("test")
        self.ornek.veri["test_acik"] = True
        self.ornek.config_yaz()
        with patch("src.temel_calistir.mae", side_effect=AssertionError("Test MAE hesaplandı")):
            kod, ekran, hata = self.ornek.cli("test", komut=self.komut)
        self.assertEqual(kod, 0, hata)
        self.assertEqual(ekran.strip(), "rapor_satiri=27")
        rapor = self.rapor("test")
        self.assertEqual(len(rapor), 27)
        self.assertEqual({s["bolum"] for s in rapor}, {"test"})
        self.assertNotIn("mae_gwei", rapor[0])
        self.assertNotIn("rmse_gwei", rapor[0])
        self.assertNotIn("skill_son_base_fee", rapor[0])
        self.assertIn("yedek_sayisi", rapor[0])

    def test_raporda_tip_son_dolu_bloktan_olculur_veya_eksik_sayilir(self):
        kod, _, hata = self.ornek.cli(komut=isle_main)
        self.assertEqual(kod, 0, hata)
        yol = self.ornek.islenmis / "gelistirme" / "bloklar.parquet"
        bloklar = pq.read_table(yol)
        for dolu_var in (True, False):
            with self.subTest(dolu_var=dolu_var):
                oranlar = [0.0] * len(bloklar)
                tipler = [0] * len(bloklar)
                oranlar[-1], tipler[-1] = 0.5, 3
                if dolu_var:
                    oranlar[0], tipler[0] = 0.5, 5
                tablo = bloklar
                for ad, degerler in (("gas_used_ratio", oranlar), ("tip_blok_p50", tipler)):
                    i = tablo.schema.get_field_index(ad)
                    tablo = tablo.set_column(i, ad, pa.array(degerler, type=tablo.schema.field(i).type))
                pq.write_table(tablo, yol, write_statistics=False)
                for komut in (hedef_main, self.komut):
                    kod, _, hata = self.ornek.cli(komut=komut)
                    self.assertEqual(kod, 0, hata)
                satirlar = [s for s in self.rapor("gelistirme") if s["ufuk_dk"] == "5"
                            and s["bolum"] == "dogrulama" and s["cesit"] == "son_base_fee"]
                base, tip = satirlar
                self.assertEqual(base["olculen_satir_sayisi"], "1")
                self.assertEqual(base["gecmis_yok_sayisi"], "2")
                self.assertEqual(tip["gecmis_yok_sayisi"], "2")
                self.assertEqual(tip["satir_sayisi"], base["satir_sayisi"])
                self.assertEqual(tip["hedef_eksik_sayisi"], base["hedef_eksik_sayisi"])
                if dolu_var:
                    self.assertEqual(tip["olculen_satir_sayisi"], "1")
                    self.assertEqual(float(tip["mae_gwei"]), 2 / 10**9)
                    self.assertEqual(tip["tahmin_eksik_sayisi"], "2")
                else:
                    self.assertEqual(tip["olculen_satir_sayisi"], "0")
                    self.assertEqual(tip["mae_gwei"], "")
                    self.assertEqual(tip["tahmin_eksik_sayisi"], tip["satir_sayisi"])
