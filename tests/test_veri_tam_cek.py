import io
import json
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, get_ident
from unittest.mock import Mock

import yaml

from src.veri.pilot_cek import json_oku, json_yaz
from src.veri.rpc import RpcAyarlari, RpcHatasi, RpcIstemcisi
from src.veri.tam_cek import (
    MERGE_BLOK, SINIRLAR, ayarlari_oku, donem_parcalari, main, parca_yolu,
    sinirlari_oku, sonraki_yolu, zaman_parcasi_yaz,
)
from src.veri.zaman_cikar import zaman_damgalari
from tests.test_veri_rpc import SAHTE_ADRES, SahteSaat, SahteYanit


CONFIG = Path(__file__).resolve().parents[1] / "config" / "veri_tam.yaml"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
SAHTE_FEE = "0xfedcba98"


class SentetikTam:
    def __init__(self, test):
        FIXTURES.mkdir(exist_ok=True)
        tmp = TemporaryDirectory(dir=FIXTURES)
        test.addCleanup(tmp.cleanup)
        self.kok = Path(tmp.name)
        self.ilk = MERGE_BLOK + 2
        self.test_ilk = self.ilk + 5
        self.bitis = self.ilk + 10
        self.zamanlar = {
            self.ilk + i: 1_700_000_000 + 12 * (i + (i >= 2) + 2 * (i >= 8))
            for i in range(-3, 13)
        }
        self.config = self.kok / "tam.yaml"
        self.veri = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
        self.veri.update(
            baslangic_utc=self.utc(self.zamanlar[self.ilk]),
            test_baslangic_utc=self.utc(self.zamanlar[self.test_ilk] - 1),
            bitis_utc=self.utc(self.zamanlar[self.bitis]),
            blok_sayisi=4,
            cikti_klasoru=str(self.kok / "ham"),
            kontrol_klasoru=str(self.kok / "islenmis"),
        )
        self.config_yaz()
        self.ayarlar = ayarlari_oku(self.config)
        self.gonder = {ad: Mock(side_effect=self.yanitla) for ad in ("fee", "zaman")}
        self.acilanlar = []

    @staticmethod
    def utc(ts):
        return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")

    def config_yaz(self):
        self.config.write_text(yaml.safe_dump(self.veri), encoding="utf-8")

    @contextmanager
    def istemci_ac(self, ayarlar, is_adi):
        self.acilanlar.append(is_adi)
        ad = ayarlar.saglayicilar["fee_history" if is_adi == "fee" else "basliklar"]
        saat = SahteSaat()
        yield RpcIstemcisi(
            ad, ayarlar.rpc[ad], self.kok / "hayali-env",
            env_oku=lambda *args, **kwargs: {ad: SAHTE_ADRES},
            gonder=self.gonder[is_adi], bekle=saat.bekle, saat=saat.oku,
            uyarlanir_hiz=ayarlar.uyarlanir_hiz if is_adi == "fee" else None,
        )

    def yanitla(self, _adres, *, json, **_):
        method, params = json["method"], json["params"]
        if method == "eth_blockNumber":
            return SahteYanit(result=hex(max(self.zamanlar)))
        if method == "eth_feeHistory":
            n, son = (int(x, 16) for x in params[:2])
            return SahteYanit(result={
                "oldestBlock": hex(son - n + 1), "baseFeePerGas": [SAHTE_FEE] * (n + 1),
                "gasUsedRatio": [0.5] * n, "reward": [["0x1", "0x2", "0x3", "0x4", "0x5"]] * n,
                "baseFeePerBlobGas": ["0x1"] * (n + 1), "blobGasUsedRatio": [0.0] * n,
            })
        assert method == "eth_getBlockByNumber" and params[1] is False
        blok = int(params[0], 16)
        return SahteYanit(result={
            "number": hex(blok), "timestamp": hex(self.zamanlar[blok]), "baseFeePerGas": SAHTE_FEE,
            "gasLimit": "0x64", "gasUsed": "0x32", "transactions": ["0x1234", "0x5678"],
        })

    def cek(self, is_adi="hepsi"):
        ekran, hatalar = io.StringIO(), io.StringIO()
        with redirect_stdout(ekran), redirect_stderr(hatalar):
            kod = main(["--config", str(self.config), "--is", is_adi], istemci_ac=self.istemci_ac)
        return kod, ekran.getvalue(), hatalar.getvalue()


