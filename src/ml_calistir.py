"""Öğrenen base fee modellerinin ayar, doğrulama ve ablasyon koşuları."""

import argparse
import csv
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import yaml

from .degerlendirme import olcutler
from .hedef import bilinen_indeksler, blok_dizileri, blok_gecmisini_oku
from .modeller.ogrenen import MODELLER, log_hedef, model_capasi, modeli_egit, tahmin_et, tahmini_geri_cevir
from .modeller.temel import WEI_GWEI
from .test_verisi import (
    ASAMA7, HIBRIT_YOLU, SECILEN_AYAR_YOLU, TAKVIMSIZ, TEST,
    birlesik_tablolari_oku, donemi_denetle, secim_haklarini_denetle, secimleri_oku,
)
from .veri.isle import DAKIKA_SN, ayarlari_oku
from .veri.pilot_cek import atomik_yaz
from .veri.tam_cek import TamCekimHatasi
from .walk_forward import (
    PROTOKOL_YOLU, bolum_etiketi, egitim_anlari, egitim_maskesi, erken_durdurma_bolumu,
    gerekli_egitim_anlari, pazartesi_tabani, sizinti_kontrol, test_kilidi, wf_ayarlari_oku,
)


LGB_AYAR_YOLU = PROTOKOL_YOLU.with_name("ayar_lightgbm.yaml")
DIGER_AYAR_YOLU = PROTOKOL_YOLU.with_name("ayar_diger.yaml")
ASAMALAR = ("ayar", "dogrulama", "ablasyon", TEST)
ANA_GRUPLAR = ("A", "B", "C")
DOGRULAMA_BOLUMLERI = ("ayar", "dogrulama_kalan", "dogrulama_tumu")
BLOK_ALANLARI = ("blok", "ts", "base_fee", "next_base_fee")
HEDEF_ALANLARI = ("hedef_dakika_bas", "hedef_base_fee", "etiket_zamani")
UFUKLU_OZELLIKLER = ("log_Mh_P", "hedef_saat", "hedef_haftagunu")


def deney_ayarlari_oku(lgb_yolu=LGB_AYAR_YOLU, diger_yolu=DIGER_AYAR_YOLU):
    lgb = yaml.safe_load(lgb_yolu.read_text(encoding="utf-8"))
    diger = yaml.safe_load(diger_yolu.read_text(encoding="utf-8"))
    ayarlar = lgb["ayarlar"]
    kimlikler = [ayar["id"] for ayar in ayarlar]
    haklar = {}
    for model, aralik in lgb["haklar"].items():
        ilk, son = aralik.split("–")
        denemeler = ayarlar[kimlikler.index(ilk):kimlikler.index(son) + 1]
        haklar[model] = {a["id"]: {k: v for k, v in a.items() if k not in ("id", "izgara_sirasi")}
                         for a in denemeler}
    alpha = diger["ridge"]["denemeler"]["alpha_logspace"]
    haklar["Ridge"] = {f"R{i:02d}": {"alpha": a} for i, a in enumerate(
        np.logspace(alpha["bas"], alpha["bit"], alpha["adet"]), start=1,
    )}
    return haklar, lgb["sabitler"], diger["ablasyon"]


def _ozellik_gruplari(wf):
    return {
        "A": ("log_P", "log_A_P", "log_Mh_P",
              *(f"log_degisim_{w}dk" for w in wf.degisim_dk),
              *(f"oynaklik_{w}dk" for w in wf.oynaklik_dk), "log_tip_son",
              *(f"log_tip_med_{w}dk" for w in wf.tip_medyan_dk)),
        "B": (*(f"dol_sapma_{i}" for i in range(wf.doluluk_son_blok)),
              f"dol_sapma_ort{wf.doluluk_ort_blok}", "bilgi_yasi_sn"),
        "C": ("hedef_saat", "hedef_haftagunu"),
        "D": ("log_blob_bf", f"blob_dol_sapma_ort{wf.doluluk_ort_blok}"),
    }


def _ozellik_sutunu(ad, h):
    return f"{ad}_{h}" if ad in UFUKLU_OZELLIKLER else ad


def _tam_dizi(sutun):
    if sutun.type != pa.int64():
        raise ValueError(f"int64 sütun bekleniyor, gelen tür: {sutun.type}")
    return pc.fill_null(sutun, 0).to_numpy()


