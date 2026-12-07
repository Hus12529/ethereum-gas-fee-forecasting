import unittest

from src.veri.zaman_cikar import ZamanHatasi, gas_limit_yaklasik, zaman_damgalari


def basliklar(zamanlar, bloklar, limitler=None):
    return [{"number": hex(blok), "timestamp": hex(zamanlar[blok]),
             "gasLimit": hex(limitler[blok]) if limitler else "0x64"} for blok in bloklar]


class ZamanCikarTesti(unittest.TestCase):
    def test_kacan_slot_yoksa_iki_uc_yeterli_ve_tek_blok(self):
        zamanlar = {i: 100 + 12 * i for i in range(5, 9)}
        self.assertEqual(zaman_damgalari(5, 8, basliklar(zamanlar, [8, 5])), zamanlar)
        self.assertEqual(zaman_damgalari(5, 5, basliklar(zamanlar, [5])), {5: zamanlar[5]})

    def test_tek_coklu_ve_ardisik_kacan_slotlar(self):
        vakalar = [
            ([1, 1, 2, 1, 1, 1], [0, 2, 3, 6]),
            ([1, 2, 1, 1, 2, 1], [0, 1, 2, 4, 5, 6]),
            ([1, 1, 4, 3, 1, 1], [0, 2, 3, 4, 6]),
        ]
        for slotlar, ornekler in vakalar:
            with self.subTest(slotlar=slotlar):
                zamanlar = {0: 100}
                for blok, slot in enumerate(slotlar, 1):
                    zamanlar[blok] = zamanlar[blok - 1] + 12 * slot
                self.assertEqual(zaman_damgalari(0, 6, basliklar(zamanlar, ornekler)), zamanlar)

    def test_eksik_ornek_zaman_tahmini_yapmaz(self):
        ts = {0: 100, 1: 124, 2: 136}
        with self.assertRaisesRegex(ZamanHatasi, "ara örnek eksik"):
            zaman_damgalari(0, 2, basliklar(ts, [0, 2]))
        with self.assertRaisesRegex(ZamanHatasi, "son örnek başlık eksik"):
            zaman_damgalari(0, 2, basliklar(ts, [0, 1]))

    def test_gecersiz_zaman_farki_ve_tekrarli_baslik_reddedilir(self):
        ts = {0: 100, 1: 112, 2: 124}
        for fark in (0, 10, 13):
            with self.subTest(fark=fark), self.assertRaisesRegex(ZamanHatasi, "slot"):
                zaman_damgalari(0, 1, basliklar({0: 100, 1: 100 + fark}, [0, 1]))
        with self.assertRaisesRegex(ZamanHatasi, "tekrarlı"):
            zaman_damgalari(0, 2, basliklar(ts, [0, 0, 2]))

    def test_gas_limit_onceki_ornekten_tasinir_ve_bayraklanir(self):
        ornekler = basliklar({5: 100, 7: 124, 8: 136}, [8, 5, 7], {5: 100, 7: 120, 8: 110})
        self.assertEqual(gas_limit_yaklasik(5, 9, ornekler), {
            5: (100, True), 6: (100, False), 7: (120, True), 8: (110, True), 9: (110, False),
        })
        with self.assertRaisesRegex(ZamanHatasi, "ilk örnek"):
            gas_limit_yaklasik(4, 9, ornekler)
