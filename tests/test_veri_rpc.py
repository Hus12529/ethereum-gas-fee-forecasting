import io
import json
import unittest
from unittest.mock import Mock

import requests

from src.veri.rpc import RpcAyarlari, RpcHatasi, RpcIstemcisi


SAHTE_ADRES = "https://sahte.example/anahtar123"


class SahteYanit:
    def __init__(self, durum=200, *, result=None, error=None):
        self.status_code = durum
        self._govde = {"result": result} if error is None else {"error": error}
        self.text = "Sunucu mesajı: " + SAHTE_ADRES

    def json(self):
        return self._govde


class SahteSaat:
    def __init__(self):
        self.zaman = 0.0
        self.beklemeler = []

    def oku(self):
        return self.zaman

    def bekle(self, saniye):
        self.beklemeler.append(saniye)
        self.zaman += saniye


class RpcTesti(unittest.TestCase):
    def hazirla(self, yanitlar, *, aralik=0.1, ust_sinir=120):
        self.gonder = Mock(side_effect=yanitlar)
        self.env_oku = Mock(return_value={"ETH_RPC_URL_2": SAHTE_ADRES})
        self.saat = SahteSaat()
        self.kayit = io.StringIO()
        return RpcIstemcisi(
            "ETH_RPC_URL_2", RpcAyarlari(aralik, 6, 4, 2, ust_sinir, 30), "sahte-env",
            env_oku=self.env_oku, gonder=self.gonder, bekle=self.saat.bekle, saat=self.saat.oku,
        )

    def satirlar(self):
        ham = self.kayit.getvalue()
        self.assertNotIn(SAHTE_ADRES, ham)
        self.assertNotIn("anahtar123", ham)
        return [json.loads(satir) for satir in ham.splitlines()]

    def test_429_bekleme_ve_basarili_yeniden_deneme(self):
        rpc = self.hazirla([SahteYanit(429), SahteYanit(result={"oldestBlock": "0x64"}),
                            SahteYanit(result="0x65")], aralik=4.0)
        output = rpc.istek("eth_feeHistory", ["0x2", "0x65", [10, 50, 90]], kayit=self.kayit)
        self.assertEqual(output, {"oldestBlock": "0x64"})
        self.assertEqual(rpc.istek("eth_blockNumber", [], kayit=self.kayit), "0x65")
        self.assertEqual(self.saat.beklemeler, [4.0, 4.0])
        self.assertEqual((rpc.istek_sayisi, rpc.yeniden_deneme_sayisi), (3, 1))
        bir, iki, uc = self.satirlar()
        self.assertEqual([x["sonuc"] for x in (bir, iki, uc)], ["yeniden_dene", "ok", "ok"])
        self.assertEqual([x["deneme_no"] for x in (bir, iki, uc)], [1, 2, 1])
        self.assertEqual(bir["http_durum"], 429)
        self.assertEqual(bir["saglayici"], "ETH_RPC_URL_2")
        self.assertEqual(bir["params_ozet"], {"ilk_blok": 100, "son_blok": 101, "blok_sayisi": 2})
        self.assertRegex(bir["zaman_utc"], r"^\d{4}-\d\d-\d\dT.*Z$")
        self.assertGreaterEqual(bir["sure_ms"], 0)
        self.env_oku.assert_called_once_with("sahte-env", interpolate=False)
        self.assertEqual(self.gonder.call_args.kwargs["timeout"], 30)
        self.assertFalse(self.gonder.call_args.kwargs["allow_redirects"])

    def test_alti_basarisiz_deneme_ve_bekleme_ust_siniri(self):
        rpc = self.hazirla([SahteYanit(503), SahteYanit(502), SahteYanit(504),
                            requests.Timeout(SAHTE_ADRES), requests.ConnectionError(SAHTE_ADRES),
                            requests.Timeout(SAHTE_ADRES)], ust_sinir=15)
        with self.assertRaisesRegex(RpcHatasi, r"ETH_RPC_URL_2 eth_blockNumber: Timeout$") as hata:
            rpc.istek("eth_blockNumber", [], kayit=self.kayit)
        self.assertNotIn("anahtar123", str(hata.exception))
        self.assertIsNone(hata.exception.__context__)
        self.assertEqual(self.gonder.call_count, 6)
        self.assertEqual(self.saat.beklemeler, [4, 8, 15, 15, 15])
        satirlar = self.satirlar()
        self.assertEqual([x["sonuc"] for x in satirlar], ["yeniden_dene"] * 5 + ["hata"])
        self.assertEqual([x["http_durum"] for x in satirlar], [503, 502, 504, None, None, None])

    def test_rpc_hatasi_yeniden_denenmez_ve_govde_sizmaz(self):
        rpc = self.hazirla([SahteYanit(error={"code": -32602, "message": SAHTE_ADRES,
                                              "data": "anahtar123"})])
        with self.assertRaisesRegex(RpcHatasi, r"RPC hatası \(-32602\)$") as hata:
            rpc.istek("eth_getBlockByNumber", ["0x64", False], kayit=self.kayit)
        self.assertNotIn(SAHTE_ADRES, str(hata.exception))
        self.assertNotIn("anahtar123", str(hata.exception))
        self.assertEqual(self.gonder.call_count, 1)
        self.assertEqual(self.saat.beklemeler, [])
        self.assertEqual(self.satirlar()[0]["sonuc"], "hata")

    def test_diger_http_ve_requests_hatalari_yeniden_denenmez(self):
        for yanit in (SahteYanit(401), requests.exceptions.InvalidURL(SAHTE_ADRES)):
            with self.subTest(yanit=type(yanit).__name__):
                rpc = self.hazirla([yanit])
                with self.assertRaises(RpcHatasi) as hata:
                    rpc.istek("eth_blockNumber", [], kayit=self.kayit)
                self.assertNotIn("anahtar123", str(hata.exception))
                self.assertEqual(self.gonder.call_count, 1)
                self.assertEqual(self.satirlar()[0]["sonuc"], "hata")

class GeciciDurumTesti(unittest.TestCase):
    def test_500_gecici_sayilir(self):
        from src.veri.rpc import GECICI_HTTP_DURUMLARI
        self.assertIn(500, GECICI_HTTP_DURUMLARI)
        self.assertIn(408, GECICI_HTTP_DURUMLARI)
        self.assertNotIn(401, GECICI_HTTP_DURUMLARI)
