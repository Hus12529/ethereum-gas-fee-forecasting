"""Kilitli dönem için doğrulanmış veri birleşimi ve dondurulmuş seçimler."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import yaml

from .veri.isle import DAKIKA_SN
from .walk_forward import PROTOKOL_YOLU


TEST = "test"
GELISTIRME = "gelistirme"
ASAMA7 = "asama7"
SECILEN_AYAR_YOLU = PROTOKOL_YOLU.with_name("secilen_ayarlar.yaml")
HIBRIT_YOLU = PROTOKOL_YOLU.with_name("hibrit_secim.yaml")
TAKVIMSIZ = "ML-saf_A+B"
BASE_SECIMLERI = ("ML-saf", "H0", "H1", "LGB-log", "Ridge", "ARIMA-ETS")
TIP_SECIMLERI = ("tip-EWMA", "tip-LGB")


def donemi_denetle(ayarlar, donem):
    if donem not in (GELISTIRME, TEST):
        raise ValueError(f"Bilinmeyen dönem: {donem}")
    if donem == TEST and ayarlar.test_acik is not True:
        raise ValueError("Test kilitli. Çalıştırmak için test_acik: true gerekir.")


def _yaml_sozluk(yol):
    try:
        veri = yaml.safe_load(Path(yol).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as hata:
        raise ValueError(f"YAML okunamadı: {yol}") from hata
    if not isinstance(veri, dict):
        raise ValueError(f"YAML sözlük olmalı: {yol}")
    return veri


@dataclass(frozen=True)
class Secimler:
    base: dict
    tip: dict
    maliyet_tip: dict
    hibrit: dict


def secimleri_oku(ufuklar, secilen_yolu=SECILEN_AYAR_YOLU, hibrit_yolu=HIBRIT_YOLU):
    veri, hibrit = _yaml_sozluk(secilen_yolu), _yaml_sozluk(hibrit_yolu)

    def kimlikler(kume, modeller, alan):
        secimler = veri.get(kume)
        if not isinstance(secimler, dict):
            raise ValueError(f"Eksik seçim kümesi: {kume}")
        sonuc = {}
        for model in modeller:
            satirlar = secimler.get(model)
            if not isinstance(satirlar, dict) or set(satirlar) != set(ufuklar):
                raise ValueError(f"Dondurulmuş ufuk seçimleri eksik veya fazla: {model}")
            for h, satir in satirlar.items():
                kimlik = satir.get(alan) if isinstance(satir, dict) else None
                if not isinstance(kimlik, str) or not kimlik:
                    raise ValueError(f"Dondurulmuş seçim geçersiz: {model} h={h}")
                sonuc[model, h] = kimlik
        return sonuc

    base = kimlikler("modeller", BASE_SECIMLERI, "ayar")
    tip = kimlikler("tip_modelleri", TIP_SECIMLERI, "deneme")
    maliyet = veri["tip_modelleri"].get("maliyet_tip_secimi")
    if (not isinstance(maliyet, dict) or set(maliyet) != set(ufuklar)
            or any(model not in TIP_SECIMLERI for model in maliyet.values())):
        raise ValueError("Dondurulmuş maliyet tip seçimleri geçersiz")
    model = hibrit.get("secilen")
    capalar = {"H0": "A", "H1": "M_h"}
    if (not isinstance(model, str) or model not in capalar or hibrit.get("capa") != capalar[model]
            or hibrit.get("ayarlar") != {h: base[model, h] for h in ufuklar}):
        raise ValueError("Dondurulmuş hibrit seçimi, çapası veya ayarları uyuşmuyor")
    return Secimler(base, tip, maliyet, hibrit)


def secim_haklarini_denetle(secimler, haklar):
    for (model, h), kimlik in secimler.items():
        if model not in haklar or kimlik not in haklar[model]:
            raise ValueError(f"Dondurulmuş seçim izinli aday değil: {model} h={h} {kimlik}")


def _anlar(tablo, kaynak):
    sutun = tablo["t"]
    if sutun.type != pa.int64() or sutun.null_count:
        raise ValueError(f"{kaynak}: t eksiksiz int64 olmalı")
    anlar = sutun.to_numpy()
    if np.any(anlar % DAKIKA_SN) or np.any(np.diff(anlar) <= 0):
        raise ValueError(f"{kaynak}: t sıralı, tekrarsız UTC dakika başı olmalı")
    return anlar


def _esit(sol, sag):
    sol = sol.combine_chunks() if isinstance(sol, pa.ChunkedArray) else sol
    sag = sag.combine_chunks() if isinstance(sag, pa.ChunkedArray) else sag
    if sol.type != sag.type:
        return False
    if pa.types.is_floating(sol.type):
        # Parquet model girdilerinde eksik kayan değerler NaN olarak saklanıyor.
        return (sol.is_null().equals(sag.is_null())
                and np.array_equal(sol.to_numpy(zero_copy_only=False), sag.to_numpy(zero_copy_only=False),
                                   equal_nan=True))
    return sol.equals(sag)


def _ortak_sutunlari_denetle(sol, sag, sol_i, sag_i, alanlar):
    for ad in alanlar:
        if not _esit(sol[ad].take(sol_i), sag[ad].take(sag_i)):
            raise ValueError(f"Çakışan t satırlarında {ad} uyuşmuyor")


def _hedef_donemini_denetle(tablo, t, ufuklar, bas, bit, veri_bas, gecikme):
    kapsam = np.zeros(len(t), dtype=bool)
    for h in ufuklar:
        son_ek = f"_{h}"
        dakika = t + (h - 1) * DAKIKA_SN
        ait = (bas <= dakika) & (dakika < bit)
        kapsam |= ait
        dk = tablo[f"hedef_dakika_bas_{h}"]
        if not _esit(dk, pa.array(dakika, mask=~ait)):
            raise ValueError(f"Hedef dakikası döneme veya ufka uymuyor: h={h}")
        ilk = max(bas, veri_bas + (h - 1) * DAKIKA_SN)
        if not np.array_equal(dakika[ait], np.arange(ilk, bit, DAKIKA_SN)):
            raise ValueError(f"Hedef dakikası ızgarasında eksik veya fazla satır var: h={h}")
        for ad in tablo.column_names:
            if ad.endswith(son_ek) and np.any(tablo[ad].is_valid().to_numpy() & ~ait):
                raise ValueError(f"Dönem dışında değer bulundu: {ad}")
        y = tablo[f"hedef_base_fee_{h}"]
        tip = tablo[f"hedef_tip_blok_p50_{h}"]
        if (y.type != pa.int64() or tip.type != pa.int64()
                or pc.any(pc.less_equal(y, 0)).as_py() or pc.any(pc.less(tip, 0)).as_py()
                or np.any(tip.is_valid().to_numpy() & y.is_null().to_numpy())):
            raise ValueError(f"Base fee veya tip hedefi veri sözleşmesine uymuyor: h={h}")
        etiket = tablo[f"etiket_zamani_{h}"]
        beklenen = pa.array(dakika + DAKIKA_SN + gecikme, mask=y.is_null().to_numpy())
        if not _esit(etiket, beklenen):
            raise ValueError(f"Etiket zamanı hedefin varlığına veya bilgi kesimine uymuyor: h={h}")
    if not np.all(kapsam):
        raise ValueError("Hiçbir ufku bu döneme ait olmayan hedef satırı var")


def birlesik_tablolari_oku(ayarlar, wf, *, ozellikler=True):
    """Hedefleri ufuk bazında döneminden, ortak girdileri tek kopya olarak al."""
    donemi_denetle(ayarlar, TEST)
    donemler = (GELISTIRME, TEST)
    hedefler = [pq.read_table(ayarlar.islenmis / ad / "hedefler.parquet") for ad in donemler]
    sol, sag = hedefler
    if not sol.schema.equals(sag.schema):
        raise ValueError("Geliştirme ve test hedef şemaları uyuşmuyor")
    anlar = [_anlar(tablo, ad) for ad, tablo in zip(donemler, hedefler, strict=True)]
    sinirlar = (wf.veri_bas, wf.test_bas, wf.test_bit)
    for i, (tablo, t) in enumerate(zip(hedefler, anlar, strict=True)):
        _hedef_donemini_denetle(tablo, t, ayarlar.ufuklar, *sinirlar[i:i + 2],
                               wf.veri_bas, ayarlar.bilgi_gecikmesi_sn)
    _, sol_i, sag_i = np.intersect1d(*anlar, assume_unique=True, return_indices=True)
    ufuk_sutunlari = {ad: h for h in ayarlar.ufuklar for ad in sol.column_names if ad.endswith(f"_{h}")}
    ortak = [ad for ad in sol.column_names if ad not in ufuk_sutunlari]
    _ortak_sutunlari_denetle(sol, sag, sol_i, sag_i, ortak)
    t = np.union1d(*anlar)

    indisler = [pa.array(np.searchsorted(an, t), mask=~np.isin(t, an, assume_unique=True)) for an in anlar]
    gelistirme_maskeleri = {h: pa.array(t + (h - 1) * DAKIKA_SN < wf.test_bas) for h in ayarlar.ufuklar}
    sutunlar = {}
    for ad in sol.column_names:
        a, b = (tablo[ad].take(i).combine_chunks() for tablo, i in zip(hedefler, indisler, strict=True))
        h = ufuk_sutunlari.get(ad)
        sutunlar[ad] = pc.coalesce(a, b) if h is None else pc.if_else(gelistirme_maskeleri[h], a, b)
    birlesik = pa.table(sutunlar)
    if not ozellikler:
        return birlesik, None

    girdiler = [pq.read_table(ayarlar.islenmis / ad / "ozellikler.parquet") for ad in donemler]
    if not girdiler[0].schema.equals(girdiler[1].schema):
        raise ValueError("Geliştirme ve test özellik şemaları uyuşmuyor")
    for ad, hedef, girdi in zip(donemler, hedefler, girdiler, strict=True):
        for alan in ("t", "bilinen_blok", "bilgi_yasi_sn"):
            if not _esit(hedef[alan], girdi[alan]):
                raise ValueError(f"{ad}: özellik ve hedef {alan} sütunları uyuşmuyor")
        if "gecmis_yok" in girdi.column_names and not _esit(hedef["gecmis_yok"], girdi["gecmis_yok"]):
            raise ValueError(f"{ad}: özellik ve hedef gecmis_yok sütunları uyuşmuyor")
    _ortak_sutunlari_denetle(*girdiler, sol_i, sag_i, girdiler[0].column_names)
    sag_yeni = np.ones(len(sag), dtype=bool)
    sag_yeni[sag_i] = False
    girdi = pa.concat_tables([girdiler[0], girdiler[1].filter(sag_yeni)])
    girdi = girdi.take(np.argsort(girdi["t"].to_numpy()))
    if not _esit(girdi["t"], birlesik["t"]):
        raise ValueError("Birleşik özellik ve hedef anları uyuşmuyor")
    return birlesik, girdi
