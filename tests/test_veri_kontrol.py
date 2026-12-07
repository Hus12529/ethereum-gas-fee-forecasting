import io
import json
import unittest
from contextlib import redirect_stdout

from src.veri.kontrol import gunu_kontrol_et, main, sonraki_base_fee
from src.veri.pilot_cek import GUN_BILGISI, SONRAKI_BASLIK, json_oku, json_yaz
from tests.test_veri_pilot_cek import SentetikPilot


class KontrolTesti(unittest.TestCase):
    def setUp(self):
        self.pilot = SentetikPilot(self)
        self.pilot.cek()
        self.klasor = self.pilot.klasor

    def kontrol(self):
        return gunu_kontrol_et(self.pilot.gun, self.pilot.ayarlar)

    def basliklari_oku(self, ad):
        satirlar = (self.klasor / ad).read_text(encoding="utf-8").splitlines()
        return [json.loads(satir) for satir in satirlar]

    def basliklari_yaz(self, ad, satirlar):
        (self.klasor / ad).write_text("".join(json.dumps(satir) + "\n" for satir in satirlar), encoding="utf-8")

    def test_temiz_veri_gecer_ve_cli_ham_dosyalari_degistirmez(self):
        once = {yol: (yol.read_bytes(), yol.stat().st_mtime_ns) for yol in self.klasor.iterdir()}
        config = self.pilot.gecici_config()
        ekran = io.StringIO()
        with redirect_stdout(ekran):
            self.assertEqual(main(["--config", str(config)]), 0)
        rapor = json_oku(self.pilot.ayarlar.kontrol_klasoru / f"kontrol_{self.pilot.gun}.json")
        self.assertTrue(rapor["gecti"])
        self.assertEqual(len(rapor["kontroller"]), 6)
        self.assertTrue(all(k["sayi"] == 0 and k["gecti"] for k in rapor["kontroller"].values()))
        self.assertIn("geçti", ekran.getvalue())
        self.assertNotIn("0x320", ekran.getvalue())
        sonra = {yol: (yol.read_bytes(), yol.stat().st_mtime_ns) for yol in self.klasor.iterdir()}
        self.assertEqual(once, sonra)

    def test_fee_history_eksik_veya_tekrarli_blok(self):
        yol = self.klasor / "fee_history_0002.json"
        veri = json_oku(yol)
        yol.unlink()
        kontrol = self.kontrol()["kontroller"]["fee_history_kapsam"]
        self.assertFalse(kontrol["gecti"])
        self.assertEqual(kontrol["eksik_blok_sayisi"], 1)

        veri["result"]["oldestBlock"] = hex(101)
        json_yaz(yol, veri)
        kontrol = self.kontrol()["kontroller"]["fee_history_kapsam"]
        self.assertFalse(kontrol["gecti"])
        self.assertEqual(kontrol["eksik_blok_sayisi"], 1)
        self.assertEqual(kontrol["tekrar_sayisi"], 1)

    def test_fee_history_yanlis_reward_ve_base_fee_boyutlari(self):
        yol = self.klasor / "fee_history_0001.json"
        veri = json_oku(yol)
        veri["result"]["reward"][0].pop()
        json_yaz(yol, veri, degistir=True)
        self.assertFalse(self.kontrol()["kontroller"]["fee_history_kapsam"]["gecti"])
        veri["result"]["reward"][0].append("0x0")
        veri["result"]["baseFeePerGas"].pop()
        json_yaz(yol, veri, degistir=True)
        self.assertFalse(self.kontrol()["kontroller"]["fee_history_kapsam"]["gecti"])

    def test_baslik_eksik_tekrarli_ve_sonraki_yok(self):
        ad = "basliklar_0001.jsonl"
        ilk, _ = self.basliklari_oku(ad)
        self.basliklari_yaz(ad, [ilk, ilk])
        (self.klasor / SONRAKI_BASLIK).unlink()
        kontrol = self.kontrol()["kontroller"]["baslik_kapsam"]
        self.assertFalse(kontrol["gecti"])
        self.assertEqual(kontrol["tekrar_sayisi"], 1)
        self.assertEqual(kontrol["eksik_blok_sayisi"], 2)

    def test_zaman_damgasi_esit_ve_onceki_blok_gun_icinde(self):
        ad = "basliklar_0001.jsonl"
        ilk, ikinci = self.basliklari_oku(ad)
        ikinci["timestamp"] = ilk["timestamp"]
        self.basliklari_yaz(ad, [ilk, ikinci])
        yol = self.klasor / GUN_BILGISI
        bilgi = json_oku(yol)
        bilgi["onceki_blok_ts"] = bilgi["ilk_blok_ts"]
        json_yaz(yol, bilgi, degistir=True)
        kontrol = self.kontrol()["kontroller"]["zaman"]
        self.assertFalse(kontrol["gecti"])
        self.assertFalse(kontrol["gun_sinirlari_gecerli"])
        self.assertEqual(kontrol["bloklar"], [100, 101])

    def test_ucret_uyusmazligi_ve_yanlis_sonraki_ucret_ayri_yakalanir(self):
        yol = self.klasor / "fee_history_0001.json"
        veri = json_oku(yol)
        veri["result"]["baseFeePerGas"][0] = "0x321"
        veri["result"]["baseFeePerGas"][-1] = "0x321"
        json_yaz(yol, veri, degistir=True)
        ad = "basliklar_0001.jsonl"
        ilk, ikinci = self.basliklari_oku(ad)
        ilk["gasUsed"] = "0x64"
        self.basliklari_yaz(ad, [ilk, ikinci])
        kontroller = self.kontrol()["kontroller"]
        self.assertEqual(kontroller["base_fee_eslesmesi"]["bloklar"], [100])
        self.assertEqual(kontroller["sonraki_base_fee"]["formul_kaynak_bloklari"], [100])
        self.assertEqual(kontroller["sonraki_base_fee"]["fee_history_sonraki_bloklari"], [102])
        self.assertFalse(kontroller["sonraki_base_fee"]["gecti"])
        self.assertNotIn("0x321", json.dumps(kontroller))

    def test_sifir_negatif_ve_eksik_ucret_sayimi(self):
        ad = "basliklar_0001.jsonl"
        ilk, ikinci = self.basliklari_oku(ad)
        ilk["baseFeePerGas"] = "0x0"
        ikinci.pop("baseFeePerGas")
        self.basliklari_yaz(ad, [ilk, ikinci])
        yol = self.klasor / "fee_history_0001.json"
        veri = json_oku(yol)
        veri["result"]["baseFeePerGas"][0] = "-0x2"
        veri["result"]["baseFeePerGas"][-1] = "0x0"
        json_yaz(yol, veri, degistir=True)
        kontrol = self.kontrol()["kontroller"]["gecersiz_base_fee"]
        self.assertFalse(kontrol["gecti"])
        self.assertEqual(kontrol["sayi"], 4)
        self.assertEqual((kontrol["fee_history_sayisi"], kontrol["fee_history_ek_sayisi"],
                          kontrol["baslik_sayisi"]), (1, 1, 2))


class FormulTesti(unittest.TestCase):
    def test_hedefin_ustu_alti_tam_hedef_ve_asgari_artis(self):
        self.assertEqual(sonraki_base_fee(800, 75, 100), 850)
        self.assertEqual(sonraki_base_fee(900, 25, 100), 844)
        self.assertEqual(sonraki_base_fee(800, 50, 100), 800)
        self.assertEqual(sonraki_base_fee(7, 51, 100), 8)
        self.assertEqual(sonraki_base_fee(7, 49, 101), 7)
