import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from src.veri.isle import BLOK_SEMA, DAKIKA_SEMA, INT64_UST, ayarlari_oku, main
from src.veri.pilot_cek import json_oku, json_yaz
from src.veri.tam_cek import ayarlari_oku as tam_ayarlari_oku, parca_yolu, sonraki_yolu
from tests.test_veri_tam_cek import SentetikTam


BAS = 1_800_000_000
TEST_BAS = BAS + 3600
BIT = BAS + 7200


class SentetikIsleme:
    def __init__(self, test):
        self.tam = SentetikTam(test)
        self.tam.test_ilk = self.tam.ilk + 8
        self.tam.bitis = self.tam.ilk + 14
        saniyeler = (-37, -25, -13, 59, 71, 95, 107, 191, 3575, 3587, 3599,
                     3611, 3623, 3671, 3683, 3695, 7199, 7211)
        self.tam.zamanlar = {self.tam.ilk + i: BAS + ts for i, ts in enumerate(saniyeler, -3)}
        self.tam.veri.update(
            baslangic_utc=self.tam.utc(BAS),
            test_baslangic_utc=self.tam.utc(TEST_BAS),
            bitis_utc=self.tam.utc(BIT),
        )
        self.tam.config_yaz()
        self.tam.ayarlar = tam_ayarlari_oku(self.tam.config)
        kod, _, hata = self.tam.cek()
        test.assertEqual(kod, 0, hata)
        kok = self.tam.kok
        self.config = kok / "isleme.yaml"
        self.islenmis = kok / "islenmis"
        self.sonuc = kok / "sonuc"
        self.veri = dict(
            ham_klasoru=str(self.tam.ayarlar.cikti_klasoru), islenmis_klasoru=str(self.islenmis),
            sonuc_klasoru=str(self.sonuc), tam_config=str(self.tam.config),
            test_baslangic_utc=self.tam.utc(TEST_BAS), ufuklar=[5, 15, 50], bilgi_gecikmesi_sn=12,
            bilgi_eski_esik_sn=36, mekanistik_k=[1, 5, 25, 100], test_acik=False,
        )
        self.config_yaz()

    def config_yaz(self):
        self.config.write_text(yaml.safe_dump(self.veri), encoding="utf-8")

    def cli(self, donem="gelistirme", *, komut=main):
        ekran, hata = io.StringIO(), io.StringIO()
        with redirect_stdout(ekran), redirect_stderr(hata):
            kod = komut(["--config", str(self.config), "--donem", donem])
        return kod, ekran.getvalue(), hata.getvalue()

    def tablo(self, ad, donem="gelistirme"):
        return pq.read_table(self.islenmis / donem / f"{ad}.parquet")


