import unittest
from datetime import datetime, timezone

from src.hedef import (
    HEDEF_BLOK_ALANLARI, bilinen_indeksler, bilinen_pencere, blok_dizileri, hedefleri_kur,
)
from src.modeller.temel import TAHMIN_BASE_FEE, persistence
from src.temel_calistir import tahmin_girdisi
from tests.test_hedef import sentetik_bloklar


def utc(*alanlar):
    return int(datetime(*alanlar, tzinfo=timezone.utc).timestamp())


VERI_BAS = utc(2025, 12, 1)
TEST_BAS = utc(2026, 10, 6)
VERI_BIT = utc(2026, 12, 1)


def oglen(saat, dakika, saniye=0):
    return utc(2025, 12, 1, saat, dakika, saniye)


def slot_bloklari(*zamanlar):
    return sentetik_bloklar(*((ts, 100, 100, 4, 0.5) for ts in zamanlar))


def hedef_satiri(bloklar, t, h=5, *, bas=oglen(12, 0), bit=oglen(13, 0), eski_esik=36, gecikme_sn=12):
    hedefler = hedefleri_kur(bloklar, (h,), bas, bas, bit, gecikme_sn, eski_esik)
    return next(satir for satir in hedefler.to_pylist() if satir["t"] == t)


class SozlesmeOrnekleriTesti(unittest.TestCase):
    def test_o1_47_saniyedeki_blok_bilinen_son_blok(self):
        zamanlar = [oglen(11, 59, 47), oglen(11, 59, 59),
                    *(oglen(12, 0, sn) for sn in (11, 23, 35, 47, 59)), oglen(12, 1, 11)]
        t = oglen(12, 1)
        self.assertEqual(t - 12, oglen(12, 0, 48))
        son = bilinen_indeksler(zamanlar, t, 12)
        self.assertEqual(zamanlar[son], oglen(12, 0, 47))
        self.assertEqual(t - zamanlar[son], 13)
        bas, bit = bilinen_pencere(zamanlar, t, 12, 60)
        self.assertEqual((bas, bit), (1, 6))
        self.assertEqual(zamanlar[bas:bit], [oglen(11, 59, 59), *(oglen(12, 0, sn) for sn in (11, 23, 35, 47))])

    def test_o1_59_saniyedeki_blok_ilk_kez_12_02de_bilinir(self):
        zamanlar = [oglen(12, 0, 47), oglen(12, 0, 59)]
        self.assertEqual(bilinen_indeksler(zamanlar, oglen(12, 1), 12), 0)
        self.assertEqual(bilinen_indeksler(zamanlar, oglen(12, 2), 12), 1)

    def test_bilinen_pencerenin_sol_ucu_haric_sag_ucu_dahil(self):
        t = oglen(12, 1)
        zamanlar = [oglen(11, 59, 48), oglen(12, 0, 23), oglen(12, 0, 48), oglen(12, 0, 59)]
        self.assertEqual(bilinen_pencere(zamanlar, t, 12, 60), (1, 3))

    def o2_hedefini_dogrula(self, h, bas, bit, blok_ts, etiket_ts):
        bloklar = slot_bloklari(oglen(12, 0, 47), bas + 11, blok_ts, bit + 11)
        satir = hedef_satiri(bloklar, oglen(12, 1), h)
        self.assertEqual(satir[f"hedef_dakika_bas_{h}"], bas)
        self.assertEqual(satir[f"hedef_dakika_bas_{h}"] + 60, bit)
        hedef_blok = satir[f"hedef_blok_{h}"]
        self.assertEqual(hedef_blok, bloklar["blok"][2].as_py())
        self.assertEqual(satir[f"etiket_zamani_{h}"], etiket_ts)

    def test_o2_bes_dakika(self):
        self.o2_hedefini_dogrula(5, oglen(12, 5), oglen(12, 6), oglen(12, 5, 59), oglen(12, 6, 12))

    def test_o2_on_bes_dakika(self):
        self.o2_hedefini_dogrula(15, oglen(12, 15), oglen(12, 16), oglen(12, 15, 59), oglen(12, 16, 12))

    def test_o2_elli_dakika(self):
        self.o2_hedefini_dogrula(50, oglen(12, 50), oglen(12, 51), oglen(12, 50, 59), oglen(12, 51, 12))

    def test_o2_son_blok_47_slotunda(self):
        bloklar = slot_bloklari(oglen(12, 5, 11), oglen(12, 5, 47), oglen(12, 6, 11))
        satir = hedef_satiri(bloklar, oglen(12, 1))
        self.assertEqual(satir["hedef_blok_5"], bloklar["blok"][1].as_py())
        self.assertEqual(satir["etiket_zamani_5"], oglen(12, 6, 12))

    def test_o2_son_blok_11_slotunda(self):
        bloklar = slot_bloklari(oglen(12, 4, 59), oglen(12, 5, 11), oglen(12, 6, 11))
        satir = hedef_satiri(bloklar, oglen(12, 1))
        self.assertEqual(satir["hedef_blok_5"], bloklar["blok"][1].as_py())
        self.assertEqual(satir["etiket_zamani_5"], oglen(12, 6, 12))

    def test_o2_bos_dakikada_etiket_yok(self):
        bloklar = slot_bloklari(oglen(12, 4, 59), oglen(12, 6, 11))
        satir = hedef_satiri(bloklar, oglen(12, 1))
        self.assertIsNone(satir["hedef_blok_5"])
        self.assertIsNone(satir["etiket_zamani_5"])

    def test_o2_etiket_zamani_gecikme_parametresini_kullanir(self):
        bloklar = slot_bloklari(oglen(12, 5, 47))
        satir = hedef_satiri(bloklar, oglen(12, 1), gecikme_sn=24)
        self.assertEqual(satir["etiket_zamani_5"], oglen(12, 6, 24))

    def o3_hedefi(self, *hedef_bloklari):
        bloklar = sentetik_bloklar(
            (oglen(12, 0, 47), 90, 100, 2, 0.75),
            (oglen(12, 4, 47), 100, 110, 8, 0.75),
            (oglen(12, 4, 59), 110, 96, 0, 0.0),
            *hedef_bloklari, (oglen(12, 6, 11), 100, 100, 9, 0.5),
        )
        return hedef_satiri(bloklar, oglen(12, 1))

    def o3_degerlerini_dogrula(self, satir, base_fee, tip, bos_dakika, bos_blok, gosterim_fee, gosterim_tip):
        self.assertEqual(satir["hedef_dakika_bas_5"], oglen(12, 5))
        self.assertEqual(satir["hedef_base_fee_5"], base_fee)
        self.assertEqual(satir["hedef_tip_blok_p50_5"], tip)
        self.assertEqual(satir["hedef_eksik_bos_dakika_5"], bos_dakika)
        self.assertEqual(satir["hedef_eksik_tip_bos_blok_5"], bos_blok)
        self.assertEqual(satir["gosterim_base_fee_5"], gosterim_fee)
        self.assertEqual(satir["gosterim_tip_5"], gosterim_tip)

    def test_o3_hedef_dakika_bos(self):
        satir = self.o3_hedefi()
        self.o3_degerlerini_dogrula(satir, None, None, 1, 0, 96, 8)
        self.assertIsNone(satir["hedef_blok_5"])
        self.assertIsNone(satir["etiket_zamani_5"])

    def test_o3_hedef_blok_bos(self):
        satir = self.o3_hedefi((oglen(12, 5, 59), 96, 84, 0, 0.0))
        self.o3_degerlerini_dogrula(satir, 96, None, 0, 1, 96, 8)
        self.assertEqual(satir["hedef_blok_5"], 103)
        self.assertEqual(satir["etiket_zamani_5"], oglen(12, 6, 12))

    def test_o3_dolu_blokta_sifir_tip_gecerli(self):
        satir = self.o3_hedefi((oglen(12, 5, 59), 96, 96, 0, 0.5))
        self.o3_degerlerini_dogrula(satir, 96, 0, 0, 0, 96, 0)

    def test_o3_59_slotu_kacinca_47_slotu_hedef(self):
        satir = self.o3_hedefi((oglen(12, 5, 47), 96, 101, 7, 0.75))
        self.o3_degerlerini_dogrula(satir, 96, 7, 0, 0, 96, 7)
        self.assertEqual(satir["hedef_blok_5"], 103)
        self.assertEqual(satir["etiket_zamani_5"], oglen(12, 6, 12))

    def o4_donemini_dogrula(self, t, h, bas, bit, beklenen_donem):
        ilk = utc(2026, 10, 5, 23)
        bloklar = slot_bloklari(utc(2026, 10, 5, 23, 54, 47), bas + 59)
        for donem, donem_bas, donem_bit in (
            ("gelistirme", ilk, TEST_BAS), ("test", TEST_BAS, utc(2026, 10, 6, 1)),
        ):
            hedefler = hedefleri_kur(bloklar, (5, 15, 50), ilk, donem_bas, donem_bit, 12, 36)
            satir = next((s for s in hedefler.to_pylist() if s["t"] == t), {})
            if donem == beklenen_donem:
                dakika_bas = satir[f"hedef_dakika_bas_{h}"]
                self.assertEqual((dakika_bas, dakika_bas + 60), (bas, bit))
                self.assertEqual(satir[f"hedef_blok_{h}"], 101)
            else:
                self.assertIsNone(satir.get(f"hedef_dakika_bas_{h}"))
                for ad, deger in satir.items():
                    if ad.endswith(f"_{h}"):
                        self.assertIsNone(deger, ad)

    def test_o4_23_55_bes_dakika_gelistirme(self):
        self.o4_donemini_dogrula(utc(2026, 10, 5, 23, 55), 5, utc(2026, 10, 5, 23, 59), TEST_BAS, "gelistirme")

    def test_o4_23_55_on_bes_dakika_test(self):
        self.o4_donemini_dogrula(utc(2026, 10, 5, 23, 55), 15, utc(2026, 10, 6, 0, 9),
                               utc(2026, 10, 6, 0, 10), "test")

    def test_o4_test_baslangici_teste_dahil_gelistirmeye_haric(self):
        self.o4_donemini_dogrula(utc(2026, 10, 5, 23, 56), 5, TEST_BAS, utc(2026, 10, 6, 0, 1), "test")

    def test_o4_gelistirme_baslangici_dahil(self):
        bloklar = slot_bloklari(VERI_BAS - 1, VERI_BAS + 59)
        hedefler = hedefleri_kur(bloklar, (5,), VERI_BAS - 5 * 60, VERI_BAS, VERI_BAS + 60, 12, 36)
        self.assertEqual(hedefler["hedef_dakika_bas_5"].to_pylist(), [VERI_BAS])
        self.assertEqual(hedefler["hedef_blok_5"].to_pylist(), [101])

    def test_o4_son_test_dakikasi_dahil_bitis_haric(self):
        bloklar = slot_bloklari(utc(2026, 11, 30, 23, 59, 59))
        hedefler = hedefleri_kur(bloklar, (5,), VERI_BAS, TEST_BAS, VERI_BIT, 12, 36)
        self.assertEqual(hedefler["t"][-1].as_py(), utc(2026, 11, 30, 23, 55))
        self.assertEqual(hedefler["hedef_dakika_bas_5"][-1].as_py(), VERI_BIT - 60)
        self.assertEqual(hedefler["hedef_blok_5"][-1].as_py(), 100)
        self.assertEqual(hedefler["etiket_zamani_5"][-1].as_py(), utc(2026, 12, 1, 0, 0, 12))

    def test_o5_veri_donemi_basinda_gecmis_yok(self):
        bloklar = slot_bloklari(oglen(0, 0, 11))
        satir = hedef_satiri(bloklar, VERI_BAS, bas=VERI_BAS)
        self.assertEqual(satir["gecmis_yok"], 1)
        self.assertIsNone(satir["bilinen_blok"])
        self.assertIsNone(satir["bilgi_yasi_sn"])
        self.assertEqual(satir["bilgi_eski"], 0)

    def test_o5_00_01de_47_saniyeye_kadar_gecmis_var(self):
        zamanlar = [oglen(0, 0, sn) for sn in (11, 23, 35, 47, 59)]
        t = oglen(0, 1)
        self.assertEqual(t - 12, oglen(0, 0, 48))
        self.assertEqual(zamanlar[:bilinen_indeksler(zamanlar, t, 12) + 1], zamanlar[:4])
        satir = hedef_satiri(slot_bloklari(*zamanlar), t, bas=VERI_BAS)
        self.assertEqual((satir["bilinen_blok"], satir["gecmis_yok"], satir["bilgi_yasi_sn"]), (103, 0, 13))

    def test_o5_37_saniyelik_bilgi_eski_ve_tahmin_var(self):
        bloklar = slot_bloklari(oglen(12, 0, 11), oglen(12, 0, 23), oglen(12, 1, 11))
        t = oglen(12, 1)
        satir = hedef_satiri(bloklar, t)
        self.assertEqual((satir["bilinen_blok"], satir["bilgi_yasi_sn"], satir["bilgi_eski"]), (101, 37, 1))
        self.assertEqual(satir["gecmis_yok"], 0)
        self.assertEqual(hedef_satiri(bloklar, t, eski_esik=37)["bilgi_eski"], 0)
        self.assertEqual(hedef_satiri(bloklar, t, eski_esik=10**25)["bilgi_eski"], 0)
        _, girdi = tahmin_girdisi(t, blok_dizileri(bloklar, HEDEF_BLOK_ALANLARI), 12, 1)
        self.assertEqual(girdi.bilinen_ts, oglen(12, 0, 23))
        self.assertEqual(persistence(girdi, 5, "son_base_fee")[TAHMIN_BASE_FEE], 100)
