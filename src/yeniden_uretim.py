"""Kilitli test sonuçlarını ham veriden, ayrı bir klasörde yeniden üretir.

Özgün test koşucusu (`src.test_calistir`) değiştirilmez. O koşucu, özgün geliştirme
deposundaki `test-oncesi-dondurma` git etiketini arar ve testin ikinci kez açılmasını
engeller. Yayın kopyasında bu etiket bulunmaz. Bu modül onun yerine şunu yapar:

1. Dondurma manifestini (`config/dondurma_manifesti.json`) denetler: test koşusunu etkileyen
   her kod ve ayar dosyasının davranışa ilişkin içeriği (Python'da yorumlar ve docstring'ler
   hariç sözdizimi ağacı, YAML'da okunan değerler; `test_acik` hariç) dondurma anındakiyle
   aynı olmalıdır.
2. Ham veriden geliştirme dönemi işleme, hedef ve özellik dosyalarını ayrı bir klasörde kurar.
3. Özgün koşucunun dokuz adımını aynı fonksiyonlarla, aynı sırayla yürütür. Çıktılar yalnız
   `--cikti` klasörüne yazılır; özgün sonuçlar ve işlenmiş veriler okunmaz, değiştirilmez.
4. Üretilen tabloları yayımlanmış V1 tablolarıyla (`results/v1/`) karşılaştırır ve raporlar.

Bu bir yeniden üretimdir: seçimler, ayarlar ve modeller dondurulmuş haliyle kullanılır;
hiçbir ayar sonuca göre değiştirilmez.
"""

import argparse
import ast
import csv
import hashlib
import json
import math
import sys
from dataclasses import replace
from pathlib import Path

import yaml

from . import test_calistir
from .hedef import hedefleri_yaz
from .ozellikler import ozellikleri_yaz
from .test_calistir import Adim
from .test_verisi import ASAMA7, GELISTIRME, TEST
from .veri.isle import ayarlari_oku, isle
from .veri.tam_cek import TamCekimHatasi

KOK = Path(__file__).resolve().parents[1]
MANIFEST_YOLU = KOK / "config" / "dondurma_manifesti.json"
REFERANS_YOLU = KOK / "results" / "v1"
VARSAYILAN_CIKTI = KOK / "data" / "processed" / "yeniden_uretim"
KARSILASTIRMA_DISI = {"kosu_ozeti.json"}  # zaman damgası içerir
GORELI_TOLERANS = 1e-9