def _takvim_kilidi(ayarlar, donem, asama, ufuklar, wf):
    if donem == "test" and ayarlar.test_acik is not True:
        raise ValueError("Test kilitli. Çalıştırmak için test_acik: true gerekir.")
    if donem == TEST and asama == TEST:
        return
    if donem != "gelistirme":
        raise ValueError("Aşama 4 koşuları geliştirme dönemi girdilerini kullanır")
    son = wf.ayar_bit if asama == "ayar" else wf.test_bas
    # Girdi okunmadan önce, hedef sınırlarından çıkabilecek bütün eğitim anlarını denetle.
    T_listesi = set()
    for h in ufuklar:
        kayma = (h - 1) * DAKIKA_SN
        bas = int(pazartesi_tabani(wf.dogrulama_bas - kayma))
        bit = int(pazartesi_tabani(son - DAKIKA_SN - kayma)) + 1
        T_listesi.update(egitim_anlari(bas, bit))
    test_kilidi(sorted(T_listesi), wf, test_acik=ayarlar.test_acik)


@dataclass(frozen=True)
class UfukVerisi:
    t: np.ndarray
    dakika: np.ndarray
    etiket: pa.ChunkedArray
    y: pa.ChunkedArray
    P: np.ndarray
    A: np.ndarray
    capa_var: np.ndarray
    gecerli: np.ndarray
    bolum: np.ndarray
    X: pd.DataFrame


def _veriyi_oku(ayarlar, wf, ufuklar, *, d_grubu=False, donem="gelistirme", birlesik=None):
    donemi_denetle(ayarlar, donem)
    dizin = ayarlar.islenmis / donem
    hedef_sutunlari = [
        "t", "bilinen_blok", "gecmis_yok", *(f"{ad}_{h}" for h in ufuklar for ad in HEDEF_ALANLARI),
    ]
    if donem == TEST:
        if d_grubu:
            raise ValueError("Testte D grubu öngörülmedi")
        hedefler, ana = birlesik if birlesik is not None else birlesik_tablolari_oku(ayarlar, wf)
    else:
        hedefler = pq.read_table(dizin / "hedefler.parquet", columns=hedef_sutunlari)
    t = _tam_dizi(hedefler["t"])
    if hedefler["t"].null_count or np.any(t % DAKIKA_SN) or np.any(np.diff(t) <= 0):
        raise ValueError("Hedef anları sıralı, tekrarsız UTC dakika başları olmalı")

    gruplar = _ozellik_gruplari(wf)
    ana_adlar = tuple(ad for grup in ANA_GRUPLAR for ad in gruplar[grup])
    ana_sutunlar = dict.fromkeys(_ozellik_sutunu(ad, h) for h in ufuklar for ad in ana_adlar)
    if donem != TEST:
        ana = pq.read_table(dizin / "ozellikler.parquet", columns=["t", *ana_sutunlar])
    if not ana["t"].combine_chunks().equals(hedefler["t"].combine_chunks()):
        raise ValueError("Özellik ve hedef tablolarındaki t dizileri uyuşmuyor")
    d_dizileri = {}
    if d_grubu:
        d = pq.read_table(dizin / "ozellikler_d.parquet", columns=["t", *gruplar["D"]])
        if not d["t"].combine_chunks().equals(hedefler["t"].combine_chunks()):
            raise ValueError("D grubu ve hedef tablolarındaki t dizileri uyuşmuyor")
        d_dizileri = {ad: d[ad].to_numpy() for ad in gruplar["D"]}

    bloklar = blok_dizileri(blok_gecmisini_oku(ayarlar, donem, BLOK_ALANLARI), BLOK_ALANLARI)
    bilinen_blok = hedefler["bilinen_blok"]
    capa_var = bilinen_blok.is_valid().to_numpy()
    blok_numaralari = _tam_dizi(bilinen_blok)[capa_var]
    i = np.searchsorted(bloklar["blok"], blok_numaralari)
    beklenen = bilinen_indeksler(bloklar["ts"], t, ayarlar.bilgi_gecikmesi_sn)
    gecmis_yok = hedefler["gecmis_yok"].to_numpy()
    if (np.any(capa_var != (beklenen >= 0)) or np.any(gecmis_yok != ~capa_var)
            or not np.array_equal(i, beklenen[capa_var])
            or not np.array_equal(bloklar["blok"][i], blok_numaralari)):
        raise ValueError("Hedef tablosunun bilgi kümesi blok geçmişiyle uyuşmuyor")
    P, A = np.zeros(len(t), dtype=np.int64), np.zeros(len(t), dtype=np.int64)
    P[capa_var], A[capa_var] = bloklar["base_fee"][i], bloklar["next_base_fee"][i]

    veriler = {}
    for h in ufuklar:
        hedef_dakika = hedefler[f"hedef_dakika_bas_{h}"]
        dakika = _tam_dizi(hedef_dakika)
        dakikasi_var = hedef_dakika.is_valid().to_numpy()
        if np.any(dakikasi_var & (dakika != t + (h - 1) * DAKIKA_SN)):
            raise ValueError(f"Hedef dakikası tahmin anı ve ufukla uyuşmuyor: {h}")
        bolum = np.where(dakikasi_var, bolum_etiketi(dakika, wf), "disarida")
        y = hedefler[f"hedef_base_fee_{h}"]
        etiket = hedefler[f"etiket_zamani_{h}"]
        beklenen_etiket = t + h * DAKIKA_SN + ayarlar.bilgi_gecikmesi_sn
        if np.any(etiket.is_valid().to_numpy() & (_tam_dizi(etiket) != beklenen_etiket)):
            raise ValueError(f"Etiket zamanı tahmin anı, ufuk ve bilgi gecikmesiyle uyuşmuyor: {h}")
        gecerli = (_tam_dizi(y) > 0) & (gecmis_yok == 0)
        X = pd.DataFrame({ad: ana[_ozellik_sutunu(ad, h)].to_numpy() for ad in ana_adlar} | d_dizileri)
        veriler[h] = UfukVerisi(t, dakika, etiket, y, P, A, capa_var, gecerli, bolum, X)
    return veriler


