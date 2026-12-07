import csv
import io
import math
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from statistics import median, pstdev
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from src.hedef import main as hedef_main
from src.modeller.capalar import haftalik_betalar
from src.ozellikler import main, ozellikleri_kur
from src.veri.isle import BLOK_SEMA, main as isle_main
from src.walk_forward import PROTOKOL_YOLU, gerekli_egitim_anlari, pazartesi_tabani, wf_ayarlari_oku
from tests.test_hedef import sentetik_bloklar
from tests.test_isle import BAS, BIT, TEST_BAS, SentetikIsleme
from tests.test_walk_forward import utc


UFUKLAR = (5, 15, 50)
GWEI = 10**9


def rastgele_bloklar(ts):
    rng = np.random.default_rng(42)
    n = len(ts)
    return pa.table({
        "blok": np.arange(100, 100 + n), "ts": ts,
        "base_fee": rng.integers(1, 10 * GWEI, n), "next_base_fee": rng.integers(1, 10 * GWEI, n),
        "gas_used_ratio": rng.choice([0, 0.15, 0.3, 0.5, 0.7, 0.95, 1], n),
        **{f"tip_blok_p{p}": rng.integers(0, GWEI, n) for p in (10, 25, 50, 75, 90)},
        "blob_base_fee": rng.integers(1, GWEI, n), "blob_gas_used_ratio": rng.random(n),
        "gas_limit": rng.integers(1, 100, n), "gas_limit_kesin": rng.choice([True, False], n),
    }, schema=BLOK_SEMA)


def saf_ozellik(satirlar, t, betalar, gecikme, ayarlar):
    """Bir dakika için, doğrudan pencere taramasıyla bağımsız Python hesabı."""
    k = t - gecikme
    gecmis = [b for b in satirlar if b["ts"] <= k]
    son = gecmis[-1] if gecmis else None
    dolu = [b for b in gecmis if b["gas_used_ratio"] > 0]
    sonuc = {"t": t, "bilinen_blok": son["blok"] if son else None}
    P = son["base_fee"] if son else None
    A = son["next_base_fee"] if son else None
    c = float(ayarlar.c_gwei)
    sonuc["log_P"] = math.log(P / GWEI) if son else math.nan
    sonuc["log_A_P"] = math.log(A / P) if son else math.nan
    sonuc["bilgi_yasi_sn"] = t - son["ts"] if son else None
    sonuc["log_tip_son"] = math.log(dolu[-1]["tip_blok_p50"] / GWEI + c) if dolu else math.nan
    for w in ayarlar.degisim_dk:
        eski = [b for b in gecmis if b["ts"] <= k - w * 60]
        sonuc[f"log_degisim_{w}dk"] = math.log(P / eski[-1]["base_fee"]) if eski else math.nan
    for w in ayarlar.oynaklik_dk:
        loglar = [math.log(b["base_fee"] / GWEI) for b in gecmis if k - w * 60 < b["ts"]]
        farklar = [b - a for a, b in zip(loglar, loglar[1:])]
        sonuc[f"oynaklik_{w}dk"] = pstdev(farklar) if len(farklar) >= 2 else math.nan
    for w in ayarlar.tip_medyan_dk:
        tipler = [b["tip_blok_p50"] for b in dolu if k - w * 60 < b["ts"]]
        sonuc[f"log_tip_med_{w}dk"] = math.log(median(tipler) / GWEI + c) if tipler else math.nan
    for j in range(ayarlar.doluluk_son_blok):
        sonuc[f"dol_sapma_{j}"] = gecmis[-1 - j]["gas_used_ratio"] - 0.5 if len(gecmis) > j else math.nan
    n = ayarlar.doluluk_ort_blok
    sonuc[f"dol_sapma_ort{n}"] = sum(b["gas_used_ratio"] for b in gecmis[-n:]) / n - 0.5 if len(gecmis) >= n else math.nan
    for h in UFUKLAR:
        hedef = datetime.fromtimestamp(t + (h - 1) * 60, timezone.utc)
        sonuc[f"hedef_saat_{h}"] = hedef.hour
        sonuc[f"hedef_haftagunu_{h}"] = hedef.weekday()
        sonuc[f"log_Mh_P_{h}"] = math.nan
        if son:
            N = (t + h * 60 - 1 - son["ts"]) // 12
            carpan = 1
            beta, _ = betalar[int(pazartesi_tabani(t))]
            for katsayi in beta[:N - 1]:
                r = max(0, min(1, 0.5 + katsayi * (son["gas_used_ratio"] - 0.5)))
                carpan *= 1 + (2 * r - 1) / 8
            sonuc[f"log_Mh_P_{h}"] = math.log(A * carpan / P)
    return sonuc


