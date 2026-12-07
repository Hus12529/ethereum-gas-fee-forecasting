import unittest
from fractions import Fraction
from math import sqrt
from pathlib import Path
from statistics import NormalDist
from time import perf_counter
from unittest.mock import patch

import numpy as np
import yaml

from src.degerlendirme.belirsizlik import (
    alt_sinir, blok_baslangiclari, bootstrap_delta_skill, bootstrap_skill,
    dm_testi, holm, protokol_ayarlari_oku, saptanabilir_fark,
)


AYAR_YOLU = Path(__file__).resolve().parents[1] / "config" / "protokol.yaml"


class ProtokolAyarlariTesti(unittest.TestCase):
    def test_protokol_sabitleri_ve_kesir_bandi(self):
        okunan = protokol_ayarlari_oku(AYAR_YOLU)
        # Yeni bölümler (donemler, walk_forward, capa, ozellikler) kendi testlerinde denetlenir.
        self.assertTrue({"donemler", "walk_forward", "capa", "ozellikler"} <= okunan.keys())
        beklenen = {
            "seed": 42,
            "bootstrap": {"blok_dk": 1440, "duyarlilik_blok_dk": [2880, 4320],
                          "tekrar": 10000, "alfa": 0.05},
            "pratik_esik": 0.01,
            "dm_bant_dk": 1440,
            "guc": 0.80,
            "aralik_kuantilleri": [0.1, 0.9],
            "yon_bandi": Fraction(1, 20),
            "sicrama": {"pencere_dk": 360, "en_az_gecerli_dk": 180, "kat": 3,
                        "mutlak_artis_wei": 100_000_000, "birlestir_dk": 10},
        }
        self.assertEqual({alan: okunan[alan] for alan in beklenen}, beklenen)

    def test_eksik_ve_yanlis_turde_ayarlar(self):
        metin = AYAR_YOLU.read_text(encoding="utf-8")
        for bolum, alan, deger in ((None, "seed", True), (None, "sicrama", []),
                                   (None, "yon_bandi", 0.05), (None, "yon_bandi", "1/0"),
                                   (None, "aralik_kuantilleri", ["0.1", 0.9]),
                                   ("bootstrap", "duyarlilik_blok_dk", [2880, "4320"]),
                                   ("bootstrap", "tekrar", None),
                                   ("sicrama", "kat", "3")):
            with self.subTest(bolum=bolum, alan=alan, deger=deger):
                ayarlar = yaml.safe_load(metin)
                konum = ayarlar[bolum] if bolum else ayarlar
                if deger is None:
                    del konum[alan]
                else:
                    konum[alan] = deger
                with patch.object(Path, "read_text", return_value=yaml.safe_dump(ayarlar)):
                    with self.assertRaises(ValueError):
                        protokol_ayarlari_oku(AYAR_YOLU)


class BootstrapTesti(unittest.TestCase):
    def test_blok_baslangiclari_tekrarlanabilir_ve_aralikta(self):
        sonuc = blok_baslangiclari(n=11, blok=4, tekrar=200, seed=42)
        self.assertEqual(sonuc.shape, (200, 3))
        self.assertTrue(np.issubdtype(sonuc.dtype, np.integer))
        self.assertEqual((sonuc.min(), sonuc.max()), (0, 7))
        np.testing.assert_array_equal(sonuc, blok_baslangiclari(11, 4, 200, 42))
        np.testing.assert_array_equal(blok_baslangiclari(11, 11, 2, 42), [[0], [0]])
        with self.assertRaises(ValueError):
            blok_baslangiclari(11, 12, 2, 42)

    def test_sabit_hatalar_tek_deger_ve_skill(self):
        p, r, h = (np.full(12, hata) for hata in (8.0, 7.0, 3.0))
        gecerli = np.ones(12, dtype=bool)
        secim = blok_baslangiclari(12, 5, 9, 17)
        dagilim, nan_sayisi = bootstrap_delta_skill(p, r, h, gecerli, secim, 5)
        np.testing.assert_array_equal(dagilim, np.full(9, 0.5))
        self.assertEqual(nan_sayisi, 0)
        skill, nan_sayisi = bootstrap_skill(p, h, gecerli, secim, 5)
        np.testing.assert_array_equal(skill, np.full(9, 0.625))
        self.assertEqual(nan_sayisi, 0)

    def test_son_blok_yalniz_ilk_500_dakikayi_kullanir(self):
        p = r = np.ones(2500)
        h = np.zeros(2500)
        h[1500:2000] = 2
        h[2000:] = 10
        dagilim, nan_sayisi = bootstrap_delta_skill(
            p, r, h, np.ones(2500, dtype=bool), [[0, 0, 1500]], 1000,
        )
        np.testing.assert_array_equal(dagilim, [0.6])
        self.assertEqual(nan_sayisi, 0)

    def test_vektorlu_hesap_saf_python_ile_ayni(self):
        p = [3, float("nan"), 7, 0, 2, 1, 8]
        r = [5, float("nan"), 8, 2, 3, 4, 10]
        h = [3, float("nan"), 10, 1, 2, 3, 5]
        gecerli = [True, False, True, True, True, True, True]
        secim = [[0, 2, 1], [3, 4, 0], [4, 4, 4]]
        blok = 3
        beklenen = []
        for baslangiclar in secim:
            dakikalar = [i for b in baslangiclar for i in range(b, b + blok)][:len(p)]
            gecerli_dakikalar = [i for i in dakikalar if gecerli[i]]
            payda, referans, hibrit = (sum(hata[i] for i in gecerli_dakikalar)
                                       for hata in (p, r, h))
            beklenen.append((referans - hibrit) / payda)
        dagilim, nan_sayisi = bootstrap_delta_skill(p, r, h, gecerli, secim, blok)
        np.testing.assert_array_equal(dagilim, beklenen)
        self.assertEqual(nan_sayisi, 0)

    def test_gecerli_dakika_yoksa_veya_payda_sifirsa_nan(self):
        p = [float("nan"), float("nan"), 0, 5]
        r = h = [float("nan"), float("nan"), 1, 2]
        dagilim, nan_sayisi = bootstrap_delta_skill(
            p, r, h, [False, False, True, True], [[0, 0], [1, 1], [2, 2]], 2,
        )
        np.testing.assert_array_equal(dagilim, [np.nan, np.nan, 0.0])
        self.assertEqual(nan_sayisi, 2)

    def test_alt_sinir_nan_atip_kuantil_hesaplar(self):
        self.assertAlmostEqual(alt_sinir([np.nan, 0.0, 10.0, 20.0], 0.05), 1.0)
        with self.assertRaises(ValueError):
            alt_sinir([np.nan, np.nan], 0.05)


