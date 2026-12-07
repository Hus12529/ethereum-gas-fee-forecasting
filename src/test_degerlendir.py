"""Dondurulmuş tahminlerden Aşama 7 ve keşif amaçlı doğrulama tablolarını üretir."""

import argparse
import json
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

from . import cekirdek_deney as cekirdek, ml_calistir as ml
from .degerlendirme import olcutler
from .degerlendirme.belirsizlik import (
    alt_sinir, blok_baslangiclari, bootstrap_delta_skill, dm_testi, holm, protokol_ayarlari_oku,
)
from .degerlendirme.sicrama import olay_agirlikli_mae
from .modeller.temel import WEI_GWEI
from .test_verisi import (
    ASAMA7, GELISTIRME, HIBRIT_YOLU, SECILEN_AYAR_YOLU, TAKVIMSIZ, TEST,
    donemi_denetle, secimleri_oku,
)
from .veri.isle import DAKIKA_SN, ayarlari_oku
from .veri.pilot_cek import atomik_yaz
from .veri.tam_cek import TamCekimHatasi
from .walk_forward import HAFTA_SN, PROTOKOL_YOLU, pazartesi_tabani, wf_ayarlari_oku


PROTOKOL_METNI = PROTOKOL_YOLU.parents[1] / "docs" / "protokol.md"
MODELLER = (*cekirdek.MODELLER, TAKVIMSIZ)
RAPORLAR = (
    "uclu_karsilastirma.csv", "bootstrap.csv", "basari_hukmu.json", "haftalik_farklar.csv",
    "hafta_disarida.csv", "yon_dogrulugu.csv", "ablasyon_takvim.csv", "tip.csv", "aralik.csv",
    "maliyet.csv", "ozet.json",
)


def ana_ufuklari_oku(ufuklar, yol=PROTOKOL_METNI):
    # §9'un ana ufukları YAML'da ayrı bir alan olarak bulunmuyor.
    eslesme = re.findall(r"^- \*\*Ortak üstünlük:\*\* .*?\*\*h = (.+?)\*\*",
                         Path(yol).read_text(encoding="utf-8"), re.MULTILINE)
    if len(eslesme) != 1 or not re.fullmatch(r"\d+ ve h = \d+", eslesme[0]):
        raise ValueError("Protokol §9 ana ufukları tek ve açık bir çift olmalı")
    ana = tuple(map(int, re.findall(r"\d+", eslesme[0])))
    if len(set(ana)) != len(ana) or not set(ana) <= set(ufuklar):
        raise ValueError("Protokol §9 ana ufukları işleme ufuklarıyla uyuşmuyor")
    return ana


@dataclass(frozen=True)
class Eslesme:
    t: np.ndarray
    dakika_indisi: np.ndarray
    gercek: np.ndarray
    tahmin: dict
    hata: dict
    yedek: dict
    olay: np.ndarray
    onceden: np.ndarray
    izgara_sayilari: dict


