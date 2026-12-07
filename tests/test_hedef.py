import unittest

import pyarrow as pa
import pyarrow.parquet as pq

from src.hedef import HEDEF_BLOK_ALANLARI, blok_dizileri, hedefleri_kur, main
from src.modeller.temel import mekanistik_yaklasik, persistence
from src.temel_calistir import tahmin_girdisi
from src.veri.isle import main as isle_main
from tests.test_isle import BIT, TEST_BAS, SentetikIsleme


def sentetik_bloklar(*satirlar):
    """Her satır (ts, base fee, next base fee, tip, oran) ve ardışık blok numarası."""
    return pa.table(
        dict(
            blok=range(100, 100 + len(satirlar)), ts=[s[0] for s in satirlar],
            base_fee=[s[1] for s in satirlar], next_base_fee=[s[2] for s in satirlar],
            tip_blok_p50=[s[3] for s in satirlar], gas_used_ratio=[s[4] for s in satirlar],
        ),
        schema=pa.schema([(ad, pa.float64() if ad == "gas_used_ratio" else pa.int64())
                          for ad in HEDEF_BLOK_ALANLARI]),
    )


class HedefTesti(unittest.TestCase):
    def test_bos_dakika_ve_bos_blok_degerleri_yalniz_gosterimde_tasinir(self):
        bloklar = sentetik_bloklar(
            (11, 100, 110, 2, 0.5),
            (311, 110, 120, 8, 0.5),
            (359, 120, 105, 0, 0),
            (419, 105, 92, 0, 0),
            (1799, 92, 90, 13, 0.5),
            (3059, 90, 80, 0, 0),
        )
        hedefler = hedefleri_kur(bloklar, (5, 15, 50), 0, 0, 7200, 12, 36)
        satir = next(s for s in hedefler.to_pylist() if s["t"] == 60)
        self.assertEqual(satir["hedef_dakika_bas_5"], 300)
        alanlar = (
            "hedef_base_fee", "hedef_tip_blok_p50", "hedef_eksik_bos_dakika", "hedef_eksik_tip_bos_blok",
            "gosterim_base_fee", "gosterim_tip",
        )
        self.assertEqual(tuple(satir[f"{ad}_5"] for ad in alanlar), (120, None, 0, 1, 120, 8))
        self.assertEqual(tuple(satir[f"{ad}_15"] for ad in alanlar), (None, None, 1, 0, 92, 8))
        self.assertEqual(tuple(satir[f"{ad}_50"] for ad in alanlar), (90, None, 0, 1, 90, 13))

    def test_bilinen_blok_yok_ve_gelecek_ilk_blok_tasinmaz(self):
        bloklar = sentetik_bloklar((371, 100, 101, 12, 1.0))
        hedefler = hedefleri_kur(bloklar, (5,), 0, 0, 720, 12, 36)
        ilk = hedefler.to_pylist()[0]
        self.assertEqual((ilk["gecmis_yok"], ilk["bilinen_blok"], ilk["hedef_eksik_bos_dakika_5"]), (1, None, 1))
        for alan in ("hedef_base_fee_5", "hedef_tip_blok_p50_5", "gosterim_base_fee_5", "gosterim_tip_5"):
            self.assertIsNone(ilk[alan])

    def test_sizinti_59_slotu_ve_t_sonrasi_bilgiler_modele_girmez(self):
        gecmis = ((11, 100, 99, 2, 0.5), (47, 99, 105, 3, 0.6))
        ilk = sentetik_bloklar(*gecmis, (59, 105, 111, 4, 0.9), (71, 111, 122, 5, 0.8))
        degisen = sentetik_bloklar(*gecmis, (59, 105, 1, 400, 0.1), (71, 1, 2, 500, 0.2))
        ts = dict(zip(ilk["blok"].to_pylist(), ilk["ts"].to_pylist(), strict=True))
        hedefler = hedefleri_kur(ilk, (5,), 0, 0, 720, 12, 36)
        satirlar = hedefler.to_pylist()
        self.assertIsNone(satirlar[0]["bilinen_blok"])
        self.assertEqual(satirlar[1]["bilinen_blok"], 101)
        for satir in satirlar:
            if not satir["gecmis_yok"]:
                self.assertLessEqual(ts[satir["bilinen_blok"]], satir["t"] - 12)
        girdiler = []
        for tablo in (ilk, degisen):
            diziler = blok_dizileri(tablo, HEDEF_BLOK_ALANLARI)
            blok, girdi = tahmin_girdisi(60, diziler, 12, 100)
            self.assertEqual(blok, 101)
            self.assertEqual(girdi.bilinen_ts, 47)
            self.assertEqual(girdi.gas_used_ratio, (0.5, 0.6))
            # 59 saniyeli blok tam 12 saniye sonra bilinir.
            self.assertEqual(tahmin_girdisi(70, diziler, 12, 1)[0], 101)
            self.assertEqual(tahmin_girdisi(71, diziler, 12, 1)[0], 102)
            girdiler.append(girdi)
        self.assertEqual(*girdiler)
        self.assertEqual(*(persistence(girdi, 5, "next_base_fee") for girdi in girdiler))
        self.assertEqual(*(mekanistik_yaklasik(girdi, 5, 2) for girdi in girdiler))
        with self.assertRaisesRegex(ValueError, "en az 12"):
            hedefleri_kur(ilk, (5,), 0, 0, 720, 1, 36)

    def test_donem_ayrimi_ve_testin_gelistirme_gecmisi(self):
        ornek = SentetikIsleme(self)
        for komut in (isle_main, main):
            kod, _, hata = ornek.cli(komut=komut)
            self.assertEqual(kod, 0, hata)
        # Geliştirme hedefleri test bloku tablosu henüz yokken üretildi.
        self.assertFalse((ornek.islenmis / "test" / "bloklar.parquet").exists())
        kod, _, hata = ornek.cli("test")
        self.assertEqual(kod, 0, hata)
        kod, ekran, hata = ornek.cli("test", komut=main)
        self.assertEqual(kod, 0, hata)
        self.assertRegex(ekran.strip(), r"^[a-z_]+=\d+( \| [a-z_0-9]+=\d+)*$")
        for alan in ("gecmis_yok", "bilgi_eski", "hedef_eksik_bos_dakika_5", "hedef_eksik_tip_bos_blok_5"):
            self.assertIn(f"{alan}=", ekran)
        gel = {s["t"]: s for s in ornek.tablo("hedefler").to_pylist()}
        test = {s["t"]: s for s in ornek.tablo("hedefler", "test").to_pylist()}
        for h in (5, 15, 50):
            ad = f"hedef_dakika_bas_{h}"
            sinir_ani = TEST_BAS - (h - 1) * 60
            onceki_an = sinir_ani - 60
            self.assertEqual(gel[onceki_an][ad], TEST_BAS - 60)
            self.assertEqual(test[sinir_ani][ad], TEST_BAS)
            self.assertIsNone(gel.get(sinir_ani, {}).get(ad))
            self.assertIsNone(test.get(onceki_an, {}).get(ad))
            self.assertTrue(all(s[ad] is None or s[ad] < TEST_BAS for s in gel.values()))
            self.assertTrue(all(s[ad] is None or TEST_BAS <= s[ad] < BIT for s in test.values()))

        ilk_test_ani = TEST_BAS - 49 * 60
        self.assertEqual(test[ilk_test_ani]["bilinen_blok"], ornek.tam.ilk + 4)
        self.assertEqual(test[TEST_BAS]["bilinen_blok"], ornek.tam.test_ilk - 2)
        self.assertIsNotNone(gel[ilk_test_ani]["hedef_dakika_bas_5"])
        self.assertTrue(all(deger is None for ad, deger in test[ilk_test_ani].items() if ad.endswith("_5")))
        meta = pq.read_metadata(ornek.islenmis / "test" / "hedefler.parquet")
        grup = meta.row_group(0)
        self.assertTrue(all(grup.column(j).statistics is None for j in range(grup.num_columns)))