class IslemeTesti(unittest.TestCase):
    def setUp(self):
        self.ornek = SentetikIsleme(self)
        self.tam = self.ornek.tam

    def test_bilgi_eski_esigi_ayardan_okunur_ve_dogrulanir(self):
        for esik in (12, 36, 60, 10**25):
            with self.subTest(esik=esik):
                self.ornek.veri["bilgi_eski_esik_sn"] = esik
                self.ornek.config_yaz()
                self.assertEqual(ayarlari_oku(self.ornek.config).bilgi_eski_esik_sn, esik)
        for esik in (11, 0, -1, 36.0, True, "36", None):
            with self.subTest(esik=esik):
                self.ornek.veri["bilgi_eski_esik_sn"] = esik
                self.ornek.config_yaz()
                with self.assertRaisesRegex(ValueError, "bilgi_eski_esik_sn en az 12"):
                    ayarlari_oku(self.ornek.config)
        del self.ornek.veri["bilgi_eski_esik_sn"]
        self.ornek.config_yaz()
        with self.assertRaisesRegex(ValueError, "bilgi_eski_esik_sn en az 12"):
            ayarlari_oku(self.ornek.config)

    def test_blok_ve_dakika_tablolari_bos_dakika_ve_gas_limit(self):
        kod, ekran, hata = self.ornek.cli()
        self.assertEqual(kod, 0, hata)
        bloklar = self.ornek.tablo("bloklar")
        self.assertEqual(bloklar.schema, BLOK_SEMA)
        self.assertEqual(bloklar["blok"].to_pylist(), list(range(self.tam.ilk, self.tam.test_ilk)))
        self.assertEqual(bloklar["ts"].to_pylist(), [self.tam.zamanlar[i] for i in range(self.tam.ilk, self.tam.test_ilk)])
        self.assertEqual(bloklar["tip_blok_p50"].to_pylist(), [3] * 8)
        self.assertEqual(bloklar["gas_limit"].to_pylist(), [100] * 8)
        # İlk parçadaki kaçan slot örnekleri kesin. İkinci parçada 3587 ara bloktur.
        self.assertFalse(bloklar["gas_limit_kesin"][6].as_py())
        self.assertEqual(bloklar["base_fee"].type, pa.int64())

        dakikalar = self.ornek.tablo("dakikalar")
        self.assertEqual(dakikalar.schema, DAKIKA_SEMA)
        self.assertEqual(dakikalar["dakika"].to_pylist(), list(range(BAS, TEST_BAS, 60)))
        dolu = dakikalar.to_pylist()[1]
        self.assertEqual(dolu["blok_sayisi"], 3)
        self.assertEqual(dolu["base_fee_son"], bloklar["base_fee"][3].as_py())
        self.assertEqual(dolu["tip_blok_p50_ortanca"], 3)
        self.assertEqual(dolu["gas_used_ratio_ortalama"], 0.5)
        self.assertEqual(dolu["hedef_ustu_blok_payi"], 0)
        bos = dakikalar.to_pylist()[2]
        self.assertEqual((bos["blok_sayisi"], bos["bos_dakika"], bos["base_fee_son"]), (0, 1, None))
        self.assertIn("bos_dakika=56", ekran)

    def test_parca_ve_donem_sonunda_fazladan_ucret_ogesi(self):
        son_ucret = 1_234_567_890
        yol = parca_yolu(self.tam.ayarlar, "gelistirme", "fee", 2)
        veri = json_oku(yol)
        veri["result"]["baseFeePerGas"][-1] = hex(son_ucret)
        json_yaz(yol, veri, degistir=True)
        yol = sonraki_yolu(self.tam.ayarlar, "gelistirme")
        baslik = json_oku(yol)
        baslik["baseFeePerGas"] = hex(son_ucret)
        yol.write_text(json.dumps(baslik) + "\n", encoding="utf-8")
        kod, _, hata = self.ornek.cli()
        self.assertEqual(kod, 0, hata)
        satirlar = self.ornek.tablo("bloklar").to_pylist()
        self.assertEqual(satirlar[3]["next_base_fee"], satirlar[4]["base_fee"])
        self.assertEqual(satirlar[-1]["next_base_fee"], son_ucret)
        self.assertEqual(len(satirlar), 8)

    def test_int64_tasmasi_ve_veri_degerinin_hatada_yazilmamasi(self):
        yol = parca_yolu(self.tam.ayarlar, "gelistirme", "fee", 1)
        veri = json_oku(yol)
        veri["result"]["reward"][0][2] = hex(INT64_UST + 1)
        json_yaz(yol, veri, degistir=True)
        kod, _, hata = self.ornek.cli()
        self.assertEqual(kod, 1)
        self.assertIn("tip_blok_p50 int64", hata)
        self.assertNotIn(hex(INT64_UST + 1), hata)
        self.assertFalse((self.ornek.islenmis / "gelistirme" / "bloklar.parquet").exists())

    def test_eksik_ve_tekrarli_parca_acik_hata(self):
        yol = parca_yolu(self.tam.ayarlar, "gelistirme", "fee", 2)
        orijinal = json_oku(yol)
        yol.unlink()
        kod, _, hata = self.ornek.cli()
        self.assertEqual(kod, 1)
        self.assertIn("eksik", hata)
        veri = json_oku(parca_yolu(self.tam.ayarlar, "gelistirme", "fee", 1))
        json_yaz(yol, veri)
        kod, _, hata = self.ornek.cli()
        self.assertEqual(kod, 1)
        self.assertIn("tekrarlı", hata)
        json_yaz(yol, orijinal, degistir=True)
        zaman = parca_yolu(self.tam.ayarlar, "gelistirme", "zaman", 2)
        satirlar = zaman.read_text(encoding="utf-8").splitlines()
        zaman.write_text("\n".join([*satirlar, satirlar[-1]]) + "\n", encoding="utf-8")
        kod, _, hata = self.ornek.cli()
        self.assertEqual(kod, 1)
        self.assertIn("tekrarlı", hata)

    def test_test_ciktisi_sadece_sayaclar_ve_istatistiksiz_parquet(self):
        kod, ekran, hata = self.ornek.cli("test")
        self.assertEqual(kod, 0, hata)
        self.assertRegex(ekran.strip(), r"^[a-z_]+=\d+( \| [a-z_]+=\d+)*$")
        for ad in ("bloklar", "dakikalar"):
            meta = pq.read_metadata(self.ornek.islenmis / "test" / f"{ad}.parquet")
            for i in range(meta.num_row_groups):
                grup = meta.row_group(i)
                self.assertTrue(all(grup.column(j).statistics is None for j in range(grup.num_columns)))

    def test_tutarsiz_test_baslangici(self):
        self.ornek.veri["test_baslangic_utc"] = self.tam.utc(TEST_BAS + 60)
        self.ornek.config_yaz()
        with self.assertRaisesRegex(ValueError, "test_baslangic_utc.*uyuşmuyor"):
            ayarlari_oku(self.ornek.config)
