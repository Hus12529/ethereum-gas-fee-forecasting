"""Base fee için doğrulama döneminde %80 tahmin aralıkları üretir."""

import argparse
import sys
from pathlib import Path

import numpy as np
import pyarrow as pa
from lightgbm.basic import LightGBMError

from .cekirdek_deney import HIBRIT_YOLU, _hibrit_oku, _olaylari_oku
from .degerlendirme import olcutler
from .ml_calistir import (
    DOGRULAMA_BOLUMLERI, LGB_AYAR_YOLU, _anahtar, _csv_oku, _csv_yaz, _tahminleri_yaz,
    _tam_dizi, _veriyi_oku,
)
from .modeller.ogrenen import log_hedef, model_capasi, modeli_egit, tahmin_et, tahmini_geri_cevir
from .modeller.temel import WEI_GWEI
from .test_verisi import ASAMA7, TEST, secim_haklarini_denetle, secimleri_oku
from .tip_calistir import (
    TIP_AYAR_YOLU, _asama6_hazirla, _egitim_indisleri, _erken_ayir, _lgb_ayarlari, _olay_sayilari,
    _rapor_maskeleri, _rapor_tamam, _yaml_oku,
)
from .veri.isle import ayarlari_oku
from .veri.tam_cek import TamCekimHatasi
from .walk_forward import PROTOKOL_YOLU, gerekli_egitim_anlari, pazartesi_tabani, test_kilidi


SECILEN_AYAR_YOLU = PROTOKOL_YOLU.with_name("secilen_ayarlar.yaml")


def _haftalar(veri, secim, wf, ayarlar):
    anlar = veri.t[secim]
    haftalar = pazartesi_tabani(anlar)
    T_listesi = gerekli_egitim_anlari(anlar)
    test_kilidi(T_listesi, wf, test_acik=ayarlar.test_acik)
    for T in T_listesi:
        yield T, np.flatnonzero((haftalar == T) & veri.capa_var[secim])


def _sinir(f, capa):
    # 0 wei burada geçersiz sınırı temsil eder. Parquet'e null olarak yazılır.
    sinir, _ = tahmini_geri_cevir(f, capa, np.zeros(len(capa), dtype=np.int64))
    return sinir


def persistence_sinirlari(veri, secim, kuantiller, wf, ayarlar):
    z = log_hedef(_tam_dizi(veri.y), veri.P)
    sinirlar = np.zeros((len(kuantiller), len(secim)), dtype=np.int64)
    for T, hafta in _haftalar(veri, secim, wf, ayarlar):
        egitim = _egitim_indisleri(veri, z, T, wf)
        if len(egitim) and len(hafta):
            capa = veri.P[secim[hafta]]
            for j, q in enumerate(np.quantile(z[egitim], kuantiller)):
                sinirlar[j, hafta] = _sinir(np.full(len(hafta), q), capa)
    return sinirlar


def _kuantil_sinirlari(veri, secim, model, h, kimlik, parametre, sabitler, ayar, wf, ayarlar):
    capa = model_capasi(model, veri.P, veri.A, veri.X["log_Mh_P"].to_numpy())
    z = log_hedef(_tam_dizi(veri.y), capa)
    sinirlar = np.zeros((len(ayar["kuantiller"]), len(secim)), dtype=np.int64)
    for T, hafta in _haftalar(veri, secim, wf, ayarlar):
        egitim, erken = _erken_ayir(veri.t, _egitim_indisleri(veri, z, T, wf), T, wf)
        if not len(egitim) or not len(erken):
            print(f"Aralık {model} h={h} {kimlik} T={T} | persistence aralığı yedeği", flush=True)
            continue
        for j, alfa in enumerate(ayar["kuantiller"]):
            print(f"Aralık {model} h={h} {kimlik} T={T} q={alfa} | eğitim={len(egitim)}", flush=True)
            try:
                nesne = modeli_egit(model, veri.X.iloc[egitim], z[egitim], veri.X.iloc[erken], z[erken],
                                    parametre, lgb_sabitleri=sabitler, amac=ayar["amac"], alfa=alfa)
                if len(hafta):
                    i = secim[hafta]
                    sinirlar[j, hafta] = _sinir(tahmin_et(nesne, veri.X.iloc[i]), capa[i])
            except (FloatingPointError, OverflowError, LightGBMError) as hata:
                print(f"Aralık {model} h={h} T={T} q={alfa} | persistence aralığı yedeği | {hata}", flush=True)
    return sinirlar