@dataclass(frozen=True)
class HaftalikSonuc:
    tablo: pa.Table
    turlar: dict[int, int | None]


def haftalik_tahmin(veri, secim, model, h, ayar_id, ayar, lgb_sabitleri, wf, ayarlar, *, gruplar=ANA_GRUPLAR):
    """Seçilen hedef satırlarını tahmin anlarına göre haftalık modellere atar."""
    anlar = veri.t[secim]
    haftalar = pazartesi_tabani(anlar)
    T_listesi = gerekli_egitim_anlari(anlar)
    test_kilidi(T_listesi, wf, test_acik=ayarlar.test_acik)
    grup_adlari = _ozellik_gruplari(wf)
    X = veri.X[[ad for grup in gruplar for ad in grup_adlari[grup]]]
    capa = model_capasi(model, veri.P, veri.A, veri.X["log_Mh_P"].to_numpy())
    z = log_hedef(_tam_dizi(veri.y), capa)
    P = veri.P[secim]
    capa_var = veri.capa_var[secim]
    tahmin, yedek = P.copy(), np.zeros(len(anlar), dtype=bool)
    turlar = {}
    for T in T_listesi:
        hafta = np.flatnonzero((haftalar == T) & capa_var)
        egitim = np.flatnonzero(egitim_maskesi(veri.t, veri.etiket, veri.gecerli, T, wf) & np.isfinite(z))
        sizinti_kontrol(veri.t[egitim], veri.etiket.take(egitim), T, wf)
        erken = None
        if model != "Ridge":
            ana_maske, erken_maske = erken_durdurma_bolumu(veri.t[egitim], T, wf)
            erken, egitim = egitim[erken_maske], egitim[ana_maske]
        if not len(egitim) or (erken is not None and not len(erken)):
            yedek[hafta] = True
            print(f"{model} h={h} {ayar_id} T={T} | persistence yedeği", flush=True)
            continue

        print(f"{model} h={h} {ayar_id} T={T} | eğitim={len(egitim)}", flush=True)
        try:
            nesne = modeli_egit(model, X.iloc[egitim], z[egitim],
                                X.iloc[erken] if erken is not None else None,
                                z[erken] if erken is not None else None, ayar, lgb_sabitleri=lgb_sabitleri)
            turlar[T] = nesne.tur
            if len(hafta):
                f = tahmin_et(nesne, X.iloc[secim[hafta]])
                tahmin[hafta], yedek[hafta] = tahmini_geri_cevir(f, capa[secim[hafta]], P[hafta])
        except (FloatingPointError, OverflowError):
            yedek[hafta] = True

    tablo = pa.table({
        "t": anlar, "hedef_dakika_bas": veri.dakika[secim], "y_wei": veri.y.take(secim),
        "P_wei": pa.array(P, mask=~capa_var), "tahmin_wei": pa.array(tahmin, mask=~capa_var),
        "yedek": yedek, "gecerli": veri.gecerli[secim],
    })
    return HaftalikSonuc(tablo, turlar)


