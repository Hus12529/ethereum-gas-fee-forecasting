import io
import json
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from src import test_calistir as kosu
from src.veri.isle import IslemeAyarlari
from src.walk_forward import PROTOKOL_YOLU, wf_ayarlari_oku


class OnKontrolTesti(unittest.TestCase):
    def setUp(self):
        # resolve(): geçici klasör kısa ad (RUNNER~1) ya da bağlantı üzerinden gelirse
        # koşucunun çözümlenmiş yol karşılaştırmasıyla aynı biçimde olsun.
        self.kok = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.stdout = self.enterContext(redirect_stdout(io.StringIO()))
        self.config = self.kok / kosu.CONFIG
        self.config.parent.mkdir()
        self.config.write_text("test_acik: false\n", encoding="utf-8")
        self.git("init", "-q")
        self.git("config", "user.name", "Sentetik Test")
        self.git("config", "user.email", "sentetik@example.invalid")
        self.commit("dondur")
        self.enterContext(patch.object(kosu, "PROTOKOL_YOLU", self.config.with_name("protokol.yaml")))

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.kok), *args], check=True, capture_output=True)

    def commit(self, mesaj):
        self.git("add", "--all")
        self.git("commit", "-qm", mesaj)

    def ac(self, *, icerik="test_acik: true\n", etiket=True):
        if etiket:
            self.git("tag", kosu.ETIKET)
        self.config.write_text(icerik, encoding="utf-8")
        self.commit("kilidi ac")

    def reddedilir(self, mesaj):
        with (patch.object(kosu, "ayarlari_oku") as ayar,
              patch.object(kosu, "_adimlar") as adim, patch.object(kosu.pq, "read_table") as oku,
              self.assertRaisesRegex(ValueError, mesaj)):
            kosu.calistir(self.config)
        ayar.assert_not_called()
        adim.assert_not_called()
        oku.assert_not_called()

    def test_kilit_kapali(self):
        self.reddedilir("Test kilitli")

    def test_kirli_agac(self):
        self.ac()
        (self.kok / "izlenmeyen.txt").write_text("kirli", encoding="utf-8")
        self.reddedilir("çalışma ağacı temiz")

    def test_etiket_yok(self):
        self.ac(etiket=False)
        self.reddedilir("etiketi bulunamadı")

    def test_dondurma_sonrasi_baska_dosya(self):
        self.ac()
        (self.kok / "baska.txt").write_text("değişiklik", encoding="utf-8")
        self.commit("baska degisiklik")
        self.reddedilir("tek dosya")

    def test_dondurma_sonrasi_ayni_dosyada_baska_satir(self):
        self.ac(icerik="test_acik: true\nbaska: 1\n")
        self.reddedilir("yalnız test_acik")

    def test_hibrit_uyusmazligi_adimlari_baslatmaz(self):
        self.ac()
        with (patch.object(kosu, "ayarlari_oku", return_value=IslemeAyarlari(
                  None, self.kok / "islenmis", self.kok / "sonuc", (5, 15, 50), 12, 36, (), True)),
              patch.object(kosu, "secimleri_oku", side_effect=ValueError("Hibrit uyuşmuyor")),
              patch.object(kosu, "_adimlar") as adim, patch.object(kosu.pq, "read_table") as oku,
              self.assertRaisesRegex(ValueError, "Hibrit uyuşmuyor")):
            kosu.calistir(self.config)
        adim.assert_not_called()
        oku.assert_not_called()

    def test_kuru_kosu_yalniz_liste_yazar(self):
        kosu.PROTOKOL_YOLU.write_bytes(PROTOKOL_YOLU.read_bytes())
        self.commit("protokolu dondur")
        self.ac()
        wf = wf_ayarlari_oku(PROTOKOL_YOLU)
        tam = SimpleNamespace(hedef_ts={
            "ilk_blok": wf.veri_bas, "test_ilk_blok": wf.test_bas, "bitis_blok": wf.test_bit,
        }.__getitem__)
        ayar = IslemeAyarlari(tam, self.kok / "islenmis", self.kok / "sonuc", (5, 15, 50), 12, 36, (), True)
        with (patch.object(kosu, "ayarlari_oku", return_value=ayar), patch.object(kosu, "isle") as isle,
              patch.object(kosu.pq, "read_table") as oku):
            kosu.calistir(self.config, kuru=True)
        isle.assert_not_called()
        oku.assert_not_called()
        self.assertFalse(ayar.sonuc.exists())
        self.assertIn("1. isleme_ve_hedefler", self.stdout.getvalue())
        self.assertIn("9. nihai_degerlendirme", self.stdout.getvalue())


