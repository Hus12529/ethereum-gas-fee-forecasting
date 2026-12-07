import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout

from src.veri.kontrol_tam import donemi_kontrol_et, main
from src.veri.pilot_cek import json_oku, json_yaz
from src.veri.tam_cek import SINIRLAR, parca_yolu, sinirlari_oku, sonraki_yolu
from tests.test_veri_rpc import SAHTE_ADRES
from tests.test_veri_tam_cek import SAHTE_FEE, SentetikTam


class KontrolTamTesti(unittest.TestCase):
    def setUp(self):
        self.tam = SentetikTam(self)
        kod, _, hata = self.tam.cek()
        self.assertEqual(kod, 0, hata)
        self.ayarlar = self.tam.ayarlar
        self.sinirlar = sinirlari_oku(self.ayarlar)

    def parca(self, is_adi, sira=1, donem="gelistirme"):
        return parca_yolu(self.ayarlar, donem, is_adi, sira)

    def kontrol(self):
        return donemi_kontrol_et(self.ayarlar, self.sinirlar, "gelistirme")

    def cli(self, donem="hepsi"):
        ekran, hata = io.StringIO(), io.StringIO()
        with redirect_stdout(ekran), redirect_stderr(hata):
            kod = main(["--config", str(self.tam.config), "--donem", donem])
        return kod, ekran.getvalue(), hata.getvalue()

    def rapor(self, donem):
        return json_oku(self.ayarlar.kontrol_klasoru / f"kontrol_{donem}.json")

    @staticmethod
    def basliklari_oku(yol):
        return [json.loads(s) for s in yol.read_text(encoding="utf-8").splitlines()]

    @staticmethod
    def basliklari_yaz(yol, basliklar):
        yol.write_text("".join(json.dumps(x) + "\n" for x in basliklar), encoding="utf-8")

    def test_temiz_veri_iki_donemde_de_gecer_ve_ham_dosyalar_degismez(self):
        dosyalar = [yol for yol in self.ayarlar.cikti_klasoru.rglob("*") if yol.is_file()]
        once = {yol: (yol.read_bytes(), yol.stat().st_mtime_ns) for yol in dosyalar}
        kod, ekran, hata = self.cli()
        self.assertEqual(kod, 0, hata)
        for donem in ("gelistirme", "test"):
            rapor = self.rapor(donem)
            self.assertTrue(rapor["gecti"])
            self.assertTrue(all(k["gecti"] and k["sayi"] == 0 for k in rapor["kontroller"].values()))
            self.assertNotIn(SAHTE_FEE, json.dumps(rapor))
        self.assertNotIn(SAHTE_FEE, ekran)
        self.assertEqual({yol: (yol.read_bytes(), yol.stat().st_mtime_ns) for yol in dosyalar}, once)

    def test_parca_siniri_ve_donem_sonu_ucret_tutarsizligi(self):
        yol = self.parca("fee")
        veri = json_oku(yol)
        veri["result"]["baseFeePerGas"][-1] = "0x777"
        json_yaz(yol, veri, degistir=True)
        sonraki = sonraki_yolu(self.ayarlar, "gelistirme")
        baslik = json_oku(sonraki)
        baslik["baseFeePerGas"] = "0x888"
        self.basliklari_yaz(sonraki, [baslik])
        kontrol = self.kontrol()["parca_siniri_base_fee"]
        self.assertEqual(kontrol["bloklar"], [self.tam.test_ilk - 1, self.tam.test_ilk])
        self.assertEqual(kontrol["sayi"], 2)

    def test_donemler_arasi_ucret_tutarsizligi_tek_donemde_de_kontrol_edilir(self):
        yol = self.parca("fee", donem="test")
        veri = json_oku(yol)
        veri["result"]["baseFeePerGas"][0] = SAHTE_ADRES
        json_yaz(yol, veri, degistir=True)
        kod, ekran, hata = self.cli("gelistirme")
        self.assertEqual(kod, 1)
        rapor = self.rapor("gelistirme")
        self.assertFalse((self.ayarlar.kontrol_klasoru / "kontrol_test.json").exists())
        self.assertEqual(rapor["kontroller"]["donemler_arasi_base_fee"]["bloklar"], [self.tam.test_ilk])
        self.assertNotIn(SAHTE_ADRES, json.dumps(rapor) + ekran + hata)

    def test_gelistirme_sonraki_basliginin_orani_testin_ilk_fee_parcasiyla_eslesir(self):
        yol = sonraki_yolu(self.ayarlar, "gelistirme")
        baslik = json_oku(yol)
        baslik["gasUsed"] = "0x64"
        self.basliklari_yaz(yol, [baslik])
        kod, _, _ = self.cli("gelistirme")
        self.assertEqual(kod, 1)
        kontroller = self.rapor("gelistirme")["kontroller"]
        self.assertTrue(kontroller["donemler_arasi_base_fee"]["gecti"])
        self.assertEqual(kontroller["donemler_arasi_gas_orani"]["bloklar"], [self.tam.test_ilk])

    def test_parca_ici_ve_parcalar_arasi_slot_farki_hatasi(self):
        yol = self.parca("zaman")
        basliklar = self.basliklari_oku(yol)
        basliklar[1]["timestamp"] = hex(int(basliklar[1]["timestamp"], 16) + 1)
        self.basliklari_yaz(yol, basliklar)
        self.assertEqual(self.kontrol()["zaman"]["bloklar"], [self.tam.ilk + 1])
        basliklar[1]["timestamp"] = hex(int(basliklar[1]["timestamp"], 16) - 1)
        self.basliklari_yaz(yol, basliklar)
        sonraki_parca = self.parca("zaman", 2)
        son = json_oku(sonraki_parca)
        son["timestamp"] = hex(int(son["timestamp"], 16) + 1)
        self.basliklari_yaz(sonraki_parca, [son])
        self.assertEqual(self.kontrol()["zaman"]["bloklar"], [self.tam.test_ilk - 1, self.tam.test_ilk])

    def test_kaynaklar_arasi_base_fee_ve_gas_orani(self):
        yol = self.parca("zaman")
        basliklar = self.basliklari_oku(yol)
        basliklar[0]["baseFeePerGas"] = "0x777"
        basliklar[1]["gasUsed"] = "0x33"
        self.basliklari_yaz(yol, basliklar)
        kontroller = self.kontrol()
        self.assertEqual(kontroller["kaynak_base_fee"]["bloklar"], [self.tam.ilk])
        self.assertEqual(kontroller["kaynak_gas_orani"]["bloklar"], [self.tam.ilk + 1])

    def test_yuzdelik_sirasi_bozuk_sifir_base_fee_ve_formul_sapmasi(self):
        yol = self.parca("fee")
        kayit = json_oku(yol)
        veri = kayit["result"]
        veri["reward"][1] = ["0x1", "0x2", "0x3", "0x5", "0x4"]
        veri["baseFeePerGas"][0] = "0x0"
        veri["gasUsedRatio"][2] = 0.75
        json_yaz(yol, kayit, degistir=True)
        kontroller = self.kontrol()
        self.assertEqual(kontroller["yuzdelik_sirasi"]["bloklar"], [self.tam.ilk + 1])
        self.assertEqual(kontroller["gecersiz_base_fee"]["fee_history_bloklari"], [self.tam.ilk])
        self.assertEqual(kontroller["mekanistik_formul"]["bloklar"], [self.tam.ilk + 2])
        self.assertNotIn(SAHTE_FEE, json.dumps(kontroller))

    def test_eksik_tekrar_aralik_disi_ve_blob_dizi_boyutu(self):
        yol = self.parca("fee", 2)
        kayit = json_oku(yol)
        veri = kayit["result"]
        veri["oldestBlock"] = hex(self.tam.test_ilk - 2)
        veri["blobGasUsedRatio"] = []
        json_yaz(yol, kayit, degistir=True)
        fazla_yol = self.parca("fee", 3)
        veri["oldestBlock"] = hex(self.tam.test_ilk)
        json_yaz(fazla_yol, kayit)
        kontroller = self.kontrol()
        kontrol = kontroller["fee_history_kapsam"]
        self.assertEqual(kontrol["eksik_blok_sayisi"], 1)
        self.assertEqual(kontrol["tekrar_sayisi"], 1)
        self.assertEqual(kontrol["aralik_disi_sayisi"], 1)
        self.assertEqual(kontrol["fazla_dosya_sayisi"], 1)
        self.assertEqual(kontrol["bloklar"], [self.tam.test_ilk - 2, self.tam.test_ilk - 1, self.tam.test_ilk])
        self.assertEqual(kontroller["fee_history_boyut"]["bloklar"], [self.tam.test_ilk - 1])

    def test_blob_ve_reward_boyutlari_kapsam_tam_olsa_da_kalir(self):
        yol = self.parca("fee")
        for alan in ("baseFeePerBlobGas", "blobGasUsedRatio", "baseFeePerGas", "reward"):
            with self.subTest(alan=alan):
                kayit = json_oku(yol)
                son = kayit["result"][alan].pop()
                json_yaz(yol, kayit, degistir=True)
                kontroller = self.kontrol()
                self.assertTrue(kontroller["fee_history_kapsam"]["gecti"])
                self.assertEqual(kontroller["fee_history_boyut"]["bloklar"], [self.tam.ilk])
                kayit["result"][alan].append(son)
                json_yaz(yol, kayit, degistir=True)

    def test_bozuk_sinirlar_donem_raporlarini_basarisiz_yazar(self):
        yol = self.ayarlar.cikti_klasoru / SINIRLAR
        yol.write_text(SAHTE_ADRES, encoding="utf-8")
        kod, ekran, hata = self.cli()
        self.assertEqual(kod, 1)
        self.assertNotIn(SAHTE_ADRES, ekran + hata)
        self.assertFalse(self.rapor("gelistirme")["kontroller"]["sinirlar"]["gecti"])
        self.assertFalse(self.rapor("test")["kontroller"]["sinirlar"]["gecti"])

    def test_sinir_komsusunun_slot_farki_bozuksa_blok_raporlanir(self):
        yol = self.ayarlar.cikti_klasoru / SINIRLAR
        self.sinirlar["komsu_zamanlari"]["ilk_blok"]["onceki_blok_ts"] -= 1
        json_yaz(yol, self.sinirlar, degistir=True)
        kod, _, _ = self.cli("gelistirme")
        self.assertEqual(kod, 1)
        self.assertEqual(self.rapor("gelistirme")["kontroller"]["sinirlar"]["bloklar"], [self.tam.ilk])