def _olc(sonuc, maske, *, ayar_icin=False):
    tablo = sonuc.tablo.filter(maske)
    olculen = tablo.filter(tablo["gecerli"])
    mae_wei = mae_p_gwei = mae_gwei = rmse_gwei = skill = None
    if len(olculen):
        y, tahmin, P = (olculen[ad].to_numpy() for ad in ("y_wei", "tahmin_wei", "P_wei"))
        mae_wei, mae_p = olcutler.mae(y, tahmin), olcutler.mae(y, P)
        mae_gwei, mae_p_gwei = mae_wei / WEI_GWEI, mae_p / WEI_GWEI
        rmse_gwei = olcutler.rmse(y, tahmin) / WEI_GWEI
        skill = olcutler.skill(mae_wei, mae_p)
    T_listesi = gerekli_egitim_anlari(tablo["t"].to_numpy())
    egitimler = [sonuc.turlar[T] for T in T_listesi if T in sonuc.turlar]
    turlar = [tur for tur in egitimler if tur is not None]
    rapor = dict(
        mae_gwei=mae_gwei, mae_p_gwei=mae_p_gwei, rmse_gwei=rmse_gwei, skill=skill,
        satir_sayisi=len(tablo), olculen_satir_sayisi=len(olculen), gecersiz_sayisi=len(tablo) - len(olculen),
        yedek_sayisi=int(np.count_nonzero(tablo["yedek"].to_numpy())), hafta_sayisi=len(T_listesi),
        egitim_sayisi=len(egitimler), ortalama_tur_sayisi=float(np.mean(turlar)) if turlar else None,
    )
    if ayar_icin:
        rapor["mae_wei"] = mae_wei  # Yeniden başlatılan seçimde birim dönüşümü yapılmasın.
    return rapor


def _csv_oku(yol):
    try:
        with yol.open(encoding="utf-8", newline="") as dosya:
            return list(csv.DictReader(dosya))
    except FileNotFoundError:
        return []


def _csv_yaz(yol, satirlar):
    def yaz(dosya):
        yazar = csv.DictWriter(dosya, fieldnames=list(satirlar[0]))
        yazar.writeheader()
        yazar.writerows(satirlar)

    atomik_yaz(yol, yaz, degistir=True)


def _anahtar(satir):
    return satir["model"], int(satir["ufuk_dk"])


def _ayar_asamasi(cikti, ciftler, haklar, veriyi_al, tahminleri_al):
    deneme_yolu = cikti / "ayar_denemeleri.csv"
    secim_yolu = cikti / "secilen_ayarlar.csv"
    satirlar = _csv_oku(deneme_yolu)
    denemeler = {(*_anahtar(s), s["ayar"]): s for s in satirlar}
    secimler = {_anahtar(s): s for s in _csv_oku(secim_yolu)}
    yeni = 0
    for model, h in ciftler:
        for ayar in haklar[model]:
            anahtar = (model, h, ayar)
            if anahtar in denemeler:
                continue
            veri = veriyi_al()[h]
            secim = np.flatnonzero(veri.bolum == "ayar")
            sonuc = tahminleri_al(veri, secim, model, h, ayar)
            satir = dict(model=model, ufuk_dk=h, ayar=ayar,
                         **_olc(sonuc, np.ones(len(secim), dtype=bool), ayar_icin=True))
            satirlar.append(satir)
            _csv_yaz(deneme_yolu, satirlar)
            denemeler[anahtar] = satir
            yeni += 1
        adaylar = [denemeler[model, h, ayar] for ayar in haklar[model]]
        secilen = min((s for s in adaylar if s["mae_wei"] not in (None, "")),
                     key=lambda s: float(s["mae_wei"]), default=None)
        if secilen is None:
            raise ValueError(f"Ayar için ölçülebilir satır yok: {model} h={h}")
        secimler[model, h] = {ad: secilen[ad] for ad in ("model", "ufuk_dk", "ayar", "mae_gwei")}
        _csv_yaz(secim_yolu, list(secimler.values()))
    return yeni


