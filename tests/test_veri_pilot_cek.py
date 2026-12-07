import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests
import yaml

from src.veri.pilot_cek import (
    GUN_BILGISI, SONRAKI_BASLIK, PilotHatasi, atomik_yaz, ayarlari_oku, blok_parcalari,
    gunu_cek, json_oku, main,
)
from src.veri.rpc import RpcHatasi, RpcIstemcisi
from tests.test_veri_rpc import SAHTE_ADRES, SahteSaat, SahteYanit


CONFIG = Path(__file__).resolve().parents[1] / "config" / "veri_pilot.yaml"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


class SentetikPilot:
    def __init__(self, test):
        FIXTURES.mkdir(exist_ok=True)
        tmp = TemporaryDirectory(dir=FIXTURES)
        test.addCleanup(tmp.cleanup)
        self.kok = Path(tmp.name)
        self.gun = date(2026, 9, 1)
        bas = int(datetime(2026, 9, 1, tzinfo=timezone.utc).timestamp())
        self.bas_ts = bas
        self.zamanlar = {99: bas - 12, 100: bas, 101: bas + 12, 102: bas + 86_399,
                         103: bas + 86_400, 104: bas + 86_412}
        self.ayarlar = replace(
            ayarlari_oku(CONFIG), gunler=(self.gun,), blok_sayisi=2, ikili_arama_alt_blok=99,
            cikti_klasoru=self.kok / "ham", kontrol_klasoru=self.kok / "islenmis",
        )
        self.klasor = self.ayarlar.cikti_klasoru / self.gun.isoformat()
        self.gonder = Mock(side_effect=self.yanitla)
        self.saat = SahteSaat()
        self.adresler = {"ETH_RPC_URL_2": SAHTE_ADRES, "ETH_RPC_URL": "https://baslik.sahte.example"}
        self.istemciler = {
            rol: RpcIstemcisi(ad, self.ayarlar.rpc[ad], self.kok / "sahte-env",
                             env_oku=lambda *args, **kwargs: self.adresler,
                             gonder=self.gonder, bekle=self.saat.bekle, saat=self.saat.oku)
            for rol, ad in self.ayarlar.saglayicilar.items()
        }

    def yanitla(self, adres, *, json, **_):
        method, params = json["method"], json["params"]
        if method == "eth_feeHistory":
            assert adres == self.adresler["ETH_RPC_URL_2"]
            adet, son = (int(x, 16) for x in params[:2])
            return SahteYanit(result={
                "oldestBlock": hex(son - adet + 1), "baseFeePerGas": ["0x320"] * (adet + 1),
                "gasUsedRatio": [0.5] * adet, "reward": [["0x1"] * len(params[2])] * adet,
                "baseFeePerBlobGas": ["0x1"] * (adet + 1),
            })
        assert adres == self.adresler["ETH_RPC_URL"]
        if method == "eth_blockNumber":
            return SahteYanit(result=hex(max(self.zamanlar)))
        assert method == "eth_getBlockByNumber" and params[1] is False
        blok = int(params[0], 16)
        return SahteYanit(result={
            "number": hex(blok), "timestamp": hex(self.zamanlar[blok]), "baseFeePerGas": "0x320",
            "gasUsed": "0x32", "gasLimit": "0x64", "transactions": ["0xabc", "0xdef"],
            "hash": "0x1234",
        })

    def cek(self):
        return gunu_cek(self.gun, self.ayarlar, **self.istemciler)

    def cagrilar(self):
        return [(c.kwargs["json"]["method"], c.kwargs["json"]["params"]) for c in self.gonder.call_args_list]

    def gecici_config(self):
        veri = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
        veri.update(gunler=[self.gun.isoformat()], blok_sayisi=self.ayarlar.blok_sayisi,
                    ikili_arama_alt_blok=self.ayarlar.ikili_arama_alt_blok,
                    cikti_klasoru=str(self.ayarlar.cikti_klasoru), kontrol_klasoru=str(self.ayarlar.kontrol_klasoru))
        yol = self.kok / "pilot.yaml"
        yol.write_text(yaml.safe_dump(veri), encoding="utf-8")
        return yol


