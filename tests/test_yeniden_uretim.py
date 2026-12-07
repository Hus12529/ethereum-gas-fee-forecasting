import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from src import yeniden_uretim as yu


class NormalOzetTest(unittest.TestCase):
    def test_python_yorum_ve_docstring_degisikligi_ozeti_degistirmez(self):
        a = b'"""Eski."""\nx = 1  # yorum\n\ndef f():\n    """Belge."""\n    return x\n'
        b = b'"""Yeni."""\nx = 1\n\ndef f():\n    """Ba\xc5\x9fka."""\n    return x\n'
        self.assertEqual(yu.normal_ozet("src/a.py", a), yu.normal_ozet("src/a.py", b))

    def test_python_kod_degisikligi_ozeti_degistirir(self):
        a = b"x = 1\n"
        b = b"x = 2\n"
        self.assertNotEqual(yu.normal_ozet("src/a.py", a), yu.normal_ozet("src/a.py", b))

    def test_isleme_yaml_test_acik_ve_yorum_haric(self):
        a = b"# yorum\nufuklar: [5, 15, 50]\ntest_acik: false\n"
        b = b"ufuklar: [5, 15, 50]\ntest_acik: true\n"
        self.assertEqual(yu.normal_ozet("config/isleme.yaml", a), yu.normal_ozet("config/isleme.yaml", b))
        c = b"ufuklar: [5, 15, 60]\ntest_acik: true\n"
        self.assertNotEqual(yu.normal_ozet("config/isleme.yaml", a), yu.normal_ozet("config/isleme.yaml", c))

    def test_baska_yaml_test_acik_haric_tutulmaz(self):
        a = b"test_acik: false\n"
        b = b"test_acik: true\n"
        self.assertNotEqual(yu.normal_ozet("config/x.yaml", a), yu.normal_ozet("config/x.yaml", b))

    def test_metin_satir_sonu_normalize(self):
        self.assertEqual(yu.normal_ozet("requirements.txt", b"a==1\r\n"), yu.normal_ozet("requirements.txt", b"a==1\n"))


class ManifestTest(unittest.TestCase):
    def test_depodaki_dosyalar_manifestle_uyusur(self):
        self.assertEqual(len(yu.manifesti_denetle()), 64)

    def test_degisen_kod_yakalanir(self):
        manifest = json.loads(yu.MANIFEST_YOLU.read_text(encoding="utf-8"))
        hedef = "src/modeller/temel.py"
        self.assertIn(hedef, manifest["dosyalar"])
        with tempfile.TemporaryDirectory() as klasor:
            kok = Path(klasor)
            for goreli in manifest["dosyalar"]:
                (kok / goreli).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(yu.KOK / goreli, kok / goreli)
            yu.manifesti_denetle(kok)
            with (kok / hedef).open("a", encoding="utf-8") as dosya:
                dosya.write("\nEK_SABIT = 1\n")
            with self.assertRaisesRegex(ValueError, "temel.py"):
                yu.manifesti_denetle(kok)
            (kok / hedef).unlink()
            with self.assertRaisesRegex(ValueError, "eksik: src/modeller/temel.py"):
                yu.manifesti_denetle(kok)


class KarsilastirmaTest(unittest.TestCase):
    def _yaz(self, yol, metin):
        yol.write_text(metin, encoding="utf-8", newline="")

    def test_ayni_tolerans_farkli_eksik(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            ref, yeni = Path(a), Path(b)
            self._yaz(ref / "ayni.csv", "model,skill\nH0,0.1376\n")
            self._yaz(yeni / "ayni.csv", "model,skill\nH0,0.13760000000001\n")
            self._yaz(ref / "farkli.csv", "model,skill\nH0,0.1376\n")
            self._yaz(yeni / "farkli.csv", "model,skill\nH0,0.1377\n")
            self._yaz(ref / "eksik.csv", "a\n1\n")
            self._yaz(ref / "boyut.csv", "a\n1\n")
            self._yaz(yeni / "boyut.csv", "a\n1\n2\n")
            self._yaz(ref / "ozet.json", '{"a": [1, "x", NaN]}')
            self._yaz(yeni / "ozet.json", '{"a": [1.0000000000001, "x", NaN]}')
            self._yaz(ref / "kosu_ozeti.json", '{"zaman": 1}')
            sonuc = yu.tablolari_karsilastir(yeni, ref)
        self.assertEqual(sonuc, {
            "ayni.csv": "aynı", "boyut.csv": "farklı (boyut)", "eksik.csv": "eksik",
            "farkli.csv": "farklı (1 hücre)", "ozet.json": "aynı",
        })


class KuruKosuTest(unittest.TestCase):
    def test_kuru_kosu_veri_okumadan_adimlari_listeler(self):
        with tempfile.TemporaryDirectory() as klasor:
            cikti = io.StringIO()
            with contextlib.redirect_stdout(cikti):
                kod = yu.main(["--config", str(yu.KOK / "config" / "isleme.yaml"), "--kuru",
                               "--cikti", klasor, "--ham", str(Path(klasor) / "ham")])
            self.assertEqual(kod, 0)
            self.assertEqual(list(Path(klasor).iterdir()), [])
        metin = cikti.getvalue()
        self.assertIn("1. gelistirme_isleme", metin)
        self.assertIn("12. nihai_degerlendirme", metin)

    def test_baska_config_reddedilir(self):
        with tempfile.TemporaryDirectory() as klasor:
            yol = Path(klasor) / "isleme.yaml"
            shutil.copyfile(yu.KOK / "config" / "isleme.yaml", yol)
            hata = io.StringIO()
            with contextlib.redirect_stderr(hata):
                self.assertEqual(yu.main(["--config", str(yol), "--kuru"]), 1)
        self.assertIn("config/isleme.yaml", hata.getvalue())


if __name__ == "__main__":
    unittest.main()