class TamCekimTesti(unittest.TestCase):
    def test_1024_luk_parcalar_sinirda_yeniden_baslar(self):
        ayarlar = ayarlari_oku(CONFIG)
        sinirlar = {"ilk_blok": 100, "test_ilk_blok": 1125, "bitis_blok": 1127}
        self.assertEqual(list(donem_parcalari(ayarlar, sinirlar, "gelistirme")), [(100, 1123), (1124, 1124)])
        self.assertEqual(list(donem_parcalari(ayarlar, sinirlar, "test")), [(1125, 1126)])

    def test_ikili_arama_ve_dosya_bicimi(self):
        tam = SentetikTam(self)
        kod, ekran, hata = tam.cek()
        self.assertEqual(kod, 0, hata)
        self.assertNotIn(SAHTE_FEE, ekran)
        bilgi = sinirlari_oku(tam.ayarlar)
        for ad, blok in zip(("ilk_blok", "test_ilk_blok", "bitis_blok"), (tam.ilk, tam.test_ilk, tam.bitis)):
            self.assertEqual(bilgi[ad], blok)
            self.assertEqual(bilgi["komsu_zamanlari"][ad], {
                "onceki_blok_ts": tam.zamanlar[blok - 1], "blok_ts": tam.zamanlar[blok],
            })
        for donem, ilk, son in (("gelistirme", tam.ilk, tam.test_ilk), ("test", tam.test_ilk, tam.bitis)):
            fee = json_oku(parca_yolu(tam.ayarlar, donem, "fee", 1))
            self.assertEqual(fee["saglayici"], "ETH_RPC_URL_2")
            self.assertEqual(fee["yuzdelikler"], [10, 25, 50, 75, 90])
            self.assertEqual(fee["istenen_blockCount"], "0x4")
            self.assertEqual(fee["istenen_newestBlock"], hex(ilk + 3))
            self.assertEqual(fee["result"]["baseFeePerGas"], [SAHTE_FEE] * 5)
            self.assertEqual(fee["result"]["blobGasUsedRatio"], [0.0] * 4)
            self.assertTrue(fee["cekim_zamani_utc"].endswith("Z"))
            self.assertEqual(json_oku(sonraki_yolu(tam.ayarlar, donem))["number"], hex(son))
            self.assertEqual(json_oku(parca_yolu(tam.ayarlar, donem, "fee", 2))["istenen_blockCount"], "0x1")
        for ad in ("fee", "zaman"):
            ham = tam.ayarlar.cikti_klasoru
            ozet = json_oku(ham / f"ilerleme_{ad}.json")
            self.assertEqual(ozet["tamamlanan_parca"], 4)
            self.assertEqual(ozet["toplam_parca"], 4)
            self.assertEqual(ozet["istek_sayisi"], tam.gonder[ad].call_count)
            self.assertEqual(ozet["tahmini_kalan_sure_sn"], 0)
            self.assertNotIn(SAHTE_ADRES, (ham / "kayit" / f"{ad}_istekleri.jsonl").read_text(encoding="utf-8"))

    def test_zaman_isi_yalniz_gerekli_basliklari_ister(self):
        tam = SentetikTam(self)
        a, b = tam.ilk, tam.ilk + 8
        for blok in range(a, b + 1):
            tam.zamanlar[blok] = 1_700_000_000 + 12 * (blok - a + (blok >= a + 5))
        istek = Mock(side_effect=lambda method, params: tam.yanitla(None, json={
            "method": method, "params": params,
        }).json()["result"])
        yol = tam.kok / "zaman.jsonl"
        zaman_parcasi_yaz(yol, a, b, istek)
        cagrilar = [int(c.args[1][0], 16) for c in istek.call_args_list]
        self.assertEqual(cagrilar, [a, b, a + 4, a + 6, a + 5])
        basliklar = [json.loads(s) for s in yol.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([int(x["number"], 16) for x in basliklar], sorted(cagrilar))
        self.assertTrue(all(x["transactions_sayisi"] == 2 and "transactions" not in x for x in basliklar))
        self.assertEqual(zaman_damgalari(a, b, basliklar), {i: tam.zamanlar[i] for i in range(a, b + 1)})

    def test_biri_hata_verdiginde_diger_is_tamamlanir(self):
        for bozulan, tamamlanan in (("fee", "zaman"), ("zaman", "fee")):
            with self.subTest(bozulan=bozulan):
                tam = SentetikTam(self)
                ham = tam.ayarlar.cikti_klasoru
                # Sınırlar hazırken iki işin kendi gönderimini aynı anda başlatmasını doğrula.
                self.assertEqual(tam.cek("zaman")[0], 0)
                for yol in ham.glob("*/zaman/*.jsonl"):
                    yol.unlink()
                bulusma = Barrier(2, timeout=5)
                threadler = {}

                def yanit_ver(ad):
                    def gonder(*args, **kwargs):
                        if ad not in threadler:
                            threadler[ad] = get_ident()
                            bulusma.wait()
                        if ad == bozulan:
                            return SahteYanit(error={"code": -1, "message": SAHTE_ADRES})
                        return tam.yanitla(*args, **kwargs)
                    return gonder

                for ad in ("fee", "zaman"):
                    tam.gonder[ad].side_effect = yanit_ver(ad)
                kod, ekran, hata = tam.cek()
                self.assertEqual(kod, 1)
                self.assertIn(f"{bozulan} işi durdu", hata)
                self.assertIn("RPC hatası (-1)", hata)
                self.assertNotIn(SAHTE_ADRES, ekran + hata)
                self.assertNotEqual(threadler["fee"], threadler["zaman"])
                self.assertEqual(json_oku(ham / f"ilerleme_{tamamlanan}.json")["tamamlanan_parca"], 4)
                self.assertFalse(parca_yolu(tam.ayarlar, "gelistirme", bozulan, 1).exists())
                kayit = ham / "kayit" / f"{bozulan}_istekleri.jsonl"
                self.assertNotIn(SAHTE_ADRES, kayit.read_text(encoding="utf-8"))

    def test_devam_tamamlananlari_atlar_ve_ham_dosyalari_korur(self):
        tam = SentetikTam(self)
        self.assertEqual(tam.cek()[0], 0)
        ham = tam.ayarlar.cikti_klasoru
        eksik = parca_yolu(tam.ayarlar, "gelistirme", "fee", 2)
        eksik.unlink()
        yollar = [ham / SINIRLAR, *ham.glob("*/*/fee_*.json"), *ham.glob("*/zaman/*.jsonl")]
        eski = {yol: (yol.read_bytes(), yol.stat().st_mtime_ns) for yol in yollar}
        for gonder in tam.gonder.values():
            gonder.reset_mock()
        self.assertEqual(tam.cek()[0], 0)
        tam.gonder["zaman"].assert_not_called()
        self.assertEqual(tam.gonder["fee"].call_count, 1)
        self.assertEqual(tam.gonder["fee"].call_args.kwargs["json"]["params"][1], hex(tam.test_ilk - 1))
        self.assertTrue(eksik.is_file())
        self.assertEqual({yol: (yol.read_bytes(), yol.stat().st_mtime_ns) for yol in yollar}, eski)

    def test_yalniz_fee_zaman_siniri_bulur_ama_zaman_parcasi_yazmaz(self):
        tam = SentetikTam(self)
        self.assertEqual(tam.cek("fee")[0], 0)
        self.assertEqual(tam.acilanlar, ["zaman", "fee"])
        self.assertFalse(parca_yolu(tam.ayarlar, "test", "zaman", 1).exists())
        self.assertFalse((tam.ayarlar.cikti_klasoru / "ilerleme_zaman.json").exists())
        tam.acilanlar.clear()
        self.assertEqual(tam.cek("fee")[0], 0)
        self.assertEqual(tam.acilanlar, [])

    def test_merge_oncesi_baslangic_ve_gecersiz_kayit_reddedilir(self):
        tam = SentetikTam(self)
        tam.veri["baslangic_utc"] = tam.utc(tam.zamanlar[MERGE_BLOK] - 1)
        tam.config_yaz()
        kod, _, hata = tam.cek()
        self.assertEqual(kod, 1)
        self.assertIn("Merge öncesinde", hata)
        yol = tam.ayarlar.cikti_klasoru / SINIRLAR
        self.assertFalse(yol.exists())
        tam.gonder["fee"].assert_not_called()

        tam.veri["baslangic_utc"] = tam.ayarlar.donem_utc["baslangic_utc"]
        tam.config_yaz()
        self.assertEqual(tam.cek()[0], 0)
        bilgi = json_oku(yol)
        bilgi["komsu_zamanlari"]["test_ilk_blok"]["onceki_blok_ts"] = tam.zamanlar[tam.test_ilk]
        json_yaz(yol, bilgi, degistir=True)
        tam.acilanlar.clear()
        self.assertEqual(tam.cek()[0], 1)
        self.assertEqual(tam.acilanlar, [])

    def test_kisa_fee_yaniti_tamamlanmis_dosya_yayimlamaz(self):
        tam = SentetikTam(self)
        tam.gonder["fee"].return_value = SahteYanit(result={"oldestBlock": hex(tam.ilk)})
        tam.gonder["fee"].side_effect = None
        kod, _, hata = tam.cek("fee")
        self.assertEqual(kod, 1)
        self.assertIn("dizi boyutu", hata)
        self.assertFalse(parca_yolu(tam.ayarlar, "gelistirme", "fee", 1).exists())


class UyarlanirHizTesti(unittest.TestCase):
    def test_hiz_araligi_artis_azalis_bekleme_ve_sinirlar(self):
        ayar = ayarlari_oku(CONFIG)
        saat, kayit = SahteSaat(), io.StringIO()
        gonder = Mock(side_effect=[SahteYanit(429), SahteYanit(result={})])
        rpc = RpcIstemcisi(
            "ETH_RPC_URL_2", RpcAyarlari(2.0, 2, 0.5, 2, 1, 30), "hayali-env",
            gonder=gonder, env_oku=lambda *a, **k: {"ETH_RPC_URL_2": SAHTE_ADRES},
            bekle=saat.bekle, saat=saat.oku, uyarlanir_hiz=ayar.uyarlanir_hiz,
        )

        def istek():
            return rpc.istek("eth_blockNumber", [], kayit=kayit)

        istek()
        self.assertEqual(rpc.istek_araligi_sn, 3.0)
        self.assertEqual(saat.beklemeler, [3.0])
        gonder.side_effect = None
        gonder.return_value = SahteYanit(result={})
        for _ in range(23):
            istek()
        self.assertEqual(rpc.istek_araligi_sn, 3.0)
        istek()
        self.assertEqual(rpc.istek_araligi_sn, 2.7)
        for _ in range(500):
            istek()
        self.assertEqual(rpc.istek_araligi_sn, 1.0)
        gonder.return_value = SahteYanit(503)
        for _ in range(4):
            with self.assertRaises(RpcHatasi):
                istek()
        self.assertEqual(rpc.istek_araligi_sn, 8.0)
        gonder.return_value = SahteYanit(result={})
        for _ in range(24):
            istek()
        gonder.return_value = SahteYanit(502)
        with self.assertRaises(RpcHatasi):
            istek()
        gonder.return_value = SahteYanit(result={})
        istek()
        self.assertEqual(rpc.istek_araligi_sn, 8.0)
        self.assertNotIn(SAHTE_ADRES, kayit.getvalue())