class OzellikTesti(unittest.TestCase):
    def setUp(self):
        self.isleme = SimpleNamespace(bilgi_gecikmesi_sn=12)
        self.wf = replace(wf_ayarlari_oku(PROTOKOL_YOLU), bilgi_gecikmesi_sn=self.isleme.bilgi_gecikmesi_sn)

    def betalar(self, bloklar, anlar):
        return haftalik_betalar(
            bloklar["ts"].to_numpy(), bloklar["gas_used_ratio"].to_numpy(),
            gerekli_egitim_anlari(anlar), self.wf,
        )

    def test_sozlesme_ornek_1_ve_elle_hesaplanan_ozellikler(self):
        t = utc("2026-02-24", "12:01:00")
        k = t - 12
        # 25 bilinen blok: oranların toplamı 6,5. :59 gelecek bloğu dahil edilmez.
        baslangic = [(k - 300 + 12 * i, 2 * GWEI, 2 * GWEI, GWEI, 0.25) for i in range(20)]
        son = [
            (t - 61, 2 * GWEI, 2 * GWEI, 0, 0.5), (t - 49, 2 * GWEI, 4 * GWEI, 100 * GWEI, 0.0),
            (t - 37, 4 * GWEI, 4 * GWEI, 6 * GWEI, 1), (t - 25, 4 * GWEI, 8 * GWEI, 100 * GWEI, 0.0),
            (t - 13, 8 * GWEI, 9 * GWEI, 100 * GWEI, 0.0), (t - 1, 9 * GWEI, GWEI, GWEI, 1),
        ]
        bloklar = sentetik_bloklar(*baslangic, *son)
        beta = {int(pazartesi_tabani(t)): (np.zeros(4), "yetersiz_gecmis")}
        tablo = ozellikleri_kur(bloklar, [t], UFUKLAR, beta, self.isleme, self.wf)
        s, = tablo.to_pylist()
        self.assertEqual(s["bilinen_blok"], 124)
        self.assertEqual(s["bilgi_yasi_sn"], 13)
        self.assertAlmostEqual(s["log_P"], math.log(8))
        self.assertAlmostEqual(s["log_A_P"], math.log(9 / 8))
        self.assertAlmostEqual(s["log_degisim_1dk"], math.log(4))
        self.assertAlmostEqual(s["log_degisim_5dk"], math.log(4))
        self.assertTrue(math.isnan(s["log_degisim_30dk"]))
        # Pencerede 24 blok ve 23 fark: 2 log(2) ve 21 sıfır.
        L = math.log(2)
        self.assertAlmostEqual(s["oynaklik_5dk"], L * math.sqrt((2 / 23) * (1 - 2 / 23)))
        self.assertAlmostEqual(s["oynaklik_30dk"], L * math.sqrt((2 / 24) * (1 - 2 / 24)))
        self.assertAlmostEqual(s["log_tip_son"], math.log(6.001))
        self.assertAlmostEqual(s["log_tip_med_1dk"], math.log(3.001))
        self.assertAlmostEqual(s["log_tip_med_5dk"], math.log(1.001))
        self.assertEqual([s[f"dol_sapma_{j}"] for j in range(5)], [-0.5, -0.5, 0.5, -0.5, 0])
        self.assertAlmostEqual(s["dol_sapma_ort25"], 6.5 / 25 - 0.5)
        self.assertEqual([s[f"log_Mh_P_{h}"] for h in UFUKLAR], [s["log_A_P"]] * 3)
        self.assertEqual(tablo["bilgi_yasi_sn"].type, pa.int64())
        self.assertEqual(tablo["bilinen_blok"].type, pa.int64())
        self.assertEqual(tablo["log_P"].type, pa.float64())
        self.assertNotIn("log_blob_bf", tablo.column_names)

    def test_d_grubu_elle_hesaplanan_ozellikler(self):
        t = utc("2026-02-24", "12:01:00")
        ts = t - 13 - np.arange(24, -1, -1) * 12
        bloklar = rastgele_bloklar(ts)
        liste = bloklar.to_pylist()
        sonuc, = ozellikleri_kur(
            bloklar, [t], UFUKLAR, self.betalar(bloklar, [t]), self.isleme, self.wf, d_grubu=True,
        ).to_pylist()
        self.assertAlmostEqual(sonuc["log_blob_bf"], math.log(liste[-1]["blob_base_fee"] / GWEI + 0.001))
        self.assertAlmostEqual(
            sonuc["blob_dol_sapma_ort25"], sum(b["blob_gas_used_ratio"] for b in liste) / 25 - 0.5,
        )

    def test_yetersiz_pencere_gecmis_yok_ve_gun_donumu(self):
        t = utc("2026-02-22", "23:30:00")
        bloklar = sentetik_bloklar((t - 12, GWEI, GWEI, 0, 0.5), (t + 12, 2 * GWEI, 2 * GWEI, 0, 0))
        anlar = [t - 60, t, t + 60]
        tablo = ozellikleri_kur(bloklar, anlar, UFUKLAR, self.betalar(bloklar, anlar), self.isleme, self.wf)
        once, kesim, sonra = tablo.to_pylist()
        for ad, deger in once.items():
            if ad == "t" or ad.startswith("hedef_"):
                continue
            self.assertTrue(deger is None or math.isnan(deger), ad)
        self.assertEqual(kesim["bilinen_blok"], 100)
        self.assertAlmostEqual(kesim["log_tip_son"], math.log(0.001))
        self.assertAlmostEqual(sonra["log_tip_son"], math.log(0.001))
        self.assertTrue(math.isnan(sonra["log_tip_med_1dk"]))
        self.assertTrue(math.isnan(sonra["oynaklik_5dk"]))
        self.assertTrue(math.isnan(sonra["dol_sapma_ort25"]))
        self.assertEqual((kesim["hedef_saat_5"], kesim["hedef_haftagunu_5"]), (23, 6))
        self.assertEqual((kesim["hedef_saat_50"], kesim["hedef_haftagunu_50"]), (0, 0))
        self.assertEqual(tablo["hedef_saat_50"].type, pa.int8())
        self.assertEqual(tablo["hedef_haftagunu_50"].type, pa.int8())

    def test_vektor_dakika_dakika_saf_python_ile_esit(self):
        T = utc("2026-03-02")
        ts = T + np.arange(-2400, 1200, 12)
        bloklar = rastgele_bloklar(ts[np.arange(len(ts)) % 4 != 1])
        anlar = np.arange(T - 2460, T + 1200, 60)
        betalar = self.betalar(bloklar, anlar)
        sonuc = ozellikleri_kur(bloklar, anlar, UFUKLAR, betalar, self.isleme, self.wf)
        blok_satirlari = bloklar.to_pylist()
        for t, vektor in zip(anlar, sonuc.to_pylist(), strict=True):
            saf = saf_ozellik(blok_satirlari, int(t), betalar, 12, self.wf)
            self.assertEqual(vektor.keys(), saf.keys())
            for ad, beklenen in saf.items():
                with self.subTest(t=t, ad=ad):
                    if isinstance(beklenen, float) and math.isnan(beklenen):
                        self.assertTrue(math.isnan(vektor[ad]))
                    else:
                        self.assertAlmostEqual(vektor[ad], beklenen)

    def test_sizinti_gelecekteki_tum_bloklar_degisse_de_ozellikler_ayni(self):
        T = utc("2026-03-02")
        t = T + 60
        ts = T + np.arange(-1200, 1200, 12)
        k = t - 12
        bloklar = rastgele_bloklar(ts)
        gelecek = ts > k
        degisen = bloklar
        for i, ad in enumerate(bloklar.column_names):
            if ad == "blok":  # Ardışık blok kimlikleri sabit.
                continue
            dizi = bloklar[ad].to_numpy().copy()
            if ad == "ts":
                dizi[gelecek] += 1
            elif ad.endswith("_ratio"):
                dizi[gelecek] = np.where(dizi[gelecek] == 0.5, 0, 1 - dizi[gelecek])
            elif dizi.dtype == bool:
                dizi[gelecek] = ~dizi[gelecek]
            else:
                dizi[gelecek] += 2 * GWEI
            self.assertTrue(np.all(dizi[gelecek] != bloklar[ad].to_numpy()[gelecek]))
            degisen = degisen.set_column(i, ad, pa.array(dizi))

        def ozellik(tablo):
            return ozellikleri_kur(
                tablo, [t], UFUKLAR, self.betalar(tablo, [t]), self.isleme, self.wf, d_grubu=True,
            ).to_pylist()[0]

        ilk, ikinci = ozellik(bloklar), ozellik(degisen)
        self.assertIn("log_blob_bf", ilk)
        self.assertIn("blob_dol_sapma_ort25", ilk)
        bilinen = bloklar.slice(0, int(np.count_nonzero(~gelecek)))
        ucuncu = ozellik(bilinen)
        for ad in ilk:
            with self.subTest(ad=ad):
                np.testing.assert_equal(ilk[ad], ikinci[ad])
                np.testing.assert_equal(ilk[ad], ucuncu[ad])
        i = degisen.schema.get_field_index("base_fee")
        bf = degisen["base_fee"].to_numpy().copy()
        bf[ts == k] *= 2
        degisen = degisen.set_column(i, "base_fee", pa.array(bf))
        self.assertAlmostEqual(ozellik(degisen)["log_P"] - ilk["log_P"], math.log(2))