def _eslestir(tablolar, h, wf, olaylar, donem, bas, bit):
    sirali = {ad: cekirdek._tahmini_denetle(tablo, ad, h, wf, donem=donem)
              for ad, tablo in tablolar.items()}
    ref = sirali["P"]
    for model, tablo in sirali.items():
        for ad in ("t", "hedef_dakika_bas", "y_wei", "P_wei", "gecerli"):
            if not cekirdek._sutun_esit(tablo[ad], ref[ad]):
                raise ValueError(f"{model}_{h} ve P_{h}: {ad} hizalaması uyuşmuyor")
    dakika = ref["hedef_dakika_bas"].to_numpy()
    if np.any((dakika < bas) | (dakika >= bit)):
        raise ValueError(f"h={h}: değerlendirme dışı hedef dakikası")
    n = (bit - bas) // DAKIKA_SN
    if donem == TEST and not np.array_equal(dakika, np.arange(bas, bit, DAKIKA_SN)):
        raise ValueError(f"h={h}: test tahminleri tam hedef dakikası ızgarasını kapsamıyor")
    i = np.searchsorted(olaylar.dakika, dakika)
    if np.any(i == len(olaylar.dakika)) or not np.array_equal(olaylar.dakika[i], dakika):
        raise ValueError(f"h={h}: tahmin hedef dakikası dakika tablosunda yok")
    if not cekirdek._sutun_esit(ref["y_wei"], olaylar.base_fee.take(i)):
        raise ValueError(f"h={h}: gerçek hedef ve dakika base fee değeri uyuşmuyor")
    gecerli = ref["gecerli"].to_numpy()
    hedef_var = ref["y_wei"].is_valid().to_numpy()
    gecmis_var = ref["P_wei"].is_valid().to_numpy()
    beklenen = hedef_var & gecmis_var
    if not np.array_equal(gecerli, beklenen):
        raise ValueError(f"h={h}: geçerlilik bayrağı hedef ve geçmişle uyuşmuyor")
    secim = np.flatnonzero(gecerli)
    t = ref["t"].to_numpy()[secim]
    gercek = cekirdek._ucret_dizisi(ref["y_wei"].take(secim), "y_wei")
    olay = olaylar.olay_no[i[secim]]
    sicrama = olay >= 0
    onceden = sicrama.copy()
    onceden[sicrama] = olaylar.olay_baslari[olay[sicrama]] >= t[sicrama]
    tahmin = {m: cekirdek._ucret_dizisi(tablo["tahmin_wei"].take(secim), f"{m}_{h} tahmin_wei")
              for m, tablo in sirali.items()}
    if np.any(tahmin["P"] <= 0):
        raise ValueError(f"h={h}: yön hesabı için persistence pozitif olmalı")
    hata = {m: np.abs(gercek - dizi).astype(float) for m, dizi in tahmin.items()}
    yedek = {m: tablo["yedek"].to_numpy()[secim] for m, tablo in sirali.items()}
    sayilar = dict(dakika=n, tahmin_satiri=len(dakika), tahmin_satiri_eksik=n - len(dakika),
                   gecerli=len(secim), hedef_eksik=int((~hedef_var).sum()),
                   gecmis_yok=int((~gecmis_var).sum()),
                   tum_yedekler={m: int(tablo["yedek"].to_numpy().sum()) for m, tablo in sirali.items()})
    return Eslesme(t, (dakika[secim] - bas) // DAKIKA_SN, gercek, tahmin, hata, yedek, olay, onceden, sayilar)


def _yon(gercek, tahmin, p, bant):
    siniflar = {-1: "azalis", 0: "yatay", 1: "artis"}
    sonuc = olcutler.yon_dogrulugu(gercek, tahmin, p, bant) if len(gercek) else None
    k = sonuc["karisiklik"] if sonuc else dict.fromkeys(
        ((g, t) for g in siniflar for t in siniflar), 0)
    return dict(
        yon_dogrulugu=sonuc["dogruluk"] if sonuc else None,
        **{f"gercek_{ad}": sum(k[g, t] for t in siniflar) for g, ad in siniflar.items()},
        **{f"tahmin_{ad}": sum(k[g, t] for g in siniflar) for t, ad in siniflar.items()},
        **{f"gercek_{siniflar[g]}_tahmin_{siniflar[t]}": adet for (g, t), adet in k.items()},
    )


def _olcumler(veriler, bolum, hibrit, bant):
    olcumler, yonler, ablasyon = [], [], []
    for h, veri in veriler.items():
        sicrama = veri.olay >= 0
        kumeler = {"tumu": np.ones(len(sicrama), dtype=bool), "sakin": ~sicrama,
                   "sicrama": sicrama, "sicrama_onceden": veri.onceden}
        for kume, secim in kumeler.items():
            y, olay, p = veri.gercek[secim], veri.olay[secim], veri.tahmin["P"][secim]
            n = len(y)
            mae_p = veri.hata["P"][secim].mean() if n else None
            kimlik = dict(bolum=bolum, ufuk_dk=h, alt_kume=kume, dakika_sayisi=n,
                          olay_sayisi=cekirdek._olay_sayisi(olay))
            for model, dizi in veri.hata.items():
                hata = dizi[secim]
                mae = hata.mean() if n else None
                olay_mae = olay_agirlikli_mae(hata, olay)
                olcumler.append(dict(**kimlik, model=model, mae_gwei=mae / WEI_GWEI if n else None,
                                     rmse_gwei=np.sqrt(np.mean(hata**2)) / WEI_GWEI if n else None,
                                     skill=olcutler.skill(mae, mae_p) if n else None,
                                     olay_agirlikli_mae_gwei=olay_mae / WEI_GWEI if olay_mae is not None else None,
                                     yedek_sayisi=int(veri.yedek[model][secim].sum()),
                                     rol="ikincil" if model == TAKVIMSIZ else cekirdek._rol(model, hibrit)))
                yonler.append(dict(**kimlik, model=model, **_yon(y, veri.tahmin[model][secim], p, bant)))
            takvim, takvimsiz = (veri.hata[m][secim].mean() if n else None for m in ("ML-saf", TAKVIMSIZ))
            ablasyon.append(dict(**kimlik, mae_ABC_gwei=takvim / WEI_GWEI if n else None,
                                 mae_AB_gwei=takvimsiz / WEI_GWEI if n else None,
                                 mae_AB_eksi_ABC_gwei=(takvimsiz - takvim) / WEI_GWEI if n else None,
                                 delta_s=olcutler.delta_skill(takvimsiz, takvim, mae_p) if n else None))
    return olcumler, yonler, ablasyon


def _fark(hata, model, referans, secim):
    if not np.any(secim):
        return None, None
    p, r, m = (hata[ad][secim].mean() for ad in ("P", referans, model))
    return olcutler.delta_skill(r, m, p), (r - m) / WEI_GWEI


def _bootstrap_satirlari(veriler, karsilastirmalar, protokol, ana_ufuklar, n, donem):
    ayar = protokol["bootstrap"]
    ana_blok, alfa = ayar["blok_dk"], ayar["alfa"]
    izgaralar = {}
    for h, veri in veriler.items():
        maske = np.zeros(n, dtype=bool)
        maske[veri.dakika_indisi] = True
        hata = {ad: np.zeros(n) for ad in veri.hata}
        for ad, dizi in veri.hata.items():
            hata[ad][veri.dakika_indisi] = dizi
        izgaralar[h] = hata, maske
    satirlar, ana_satirlar = [], []
    for blok in dict.fromkeys((ana_blok, *ayar["duyarlilik_blok_dk"])):
        baslangiclar = blok_baslangiclari(n, blok, ayar["tekrar"], protokol["seed"])
        for h, (hata, maske) in izgaralar.items():
            veri = veriler[h]
            for k in karsilastirmalar:
                m, r = k.model, k.referans
                delta, gwei = _fark(hata, m, r, maske)
                dagilim, gecersiz = bootstrap_delta_skill(hata["P"], hata[r], hata[m], maske, baslangiclar, blok)
                gecerli = dagilim[np.isfinite(dagilim)]
                alt = alt_sinir(gecerli, alfa) if len(gecerli) else None
                satir = dict(
                    donem=donem, yorum="nihai" if donem == TEST else "keşif",
                    karsilastirma=k.ad, model=m, referans=r, tur=k.tur, ufuk_dk=h, blok_dk=blok,
                    delta_s=delta, gwei_farki=gwei, alt_sinir=alt, alfa=alfa, gecersiz_tekrar=gecersiz,
                    bootstrap_se=float(gecerli.std(ddof=1)) if len(gecerli) >= 2 else None,
                    dm_istatistik=None, dm_p_tek_yonlu=None, dm_tanimsiz=None, holm_red=None,
                )
                if blok == ana_blok:
                    try:
                        dm = dm_testi(veri.hata[r], veri.hata[m], protokol["dm_bant_dk"],
                                     dakika=veri.dakika_indisi)
                    except ValueError as hata_dm:
                        satir["dm_tanimsiz"] = str(hata_dm)
                    else:
                        satir.update(dm_istatistik=dm["istatistik"], dm_p_tek_yonlu=dm["p_tek_yonlu"])
                    if k.tur == "ana" and h in ana_ufuklar:
                        ana_satirlar.append(satir)
                satirlar.append(satir)
    # Tanımsız DM, Holm ailesinde yerini korur ve ret üretemez.
    p = [1.0 if s["dm_p_tek_yonlu"] is None else s["dm_p_tek_yonlu"] for s in ana_satirlar]
    for satir, ret in zip(ana_satirlar, holm(p, alfa), strict=True):
        satir["holm_red"] = ret
    return satirlar, ana_satirlar


def _hukum(satirlar, ana_ufuklar, hibrit, esik, donem):
    refler = ("P", "ML-saf", hibrit["capa"])
    beklenen = {(h, r) for h in ana_ufuklar for r in refler}
    if len(satirlar) != len(beklenen) or {(s["ufuk_dk"], s["referans"]) for s in satirlar} != beklenen:
        raise ValueError("§9 başarı ölçütü bileşenleri eksik veya yineleniyor")
    acik = []
    ortak, pratik = True, True
    for s in satirlar:
        alt = s["alt_sinir"]
        ortak_acik = alt is None or alt <= 0
        pratik_acik = s["referans"] == "ML-saf" and (alt is None or alt < esik)
        ortak &= not ortak_acik
        pratik &= not pratik_acik
        if ortak_acik or pratik_acik:
            acik.append({ad: s[ad] for ad in ("ufuk_dk", "referans", "alt_sinir", "delta_s", "gwei_farki")}
                        | {"ortak_esik_acik": ortak_acik, "pratik_esik_acik": pratik_acik})
    return dict(donem=donem, yorum="nihai" if donem == TEST else "keşif", hibrit=hibrit["secilen"],
                ana_ufuklar=ana_ufuklar, pratik_esik=esik, ortak_ustunluk=ortak,
                pratik_ustunluk=ortak and pratik, acik_bilesenler=acik)


def _haftalar(veriler, karsilastirmalar, bas, bit):
    haftalik, disarida = [], []
    for h, veri in veriler.items():
        kayma = (h - 1) * DAKIKA_SN
        ilk = int(pazartesi_tabani(bas - kayma))
        son = int(pazartesi_tabani(bit - DAKIKA_SN - kayma))
        haftalar = pazartesi_tabani(veri.t)
        for T in range(ilk, son + 1, HAFTA_SN):
            hafta = haftalar == T
            for tablo, maske in ((haftalik, hafta), (disarida, ~hafta)):
                for k in karsilastirmalar:
                    delta, gwei = _fark(veri.hata, k.model, k.referans, maske)
                    tablo.append(dict(hafta_bas_utc=cekirdek._utc(T), ufuk_dk=h, model=k.model,
                                      referans=k.referans, tur=k.tur, dakika_sayisi=int(maske.sum()),
                                      delta_s=delta, gwei_farki=gwei))
    return haftalik, disarida


def _gelistirme_ablasyonu(ayarlar, wf, secimler, cikti):
    eksik = [h for h in ayarlar.ufuklar if not cekirdek._tahmin_yolu(cikti, TAKVIMSIZ, h).is_file()]
    if not eksik:
        return
    haklar, sabitler, plan = ml.deney_ayarlari_oku()
    gruplar, = [tuple(k["gruplar"]) for k in plan["kumeler"] if k["ad"] == "A+B"]
    for h, veri in ml._veriyi_oku(ayarlar, wf, tuple(eksik)).items():
        secim = np.flatnonzero(np.isin(veri.bolum, ml.DOGRULAMA_BOLUMLERI[:2]))
        ayar = secimler.base["ML-saf", h]
        sonuc = ml.haftalik_tahmin(veri, secim, "ML-saf", h, ayar, haklar["ML-saf"][ayar],
                                  sabitler, wf, ayarlar, gruplar=gruplar)
        ml._tahminleri_yaz(cekirdek._tahmin_yolu(cikti, TAKVIMSIZ, h), sonuc.tablo)


def _json_yaz(yol, veri):
    atomik_yaz(yol, lambda f: json.dump(veri, f, ensure_ascii=False, indent=2, allow_nan=False), degistir=True)


def calistir(ayarlar, donem=TEST, *, protokol_yolu=PROTOKOL_YOLU, protokol_metni=PROTOKOL_METNI,
             secilen_yolu=SECILEN_AYAR_YOLU, hibrit_yolu=HIBRIT_YOLU):
    donemi_denetle(ayarlar, donem)
    secimler = secimleri_oku(ayarlar.ufuklar, secilen_yolu, hibrit_yolu)
    ana_ufuklar = ana_ufuklari_oku(ayarlar.ufuklar, protokol_metni)
    wf = replace(wf_ayarlari_oku(protokol_yolu), bilgi_gecikmesi_sn=ayarlar.bilgi_gecikmesi_sn)
    protokol = protokol_ayarlari_oku(protokol_yolu)
    test = donem == TEST
    bas, bit = (wf.test_bas, wf.test_bit) if test else (wf.dogrulama_bas, wf.test_bas)
    n = (bit - bas) // DAKIKA_SN
    cikti = ayarlar.sonuc / (ASAMA7 if test else f"{ASAMA7}_{GELISTIRME}")
    asama6 = cikti if test else ayarlar.sonuc / "asama6"
    asama6_raporlari = {
        "tip": "tip.csv" if test else "tip_dogrulama.csv",
        "aralik": "aralik.csv" if test else "aralik_sonuclari.csv",
        "maliyet": "maliyet.csv",
    }
    yan_raporlar = {ad: ml._csv_oku(asama6 / dosya) for ad, dosya in asama6_raporlari.items()}
    if any(not satirlar for satirlar in yan_raporlar.values()):
        raise ValueError("Tip, aralık ve maliyet raporlarının tamamı gerekli")
    olaylar = cekirdek._olaylari_oku(ayarlar, wf, protokol["sicrama"], donem)
    capalar = {} if test else dict(cekirdek._capa_tablolari(ayarlar, wf, ayarlar.ufuklar))
    if not test:
        _gelistirme_ablasyonu(ayarlar, wf, secimler, cikti)
    veriler = {}
    for h in ayarlar.ufuklar:
        tablolar = {}
        for ad in MODELLER:
            if (ad, h) in capalar:
                tablolar[ad] = capalar[ad, h]
            else:
                kaynak = cikti if test or ad == TAKVIMSIZ else ayarlar.sonuc / "asama4"
                tablolar[ad] = pq.read_table(cekirdek._tahmin_yolu(kaynak, ad, h))
        veriler[h] = _eslestir(tablolar, h, wf, olaylar, donem, bas, bit)
    hibrit = secimler.hibrit
    karsilastirmalar = (*cekirdek._karsilastirmalar(hibrit),
                       cekirdek.Karsilastirma("ML-saf", TAKVIMSIZ, "ikincil"))
    bootstrap, ana = _bootstrap_satirlari(veriler, karsilastirmalar, protokol, ana_ufuklar, n, donem)
    hukum = _hukum(ana, ana_ufuklar, hibrit, protokol["pratik_esik"], donem)
    hafta, disarida = _haftalar(veriler, karsilastirmalar, bas, bit)
    uclu, yon, ablasyon = _olcumler(veriler, TEST if test else cekirdek.DOGRULAMA,
                                   hibrit["secilen"], protokol["yon_bandi"])
    raporlar = dict(uclu_karsilastirma=uclu, bootstrap=bootstrap, haftalik_farklar=hafta,
                   hafta_disarida=disarida, yon_dogrulugu=yon, ablasyon_takvim=ablasyon)
    if not test:
        raporlar.update(yan_raporlar)
    cikti.mkdir(parents=True, exist_ok=True)
    for ad, satirlar in raporlar.items():
        ml._csv_yaz(cikti / f"{ad}.csv", satirlar)
    _json_yaz(cikti / "basari_hukmu.json", hukum)
    ozet = dict(donem=donem, yorum=hukum["yorum"], hibrit=hibrit["secilen"], dakika_izgarasi=n,
                bas_utc=cekirdek._utc(bas), bit_utc=cekirdek._utc(bit), ana_ufuklar=ana_ufuklar,
                ufuklar={h: v.izgara_sayilari for h, v in veriler.items()},
                bootstrap=protokol["bootstrap"], seed=protokol["seed"], yon_bandi=str(protokol["yon_bandi"]),
                tablo_satirlari={ad: len(s) for ad, s in (raporlar | yan_raporlar).items()})
    _json_yaz(cikti / "ozet.json", ozet)
    return ozet


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--donem", required=True, choices=(TEST, GELISTIRME))
    args = parser.parse_args(argv)
    try:
        ayarlar = ayarlari_oku(args.config, donem=args.donem, kilidi_kontrol_et=True)
        calistir(ayarlar, args.donem)
    except (OSError, ValueError, OverflowError, TamCekimHatasi) as hata:
        print(f"Değerlendirme durdu | {hata}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
