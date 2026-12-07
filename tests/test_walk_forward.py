import unittest
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pyarrow as pa
import yaml

from src.walk_forward import (
    GUN_SN, PROTOKOL_YOLU, bolum_etiketi, bolum_ozeti, egitim_anlari, egitim_maskesi, erken_durdurma_bolumu,
    gerekli_egitim_anlari, pazartesi_tabani, sizinti_kontrol, test_kilidi, wf_ayarlari_oku,
)


def utc(gun, saat="00:00:00"):
    return int(datetime.fromisoformat(f"{gun}T{saat}Z").timestamp())


class WalkForwardTesti(unittest.TestCase):
    def setUp(self):
        self.ayarlar = wf_ayarlari_oku(PROTOKOL_YOLU)

    def test_pazartesi_tabani_utc_ve_tam_sinir(self):
        gunler = [utc(gun) for gun in ("2025-12-01", "2026-02-23", "2026-10-05")]
        np.testing.assert_array_equal(pazartesi_tabani(gunler), gunler)
        pazar = utc("2026-02-22", "23:59:00")
        sali = utc("2026-02-24", "10:30:00")
        np.testing.assert_array_equal(
            pazartesi_tabani([pazar, gunler[1], sali]),
            [utc("2026-02-16"), gunler[1], gunler[1]],
        )

    def test_dogrulamanin_33_pazartesisi_ve_yari_acik_sinir(self):
        pazartesiler = egitim_anlari(self.ayarlar.dogrulama_bas, self.ayarlar.test_bas)
        self.assertEqual(len(pazartesiler), 33)
        self.assertEqual(pazartesiler[0], utc("2026-02-23"))
        self.assertEqual(pazartesiler[-1], utc("2026-10-05"))
        self.assertEqual(egitim_anlari(pazartesiler[0] + 1, pazartesiler[1]), [])
        self.assertEqual(egitim_anlari(pazartesiler[0] + 1, pazartesiler[1] + 1), pazartesiler[1:2])

    def test_50_dakika_dogrulamasinin_gerekli_34_pazartesisi(self):
        hedef = np.arange(self.ayarlar.dogrulama_bas, self.ayarlar.test_bas, 60)
        t = hedef - 49 * 60
        haftalar = gerekli_egitim_anlari(t)
        self.assertEqual(haftalar, [utc("2026-02-16"), *egitim_anlari(utc("2026-02-23"), utc("2026-10-06"))])
        self.assertEqual(len(haftalar), 34)
        self.assertEqual(haftalar[-1], utc("2026-10-05"))
        self.assertEqual(gerekli_egitim_anlari([t[-1], t[0], t[-1]]), [haftalar[0], haftalar[-1]])
        ozet = bolum_ozeti(t, hedef, self.ayarlar)
        self.assertEqual(ozet["dogrulama_basindan_once_egitim"], 49)
        self.assertEqual(ozet["ayar"] + ozet["dogrulama_kalan"], 225 * 1440)
        self.assertEqual(ozet["isinma"] + ozet["test"] + ozet["disarida"], 0)

    def test_egitim_maskesi_alt_sinir_etiket_ve_null_turleri(self):
        T = utc("2026-02-23")
        bas = T - 84 * GUN_SN
        t = [bas, bas - 60, bas + 60, bas + 120, bas + 180, bas + 240]
        gecerli = [True, True, True, True, False, True]
        etiket = [T, T, T + 1, None, T - 1, T - 1]
        for sutun in (
            pa.array(etiket, type=pa.int64()), pa.chunked_array([etiket[:3], etiket[3:]], type=pa.int64()),
            np.array([T, T, T + 1, np.nan, T - 1, T - 1]),
            np.ma.array([T, T, T + 1, T, T - 1, T - 1], mask=[0, 0, 0, 1, 0, 0]),
            np.asarray(etiket, dtype=object),
        ):
            with self.subTest(tur=type(sutun)):
                self.assertEqual(egitim_maskesi(t, sutun, gecerli, T, self.ayarlar).tolist(),
                                 [True, False, False, False, False, True])
        self.assertFalse(egitim_maskesi([bas], pa.nulls(1), [True], T, self.ayarlar)[0])

    def test_50_dakika_etiketi_en_erken_hedef_bitisinden_sonra_bilinir(self):
        T = utc("2026-02-23")
        t = np.arange(T - 60 * 60, T, 60)
        etiket = t + 50 * 60 + 12
        gecerli = egitim_maskesi(t, etiket, np.ones(len(t), dtype=bool), T, self.ayarlar)
        self.assertLessEqual(t[gecerli][-1], T - 50 * 60 - 12)
        self.assertEqual(t[gecerli][-1], T - 51 * 60)

    def test_erken_durdurma_son_yedi_gun(self):
        T = utc("2026-02-23")
        sinir = T - 7 * GUN_SN
        egitim, erken = erken_durdurma_bolumu([sinir - 60, sinir, sinir + 60], T, self.ayarlar)
        self.assertEqual(egitim.tolist(), [True, False, False])
        self.assertEqual(erken.tolist(), [False, True, True])

    def test_sizinti_kontrolu_ve_test_kilidi(self):
        T = utc("2026-10-05")
        bas = T - 84 * GUN_SN
        sizinti_kontrol([bas], [T], T, self.ayarlar)
        for t, etiket in ((bas - 60, [T]), (bas, [T + 1]), (bas, pa.array([None], type=pa.int64())),
                          (bas, [np.nan])):
            with self.subTest(t=t, etiket=etiket), self.assertRaises(ValueError):
                sizinti_kontrol([t], etiket, T, self.ayarlar)
        test_kilidi([T], self.ayarlar, test_acik=False)
        with self.assertRaisesRegex(ValueError, "Test kilitli"):
            test_kilidi([T, utc("2026-10-12")], self.ayarlar, test_acik=False)
        test_kilidi([utc("2026-10-12")], self.ayarlar, test_acik=True)

    def test_bolum_sinirlari_ve_sozlesme_ornek_4(self):
        a = self.ayarlar
        hedef = [a.veri_bas - 60, a.veri_bas, a.dogrulama_bas - 60, a.dogrulama_bas, a.ayar_bit - 60,
                 a.ayar_bit, a.test_bas - 60, a.test_bas, a.test_bit - 60, a.test_bit]
        self.assertEqual(bolum_etiketi(hedef, a).tolist(), [
            "disarida", "isinma", "isinma", "ayar", "ayar", "dogrulama_kalan", "dogrulama_kalan",
            "test", "test", "disarida",
        ])
        t = utc("2026-10-05", "23:55:00")
        hedef = [t + 4 * 60, t + 14 * 60, t + 60 + 4 * 60]
        self.assertEqual(bolum_etiketi(hedef, a).tolist(), ["dogrulama_kalan", "test", "test"])

    def test_protokol_ve_isleme_test_baslangici_uyumlu(self):
        isleme = yaml.safe_load((PROTOKOL_YOLU.parent / "isleme.yaml").read_text(encoding="utf-8"))
        self.assertEqual(self.ayarlar.test_bas, int(datetime.fromisoformat(isleme["test_baslangic_utc"]).timestamp()))
        self.assertEqual(self.ayarlar.egitim_haftagunu, 0)
        self.assertEqual(str(self.ayarlar.c_gwei), "1/1000")

    def test_eksik_alan_yanlis_tur_zaman_ve_sira_hata_verir(self):
        ayarlar = yaml.safe_load(PROTOKOL_YOLU.read_text(encoding="utf-8"))
        degisimler = (
            ("donemler", "test_bas_utc", None),
            ("donemler", "test_bas_utc", "2025-12-02T00:00:00Z"),
            ("donemler", "test_bas_utc", "2026-10-06T00:00:01Z"),
            ("donemler", "test_bas_utc", "2026-10-06T00:00:00+03:00"),
            ("donemler", "test_bas_utc", "2026-10-06T00:00:00"),
            ("walk_forward", "egitim_haftagunu", True),
            ("walk_forward", "pencere_gun", "84"),
            ("capa", "beta_sayisi", 4.0),
            ("ozellikler", "c_gwei", 0.001),
            ("ozellikler", "oynaklik_dk", [5, False]),
        )
        with TemporaryDirectory() as klasor:
            yol = Path(klasor) / "protokol.yaml"
            for bolum, ad, deger in degisimler:
                with self.subTest(bolum=bolum, ad=ad, deger=deger):
                    bozuk = deepcopy(ayarlar)
                    if deger is None:
                        del bozuk[bolum][ad]
                    else:
                        bozuk[bolum][ad] = deger
                    yol.write_text(yaml.safe_dump(bozuk), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        wf_ayarlari_oku(yol)