def _tahminleri_yaz(yol, tablo):
    yol.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=yol.parent) as klasor:
        gecici = Path(klasor) / yol.name
        pq.write_table(tablo, gecici, write_statistics=False)
        gecici.replace(yol)


def _secilenlerle_calistir(cikti, asama, ciftler, haklar, kumeler, veriyi_al, tahminleri_al):
    secilenler = {_anahtar(s): s["ayar"] for s in _csv_oku(cikti / "secilen_ayarlar.csv")}
    for model, h in ciftler:
        if secilenler.get((model, h)) not in haklar[model]:
            raise ValueError(f"Geçerli seçilmiş ayar bulunamadı: {model} h={h}")

    ablasyon = asama == "ablasyon"
    rapor = cikti / ("ablasyon.csv" if ablasyon else "dogrulama_sonuclari.csv")
    satirlar = _csv_oku(rapor)
    yeni = 0
    for model, h in ciftler:
        ayar = secilenler[model, h]
        tahmin_yolu = cikti / "tahminler" / f"{model}_{h}.parquet"
        for kume, gruplar in kumeler.items():
            onceki = [s for s in satirlar if _anahtar(s) == (model, h) and (not ablasyon or s["kume"] == kume)]
            guncel = [s for s in onceki if s["ayar"] == ayar]
            if ablasyon and len(guncel) == 1:
                continue
            if (not ablasyon and len(guncel) == len(DOGRULAMA_BOLUMLERI)
                    and {s["bolum"] for s in guncel} == set(DOGRULAMA_BOLUMLERI) and tahmin_yolu.is_file()):
                continue

            veri = veriyi_al()[h]
            secim = np.flatnonzero(np.isin(veri.bolum, DOGRULAMA_BOLUMLERI[:2]))
            sonuc = tahminleri_al(veri, secim, model, h, ayar, gruplar=gruplar)
            tumu = np.ones(len(secim), dtype=bool)
            kimlik = dict(model=model, ufuk_dk=h, ayar=ayar)
            if ablasyon:
                ek = [dict(**kimlik, kume=kume, **_olc(sonuc, tumu))]
            else:
                maskeler = {ad: veri.bolum[secim] == ad for ad in DOGRULAMA_BOLUMLERI[:2]}
                maskeler["dogrulama_tumu"] = tumu
                ek = [dict(**kimlik, bolum=ad, **_olc(sonuc, maske)) for ad, maske in maskeler.items()]
                _tahminleri_yaz(tahmin_yolu, sonuc.tablo)
            satirlar = [s for s in satirlar if s not in onceki] + ek
            _csv_yaz(rapor, satirlar)
            yeni += 1
    return yeni


def _test_asamasi(cikti, ciftler, secilenler, kumeler, veriyi_al, tahminleri_al):
    yeni = 0
    for tur, (gruplar, yol) in kumeler.items():
        satirlar = _csv_oku(yol)
        for model, h in ciftler:
            if tur == TAKVIMSIZ and model != "ML-saf":
                continue
            ayar = secilenler[model, h]
            tahmin_yolu = cikti / "tahminler" / f"{model if tur != TAKVIMSIZ else tur}_{h}.parquet"
            onceki = [s for s in satirlar if _anahtar(s) == (model, h)]
            if len(onceki) == 1 and onceki[0]["ayar"] == ayar and tahmin_yolu.is_file():
                continue
            veri = veriyi_al()[h]
            secim = np.flatnonzero(veri.bolum == TEST)
            if not len(secim):
                raise ValueError(f"Test satırı yok: h={h}")
            sonuc = tahminleri_al(veri, secim, model, h, ayar, gruplar=gruplar)
            kimlik = dict(model=model, ufuk_dk=h, ayar=ayar)
            if tur == TAKVIMSIZ:
                kimlik.update(kume="+".join(gruplar))
            else:
                kimlik.update(bolum=TEST)
            ek = dict(**kimlik, **_olc(sonuc, np.ones(len(secim), dtype=bool)))
            _tahminleri_yaz(tahmin_yolu, sonuc.tablo)
            satirlar = [s for s in satirlar if _anahtar(s) != (model, h)] + [ek]
            _csv_yaz(yol, satirlar)
            yeni += 1
    return yeni