def _aralik_tablosu(veri, secim, pers, model_sinirlari=None):
    var = veri.capa_var[secim]
    if model_sinirlari is None:
        alt, ust = pers
        alt_yedek, ust_yedek = np.zeros_like(pers, dtype=bool)
    else:
        alt_yedek, ust_yedek = (model_sinirlari <= 0) & var
        alt, ust = np.where((model_sinirlari <= 0) & var, pers, model_sinirlari)
    degisti = var & (alt > 0) & (ust > 0) & (alt > ust)
    alt, ust = np.where(degisti, ust, alt), np.where(degisti, alt, ust)
    return pa.table({
        "t": veri.t[secim], "hedef_dakika_bas": veri.dakika[secim], "y_wei": veri.y.take(secim),
        "P_wei": pa.array(veri.P[secim], mask=~var),
        "alt_wei": pa.array(alt, mask=~var | (alt <= 0)),
        "ust_wei": pa.array(ust, mask=~var | (ust <= 0)),
        # Bayraklar, yer değiştirmeden önce yedeğe düşen kuantili gösterir.
        "alt_yedek": alt_yedek, "ust_yedek": ust_yedek, "yer_degisti": degisti,
        "gecerli": veri.gecerli[secim] & (alt > 0) & (ust > 0),
    })


def _aralik_olc(tablo, maske, olay_no, hedef_gecerli):
    tablo = tablo.filter(maske)
    gecerli = tablo["gecerli"].to_numpy()
    olculen = tablo.filter(gecerli)
    kapsama = genislik = None
    if len(olculen):
        kapsama, genislik = olcutler.kapsama(*(olculen[ad].to_numpy() for ad in ("y_wei", "alt_wei", "ust_wei")))
    return dict(
        kapsama_orani=kapsama, ortalama_genislik_gwei=genislik / WEI_GWEI if genislik is not None else None,
        satir_sayisi=len(tablo), olculen_satir_sayisi=len(olculen), gecersiz_sayisi=len(tablo) - len(olculen),
        gecersiz_hedef_sayisi=int(np.count_nonzero(~hedef_gecerli[maske])),
        gecersiz_aralik_sayisi=int(np.count_nonzero(hedef_gecerli[maske] & ~gecerli)),
        yedek_sayisi=int(np.count_nonzero((tablo["alt_yedek"].to_numpy() | tablo["ust_yedek"].to_numpy()))),
        alt_yedek_sayisi=int(np.count_nonzero(tablo["alt_yedek"].to_numpy())),
        ust_yedek_sayisi=int(np.count_nonzero(tablo["ust_yedek"].to_numpy())),
        yer_degistirme_sayisi=int(np.count_nonzero(tablo["yer_degisti"].to_numpy())),
        **_olay_sayilari(olay_no[maske][gecerli]),
    )


