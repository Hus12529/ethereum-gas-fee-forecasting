"""Base fee ve tip tahminlerini birleştirip tanımlı gas senaryolarını ölçer."""

import argparse
import sys
from itertools import groupby
from math import isfinite
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

from .cekirdek_deney import _capa_tablolari, _olaylari_oku, _sutun_esit, _tahmini_denetle, _tahmin_yolu, _ucret_dizisi
from .degerlendirme import olcutler
from .degerlendirme.sicrama import olay_agirlikli_mae
from .ml_calistir import _csv_oku, _csv_yaz
from .modeller.temel import WEI_GWEI
from .test_verisi import ASAMA7, HIBRIT_YOLU, SECILEN_AYAR_YOLU, TEST, secimleri_oku
from .tip_calistir import (
    ALT_KUMELER, RAPOR_KUMELERI, TIP_AYAR_YOLU, TIP_MODELLERI, _asama6_hazirla, _olay_sayilari, _rapor_maskeleri,
)
from .veri.isle import INT64_UST, ayarlari_oku
from .veri.tam_cek import TamCekimHatasi
from .walk_forward import PROTOKOL_YOLU


WEI_ETH = 10**18
TIP_ADAYLARI = TIP_MODELLERI[1:]  # Eşit ayar MAE'sinde EWMA önce gelir.
REFERANS = ("P", "tip-pers")
CAPA_CIFTI = ("A", "tip-pers")
BASE_MODELLERI = ("H0", "ML-saf")


def _tip_sec(tip_raporu, h, ayar_bolumu):
    adaylar = {}
    for satir in tip_raporu:
        model = satir["model"]
        if (int(satir["ufuk_dk"]) != h or model not in TIP_ADAYLARI
                or satir["bolum"] != ayar_bolumu or satir["alt_kume"] != "tumu"):
            continue
        if model in adaylar or satir["mae_wei"] in (None, "") or not isfinite(float(satir["mae_wei"])):
            raise ValueError(f"Tip ayar MAE'si tekil ve sonlu olmalı: {model} h={h}")
        adaylar[model] = float(satir["mae_wei"])
    if set(adaylar) != set(TIP_ADAYLARI):
        raise ValueError(f"Tip doğrulamasındaki iki aile için ayar MAE'si gerekli: h={h}")
    return min(TIP_ADAYLARI, key=adaylar.__getitem__)


def _hizala(temel, tip, h, wf, donem="gelistirme"):
    temel = {ad: _tahmini_denetle(tablo, ad, h, wf, donem=donem) for ad, tablo in temel.items()}
    # Tip ile base fee satırları yalnızca referans sütununun adında ayrılır.
    tip = {ad: _tahmini_denetle(tablo.rename_columns([
        "P_wei" if sutun == "tip_son_wei" else sutun for sutun in tablo.column_names
    ]), ad, h, wf, donem=donem) for ad, tablo in tip.items()}
    ref = temel["P"]
    for ad, tablo in (temel | tip).items():
        for alan in ("t", "hedef_dakika_bas"):
            if not _sutun_esit(tablo[alan], ref[alan]):
                raise ValueError(f"{ad}_{h}: {alan} hizalaması uyuşmuyor")
        es = ref if ad in temel else tip["tip-pers"]
        for alan in ("y_wei", "P_wei"):
            if not _sutun_esit(tablo[alan], es[alan]):
                raise ValueError(f"{ad}_{h}: {alan} hizalaması uyuşmuyor")
    return temel, tip


def _tahmin_var(tablo):
    return tablo["gecerli"].to_numpy() & tablo["tahmin_wei"].is_valid().to_numpy()


def _toplam_wei(base_fee, tip):
    if len(base_fee) and np.any(base_fee > INT64_UST - tip):
        # Sentetik uç değerlerde de wei toplamı tam sayı kalır.
        return base_fee.astype(object) + tip.astype(object)
    return base_fee + tip


def _ciftler(secilen):
    diger = next(ad for ad in TIP_ADAYLARI if ad != secilen)
    return {
        REFERANS: "ana", **{(ad, secilen): "ana" for ad in BASE_MODELLERI}, CAPA_CIFTI: "ana",
        **{(ad, diger): "bilgi" for ad in BASE_MODELLERI},
    }


