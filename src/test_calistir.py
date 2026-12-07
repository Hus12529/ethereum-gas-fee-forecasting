"""Dondurma denetiminden sonra kilitli test koşusunu sırasıyla yürütür."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow.parquet as pq
import yaml

from . import aralik_calistir, cekirdek_deney, istatistik_calistir, maliyet, ml_calistir, tip_calistir
from .degerlendirme.belirsizlik import protokol_ayarlari_oku
from .hedef import hedefleri_yaz
from .ozellikler import ozellikleri_yaz
from .test_degerlendir import RAPORLAR, _json_yaz, ana_ufuklari_oku, calistir as degerlendir
from .test_verisi import (
    ASAMA7, GELISTIRME, HIBRIT_YOLU, SECILEN_AYAR_YOLU, TAKVIMSIZ, TEST,
    donemi_denetle, secim_haklarini_denetle, secimleri_oku,
)
from .veri.isle import DAKIKA_SN, ayarlari_oku, isle
from .veri.tam_cek import TamCekimHatasi
from .walk_forward import PROTOKOL_YOLU


ETIKET = "test-oncesi-dondurma"
CONFIG = "config/isleme.yaml"
ISLENMIS = ("bloklar.parquet", "dakikalar.parquet", "hedefler.parquet")


def _git(kok, *args):
    sonuc = subprocess.run(["git", "--no-optional-locks", "-C", str(kok), *args],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if sonuc.returncode:
        raise ValueError(f"Git denetimi başarısız: {' '.join(args)}")
    return sonuc.stdout


def _yalniz_kilit(eski, yeni):
    kapali = re.compile(rb"(?m)^(test_acik:[ \t]*)false(?=[ \t]*(?:#[^\r\n]*)?\r?$)")
    beklenen, adet = kapali.subn(rb"\g<1>true", eski)
    if adet != 1 or beklenen != yeni:
        raise ValueError("Dondurma etiketinden sonra yalnız test_acik: false → true değişebilir")


def on_kontroller(config):
    # Kilit, Git'e ve diğer yapılandırmalara bakılmadan önce denetlenir.
    config = Path(config).resolve()
    if config != PROTOKOL_YOLU.parents[1] / CONFIG:
        raise ValueError("Aşama 7, çalıştırılan deponun config/isleme.yaml dosyasını gerektirir")
    try:
        config_baytlari = config.read_bytes()
        veri = yaml.safe_load(config_baytlari)
    except (OSError, UnicodeError, yaml.YAMLError) as hata:
        raise ValueError("İşleme yapılandırması okunamadı") from hata
    if not isinstance(veri, dict) or veri.get("test_acik") is not True:
        raise ValueError("Test kilitli. Çalıştırmak için test_acik: true gerekir.")
    kok = Path(_git(config.parent, "rev-parse", "--show-toplevel").decode("utf-8").strip()).resolve()
    if config != kok / CONFIG:
        raise ValueError("Aşama 7, çalıştırılan deponun config/isleme.yaml dosyasını gerektirir")
    if _git(kok, "status", "--porcelain=v1", "--untracked-files=all"):
        raise ValueError("Git çalışma ağacı temiz olmalı")
    commit = _git(kok, "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()
    try:
        dondurma = _git(kok, "rev-parse", "--verify", f"refs/tags/{ETIKET}^{{commit}}").decode("ascii").strip()
    except ValueError as hata:
        raise ValueError(f"Dondurma etiketi bulunamadı: {ETIKET}") from hata
    if _git(kok, "diff", "--name-only", "--no-renames", "-z", dondurma, commit) != CONFIG.encode() + b"\0":
        raise ValueError("Dondurma etiketinden sonra değişen tek dosya config/isleme.yaml olmalı")
    # Git, checkout sırasında satır sonlarını dönüştürebilir. İki commit bayt bayt karşılaştırılır.
    head_config = _git(kok, "show", f"{commit}:{CONFIG}")
    _yalniz_kilit(_git(kok, "show", f"{dondurma}:{CONFIG}"), head_config)
    if head_config.replace(b"\r\n", b"\n") != config_baytlari.replace(b"\r\n", b"\n"):
        raise ValueError("Çalışma ağacındaki işleme yapılandırması HEAD ile uyuşmuyor")
    ayarlar = ayarlari_oku(config, donem=TEST, kilidi_kontrol_et=True)
    secimler = secimleri_oku(ayarlar.ufuklar, SECILEN_AYAR_YOLU, HIBRIT_YOLU)
    wf, tip, ufuklar, _ = tip_calistir._asama6_hazirla(
        ayarlar, TEST, TEST, None, PROTOKOL_YOLU, tip_calistir.TIP_AYAR_YOLU,
    )
    if set(ufuklar) != set(ayarlar.ufuklar) or set(tip["aralik"]["modeller"]) != {
            "ML-saf", secimler.hibrit["secilen"]}:
        raise ValueError("Tip ufukları veya aralık modelleri dondurulmuş seçimlerle uyuşmuyor")
    haklar, _, ablasyon = ml_calistir.deney_ayarlari_oku()
    if (ablasyon["model"] != "ML-saf" or
            [tuple(k["gruplar"]) for k in ablasyon["kumeler"] if k["ad"] == "A+B"] !=
            [ml_calistir.ANA_GRUPLAR[:-1]]):
        raise ValueError("Takvim ablasyonu dondurulmuş A+B kümesiyle uyuşmuyor")
    haklar[istatistik_calistir.MODEL] = istatistik_calistir.denemeleri_oku()
    secim_haklarini_denetle(secimler.base, haklar)
    tip_lgb, _ = tip_calistir._lgb_ayarlari(tip_calistir.LGB_AYAR_YOLU)
    secim_haklarini_denetle(secimler.tip, tip_calistir._tip_adaylari(tip, tip_lgb))
    ana_ufuklari_oku(ayarlar.ufuklar)
    protokol = protokol_ayarlari_oku(PROTOKOL_YOLU)
    if (ayarlar.donem_saniyeleri(TEST) != (wf.test_bas, wf.test_bit)
            or ayarlar.donem_saniyeleri(GELISTIRME) != (wf.veri_bas, wf.test_bas)):
        raise ValueError("Tam çekim dönemleri dondurulmuş protokol sınırlarıyla uyuşmuyor")
    if max(protokol["bootstrap"]["blok_dk"], *protokol["bootstrap"]["duyarlilik_blok_dk"]) > (
            (wf.test_bit - wf.test_bas) // DAKIKA_SN):
        raise ValueError("Bootstrap blokları test ızgarasından uzun")
    return ayarlar, dict(commit=commit, etiket=ETIKET, etiket_commit=dondurma)


def _sha256(yol):
    with yol.open("rb") as dosya:
        return hashlib.file_digest(dosya, "sha256").hexdigest()


def _isle_ve_hedef(ayarlar):
    donemi_denetle(ayarlar, TEST)
    hedef = ayarlar.islenmis / TEST
    with TemporaryDirectory() as klasor:
        gecici = Path(klasor)
        sahne = replace(ayarlar, islenmis=gecici)
        isleme_sayaci = isle(sahne, TEST)
        gelistirme = gecici / GELISTIRME
        gelistirme.mkdir()
        shutil.copyfile(ayarlar.islenmis / GELISTIRME / "bloklar.parquet", gelistirme / "bloklar.parquet")
        hedef_sayaci = hedefleri_yaz(sahne, TEST)
        ozet, farkli = {}, []
        for ad in ISLENMIS:
            yeni = _sha256(gecici / TEST / ad)
            onceki = _sha256(hedef / ad) if (hedef / ad).exists() else None
            ozet[ad] = dict(mevcut_sha256=onceki, uretilen_sha256=yeni,
                            ayni=onceki == yeni if onceki is not None else None)
            print(f"{ad} | mevcut={onceki or 'yok'} | üretilen={yeni}", flush=True)
            if onceki is not None and onceki != yeni:
                farkli.append(ad)
        if farkli:
            raise ValueError(f"SHA-256 farklı: {', '.join(farkli)}. Mevcut çıktılar korundu.")
        hedef.mkdir(parents=True, exist_ok=True)
        for ad, durum in ozet.items():
            if durum["mevcut_sha256"] is None:
                kaynak, cikti = gecici / TEST / ad, hedef / ad
                try:
                    os.link(kaynak, cikti)
                except OSError as hata:
                    if cikti.exists():
                        raise ValueError(f"Yayımlama sırasında çıktı oluşturuldu: {ad}") from hata
                    # Farklı disklerde bağlantı kurulamaz. Atomik yayın için hedef diskinde kopyala.
                    with TemporaryDirectory(dir=hedef) as ayni_disk:
                        kopya = Path(ayni_disk) / ad
                        shutil.copyfile(kaynak, kopya)
                        os.link(kopya, cikti)
    return dict(**isleme_sayaci, **hedef_sayaci, sha256=ozet)


@dataclass(frozen=True)
class Adim:
    ad: str
    calistir: Callable[[], object]
    ciktilar: tuple[Path, ...]
    sayaclar: Callable[[], dict] | None = None


def _rapor_yedekleri(*yollar):
    sonuc = {}
    for yol in yollar:
        satirlar = ml_calistir._csv_oku(yol)
        for s in satirlar:
            if s.get("alt_kume", "tumu") != "tumu":
                continue
            ad = f"{s['model']}_{s['ufuk_dk']}"
            if "kume" in s:
                ad = f"{ad}_{s['kume']}"
            sonuc[ad] = {k: int(v) for k, v in s.items() if "yedek_sayisi" in k and v != ""}
    return sonuc


def _adimlar(ayarlar):
    cikti = ayarlar.sonuc / ASAMA7
    test = ayarlar.islenmis / TEST

    def tahminler(dizin, modeller):
        return tuple(cikti / dizin / f"{ad}_{h}.parquet" for ad in modeller for h in ayarlar.ufuklar)

    def raporlar(*adlar):
        return tuple(cikti / ad for ad in adlar)

    capa = tahminler("tahminler", cekirdek_deney.CAPALAR)
    ml_rapor = raporlar("test_sonuclari.csv", "ablasyon.csv")
    ist_rapor = raporlar("test_sonuclari_arima_ets.csv")
    tip_rapor = raporlar("tip.csv")
    aralik_rapor = raporlar("aralik.csv")
    tip_ayar = tip_calistir._yaml_oku(tip_calistir.TIP_AYAR_YOLU)
    return (
        Adim("isleme_ve_hedefler", lambda: _isle_ve_hedef(ayarlar), tuple(test / ad for ad in ISLENMIS)),
        Adim("ozellikler", lambda: ozellikleri_yaz(replace(ayarlar, sonuc=cikti), TEST),
             (test / "ozellikler.parquet", *raporlar("betalar_test.csv"))),
        Adim("capalar", lambda: cekirdek_deney.test_capalarini_yaz(ayarlar), capa,
             lambda: {y.stem: int(pq.read_table(y, columns=["yedek"])["yedek"].to_numpy().sum()) for y in capa}),
        Adim("ogrenen_modeller_ve_takvim", lambda: ml_calistir.calistir(ayarlar, TEST),
             (*tahminler("tahminler", (*ml_calistir.MODELLER, TAKVIMSIZ)), *ml_rapor),
             lambda: _rapor_yedekleri(*ml_rapor)),
        Adim("arima_ets", lambda: istatistik_calistir.calistir(ayarlar, TEST),
             (*tahminler("tahminler", (istatistik_calistir.MODEL,)), *ist_rapor,
              *raporlar("arima_ets_parametreler.csv")), lambda: _rapor_yedekleri(*ist_rapor)),
        Adim("tip", lambda: tip_calistir.calistir(ayarlar, TEST),
             (*tahminler("tip_tahminler", tip_calistir.TIP_MODELLERI), *tip_rapor),
             lambda: _rapor_yedekleri(*tip_rapor)),
        Adim("aralik", lambda: aralik_calistir.calistir(ayarlar, donem=TEST),
             (*tahminler("aralik_tahminler", ("pers", *tip_ayar["aralik"]["modeller"])), *aralik_rapor),
             lambda: _rapor_yedekleri(*aralik_rapor)),
        Adim("maliyet", lambda: maliyet.calistir(ayarlar, donem=TEST), raporlar("maliyet.csv")),
        Adim("nihai_degerlendirme", lambda: degerlendir(ayarlar, TEST), raporlar(*RAPORLAR)),
    )


@contextmanager
def _kosu_kilidi(yol):
    with yol.open("a+b") as dosya:
        dosya.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(dosya.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(dosya.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as hata:
            raise ValueError("Aynı çıktı dizininde bir test koşusu sürüyor") from hata
        yield


def _zaman():
    return datetime.now(timezone.utc).isoformat()


def _adimlari_yurut(adimlar, yol, kimlik):
    if yol.exists():
        ozet = json.loads(yol.read_text(encoding="utf-8"))
        if any(ozet.get(ad) != deger for ad, deger in kimlik.items()):
            raise ValueError("Mevcut koşu özeti bu commit ve dondurma etiketine ait değil")
    else:
        ozet = dict(**kimlik, adimlar={})
    for adim in adimlar:
        denemeler = ozet["adimlar"].setdefault(adim.ad, [])
        if (denemeler and denemeler[-1]["durum"] == "tamam" and all(y.is_file() for y in adim.ciktilar)):
            print(f"{adim.ad} | tamamlandı, atlandı", flush=True)
            continue
        if denemeler and denemeler[-1]["durum"] == "çalışıyor":
            denemeler[-1].update(durum="kesildi", kesinti_tespit_utc=_zaman())
        deneme = dict(baslangic_utc=_zaman(), bitis_utc=None, durum="çalışıyor", cikis_kodu=None, yedekler={})
        denemeler.append(deneme)
        _json_yaz(yol, ozet)
        print(f"{adim.ad} | başladı", flush=True)
        try:
            sonuc = adim.calistir()
            eksik = [y.name for y in adim.ciktilar if not y.is_file()]
            if eksik:
                raise ValueError(f"{adim.ad}: eksik çıktı {', '.join(eksik)}")
            if adim.sayaclar is not None:
                deneme["yedekler"] = adim.sayaclar()
            if adim.ad == "nihai_degerlendirme":
                deneme["yedekler"] = {h: s["tum_yedekler"] for h, s in sonuc["ufuklar"].items()}
            if adim.ad in ("isleme_ve_hedefler", "ozellikler"):
                deneme["sayaclar"] = {ad: int(v) if hasattr(v, "item") else v for ad, v in sonuc.items()}
        except BaseException as hata:
            deneme.update(durum="hata", cikis_kodu=1, hata=str(hata))
            raise
        else:
            deneme.update(durum="tamam", cikis_kodu=0)
        finally:
            deneme["bitis_utc"] = _zaman()
            _json_yaz(yol, ozet)
        print(f"{adim.ad} | tamamlandı", flush=True)
    return ozet


def calistir(config, *, kuru=False):
    ayarlar, kimlik = on_kontroller(config)
    adimlar = _adimlar(ayarlar)
    if kuru:
        print(f"Ön kontroller başarılı | commit={kimlik['commit']} | etiket={kimlik['etiket']}")
        for i, adim in enumerate(adimlar, start=1):
            print(f"{i}. {adim.ad}")
        return
    cikti = ayarlar.sonuc / ASAMA7
    cikti.mkdir(parents=True, exist_ok=True)
    with _kosu_kilidi(cikti / "kosu.lock"):
        return _adimlari_yurut(adimlar, cikti / "kosu_ozeti.json", kimlik)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--kuru", action="store_true", help="Ön kontroller ve adım listesi")
    args = parser.parse_args(argv)
    try:
        calistir(args.config, kuru=args.kuru)
    except (OSError, ValueError, OverflowError, TamCekimHatasi) as hata:
        print(f"Test koşusu durdu | {hata}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