def calistir(ayarlar, *, model=None, ufuk=None, donem="gelistirme", protokol_yolu=PROTOKOL_YOLU,
             tip_yolu=TIP_AYAR_YOLU, lgb_yolu=LGB_AYAR_YOLU, secilen_yolu=SECILEN_AYAR_YOLU,
             hibrit_yolu=HIBRIT_YOLU):
    asama = TEST if donem == TEST else "dogrulama"
    wf, tip, ufuklar, sicrama = _asama6_hazirla(ayarlar, donem, asama, ufuk, protokol_yolu, tip_yolu)
    aralik = tip["aralik"]
    modeller = ("pers", *aralik["modeller"])
    if model is not None and model not in modeller:
        raise ValueError(f"Bilinmeyen aralık modeli: {model}")
    modeller = (model,) if model else modeller
    lgb, sabitler = _lgb_ayarlari(lgb_yolu)
    if donem == TEST:
        secimler = secimleri_oku(ayarlar.ufuklar, secilen_yolu, hibrit_yolu)
        if secimler.hibrit["secilen"] not in aralik["modeller"]:
            raise ValueError("Aralık modelleri seçilen hibriti içermiyor")
        kimlikler = {(ad, h): secimler.base[ad, h] for ad in aralik["modeller"] for h in ufuklar}
        secim_haklarini_denetle(kimlikler, dict.fromkeys(aralik["modeller"], lgb))
    else:
        secilen = _yaml_oku(secilen_yolu)["modeller"]
        hibrit = _hibrit_oku(hibrit_yolu)
        if "H0" in aralik["modeller"] and (hibrit["secilen"] != "H0" or hibrit["capa"] != "A"
                                          or any(hibrit["ayarlar"][h] != secilen["H0"][h]["ayar"] for h in ufuklar)):
            raise ValueError("H0 seçimi, çapası veya ayarları dondurulmuş hibrit seçimiyle uyuşmuyor")
        kimlikler = {(ad, h): secilen[ad][h]["ayar"] for ad in modeller if ad != "pers" for h in ufuklar}
    cikti = ayarlar.sonuc / (ASAMA7 if donem == TEST else "asama6")
    cikti.mkdir(parents=True, exist_ok=True)
    yol = cikti / ("aralik.csv" if donem == TEST else "aralik_sonuclari.csv")
    satirlar = _csv_oku(yol)
    veriler = olaylar = None
    yeni = 0
    for h in ufuklar:
        pers = None
        for ad in modeller:
            kimlik = "" if ad == "pers" else kimlikler[ad, h]
            tahmin_yolu = cikti / "aralik_tahminler" / f"{ad}_{h}.parquet"
            onceki = [s for s in satirlar if _anahtar(s) == (ad, h)]
            if (_rapor_tamam(onceki, donem) and all(s["ayar"] == kimlik for s in onceki) and tahmin_yolu.is_file()):
                continue
            if veriler is None:
                veriler = _veriyi_oku(ayarlar, wf, ufuklar, donem=donem)
                olaylar = _olaylari_oku(ayarlar, wf, sicrama, donem)
            veri = veriler[h]
            bolumler = (TEST,) if donem == TEST else DOGRULAMA_BOLUMLERI[:2]
            secim = np.flatnonzero(np.isin(veri.bolum, bolumler))
            if pers is None:
                pers = persistence_sinirlari(veri, secim, aralik["kuantiller"], wf, ayarlar)
            sinirlar = None if ad == "pers" else _kuantil_sinirlari(
                veri, secim, ad, h, kimlik, lgb[kimlik], sabitler, aralik, wf, ayarlar,
            )
            tablo = _aralik_tablosu(veri, secim, pers, sinirlar)
            ek = [dict(model=ad, ufuk_dk=h, ayar=kimlik, bolum=b, alt_kume=k,
                       **_aralik_olc(tablo, maske, olay, veri.gecerli[secim]))
                  for b, k, maske, olay in _rapor_maskeleri(veri.dakika[secim], wf, olaylar, donem)]
            _tahminleri_yaz(tahmin_yolu, tablo)
            satirlar = [s for s in satirlar if _anahtar(s) != (ad, h)] + ek
            _csv_yaz(yol, satirlar)
            yeni += 1
    print(f"Aralık doğrulama | yeni koşu={yeni}")
    return yeni


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path, help="İşleme YAML dosyası")
    parser.add_argument("--model", help="Aralık modeli")
    parser.add_argument("--ufuk", type=int, help="Dakika cinsinden tahmin ufku")
    parser.add_argument("--asama", choices=("dogrulama", TEST), default="dogrulama")
    args = parser.parse_args(argv)
    try:
        donem = TEST if args.asama == TEST else "gelistirme"
        calistir(ayarlari_oku(args.config, donem=donem, kilidi_kontrol_et=True),
                 model=args.model, ufuk=args.ufuk, donem=donem)
    except (OSError, ValueError, OverflowError, TamCekimHatasi) as hata:
        print(f"Aralık koşusu durdu | {hata}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
