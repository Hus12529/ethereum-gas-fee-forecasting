"""Geliştirme tahminlerinden Aşama 5 çekirdek deney raporlarını üretir."""

import argparse
import json
import sys
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import yaml

from .degerlendirme import olcutler
from .degerlendirme.belirsizlik import (
    alt_sinir, blok_baslangiclari, bootstrap_delta_skill, dm_testi, holm,
    protokol_ayarlari_oku, saptanabilir_fark,
)
from .degerlendirme.sicrama import olay_agirlikli_mae, sicrama_isaretle
from .hedef import bilinen_indeksler, blok_dizileri, blok_gecmisini_oku
from .ml_calistir import _csv_yaz, _takvim_kilidi, _tahminleri_yaz
from .modeller.capalar import capa_M_ve_tasma, haftalik_beta_dizileri, haftalik_betalar
from .modeller.temel import WEI_GWEI, slot_sayisi
from .test_verisi import ASAMA7, TEST, birlesik_tablolari_oku, donemi_denetle
from .veri.isle import DAKIKA_SN, ayarlari_oku
from .veri.pilot_cek import atomik_yaz
from .veri.tam_cek import TamCekimHatasi
from .walk_forward import (
    GUN_SN, HAFTA_SN, PROTOKOL_YOLU, bolum_etiketi, gerekli_egitim_anlari,
    pazartesi_tabani, test_kilidi, wf_ayarlari_oku,
)


GELISTIRME = "gelistirme"
HIBRIT_YOLU = PROTOKOL_YOLU.with_name("hibrit_secim.yaml")
CAPALAR = ("P", "A", "M_h")
MODELLER = (*CAPALAR, "ML-saf", "H0", "H1", "LGB-log", "Ridge", "ARIMA-ETS")
DOGRULAMA = "dogrulama_tumu"
DOGRULAMA_BOLUMLERI = ("ayar", "dogrulama_kalan")
ANA_UFUKLAR = (5, 15)
GUC_PENCERE_GUN = 56  # Protokol §10. YAML'da bu pencere için ayrı bir alan yok.
TEKRAR_UYARISI = "protokol dışı tekrar sayısı"
TAHMIN_SEMASI = pa.schema([
    *((ad, pa.int64()) for ad in ("t", "hedef_dakika_bas", "y_wei", "P_wei", "tahmin_wei")),
    ("yedek", pa.bool_()), ("gecerli", pa.bool_()),
])


@dataclass(frozen=True)
class Karsilastirma:
    model: str
    referans: str
    tur: str

    @property
    def ad(self):
        return f"{self.model} vs {self.referans}"


@dataclass(frozen=True)
class Olaylar:
    dakika: np.ndarray
    base_fee: pa.ChunkedArray
    isaret: np.ndarray
    olay_no: np.ndarray
    olay_baslari: np.ndarray


@dataclass(frozen=True)
class OrtakVeri:
    t: np.ndarray
    bolum: np.ndarray
    hata: np.ndarray  # Model sırası MODELLER ile aynı, mutlak hata (wei).
    yedek: np.ndarray
    olay_no: np.ndarray
    sicrama_onceden: np.ndarray
    dakika_indisi: np.ndarray  # Tam doğrulama ızgarasındaki sıra numarası.


def _utc(an):
    return datetime.fromtimestamp(int(an), timezone.utc).isoformat().replace("+00:00", "Z")