class OzellikCliTesti(unittest.TestCase):
    def setUp(self):
        self.ornek = SentetikIsleme(self)
        protokol = yaml.safe_load(PROTOKOL_YOLU.read_text(encoding="utf-8"))
        utc_yaz = self.ornek.tam.utc
        protokol["donemler"] = dict(
            veri_bas_utc=utc_yaz(BAS - 60), dogrulama_bas_utc=utc_yaz(BAS), ayar_bit_utc=utc_yaz(TEST_BAS - 60),
            test_bas_utc=utc_yaz(TEST_BAS), test_bit_utc=utc_yaz(BIT),
        )
        yol = self.ornek.tam.kok / "protokol.yaml"
        yol.write_text(yaml.safe_dump(protokol), encoding="utf-8")
        self.komut = partial(main, protokol_yolu=yol)

    def hazirla(self):
        for komut in (isle_main, hedef_main):
            kod, _, hata = self.ornek.cli(komut=komut)
            self.assertEqual(kod, 0, hata)
        return self.ornek.islenmis / "gelistirme" / "hedefler.parquet"

    def test_cli_yazar_ve_hedef_ve_gosterim_sutunlarini_okumaz(self):
        yol = self.hazirla()
        tablo = pq.read_table(yol)
        kod, ekran, hata = self.ornek.cli(komut=self.komut)
        self.assertEqual(kod, 0, hata)
        self.assertIn(f"ozellik_satiri={len(tablo)}", ekran)
        self.assertIn("log_P_nan=2", ekran)
        ilk = self.ornek.tablo("ozellikler")
        beta_yolu = self.ornek.sonuc / "betalar_gelistirme.csv"
        beta_ilk = beta_yolu.read_text(encoding="utf-8")
        beta, = list(csv.DictReader(beta_ilk.splitlines()))
        self.assertEqual(list(beta), ["T", "beta_1", "beta_2", "beta_3", "beta_4", "durum"])
        self.assertEqual(beta["T"], str(pazartesi_tabani(BAS)))
        self.assertEqual(beta["durum"], "yetersiz_gecmis")
        okunanlar = ["t", "bilinen_blok", "gecmis_yok"]
        for i, alan in enumerate(tablo.schema):
            if alan.name not in okunanlar:
                tablo = tablo.set_column(i, alan, pa.nulls(len(tablo), type=alan.type))
        pq.write_table(tablo, yol, write_statistics=False)
        with patch("src.ozellikler.pq.read_table", wraps=pq.read_table) as oku:
            kod, _, hata = self.ornek.cli(komut=self.komut)
        self.assertEqual(kod, 0, hata)
        hedef_okuma, = (c for c in oku.call_args_list if c.args[0] == yol)
        self.assertEqual(hedef_okuma.kwargs["columns"], okunanlar)
        ikinci = self.ornek.tablo("ozellikler")
        self.assertEqual(ikinci.schema, ilk.schema)
        for sutun in ilk.column_names:
            np.testing.assert_equal(ilk[sutun].to_numpy(), ikinci[sutun].to_numpy())
        self.assertEqual(beta_yolu.read_text(encoding="utf-8"), beta_ilk)

    def test_cli_bilinen_blok_uyusmazliginda_durur(self):
        yol = self.hazirla()
        tablo = pq.read_table(yol)
        i = tablo.schema.get_field_index("bilinen_blok")
        tablo = tablo.set_column(i, tablo.schema.field(i), pa.nulls(len(tablo), type=pa.int64()))
        pq.write_table(tablo, yol, write_statistics=False)
        kod, _, hata = self.ornek.cli(komut=self.komut)
        self.assertEqual(kod, 1)
        self.assertIn("uyuşmuyor", hata)
        self.assertFalse(yol.with_name("ozellikler.parquet").exists())

    def test_cli_d_grubu_ana_ozellikleri_ezmez(self):
        yol = self.hazirla().with_name("ozellikler.parquet")
        kod, _, hata = self.ornek.cli(komut=self.komut)
        self.assertEqual(kod, 0, hata)
        onceki = yol.read_bytes()
        with redirect_stdout(io.StringIO()):
            kod = self.komut(["--config", str(self.ornek.config), "--donem", "gelistirme", "--d-grubu"])
        self.assertEqual(kod, 0)
        self.assertEqual(yol.read_bytes(), onceki)
        ana = self.ornek.tablo("ozellikler")
        d = self.ornek.tablo("ozellikler_d")
        self.assertEqual(set(d.column_names) - set(ana.column_names), {"log_blob_bf", "blob_dol_sapma_ort25"})
        self.assertTrue(d["t"].equals(ana["t"]))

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