class SurdurmeTesti(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(io.StringIO()))
        self.kok = Path(self.enterContext(TemporaryDirectory()))

    def test_yari_kesintiden_sonra_biten_adim_atlanir(self):
        a, b, yol = (self.kok / ad for ad in ("a", "b", "kosu_ozeti.json"))
        kimlik = dict(commit="123", etiket=kosu.ETIKET, etiket_commit="456")
        kosulan = []

        def ilk():
            kosulan.append("ilk")
            a.write_bytes(b"deterministik")

        def ikinci():
            kosulan.append("ikinci")
            if kosulan.count("ikinci") == 1:
                raise RuntimeError("sentetik kesinti")
            b.write_bytes(a.read_bytes())

        adimlar = (kosu.Adim("ilk", ilk, (a,)), kosu.Adim("ikinci", ikinci, (b,)))
        with self.assertRaisesRegex(RuntimeError, "sentetik kesinti"):
            kosu._adimlari_yurut(adimlar, yol, kimlik)
        onceki = json.loads(yol.read_bytes())
        self.assertEqual(onceki["adimlar"]["ikinci"][0]["cikis_kodu"], 1)
        ozet = kosu._adimlari_yurut(adimlar, yol, kimlik)
        self.assertEqual(kosulan, ["ilk", "ikinci", "ikinci"])
        self.assertEqual(ozet["adimlar"]["ilk"], onceki["adimlar"]["ilk"])
        self.assertEqual(ozet["adimlar"]["ikinci"][1]["cikis_kodu"], 0)
        self.assertEqual(a.read_bytes(), b.read_bytes())
        baytlar = yol.read_bytes()
        kosu._adimlari_yurut(adimlar, yol, kimlik)
        self.assertEqual(baytlar, yol.read_bytes())
        b.unlink()
        kosu._adimlari_yurut(adimlar, yol, kimlik)
        self.assertEqual(kosulan, ["ilk", "ikinci", "ikinci", "ikinci"])

    def test_sha256_farkinda_dosya_korunur_ve_diger_yayimlar_yapilmaz(self):
        ayarlar = IslemeAyarlari(None, self.kok / "islenmis", self.kok / "sonuc", (5,), 12, 36, (), True)
        gelistirme, test = (ayarlar.islenmis / ad for ad in ("gelistirme", "test"))
        gelistirme.mkdir(parents=True)
        test.mkdir()
        (gelistirme / "bloklar.parquet").write_bytes(b"gecmis")
        bloklar = test / "bloklar.parquet"
        bloklar.write_bytes(b"eski")

        def isle(sahne, donem):
            dizin = sahne.islenmis / donem
            dizin.mkdir()
            (dizin / "bloklar.parquet").write_bytes(b"yeni")
            (dizin / "dakikalar.parquet").write_bytes(b"dakikalar")
            return {}

        def hedef(sahne, donem):
            self.assertEqual((sahne.islenmis / "gelistirme" / "bloklar.parquet").read_bytes(), b"gecmis")
            (sahne.islenmis / donem / "hedefler.parquet").write_bytes(b"hedefler")
            return {}

        with patch.object(kosu, "isle", side_effect=isle), patch.object(kosu, "hedefleri_yaz", side_effect=hedef):
            with self.assertRaisesRegex(ValueError, "SHA-256 farklı"):
                kosu._isle_ve_hedef(ayarlar)
            self.assertEqual(bloklar.read_bytes(), b"eski")
            self.assertFalse((test / "dakikalar.parquet").exists())
            bloklar.write_bytes(b"yeni")
            ozet = kosu._isle_ve_hedef(ayarlar)
            self.assertIs(ozet["sha256"]["bloklar.parquet"]["ayni"], True)
            self.assertEqual((test / "hedefler.parquet").read_bytes(), b"hedefler")
            self.assertTrue(all(s["ayni"] for s in kosu._isle_ve_hedef(ayarlar)["sha256"].values()))


if __name__ == "__main__":
    unittest.main()