def _hibrit_oku(yol):
    try:
        ayarlar = yaml.safe_load(Path(yol).read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as hata:
        raise ValueError("Hibrit seçimi okunamadı") from hata
    if (not isinstance(ayarlar, dict) or ayarlar.get("secilen") not in ("H0", "H1")
            or ayarlar.get("capa") not in ("A", "M_h")):
        raise ValueError("Hibrit YAML dosyasında seçilen ve çapa geçerli olmalı")
    return ayarlar


def _karsilastirmalar(hibrit):
    return (
        *(Karsilastirma(hibrit["secilen"], r, "ana") for r in ("P", "ML-saf", hibrit["capa"])),
        Karsilastirma("M_h", "A", "ikincil"), Karsilastirma("H1", "H0", "ikincil"),
    )


def _tahmin_yolu(dizin, model, h):
    return dizin / "tahminler" / f"{model}_{h}.parquet"


def _sutun_esit(sol, sag):
    return sol.combine_chunks().equals(sag.combine_chunks())


def _dakika_dizisi(sutun):
    if sutun.type != pa.int64() or sutun.null_count:
        raise ValueError("Zaman sütunu eksiksiz int64 olmalı")
    dizi = sutun.to_numpy()
    if np.any(dizi % DAKIKA_SN):
        raise ValueError("Zaman sütunu UTC dakika başlarından oluşmalı")
    return dizi


def _donemi_denetle(dakika, wf, kaynak):
    if np.any(dakika >= wf.test_bas):
        raise ValueError(f"Test kilitli: {kaynak} test başlangıcında ya da sonrasında satır içeriyor")
    if np.any(dakika < wf.veri_bas):
        raise ValueError(f"{kaynak} geliştirme başlangıcından önce satır içeriyor")


def _tahmini_denetle(tablo, model, h, wf, *, donem=GELISTIRME):
    kaynak = f"{model}_{h}"
    if not tablo.schema.equals(TAHMIN_SEMASI):
        raise ValueError(f"{kaynak} tahmin şeması Aşama 4 biçimiyle uyuşmuyor")
    dakika = _dakika_dizisi(tablo["hedef_dakika_bas"])
    if donem == TEST:
        if np.any((dakika < wf.test_bas) | (dakika >= wf.test_bit)):
            raise ValueError(f"{kaynak}: hedef dakikası test dönemi dışında")
    else:
        _donemi_denetle(dakika, wf, kaynak)
    t = _dakika_dizisi(tablo["t"])
    if np.any(dakika != t + (h - 1) * DAKIKA_SN):
        raise ValueError(f"{kaynak} hedef_dakika_bas tahmin anı ve ufukla uyuşmuyor")
    if np.any(t[1:] <= t[:-1]):
        sira = np.argsort(t)
        t = t[sira]
        if np.any(t[1:] == t[:-1]):
            raise ValueError(f"{kaynak} t değerleri tekrarlı")
        tablo = tablo.take(sira)
    if tablo["yedek"].null_count or tablo["gecerli"].null_count:
        raise ValueError(f"{kaynak} yedek ve gecerli bayrakları eksiksiz olmalı")
    if model == "P" and not _sutun_esit(tablo["tahmin_wei"], tablo["P_wei"]):
        raise ValueError(f"{kaynak} tahmin_wei ile P_wei eşit olmalı")
    return tablo


def _hizala(tablolar, h, wf):
    sirali = {model: _tahmini_denetle(tablolar[model], model, h, wf) for model in MODELLER}
    referans = sirali["P"]
    for model in MODELLER[1:]:
        for ad in ("t", "hedef_dakika_bas", "y_wei", "P_wei"):
            if not _sutun_esit(sirali[model][ad], referans[ad]):
                raise ValueError(f"{model}_{h} ve P_{h} arasında {ad} hizalaması uyuşmuyor")
    return sirali


def _olaylari_oku(ayarlar, wf, sicrama, donem=GELISTIRME):
    donemi_denetle(ayarlar, donem)
    donemler = (GELISTIRME, TEST) if donem == TEST else (GELISTIRME,)
    tablolar = [pq.read_table(ayarlar.islenmis / ad / "dakikalar.parquet",
                             columns=["dakika", "base_fee_son"]) for ad in donemler]
    if donem == TEST:
        sinirlar = (wf.veri_bas, wf.test_bas, wf.test_bit)
        for i, tablo in enumerate(tablolar):
            dakika = _dakika_dizisi(tablo["dakika"])
            if not np.array_equal(dakika, np.arange(*sinirlar[i:i + 2], DAKIKA_SN)):
                raise ValueError(f"{donemler[i]} dakika geçmişi tam UTC ızgarasıyla uyuşmuyor")
    tablo = pa.concat_tables(tablolar) if donem == TEST else tablolar[0]
    dakika = _dakika_dizisi(tablo["dakika"])
    if donem != TEST:
        _donemi_denetle(dakika, wf, "dakikalar.parquet")
    base_fee = tablo["base_fee_son"]
    if base_fee.type != pa.int64():
        raise ValueError("base_fee_son sütunu int64 olmalı")
    # Null içeren int64 dizisi float64'e dönüştürülürse büyük wei değerleri yuvarlanabilir.
    isaret, olay_no = sicrama_isaretle(dakika, base_fee.to_pylist(), sicrama)
    isaretli = np.flatnonzero(isaret)
    _, ilk = np.unique(olay_no[isaretli], return_index=True)
    return Olaylar(dakika, base_fee, isaret, olay_no, dakika[isaretli[ilk]])


def _capa_tablolari(ayarlar, wf, ufuklar, donem=GELISTIRME):
    donemi_denetle(ayarlar, donem)
    if donem == TEST:
        hedefler, _ = birlesik_tablolari_oku(ayarlar, wf, ozellikler=False)
    else:
        hedefler = pq.read_table(ayarlar.islenmis / GELISTIRME / "hedefler.parquet", columns=[
            "t", "bilinen_blok", "gecmis_yok",
            *(f"{ad}_{h}" for h in ufuklar for ad in ("hedef_dakika_bas", "hedef_base_fee")),
        ])
    anlar = _dakika_dizisi(hedefler["t"])
    if donem != TEST:
        _donemi_denetle(anlar, wf, "hedefler.parquet t")
    if np.any(anlar[1:] <= anlar[:-1]):
        raise ValueError("hedefler.parquet tahmin anları artan ve tekrarsız olmalı")
    secimler = {}
    for h in ufuklar:
        hedef_dakika = hedefler[f"hedef_dakika_bas_{h}"]
        i = np.flatnonzero(hedef_dakika.is_valid().to_numpy())
        dakika = _dakika_dizisi(hedef_dakika.take(i))
        if donem != TEST:
            _donemi_denetle(dakika, wf, f"hedefler.parquet ufuk={h}")
        if np.any(dakika != anlar[i] + (h - 1) * DAKIKA_SN):
            raise ValueError(f"hedefler.parquet hedef dakikası ufukla uyuşmuyor: {h}")
        secim = dakika >= (wf.test_bas if donem == TEST else wf.dogrulama_bas)
        secimler[h] = (i[secim], dakika[secim])

    alanlar = ("blok", "ts", "base_fee", "next_base_fee", "gas_used_ratio")
    bloklar = blok_dizileri(blok_gecmisini_oku(ayarlar, donem, alanlar), alanlar)
    ts, oran = bloklar["ts"], bloklar["gas_used_ratio"]
    if donem == TEST:
        if np.any((ts < wf.veri_bas) | (ts >= wf.test_bit)):
            raise ValueError("Birleşik blok geçmişi protokol dönemleri dışında")
    else:
        _donemi_denetle(ts, wf, "bloklar.parquet")
    bilinen = bilinen_indeksler(ts, anlar, ayarlar.bilgi_gecikmesi_sn)
    capa_var = bilinen >= 0
    beklenen_blok = pa.array(bloklar["blok"]).take(pa.array(bilinen, mask=~capa_var))
    if (not hedefler["bilinen_blok"].combine_chunks().equals(beklenen_blok)
            or not np.array_equal(hedefler["gecmis_yok"].to_numpy(), ~capa_var)):
        raise ValueError("Hedef tablosunun bilgi kümesi blok geçmişiyle uyuşmuyor")

    haftalar = sorted({T for i, _ in secimler.values() for T in gerekli_egitim_anlari(anlar[i])})
    test_kilidi(haftalar, wf, test_acik=donem == TEST)
    betalar = haftalik_betalar(ts, oran, haftalar, wf)
    for h, (i, dakika) in secimler.items():
        t, j, var = anlar[i], bilinen[i], capa_var[i]
        y = hedefler[f"hedef_base_fee_{h}"].take(i)
        gecerli = pc.fill_null(pc.greater(y, 0), False).to_numpy() & var
        # ufuk_tahminleri ile aynı P/A girdileri, slot hesabı, M_h ve persistence yedeği.
        P = pa.array(bloklar["base_fee"]).take(pa.array(j, mask=~var))
        A = pa.array(bloklar["next_base_fee"]).take(pa.array(j, mask=~var))
        beta, _ = haftalik_beta_dizileri(t[var], betalar, wf.beta_sayisi)
        k = j[var]
        N = slot_sayisi(t[var], h, ts[k])
        M, tasma = capa_M_ve_tasma(bloklar["next_base_fee"][k], oran[k], beta, N)
        yedek = np.zeros(len(t), dtype=bool)
        yedek[var] = tasma | (M <= 0)
        tahmin_M = np.zeros(len(t), dtype=np.int64)
        tahmin_M[var] = np.where(yedek[var], bloklar["base_fee"][k], M)
        sifir = np.zeros(len(t), dtype=bool)
        yedek_A = sifir
        if donem == TEST:
            if np.any(bloklar["base_fee"][k] <= 0):
                raise ValueError(f"Test persistence çapası pozitif olmalı: h={h}")
            yedek_A = pc.fill_null(pc.less_equal(A, 0), False).to_numpy(zero_copy_only=False)
            A = pc.if_else(pa.array(yedek_A), P, A)
        for model, tahmin, bayrak in (("P", P, sifir), ("A", A, yedek_A),
                                     ("M_h", pa.array(tahmin_M, mask=~var), yedek)):
            yield (model, h), pa.Table.from_arrays([t, dakika, y, P, tahmin, bayrak, gecerli],
                                                    schema=TAHMIN_SEMASI)


def test_capalarini_yaz(ayarlar, *, protokol_yolu=PROTOKOL_YOLU):
    donemi_denetle(ayarlar, TEST)
    wf = replace(wf_ayarlari_oku(protokol_yolu), bilgi_gecikmesi_sn=ayarlar.bilgi_gecikmesi_sn)
    cikti = ayarlar.sonuc / ASAMA7
    eksik = {(m, h) for h in ayarlar.ufuklar for m in CAPALAR if not _tahmin_yolu(cikti, m, h).is_file()}
    if eksik:
        ufuklar = tuple(h for h in ayarlar.ufuklar if any((m, h) in eksik for m in CAPALAR))
        for (m, h), tablo in _capa_tablolari(ayarlar, wf, ufuklar, TEST):
            if (m, h) in eksik:
                _tahminleri_yaz(_tahmin_yolu(cikti, m, h), tablo)
    return len(eksik)


def _olay_sayisi(olay_no):
    return int(np.unique(olay_no[olay_no >= 0]).size)


def _ortak_veri(tablolar, olaylar, wf):
    P = tablolar["P"]
    dakika = P["hedef_dakika_bas"].to_numpy()
    i = np.searchsorted(olaylar.dakika, dakika)
    if np.any(i == len(olaylar.dakika)) or not np.array_equal(olaylar.dakika[i], dakika):
        raise ValueError("Tahmin hedef dakikası dakikalar.parquet içinde bulunamadı")
    if not _sutun_esit(P["y_wei"], olaylar.base_fee.take(i)):
        raise ValueError("Tahmin y_wei ve dakika base_fee_son değerleri uyuşmuyor")
    bolum = bolum_etiketi(dakika, wf)
    dogrulama = np.isin(bolum, DOGRULAMA_BOLUMLERI)
    gecerli = np.stack([tablo["gecerli"].to_numpy() for tablo in tablolar.values()])
    ortak = dogrulama & np.all(gecerli, axis=0)
    disarida = dogrulama & ~ortak
    sayilar = {
        "girdi_satiri": len(P), "dogrulama_satiri": int(dogrulama.sum()),
        "dogrulama_disinda_satir": int((~dogrulama).sum()), "ortak_satir": int(ortak.sum()),
        "dogrulama_izgarasinda_tahmin_yok": (wf.test_bas - wf.dogrulama_bas) // DAKIKA_SN - int(dogrulama.sum()),
        "modeller": {
            model: {"ortak_kumeden_dusen": int(disarida.sum()),
                    "kendi_gecersiz": int((dogrulama & ~maske).sum()),
                    "baska_model_nedeniyle_dusen": int((disarida & maske).sum())}
            for model, maske in zip(MODELLER, gecerli, strict=True)
        },
    }
    secim = np.flatnonzero(ortak)
    t = P["t"].to_numpy()[secim]
    olay_no = olaylar.olay_no[i[secim]]
    sicrama = olay_no >= 0
    onceden = sicrama.copy()
    onceden[sicrama] = olaylar.olay_baslari[olay_no[sicrama]] >= t[sicrama]
    y = _ucret_dizisi(P["y_wei"].take(secim), "y_wei")
    hata = np.empty((len(MODELLER), len(secim)))
    for m, model in enumerate(MODELLER):
        tahmin = _ucret_dizisi(tablolar[model]["tahmin_wei"].take(secim), f"{model} tahmin_wei")
        # İki negatif olmayan int64 değerin farkı int64'e sığar. Önce wei farkını tam al.
        hata[m] = np.abs(y - tahmin)
    yedek = np.stack([tablo["yedek"].to_numpy()[secim] for tablo in tablolar.values()])
    dakika_indisi = (dakika[secim] - wf.dogrulama_bas) // DAKIKA_SN
    return OrtakVeri(t, bolum[secim], hata, yedek, olay_no, onceden, dakika_indisi), sayilar


def _ucret_dizisi(sutun, ad):
    if sutun.null_count:
        raise ValueError(f"Ortak geçerli kümede {ad} eksik")
    dizi = sutun.to_numpy()
    if np.any(dizi < 0):
        raise ValueError(f"Ortak geçerli kümede {ad} negatif")
    return dizi


def _rol(model, secilen):
    if model == "P":
        return "persistence"
    if model in CAPALAR:
        return "yalniz_mekanistik"
    if model == "ML-saf":
        return "yalniz_lightgbm"
    if model == secilen:
        return "hibrit_secilen"
    return "hibrit_aday" if model in ("H0", "H1") else "diger"


def _skill(mae_model, mae_p):
    # H vs P ΔS ile bit düzeyinde aynı hesap.
    return olcutler.delta_skill(mae_p, mae_model, mae_p)


def _uclu_satirlar(veriler, secilen):
    for bolum in (DOGRULAMA, *DOGRULAMA_BOLUMLERI):
        for h, veri in veriler.items():
            bolum_maskesi = np.ones(len(veri.t), dtype=bool) if bolum == DOGRULAMA else veri.bolum == bolum
            sicrama = veri.olay_no >= 0
            olay_sayisi = _olay_sayisi(veri.olay_no[bolum_maskesi])
            alt_kumeler = {"tumu": bolum_maskesi, "sakin": ~sicrama,
                           "sicrama": sicrama, "sicrama_onceden": veri.sicrama_onceden}
            for alt_kume, alt_maske in alt_kumeler.items():
                secim = bolum_maskesi & alt_maske
                hata, olay = veri.hata[:, secim], veri.olay_no[secim]
                adet = hata.shape[1]
                olayli = alt_kume in ("sicrama", "sicrama_onceden")
                olay_adedi = _olay_sayisi(olay) if olayli else olay_sayisi
                mae = hata.mean(axis=1) if adet else None
                rmse = np.sqrt(np.square(hata).mean(axis=1)) if adet else None
                yedekler = veri.yedek[:, secim].sum(axis=1)
                for m, model in enumerate(MODELLER):
                    olay_mae = olay_agirlikli_mae(hata[m], olay) if olayli else None
                    yield dict(bolum=bolum, ufuk_dk=h, alt_kume=alt_kume, model=model,
                               dakika_sayisi=adet, olay_sayisi=olay_adedi,
                               mae_gwei=mae[m] / WEI_GWEI if adet else None,
                               rmse_gwei=rmse[m] / WEI_GWEI if adet else None,
                               skill=_skill(mae[m], mae[0]) if adet else None,
                               olay_agirlikli_mae_gwei=olay_mae / WEI_GWEI if olay_mae is not None else None,
                               yedek_sayisi=int(yedekler[m]), rol=_rol(model, secilen))


def _izgaralara_yay(veriler, n):
    izgaralar = {}
    for h, veri in veriler.items():
        hata = np.zeros((len(MODELLER), n))
        maske = np.zeros(n, dtype=bool)
        hata[:, veri.dakika_indisi] = veri.hata
        maske[veri.dakika_indisi] = True
        izgaralar[h] = (hata, maske)
    return izgaralar


def _delta_ve_fark(mae, karsilastirma):
    if mae is None:
        return None, None
    r, m = MODELLER.index(karsilastirma.referans), MODELLER.index(karsilastirma.model)
    return olcutler.delta_skill(mae[r], mae[m], mae[0]), (mae[r] - mae[m]) / WEI_GWEI


def _bootstrap(hata, maske, karsilastirma, baslangiclar, blok):
    r, m = MODELLER.index(karsilastirma.referans), MODELLER.index(karsilastirma.model)
    dagilim, nan_tekrar = bootstrap_delta_skill(hata[0], hata[r], hata[m], maske, baslangiclar, blok)
    gecerli = dagilim[~np.isnan(dagilim)]
    se = float(gecerli.std(ddof=1)) if gecerli.size >= 2 else None
    return gecerli, se, nan_tekrar


def _kesif_satirlari(veriler, izgaralar, karsilastirmalar, protokol, tekrar, dm_tanimsiz):
    ayar = protokol["bootstrap"]
    ana_blok, alfa = ayar["blok_dk"], ayar["alfa"]
    bloklar = dict.fromkeys((ana_blok, *ayar["duyarlilik_blok_dk"]))
    n = next(iter(izgaralar.values()))[1].size
    maeler = {h: veri.hata.mean(axis=1) if veri.t.size else None for h, veri in veriler.items()}
    satirlar, holm_satirlari = [], []
    for blok in bloklar:
        baslangiclar = blok_baslangiclari(n, blok, tekrar, protokol["seed"])
        for h, (hata, maske) in izgaralar.items():
            veri = veriler[h]
            for k in karsilastirmalar:
                delta, fark = _delta_ve_fark(maeler[h], k)
                dagilim, se, nan_tekrar = _bootstrap(hata, maske, k, baslangiclar, blok)
                alt = alt_sinir(dagilim, alfa) if dagilim.size else None
                ust = float(np.quantile(dagilim, 0.95)) if dagilim.size else None
                satir = dict(karsilastirma=k.ad, tur=k.tur, ufuk_dk=h, blok_dk=blok,
                             delta_s=delta, delta_s_gwei_fark=fark, **{"alt_sinir_%5": alt, "ust_%95": ust},
                             bootstrap_se=se, nan_tekrar=nan_tekrar, dm_istatistik=None,
                             dm_p_tek_yonlu=None, **{"holm_red_%5": None}, pratik_esik_gecti=None)
                if blok == ana_blok:
                    r, m = MODELLER.index(k.referans), MODELLER.index(k.model)
                    try:
                        dm = dm_testi(veri.hata[r], veri.hata[m], protokol["dm_bant_dk"],
                                     dakika=veri.dakika_indisi)
                    except ValueError as hata_dm:
                        dm_tanimsiz.append(dict(karsilastirma=k.ad, ufuk_dk=h, neden=str(hata_dm)))
                    else:
                        satir.update(dm_istatistik=dm["istatistik"], dm_p_tek_yonlu=dm["p_tek_yonlu"])
                    if k.tur == "ana" and h in ANA_UFUKLAR:
                        holm_satirlari.append(satir)
                if k.tur == "ana" and k.referans == "ML-saf" and h in ANA_UFUKLAR and alt is not None:
                    satir["pratik_esik_gecti"] = alt >= protokol["pratik_esik"]
                satirlar.append(satir)

    # Tanımsız DM bir ret üretmez ve kalan Holm sınamalarının ailesini küçültmez.
    p_degerleri = [1.0 if s["dm_p_tek_yonlu"] is None else s["dm_p_tek_yonlu"] for s in holm_satirlari]
    for satir, ret in zip(holm_satirlari, holm(p_degerleri, alfa), strict=True):
        satir["holm_red_%5"] = ret
    return satirlar


def _guc_satirlari(izgaralar, ana_karsilastirmalar, wf, protokol, tekrar):
    pencere_sn = GUC_PENCERE_GUN * GUN_SN
    pencere_dk = pencere_sn // DAKIKA_SN
    pencereler = range(wf.dogrulama_bas, wf.test_bas - pencere_sn + 1, HAFTA_SN)
    blok, alfa = (protokol["bootstrap"][ad] for ad in ("blok_dk", "alfa"))
    baslangiclar = blok_baslangiclari(pencere_dk, blok, tekrar, protokol["seed"]) if pencereler else None
    ana_izgaralar = {h: veri for h, veri in izgaralar.items() if h in ANA_UFUKLAR}
    standart_hatalar = {(h, k): [] for h in ana_izgaralar for k in ana_karsilastirmalar}
    for bas in pencereler:
        i = (bas - wf.dogrulama_bas) // DAKIKA_SN
        secim = slice(i, i + pencere_dk)
        for h, (hata, maske) in ana_izgaralar.items():
            pencere_hata, pencere_maske = hata[:, secim], maske[secim]
            mae = pencere_hata[:, pencere_maske].mean(axis=1) if pencere_maske.any() else None
            for k in ana_karsilastirmalar:
                delta, _ = _delta_ve_fark(mae, k)
                _, se, _ = _bootstrap(pencere_hata, pencere_maske, k, baslangiclar, blok)
                if se is not None:
                    standart_hatalar[h, k].append(se)
                yield dict(karsilastirma=k.ad, tur=k.tur, ufuk_dk=h, pencere_bas_utc=_utc(bas),
                           delta_s=delta, bootstrap_se=se, SE_56=None, saptanabilir_fark=None,
                           pencere_sayisi=None, gecerli_pencere_sayisi=None)

    for (h, k), hatalar in standart_hatalar.items():
        medyan = float(np.median(hatalar)) if hatalar else None
        yield dict(karsilastirma=k.ad, tur=k.tur, ufuk_dk=h, pencere_bas_utc="medyan",
                   delta_s=None, bootstrap_se=None, SE_56=medyan,
                   saptanabilir_fark=saptanabilir_fark(medyan, alfa, protokol["guc"]) if hatalar else None,
                   pencere_sayisi=len(pencereler), gecerli_pencere_sayisi=len(hatalar))


def _hafta_bilgi_sutunlari(toplam, adet, ana_karsilastirmalar, *, maeleri_yaz=False):
    mae = toplam / adet if adet else None
    bilgi = {f"mae_{ad}_gwei": mae[m] / WEI_GWEI if adet else None
             for m, ad in enumerate(MODELLER)} if maeleri_yaz else {}
    bilgi.update({f"skill_{ad}": _skill(mae[m], mae[0]) if adet else None
                  for m, ad in enumerate(MODELLER)})
    for k in ana_karsilastirmalar:
        delta, fark = _delta_ve_fark(mae, k)
        bilgi[f"ds_H_vs_{k.referans}"] = delta
        if maeleri_yaz:
            bilgi[f"mae_farki_H_vs_{k.referans}_gwei"] = fark
    return bilgi


def _haftalik_satirlar(veriler, ana_karsilastirmalar, wf):
    haftalik, hafta_disarida, ozet = [], [], []
    for h, veri in veriler.items():
        kayma = (h - 1) * DAKIKA_SN
        ilk = int(pazartesi_tabani(wf.dogrulama_bas - kayma))
        son = int(pazartesi_tabani(wf.test_bas - DAKIKA_SN - kayma))
        haftalar = range(ilk, son + 1, HAFTA_SN)
        indis = (pazartesi_tabani(veri.t) - ilk) // HAFTA_SN
        adetler = np.bincount(indis, minlength=len(haftalar))
        toplamlar = np.stack([np.bincount(indis, weights=hata, minlength=len(haftalar))
                              for hata in veri.hata], axis=1)
        toplam_adet, hata_toplami = int(adetler.sum()), toplamlar.sum(axis=0)
        disarida_satirlari = []
        for T, adet, toplam in zip(haftalar, adetler, toplamlar, strict=True):
            kimlik = dict(hafta_bas_utc=_utc(T), ufuk_dk=h)
            haftalik.append(dict(**kimlik, dakika_sayisi=int(adet), **_hafta_bilgi_sutunlari(
                toplam, adet, ana_karsilastirmalar, maeleri_yaz=True)))
            kalan = toplam_adet - int(adet)
            disarida_satirlari.append(dict(**kimlik, dakika_sayisi=kalan, **_hafta_bilgi_sutunlari(
                hata_toplami - toplam, kalan, ana_karsilastirmalar)))
        hafta_disarida.extend(disarida_satirlari)
        for islem in (min, max):
            degerler = {ad: islem((s[ad] for s in disarida_satirlari if s[ad] is not None), default=None)
                        for ad in disarida_satirlari[0] if ad not in ("hafta_bas_utc", "ufuk_dk")}
            ozet.append(dict(hafta_bas_utc=islem.__name__, ufuk_dk=h, **degerler))
    return haftalik, hafta_disarida + ozet


def _tahminleri_oku(ayarlar, wf, cikti, capalari_yeniden_uret):
    tablolar = {h: {} for h in ayarlar.ufuklar}
    eksik = set()
    for h, ufuk_tablolari in tablolar.items():
        for model in MODELLER:
            capa = model in CAPALAR
            yol = _tahmin_yolu(cikti if capa else ayarlar.sonuc / "asama4", model, h)
            if capa and (capalari_yeniden_uret or not yol.is_file()):
                eksik.add((model, h))
            else:
                ufuk_tablolari[model] = _tahmini_denetle(pq.read_table(yol), model, h, wf)
    capalar = {}
    if eksik:
        print("P, A ve M_h çapa tahminleri üretiliyor.", flush=True)
        ufuklar = tuple(h for h in tablolar if any((model, h) in eksik for model in CAPALAR))
        for (model, h), tablo in _capa_tablolari(ayarlar, wf, ufuklar):
            if (model, h) in eksik:
                tablolar[h][model] = capalar[model, h] = tablo
    return tablolar, capalar


def calistir(ayarlar, *, protokol_yolu=PROTOKOL_YOLU, hibrit_yolu=HIBRIT_YOLU, tekrar=None,
             capalari_yeniden_uret=False, donem=GELISTIRME):
    """Yalnız geliştirmeyi açar ve çekirdek deney özetini döndürür."""
    bas = perf_counter()
    if donem != GELISTIRME:
        raise ValueError("Test kilitli: çekirdek deney yalnız geliştirme döneminde çalışır")
    wf = replace(wf_ayarlari_oku(protokol_yolu), bilgi_gecikmesi_sn=ayarlar.bilgi_gecikmesi_sn)
    _takvim_kilidi(replace(ayarlar, test_acik=False), donem, "dogrulama", ayarlar.ufuklar, wf)
    if ayarlar.donem_saniyeleri(donem) != (wf.veri_bas, wf.test_bas):
        raise ValueError("İşleme ve protokol geliştirme sınırları uyuşmuyor")
    protokol = protokol_ayarlari_oku(protokol_yolu)
    hibrit = _hibrit_oku(hibrit_yolu)
    karsilastirmalar = _karsilastirmalar(hibrit)
    ana = tuple(k for k in karsilastirmalar if k.tur == "ana")
    uyari = None
    if tekrar is None:
        tekrar = protokol["bootstrap"]["tekrar"]
    else:
        if type(tekrar) is not int or tekrar < 1:
            raise ValueError("Tekrar sayısı pozitif tamsayı olmalı")
        uyari = f"{TEKRAR_UYARISI}: {tekrar}"
        print(uyari, flush=True)

    cikti = ayarlar.sonuc / "asama5"
    print("Geliştirme tahminleri okunuyor.", flush=True)
    tablolar, capalar = _tahminleri_oku(ayarlar, wf, cikti, capalari_yeniden_uret)
    print("Tahminler hizalanıyor ve sıçrama olayları eşleniyor.", flush=True)
    olaylar = _olaylari_oku(ayarlar, wf, protokol["sicrama"])
    veriler, sayilar = {}, {}
    for h in ayarlar.ufuklar:
        veriler[h], sayilar[h] = _ortak_veri(_hizala(tablolar.pop(h), h, wf), olaylar, wf)
    for (model, h), tablo in capalar.items():
        _tahminleri_yaz(_tahmin_yolu(cikti, model, h), tablo)
    uretilen_capa = len(capalar)
    capalar.clear()

    n = (wf.test_bas - wf.dogrulama_bas) // DAKIKA_SN
    izgaralar = _izgaralara_yay(veriler, n)
    dm_tanimsiz = []
    print("Keşif bootstrap ve DM hesaplanıyor.", flush=True)
    kesif = _kesif_satirlari(veriler, izgaralar, karsilastirmalar, protokol, tekrar, dm_tanimsiz)
    print("Güç notu hesaplanıyor.", flush=True)
    guc = list(_guc_satirlari(izgaralar, ana, wf, protokol, tekrar))
    haftalik, hafta_disarida = _haftalik_satirlar(veriler, ana, wf)
    raporlar = {
        "uclu_karsilastirma": list(_uclu_satirlar(veriler, hibrit["secilen"])), "bootstrap_kesif": kesif,
        "guc_notu": guc, "haftalik_farklar": haftalik, "hafta_disarida": hafta_disarida,
    }
    cikti.mkdir(parents=True, exist_ok=True)
    for ad, satirlar in raporlar.items():
        _csv_yaz(cikti / f"{ad}.csv", satirlar)

    dogrulama = olaylar.dakika >= wf.dogrulama_bas
    ozet = dict(
        donem=donem, dogrulama_izgara_dakika_sayisi=n, ufuklar=sayilar,
        sicrama={ad: dict(dakika_sayisi=int(maske.sum()),
                          sicrama_dakika_sayisi=int(olaylar.isaret[maske].sum()),
                          olay_sayisi=_olay_sayisi(olaylar.olay_no[maske]))
                 for ad, maske in (("gelistirme_tumu", np.ones_like(dogrulama)), (DOGRULAMA, dogrulama))},
        hizalama=dict(t=True, hedef_dakika_bas=True, hedef_ufuk_formulu=True, y_wei=True, P_wei=True,
                      p_tahmin_wei=True, dakika_base_fee_son=True, test_kilidi=True),
        protokol_yolu=str(protokol_yolu), hibrit_yolu=str(hibrit_yolu),
        protokol={**protokol, "yon_bandi": str(protokol["yon_bandi"])}, hibrit=hibrit,
        tekrar=tekrar, uyari=uyari, guc_pencere_gun=GUC_PENCERE_GUN, guc_adim_gun=HAFTA_SN // GUN_SN,
        dm_tanimsiz=dm_tanimsiz, uretilen_capa_dosyasi=uretilen_capa,
        csv_satir_sayilari={ad: len(satirlar) for ad, satirlar in raporlar.items()},
        sure_sn=perf_counter() - bas,
    )
    atomik_yaz(cikti / "ozet.json", lambda dosya: json.dump(ozet, dosya, ensure_ascii=False, indent=2),
               degistir=True)
    ortak = ", ".join(f"{h} dk={s['ortak_satir']}" for h, s in sayilar.items())
    print(f"Ortak satırlar | {ortak} | süre={ozet['sure_sn']:.2f} sn | {cikti}", flush=True)
    return ozet


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="İşleme YAML dosyası")
    parser.add_argument("--protokol", type=Path, default=PROTOKOL_YOLU, help="Protokol YAML dosyası")
    parser.add_argument("--hibrit", type=Path, default=HIBRIT_YOLU, help="Hibrit seçimi YAML dosyası")
    parser.add_argument("--tekrar", type=int, help="Hızlı deneme için bootstrap tekrar sayısı")
    parser.add_argument("--capalari-yeniden-uret", action="store_true", help="Mevcut çapa tahminlerini yeniden üret")
    parser.add_argument("--asama", choices=(GELISTIRME, TEST), default=GELISTIRME)
    args = parser.parse_args(argv)
    try:
        ayarlar = ayarlari_oku(args.config, donem=args.asama, kilidi_kontrol_et=True)
        if args.asama == TEST:
            test_capalarini_yaz(ayarlar, protokol_yolu=args.protokol)
        else:
            calistir(ayarlar, protokol_yolu=args.protokol, hibrit_yolu=args.hibrit, tekrar=args.tekrar,
                     capalari_yeniden_uret=args.capalari_yeniden_uret)
    except (OSError, ValueError, OverflowError, TamCekimHatasi) as hata:
        print(f"Çekirdek deney durdu | {hata}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