def _maliyet_satirlari(temel, tip, h, secilen, senaryolar, wf, olaylar, donem="gelistirme"):
    ciftler = _ciftler(secilen)
    hedef_gecerli = temel["P"]["gecerli"].to_numpy() & tip["tip-pers"]["gecerli"].to_numpy()
    var = {ad: _tahmin_var(tablo) for ad, tablo in (temel | tip).items()}
    ortak = hedef_gecerli.copy()
    for (base_ad, tip_ad), rol in ciftler.items():
        if rol == "ana":
            ortak &= var[base_ad] & var[tip_ad]

    def toplam(sutun, base_ad, tip_ad, i):
        bf = _ucret_dizisi(temel[base_ad][sutun].take(i), f"{base_ad} {sutun}")
        bahsis = _ucret_dizisi(tip[tip_ad][sutun].take(i), f"{tip_ad} {sutun}")
        return _toplam_wei(bf, bahsis)

    dakika = temel["P"]["hedef_dakika_bas"].to_numpy()
    satirlar = []
    for bolum, kume, maske, olay_no in _rapor_maskeleri(dakika, wf, olaylar, donem):
        ortak_satir = int(np.count_nonzero(maske & ortak))
        toplam_satir = int(np.count_nonzero(maske))
        gecerli_hedef = int(np.count_nonzero(maske & hedef_gecerli))
        for (base_ad, tip_ad), rol in ciftler.items():
            i = np.flatnonzero(maske & ortak & var[base_ad] & var[tip_ad])
            mae_wei = mae_p = skill = olay_mae = None
            if len(i):
                y = toplam("y_wei", *REFERANS, i)
                ref = toplam("tahmin_wei", *REFERANS, i)
                tahmin = toplam("tahmin_wei", base_ad, tip_ad, i)
                mae_p, mae_wei = olcutler.mae(y, ref), olcutler.mae(y, tahmin)
                skill = olcutler.skill(mae_wei, mae_p)
                olay_mae = olay_agirlikli_mae(np.abs(y - tahmin), olay_no[i])
            satirlar.append(dict(
                base_model=base_ad, tip_model=tip_ad, tip_secilen=secilen, rol=rol, ufuk_dk=h,
                bolum=bolum, alt_kume=kume, mae_wei=mae_wei, mae_pers_wei=mae_p, skill=skill,
                mae_gwei=mae_wei / WEI_GWEI if mae_wei is not None else None,
                olay_agirlikli_mae_wei=olay_mae,
                satir_sayisi=toplam_satir, ortak_satir_sayisi=ortak_satir, olculen_satir_sayisi=len(i),
                dusen_satir_sayisi=toplam_satir - ortak_satir,
                gecersiz_hedef_sayisi=toplam_satir - gecerli_hedef,
                eksik_tahmin_sayisi=gecerli_hedef - ortak_satir,
                bilgi_eksik_tahmin_sayisi=ortak_satir - len(i),
                **_olay_sayilari(olay_no[i]),
                **{f"mae_eth_{ad}": gas * mae_wei / WEI_ETH if mae_wei is not None else None
                   for ad, gas in senaryolar.items()},
            ))
    return satirlar


def _tamam(satirlar, h, secilen, donem="gelistirme"):
    onceki = [s for s in satirlar if int(s["ufuk_dk"]) == h]
    kumeler = {(TEST, k) for k in ALT_KUMELER} if donem == TEST else RAPOR_KUMELERI
    beklenen = {(a, b, d, k) for a, b in _ciftler(secilen) for d, k in kumeler}
    return (len(onceki) == len(beklenen) and all(s["tip_secilen"] == secilen for s in onceki)
            and {(s["base_model"], s["tip_model"], s["bolum"], s["alt_kume"]) for s in onceki} == beklenen)


def calistir(ayarlar, *, donem="gelistirme", protokol_yolu=PROTOKOL_YOLU, tip_yolu=TIP_AYAR_YOLU,
             secilen_yolu=SECILEN_AYAR_YOLU, hibrit_yolu=HIBRIT_YOLU):
    asama = TEST if donem == TEST else "dogrulama"
    wf, tip_ayar, ufuklar, sicrama = _asama6_hazirla(ayarlar, donem, asama, None, protokol_yolu, tip_yolu)
    cikti = ayarlar.sonuc / (ASAMA7 if donem == TEST else "asama6")
    if donem == TEST:
        secimler = secimleri_oku(ayarlar.ufuklar, secilen_yolu, hibrit_yolu).maliyet_tip
    else:
        tip_raporu = _csv_oku(cikti / "tip_dogrulama.csv")
        secimler = {h: _tip_sec(tip_raporu, h, tip_ayar["secim"]["bolum"]) for h in ufuklar}
    yol = cikti / "maliyet.csv"
    satirlar = _csv_oku(yol)
    kalan = tuple(h for h in ufuklar if not _tamam(satirlar, h, secimler[h], donem))
    if kalan:
        olaylar = _olaylari_oku(ayarlar, wf, sicrama, donem)
        base_cikti = cikti if donem == TEST else ayarlar.sonuc / "asama4"
        capalar = (((m, h), pq.read_table(_tahmin_yolu(cikti, m, h))) for h in kalan for m in ("P", "A")) \
            if donem == TEST else _capa_tablolari(ayarlar, wf, kalan)
        for h, grup in groupby(capalar, key=lambda girdi: girdi[0][1]):
            temel = {ad: tablo for (ad, _), tablo in grup if ad in ("P", "A")}
            temel.update({m: pq.read_table(_tahmin_yolu(base_cikti, m, h)) for m in BASE_MODELLERI})
            tip = {m: pq.read_table(cikti / "tip_tahminler" / f"{m}_{h}.parquet") for m in TIP_MODELLERI}
            temel, tip = _hizala(temel, tip, h, wf, donem)
            ek = _maliyet_satirlari(temel, tip, h, secimler[h], tip_ayar["maliyet_senaryolari_gas"], wf, olaylar, donem)
            satirlar = [s for s in satirlar if int(s["ufuk_dk"]) != h] + ek
            _csv_yaz(yol, satirlar)
    print(f"Maliyet {'test' if donem == TEST else 'doğrulama'} | yeni ufuk={len(kalan)}")
    return len(kalan)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path, help="İşleme YAML dosyası")
    parser.add_argument("--asama", choices=("dogrulama", TEST), default="dogrulama")
    args = parser.parse_args(argv)
    try:
        donem = TEST if args.asama == TEST else "gelistirme"
        calistir(ayarlari_oku(args.config, donem=donem, kilidi_kontrol_et=True), donem=donem)
    except (OSError, ValueError, OverflowError, TamCekimHatasi) as hata:
        print(f"Maliyet koşusu durdu | {hata}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