def _docstringleri_bosalt(agac):
    for dugum in ast.walk(agac):
        if (isinstance(dugum, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                and dugum.body and isinstance(dugum.body[0], ast.Expr)
                and isinstance(dugum.body[0].value, ast.Constant)
                and isinstance(dugum.body[0].value.value, str)):
            dugum.body[0].value.value = ""
    return agac


def normal_ozet(goreli_yol, baytlar):
    """Dosyanın davranışa ilişkin içeriğinin SHA-256 özeti."""
    if goreli_yol.endswith(".py"):
        agac = _docstringleri_bosalt(ast.parse(baytlar.decode("utf-8")))
        icerik = ast.dump(agac).encode("utf-8")
    elif goreli_yol.endswith((".yaml", ".yml")):
        veri = yaml.safe_load(baytlar.decode("utf-8"))
        if goreli_yol == "config/isleme.yaml" and isinstance(veri, dict):
            veri.pop("test_acik", None)
        icerik = json.dumps(veri, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    else:
        icerik = baytlar.replace(b"\r\n", b"\n")
    return hashlib.sha256(icerik).hexdigest()


def manifesti_denetle(kok=KOK, manifest_yolu=MANIFEST_YOLU):
    """Manifestteki her dosyanın özeti tutmazsa ValueError verir."""
    try:
        manifest = json.loads(Path(manifest_yolu).read_text(encoding="utf-8"))
        dosyalar = manifest["dosyalar"]
        surum = manifest["python"]
    except (OSError, KeyError, json.JSONDecodeError) as hata:
        raise ValueError("Dondurma manifesti okunamadı") from hata
    calisan = f"{sys.version_info.major}.{sys.version_info.minor}"
    if calisan != surum:
        raise ValueError(f"Manifest Python {surum} sözdizimi ağacıyla üretildi; çalışan sürüm {calisan}")
    eksik, farkli = [], []
    for goreli, beklenen in sorted(dosyalar.items()):
        yol = Path(kok) / goreli
        if not yol.is_file():
            eksik.append(goreli)
        elif normal_ozet(goreli, yol.read_bytes()) != beklenen:
            farkli.append(goreli)
    if eksik or farkli:
        raise ValueError("Dondurulmuş içerikle uyuşmuyor | eksik: "
                         f"{', '.join(eksik) or '-'} | farklı: {', '.join(farkli) or '-'}")
    return hashlib.sha256(Path(manifest_yolu).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _sayi(deger):
    try:
        return float(deger)
    except (TypeError, ValueError):
        return None


def _hucre_esit(a, b):
    if a == b:
        return True
    x, y = _sayi(a), _sayi(b)
    if x is None or y is None:
        return False
    if math.isnan(x) and math.isnan(y):
        return True
    return abs(x - y) <= GORELI_TOLERANS * max(1.0, abs(y))


def _json_esit(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_json_esit(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_json_esit(x, y) for x, y in zip(a, b))
    return _hucre_esit(a, b)


def tablolari_karsilastir(uretilen, referans):
    """Referans klasöründeki her CSV/JSON'u üretilen klasördeki eşiyle karşılaştırır."""
    sonuc = {}
    for ref in sorted(Path(referans).iterdir()):
        if ref.suffix not in (".csv", ".json") or ref.name in KARSILASTIRMA_DISI:
            continue
        yeni = Path(uretilen) / ref.name
        if not yeni.is_file():
            sonuc[ref.name] = "eksik"
            continue
        if ref.suffix == ".json":
            esit = _json_esit(json.loads(yeni.read_text(encoding="utf-8")),
                              json.loads(ref.read_text(encoding="utf-8")))
            sonuc[ref.name] = "aynı" if esit else "farklı"
            continue
        with ref.open(encoding="utf-8", newline="") as f1, yeni.open(encoding="utf-8", newline="") as f2:
            r, u = list(csv.reader(f1)), list(csv.reader(f2))
        if len(r) != len(u) or any(len(a) != len(b) for a, b in zip(r, u)):
            sonuc[ref.name] = "farklı (boyut)"
            continue
        farkli = sum(not _hucre_esit(x, y) for a, b in zip(u, r) for x, y in zip(a, b))
        sonuc[ref.name] = "aynı" if farkli == 0 else f"farklı ({farkli} hücre)"
    return sonuc


def _ayarlar(config, ham, cikti):
    ayarlar = ayarlari_oku(config, donem=TEST, kilidi_kontrol_et=True)
    tam = ayarlar.tam if ham is None else replace(ayarlar.tam, cikti_klasoru=Path(ham))
    return replace(ayarlar, tam=tam, islenmis=Path(cikti) / "tam", sonuc=Path(cikti) / "sonuclar")


def _adimlar(ayarlar):
    gel = ayarlar.islenmis / GELISTIRME
    hazirlik = (
        Adim("gelistirme_isleme", lambda: isle(ayarlar, GELISTIRME),
             (gel / "bloklar.parquet", gel / "dakikalar.parquet")),
        Adim("gelistirme_hedefler", lambda: hedefleri_yaz(ayarlar, GELISTIRME), (gel / "hedefler.parquet",)),
        Adim("gelistirme_ozellikler",
             lambda: ozellikleri_yaz(replace(ayarlar, sonuc=ayarlar.sonuc / GELISTIRME), GELISTIRME),
             (gel / "ozellikler.parquet",)),
    )
    return hazirlik + test_calistir._adimlar(ayarlar)


def calistir(config, *, ham=None, cikti=VARSAYILAN_CIKTI, referans=REFERANS_YOLU, kuru=False):
    config = Path(config).resolve()
    if config != KOK / "config" / "isleme.yaml":
        raise ValueError("Yeniden üretim bu deponun config/isleme.yaml dosyasını gerektirir")
    manifest_ozeti = manifesti_denetle()
    ayarlar = _ayarlar(config, ham, cikti)
    adimlar = _adimlar(ayarlar)
    kimlik = dict(mod="yeniden_uretim", manifest_sha256=manifest_ozeti)
    if kuru:
        print(f"Manifest denetimi başarılı | {manifest_ozeti}")
        print(f"Ham veri: {ayarlar.tam.cikti_klasoru} | çıktı: {Path(cikti)}")
        for i, adim in enumerate(adimlar, start=1):
            print(f"{i}. {adim.ad}")
        return None
    hedef = ayarlar.sonuc / ASAMA7
    hedef.mkdir(parents=True, exist_ok=True)
    with test_calistir._kosu_kilidi(hedef / "kosu.lock"):
        test_calistir._adimlari_yurut(adimlar, hedef / "kosu_ozeti.json", kimlik)
    karsilastirma = tablolari_karsilastir(hedef, referans)
    (Path(cikti) / "karsilastirma.json").write_text(
        json.dumps(karsilastirma, ensure_ascii=False, indent=2), encoding="utf-8")
    for ad, durum in karsilastirma.items():
        print(f"{ad} | {durum}")
    return karsilastirma


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--ham", type=Path, help="Ham tam çekim klasörü (varsayılan: config'teki ham_klasoru)")
    parser.add_argument("--cikti", type=Path, default=VARSAYILAN_CIKTI)
    parser.add_argument("--referans", type=Path, default=REFERANS_YOLU)
    parser.add_argument("--kuru", action="store_true", help="Yalnız manifest denetimi ve adım listesi")
    args = parser.parse_args(argv)
    try:
        sonuc = calistir(args.config, ham=args.ham, cikti=args.cikti, referans=args.referans, kuru=args.kuru)
    except (OSError, ValueError, OverflowError, TamCekimHatasi) as hata:
        print(f"Yeniden üretim durdu | {hata}", file=sys.stderr)
        return 1
    if sonuc is not None and any(durum != "aynı" for durum in sonuc.values()):
        print("Yeniden üretim tamamlandı, ama bazı tablolar yayımlanmış V1 tablolarından farklı.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