class PilotCekTesti(unittest.TestCase):
    def test_1024_luk_parcalar_ve_kisa_son_parca(self):
        self.assertEqual(list(blok_parcalari(100, 2149, 1024)),
                         [(100, 1123), (1124, 2147), (2148, 2149)])
        self.assertEqual(list(blok_parcalari(1, 1024, 1024)), [(1, 1024)])

    def test_ikili_arama_ve_ham_dosya_bicimi(self):
        pilot = SentetikPilot(self)
        ozet = pilot.cek()
        bilgi = json_oku(pilot.klasor / GUN_BILGISI)
        self.assertEqual((bilgi["ilk_blok"], bilgi["son_blok"]), (100, 102))
        self.assertEqual(bilgi["onceki_blok_ts"], pilot.bas_ts - 12)
        self.assertEqual(bilgi["ilk_blok_ts"], pilot.bas_ts)
        self.assertEqual(bilgi["son_blok_ts"], pilot.bas_ts + 86_399)
        self.assertEqual(bilgi["sonraki_blok_ts"], pilot.bas_ts + 86_400)
        istekler = [p for m, p in pilot.cagrilar() if m == "eth_feeHistory"]
        self.assertEqual(istekler, [["0x2", "0x65", [10, 50, 90]], ["0x1", "0x66", [10, 50, 90]]])
        fee = json_oku(pilot.klasor / "fee_history_0001.json")
        self.assertEqual(fee["saglayici"], "ETH_RPC_URL_2")
        self.assertEqual(fee["istenen_blockCount"], "0x2")
        self.assertEqual(fee["istenen_newestBlock"], "0x65")
        self.assertEqual(fee["result"]["baseFeePerGas"], ["0x320"] * 3)
        self.assertEqual(fee["result"]["baseFeePerBlobGas"], ["0x1"] * 3)
        self.assertTrue(fee["cekim_zamani_utc"].endswith("Z"))
        baslik = json.loads((pilot.klasor / "basliklar_0001.jsonl").read_text(encoding="utf-8").splitlines()[0])
        self.assertNotIn("transactions", baslik)
        self.assertEqual(baslik["transactions_sayisi"], 2)
        self.assertEqual(baslik["baseFeePerGas"], "0x320")
        self.assertEqual(json_oku(pilot.klasor / SONRAKI_BASLIK)["number"], "0x67")
        self.assertEqual(json_oku(pilot.klasor / "cekim_ozeti.json"), ozet)
        self.assertEqual(ozet["blok_sayisi"], 3)
        self.assertEqual(ozet["parca_sayisi"], 2)
        self.assertEqual(ozet["istek_sayisi"], pilot.gonder.call_count)
        self.assertEqual(ozet["yeniden_deneme_sayisi"], 0)

    def test_kilitli_gune_istek_atilmaz(self):
        pilot = SentetikPilot(self)
        kesirli_kilit = replace(pilot.ayarlar, kilit_siniri_utc=datetime(2026, 9, 23, 12, tzinfo=timezone.utc))
        for gun, ayar in ((date(2026, 9, 24), pilot.ayarlar), (date(2026, 9, 25), pilot.ayarlar),
                          (date(2026, 9, 23), kesirli_kilit)):
            with self.subTest(gun=gun):
                with self.assertRaisesRegex(PilotHatasi, "test kilidi"):
                    gunu_cek(gun, ayar, **pilot.istemciler)
        pilot.gonder.assert_not_called()
        self.assertFalse(pilot.ayarlar.cikti_klasoru.exists())

    def test_cli_kilitli_gun_varsa_rpc_istemcisi_acmaz(self):
        with patch("src.veri.pilot_cek.RpcIstemcisi") as rpc, patch("sys.stderr"):
            kod = main(["--config", str(CONFIG), "--gun", "2026-09-01", "2026-09-24"])
        self.assertEqual(kod, 1)
        rpc.assert_not_called()

    def test_cli_sentetik_cekimi_ve_yeniden_deneme_ozetini_yazar(self):
        pilot = SentetikPilot(self)
        config = pilot.gecici_config()
        ilk_fee = True

        def gecici_hatali_gonder(adres, **kwargs):
            nonlocal ilk_fee
            if ilk_fee and kwargs["json"]["method"] == "eth_feeHistory":
                ilk_fee = False
                return SahteYanit(429)
            return pilot.yanitla(adres, **kwargs)

        pilot.gonder.side_effect = gecici_hatali_gonder
        ekran = io.StringIO()
        with (patch("src.veri.pilot_cek.RpcIstemcisi", side_effect=pilot.istemciler.values()),
              redirect_stdout(ekran)):
            self.assertEqual(main(["--config", str(config), "--gun", pilot.gun.isoformat()]), 0)
        ozet = json_oku(pilot.klasor / "cekim_ozeti.json")
        self.assertEqual(ozet["istek_sayisi"], pilot.gonder.call_count)
        self.assertEqual(ozet["yeniden_deneme_sayisi"], 1)
        self.assertNotIn("0x320", ekran.getvalue())
        self.assertNotIn(SAHTE_ADRES, ekran.getvalue())

    def test_zincir_sonu_gun_icerisindeyse_eksik_gun_yayimlanmaz(self):
        pilot = SentetikPilot(self)
        pilot.zamanlar.pop(104)
        pilot.zamanlar.pop(103)
        with self.assertRaisesRegex(PilotHatasi, "tam blok aralığı"):
            pilot.cek()
        self.assertFalse((pilot.klasor / GUN_BILGISI).is_file())
        self.assertFalse([p for m, p in pilot.cagrilar() if m == "eth_feeHistory"])

    def test_kesintiden_sonra_sadece_eksik_dosyalar_cekilir(self):
        pilot = SentetikPilot(self)
        # Arama sırasında da 102 okunur. Yalnızca son parça başlığı yazılırken hata ver.
        def kesintili_yanit(adres, **kwargs):
            if list(pilot.klasor.glob("basliklar_0002.jsonl.*.tmp")):
                raise requests.ConnectionError(SAHTE_ADRES)
            return pilot.yanitla(adres, **kwargs)

        pilot.gonder.side_effect = kesintili_yanit
        with self.assertRaises(RpcHatasi):
            pilot.cek()
        tamam = [pilot.klasor / ad for ad in
                 (GUN_BILGISI, "fee_history_0001.json", "basliklar_0001.jsonl", "fee_history_0002.json")]
        ilk_halleri = {yol: (yol.read_bytes(), yol.stat().st_mtime_ns) for yol in tamam}
        self.assertFalse((pilot.klasor / "basliklar_0002.jsonl").exists())
        kayit = pilot.klasor / "istek_kaydi.jsonl"
        ilk_kayit = kayit.read_bytes()
        self.assertIn(b'"sonuc": "hata"', ilk_kayit)

        pilot.gonder.reset_mock()
        pilot.gonder.side_effect = pilot.yanitla
        ozet = pilot.cek()
        self.assertEqual(pilot.cagrilar(), [("eth_getBlockByNumber", ["0x66", False]),
                                            ("eth_getBlockByNumber", ["0x67", False])])
        self.assertEqual(ozet["istek_sayisi"], 2)
        self.assertTrue(kayit.read_bytes().startswith(ilk_kayit))
        for yol, ilk_hal in ilk_halleri.items():
            self.assertEqual((yol.read_bytes(), yol.stat().st_mtime_ns), ilk_hal)
        pilot.gonder.reset_mock()
        self.assertEqual(pilot.cek()["istek_sayisi"], 0)
        pilot.gonder.assert_not_called()

    def test_yarim_tmp_dosyasi_tamamlanmis_sayilmaz(self):
        pilot = SentetikPilot(self)
        pilot.klasor.mkdir(parents=True)
        yarim = pilot.klasor / "fee_history_0001.json.tmp"
        yarim.write_text("{", encoding="utf-8")
        pilot.cek()
        self.assertEqual(yarim.read_text(encoding="utf-8"), "{")
        self.assertEqual(json_oku(pilot.klasor / "fee_history_0001.json")["istenen_blockCount"], "0x2")

    def test_atomik_yayin_es_zamanli_tamamlanmis_dosyayi_ezmez(self):
        pilot = SentetikPilot(self)
        hedef = pilot.kok / "yaris.json"

        def yaz(dosya):
            dosya.write('"kaybeden"')
            self.assertFalse(hedef.exists())
            hedef.write_text('"kazanan"', encoding="utf-8")

        atomik_yaz(hedef, yaz)
        self.assertEqual(json_oku(hedef), "kazanan")
        self.assertFalse(list(hedef.parent.glob("*.tmp")))