def calistir(ayarlar, asama, *, model=None, ufuk=None, donem="gelistirme", protokol_yolu=PROTOKOL_YOLU,
             lgb_yolu=LGB_AYAR_YOLU, diger_yolu=DIGER_AYAR_YOLU,
             secilen_yolu=SECILEN_AYAR_YOLU, hibrit_yolu=HIBRIT_YOLU):
    if asama not in ASAMALAR:
        raise ValueError(f"Bilinmeyen aşama: {asama}")
    donem = TEST if asama == TEST else donem
    donemi_denetle(ayarlar, donem)
    wf = replace(wf_ayarlari_oku(protokol_yolu), bilgi_gecikmesi_sn=ayarlar.bilgi_gecikmesi_sn)
    if ufuk is not None and ufuk not in ayarlar.ufuklar:
        raise ValueError(f"Bilinmeyen ufuk: {ufuk}")
    ufuklar = (ufuk,) if ufuk is not None else ayarlar.ufuklar
    _takvim_kilidi(ayarlar, donem, asama, ufuklar, wf)

    haklar, sabitler, ablasyon = deney_ayarlari_oku(lgb_yolu, diger_yolu)
    modeller = (ablasyon["model"],) if asama == "ablasyon" else MODELLER
    if model is not None and model not in modeller:
        raise ValueError(f"{asama} aşamasında model seçilemez: {model}")
    ciftler = [(ad, h) for ad in ((model,) if model else modeller) for h in ufuklar]
    kumeler = ({k["ad"]: tuple(k["gruplar"]) for k in ablasyon["kumeler"]} if asama == "ablasyon"
               else {"A+B+C": ANA_GRUPLAR})
    veriler = None

    def veriyi_al():
        nonlocal veriler
        if veriler is None:
            veriler = _veriyi_oku(ayarlar, wf, ufuklar, donem=donem,
                                  d_grubu=any("D" in g for g in kumeler.values()))
        return veriler

    def tahminleri_al(veri, secim, model, h, ayar, *, gruplar=ANA_GRUPLAR):
        return haftalik_tahmin(veri, secim, model, h, ayar, haklar[model][ayar], sabitler, wf,
                               ayarlar, gruplar=gruplar)

    if asama == TEST:
        secimler = secimleri_oku(ayarlar.ufuklar, secilen_yolu, hibrit_yolu).base
        secim_haklarini_denetle({cift: secimler[cift] for cift in ciftler}, haklar)
        takvim_kumeleri = [tuple(k["gruplar"]) for k in ablasyon["kumeler"] if k["ad"] == "A+B"]
        if ablasyon["model"] != "ML-saf" or takvim_kumeleri != [ANA_GRUPLAR[:-1]]:
            raise ValueError("Takvim ablasyonu dondurulmuş A+B kümesiyle uyuşmuyor")
        cikti = ayarlar.sonuc / ASAMA7
        kumeler_test = {
            "ana": (ANA_GRUPLAR, cikti / "test_sonuclari.csv"),
            TAKVIMSIZ: (takvim_kumeleri[0], cikti / "ablasyon.csv"),
        }
        return _test_asamasi(cikti, ciftler, secimler, kumeler_test, veriyi_al, tahminleri_al)

    cikti = ayarlar.sonuc / "asama4"
    cikti.mkdir(parents=True, exist_ok=True)
    if asama == "ayar":
        yeni = _ayar_asamasi(cikti, ciftler, haklar, veriyi_al, tahminleri_al)
    else:
        yeni = _secilenlerle_calistir(cikti, asama, ciftler, haklar, kumeler, veriyi_al, tahminleri_al)
    print(f"{asama} | model-ufuk çifti={len(ciftler)} | yeni koşu={yeni}")
    return yeni


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path, help="İşleme YAML dosyası")
    parser.add_argument("--asama", required=True, choices=ASAMALAR)
    parser.add_argument("--model", choices=MODELLER)
    parser.add_argument("--ufuk", type=int, help="Dakika cinsinden tahmin ufku")
    args = parser.parse_args(argv)
    try:
        calistir(ayarlari_oku(args.config, donem=args.asama, kilidi_kontrol_et=True),
                 args.asama, model=args.model, ufuk=args.ufuk)
    except (OSError, ValueError, OverflowError, TamCekimHatasi) as hata:
        print(f"Öğrenen modeller durdu | {hata}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