class DigerBelirsizlikTesti(unittest.TestCase):
    def test_dm_bartlett_hesabi_saf_python_ile_ayni(self):
        r, h = [7, 3, 4, 9, 2, 8], [3, 4, 1, 4, 3, 5]
        fark = [a - b for a, b in zip(r, h)]
        n = len(fark)
        ortalama = sum(fark) / n
        merkezli = [x - ortalama for x in fark]
        kovaryans = [sum(merkezli[i] * merkezli[i - k] for i in range(k, n)) / n
                     for k in range(3)]
        varyans = kovaryans[0] + 2 * (2 / 3 * kovaryans[1] + 1 / 3 * kovaryans[2])
        istatistik = ortalama / sqrt(varyans / n)
        sonuc = dm_testi(r, h, 2)
        self.assertAlmostEqual(sonuc["ortalama_fark"], ortalama)
        self.assertAlmostEqual(sonuc["istatistik"], istatistik)
        self.assertAlmostEqual(sonuc["p_tek_yonlu"], 1 - NormalDist().cdf(istatistik))
        self.assertGreater(dm_testi(h, r, 2)["p_tek_yonlu"], 0.5)

    def test_dm_eksik_dakikalarda_gercek_dakika_gecikmesi(self):
        # D1 bulgu 3: [0, 1, 5, 6] dakikalarında 1 dakikalık bant yalnız (0,1) ve (5,6)
        # çiftlerini kullanmalı; (1,5) çifti 4 dakika uzakta olduğu için girmemeli.
        r, h, dakika = [5.0, 1.0, 3.0, 6.0], [0.0, 0.0, 0.0, 0.0], [0, 1, 5, 6]
        n = 4
        ortalama = sum(r) / n
        m = [x - ortalama for x in r]
        g0 = sum(x * x for x in m) / n
        g1 = (m[1] * m[0] + m[3] * m[2]) / n
        istatistik = ortalama / sqrt((g0 + 2 * 0.5 * g1) / n)
        self.assertAlmostEqual(dm_testi(r, h, 1, dakika=dakika)["istatistik"], istatistik)
        # Boşluksuz dakikalarda eski sonuçla aynı; boşluk yok sayılınca farklı.
        self.assertAlmostEqual(dm_testi(r, h, 1, dakika=[3, 4, 5, 6])["istatistik"],
                               dm_testi(r, h, 1)["istatistik"])
        self.assertNotAlmostEqual(dm_testi(r, h, 1)["istatistik"], istatistik)
        with self.assertRaises(ValueError):
            dm_testi(r, h, 1, dakika=[0, 1, 1, 2])

    def test_dm_yetersiz_gozlem_ve_sifir_varyans(self):
        with self.assertRaises(ValueError):
            dm_testi([1, 2], [0, 0], 2)
        with self.assertRaises(ValueError):
            dm_testi([0.1] * 6, [0.0] * 6, 2)

    def test_saptanabilir_fark(self):
        self.assertAlmostEqual(saptanabilir_fark(1, 0.05, 0.8), 2.486, places=3)

    def test_holm_ilk_reddedilemeyende_durur_ve_girdi_sirasini_korur(self):
        self.assertEqual(holm([0.03, 0.01, 0.04, 0.001], 0.05), [False, True, False, True])
        self.assertEqual(holm([0.05, 0.025], 0.05), [True, True])


def zamanlama():
    """Sentetik protokol boyutlarında iki hesabı ölçer."""
    ayarlar = protokol_ayarlari_oku(AYAR_YOLU)
    bootstrap = ayarlar["bootstrap"]
    uretec = np.random.default_rng(ayarlar["seed"])
    n = 80640
    p, r, h = uretec.uniform(0, 10, size=(3, n))
    gecerli = uretec.random(n) < 0.99
    secim = blok_baslangiclari(n, bootstrap["blok_dk"], bootstrap["tekrar"], ayarlar["seed"])
    bas = perf_counter()
    bootstrap_delta_skill(p, r, h, gecerli, secim, bootstrap["blok_dk"])
    bootstrap_sure = perf_counter() - bas

    t = 80000
    bas = perf_counter()
    dm_testi(r[:t], h[:t], ayarlar["dm_bant_dk"])
    return bootstrap_sure, perf_counter() - bas
