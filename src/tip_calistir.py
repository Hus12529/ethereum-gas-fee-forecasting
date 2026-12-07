"""Tip modellerinin ayar ve doğrulama koşuları."""

import argparse
import sys
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from .cekirdek_deney import _olay_sayisi, _olaylari_oku, _sutun_esit
from .degerlendirme import olcutler
from .degerlendirme.sicrama import olay_agirlikli_mae
from .hedef import blok_dizileri, blok_gecmisini_oku
from .ml_calistir import (
    DOGRULAMA_BOLUMLERI, LGB_AYAR_YOLU, HaftalikSonuc, _anahtar, _csv_oku, _csv_yaz,
    _tahminleri_yaz, _takvim_kilidi, _tam_dizi, _veriyi_oku,
)
from .modeller.ogrenen import modeli_egit, tahmin_et
from .modeller.temel import WEI_GWEI
from .modeller.tip import tip_ewma, tip_gecmisi, tip_geri_cevir, tip_hedefi, tip_persistence
from .test_verisi import (
    ASAMA7, HIBRIT_YOLU, SECILEN_AYAR_YOLU, TEST, birlesik_tablolari_oku,
    donemi_denetle, secim_haklarini_denetle, secimleri_oku,
)
from .veri.isle import ayarlari_oku
from .veri.tam_cek import TamCekimHatasi
from .walk_forward import (
    PROTOKOL_YOLU, bolum_etiketi, egitim_maskesi, erken_durdurma_bolumu, gerekli_egitim_anlari,
    pazartesi_tabani, sizinti_kontrol, test_kilidi, wf_ayarlari_oku,
)


TIP_AYAR_YOLU = PROTOKOL_YOLU.with_name("ayar_tip.yaml")
TIP_MODELLERI = ("tip-pers", "tip-EWMA", "tip-LGB")
ASAMALAR = ("ayar", "dogrulama", TEST)
ALT_KUMELER = ("tumu", "sakin", "sicrama")
RAPOR_KUMELERI = {(b, k) for b in DOGRULAMA_BOLUMLERI for k in ALT_KUMELER}


def _yaml_oku(yol):
    return yaml.safe_load(Path(yol).read_text(encoding="utf-8"))


def _asama6_hazirla(ayarlar, donem, asama, ufuk, protokol_yolu, tip_yolu):
    donemi_denetle(ayarlar, donem)
    wf = replace(wf_ayarlari_oku(protokol_yolu), bilgi_gecikmesi_sn=ayarlar.bilgi_gecikmesi_sn)
    tip = _yaml_oku(tip_yolu)
    protokol = _yaml_oku(protokol_yolu)
    if tip["aralik"]["kuantiller"] != protokol["aralik_kuantilleri"]:
        raise ValueError("Ayar tip ve protokol kuantilleri uyuşmuyor")
    ufuklar = tuple(h for h in tip["ufuklar"] if h in ayarlar.ufuklar)
    if ufuk is not None:
        if ufuk not in ufuklar:
            raise ValueError(f"Bilinmeyen ufuk: {ufuk}")
        ufuklar = (ufuk,)
    _takvim_kilidi(ayarlar, donem, asama, ufuklar, wf)
    if not ufuklar:
        raise ValueError("Aşama 6 için ortak yapılandırılmış ufuk yok")
    return wf, tip, ufuklar, protokol["sicrama"]


def _lgb_ayarlari(yol):
    lgb = _yaml_oku(yol)
    ayarlar = {a["id"]: {k: v for k, v in a.items() if k not in ("id", "izgara_sirasi")}
               for a in lgb["ayarlar"]}
    return ayarlar, lgb["sabitler"]


def _tip_adaylari(tip, lgb):
    agac = tip["tip_lightgbm"]
    return {
        "tip-EWMA": {a["id"]: a["yari_omur_blok"] for a in tip["tip_ewma"]["denemeler"]},
        "tip-LGB": {f"{olcek}-{kimlik}": (olcek, lgb[kimlik])
                    for olcek in agac["olcekler"] for kimlik in agac["ayarlar"]},
    }


def _egitim_indisleri(veri, z, T, wf):
    maske = egitim_maskesi(veri.t, veri.etiket, veri.gecerli, T, wf)
    i = np.flatnonzero(maske & np.isfinite(z))
    sizinti_kontrol(veri.t[i], veri.etiket.take(i), T, wf)
    return i


def _erken_ayir(t, i, T, wf):
    ana, erken = erken_durdurma_bolumu(t[i], T, wf)
    return i[ana], i[erken]


def _rapor_maskeleri(dakika, wf, olaylar, donem="gelistirme"):
    i = np.searchsorted(olaylar.dakika, dakika)
    if np.any(i == len(olaylar.dakika)) or not np.array_equal(olaylar.dakika[i], dakika):
        raise ValueError("Tahmin hedef dakikası dakikalar.parquet içinde bulunamadı")
    olay_no = olaylar.olay_no[i]
    sicrama = olay_no >= 0
    kumeler = {"tumu": np.ones(len(dakika), dtype=bool), "sakin": ~sicrama, "sicrama": sicrama}
    bolum = bolum_etiketi(dakika, wf)
    for b in ((TEST,) if donem == TEST else DOGRULAMA_BOLUMLERI):
        bolum_maske = np.isin(bolum, DOGRULAMA_BOLUMLERI[:2]) if b == "dogrulama_tumu" else bolum == b
        for k, maske in kumeler.items():
            yield b, k, bolum_maske & maske, olay_no


def _olay_sayilari(olay_no):
    return dict(sicrama_dakika_sayisi=int(np.count_nonzero(olay_no >= 0)),
                olay_sayisi=_olay_sayisi(olay_no))


def _rapor_tamam(satirlar, donem="gelistirme"):
    kumeler = {(TEST, k) for k in ALT_KUMELER} if donem == TEST else RAPOR_KUMELERI
    return len(satirlar) == len(kumeler) and {
        (s["bolum"], s["alt_kume"]) for s in satirlar
    } == kumeler


@dataclass(frozen=True)
class TipVerisi:
    t: np.ndarray
    dakika: np.ndarray
    etiket: pa.ChunkedArray
    y: pa.ChunkedArray
    bolum: np.ndarray
    X: pd.DataFrame
    tip_son: np.ndarray
    tip_var: np.ndarray
    gecerli: np.ndarray


def _tip_verisini_oku(ayarlar, wf, ufuklar, donem="gelistirme"):
    donemi_denetle(ayarlar, donem)
    adlar = {h: f"hedef_tip_blok_p50_{h}" for h in ufuklar}
    if donem == TEST:
        birlesik = birlesik_tablolari_oku(ayarlar, wf)
        hedefler = birlesik[0]
        base = _veriyi_oku(ayarlar, wf, ufuklar, donem=donem, birlesik=birlesik)
    else:
        base = _veriyi_oku(ayarlar, wf, ufuklar)
        hedefler = pq.read_table(ayarlar.islenmis / donem / "hedefler.parquet",
                                columns=["t", *adlar.values()])
    t = base[ufuklar[0]].t
    if not _sutun_esit(hedefler["t"], pa.chunked_array([t])):
        raise ValueError("Tip ve özellik tablolarındaki t dizileri uyuşmuyor")
    alanlar = ("blok", "ts", "gas_used_ratio", "tip_blok_p50")
    bloklar = blok_dizileri(blok_gecmisini_oku(ayarlar, donem, alanlar), alanlar)
    tipler, konum = tip_gecmisi(bloklar, t, ayarlar.bilgi_gecikmesi_sn)
    tip_son = tip_persistence(tipler, konum)
    tip_var = (konum >= 0) & base[ufuklar[0]].capa_var  # gecmis_yok denetimi _veriyi_oku'da.
    veriler = {}
    for h, v in base.items():
        y = hedefler[adlar[h]]
        veriler[h] = TipVerisi(t, v.dakika, v.etiket, y, v.bolum, v.X, tip_son, tip_var,
                               y.is_valid().to_numpy() & tip_var)
    return veriler, tipler, konum


def _tip_tahmin_tablosu(veri, secim, tahmin, yedek):
    var = veri.tip_var[secim]
    return pa.table({
        "t": veri.t[secim], "hedef_dakika_bas": veri.dakika[secim], "y_wei": veri.y.take(secim),
        "tip_son_wei": pa.array(veri.tip_son[secim], mask=~var),
        "tahmin_wei": pa.array(tahmin, mask=~var), "yedek": yedek, "gecerli": veri.gecerli[secim],
    })


def haftalik_tip(veri, secim, h, deneme, aday, sabitler, wf, ayarlar, *, c_gwei, amac):
    anlar = veri.t[secim]
    haftalar = pazartesi_tabani(anlar)
    T_listesi = gerekli_egitim_anlari(anlar)
    test_kilidi(T_listesi, wf, test_acik=ayarlar.test_acik)
    olcek, parametre = aday
    z = tip_hedefi(_tam_dizi(veri.y), veri.tip_son, olcek, c_gwei)
    tahmin = veri.tip_son[secim].copy()
    yedek = np.zeros(len(secim), dtype=bool)
    turlar = {}
    for T in T_listesi:
        hafta = np.flatnonzero((haftalar == T) & veri.tip_var[secim])
        egitim, erken = _erken_ayir(veri.t, _egitim_indisleri(veri, z, T, wf), T, wf)
        if not len(egitim) or not len(erken):
            yedek[hafta] = True
            print(f"tip-LGB h={h} {deneme} T={T} | persistence yedeği", flush=True)
            continue
        print(f"tip-LGB h={h} {deneme} T={T} | eğitim={len(egitim)}", flush=True)
        try:
            # ML-saf ile aynı A+B+C şeması ve aynı ağaç eğiticisi.
            nesne = modeli_egit("ML-saf", veri.X.iloc[egitim], z[egitim], veri.X.iloc[erken],
                                z[erken], parametre, lgb_sabitleri=sabitler, amac=amac)
            turlar[T] = nesne.tur
            if len(hafta):
                f = tahmin_et(nesne, veri.X.iloc[secim[hafta]])
                tahmin[hafta], yedek[hafta] = tip_geri_cevir(f, tahmin[hafta], olcek, c_gwei)
        except (FloatingPointError, OverflowError):
            yedek[hafta] = True
    return HaftalikSonuc(_tip_tahmin_tablosu(veri, secim, tahmin, yedek), turlar)


def _tip_olc(sonuc, maske, olay_no=None):
    tablo = sonuc.tablo.filter(maske)
    gecerli = tablo["gecerli"].to_numpy()
    olculen = tablo.filter(gecerli)
    mae_wei = mae_p = rmse_gwei = skill = olay_mae = None
    if len(olculen):
        y, tahmin, P = (olculen[ad].to_numpy() for ad in ("y_wei", "tahmin_wei", "tip_son_wei"))
        mae_wei, mae_p = olcutler.mae(y, tahmin), olcutler.mae(y, P)
        rmse_gwei = olcutler.rmse(y, tahmin) / WEI_GWEI
        skill = olcutler.skill(mae_wei, mae_p)
        if olay_no is not None:
            olay_mae = olay_agirlikli_mae(np.abs(y - tahmin) / WEI_GWEI, olay_no[maske][gecerli])
    haftalar = gerekli_egitim_anlari(tablo["t"].to_numpy())
    egitimler = [sonuc.turlar[T] for T in haftalar if T in sonuc.turlar]
    rapor = dict(
        mae_wei=mae_wei, mae_gwei=mae_wei / WEI_GWEI if mae_wei is not None else None,
        mae_tip_pers_gwei=mae_p / WEI_GWEI if mae_p is not None else None, skill=skill, rmse_gwei=rmse_gwei,
        satir_sayisi=len(tablo), olculen_satir_sayisi=len(olculen), gecersiz_sayisi=len(tablo) - len(olculen),
        yedek_sayisi=int(np.count_nonzero(tablo["yedek"].to_numpy())), hafta_sayisi=len(haftalar),
        egitim_sayisi=len(egitimler), ortalama_tur_sayisi=float(np.mean(egitimler)) if egitimler else None,
    )
    if olay_no is not None:
        rapor.update(_olay_sayilari(olay_no[maske][gecerli]), olay_agirlikli_mae_gwei=olay_mae)
    return rapor


def _tip_ayar_asamasi(cikti, ciftler, adaylar, tahmin, bolum):
    deneme_yolu = cikti / "tip_ayar_denemeleri.csv"
    secim_yolu = cikti / "tip_secilen.csv"
    denemeler = {(*_anahtar(s), s["deneme"]): s for s in _csv_oku(deneme_yolu)}
    secimler = {_anahtar(s): s for s in _csv_oku(secim_yolu)}
    yeni = 0
    for model, h in ciftler:
        for deneme in adaylar[model]:
            anahtar = model, h, deneme
            if anahtar in denemeler:
                continue
            sonuc = tahmin(model, h, deneme, (bolum,))
            olcum = _tip_olc(sonuc, np.ones(len(sonuc.tablo), dtype=bool))
            denemeler[anahtar] = dict(model=model, ufuk_dk=h, deneme=deneme, **olcum)
            _csv_yaz(deneme_yolu, list(denemeler.values()))
            yeni += 1
        satirlar = (denemeler[model, h, d] for d in adaylar[model])
        secilen = min((s for s in satirlar if s["mae_wei"] not in (None, "")),
                      key=lambda s: float(s["mae_wei"]), default=None)
        if secilen is None:
            raise ValueError(f"Ayar için ölçülebilir satır yok: {model} h={h}")
        secim = {ad: str(secilen[ad]) for ad in ("model", "ufuk_dk", "deneme", "mae_wei", "mae_gwei")}
        if secimler.get((model, h)) != secim:
            secimler[model, h] = secim
            _csv_yaz(secim_yolu, list(secimler.values()))
    return yeni


def _tip_dogrulama(cikti, ciftler, adaylar, tahmin, olaylari_al, wf, *,
                   donem="gelistirme", secilenler=None):
    if secilenler is None:
        secilenler = {_anahtar(s): s["deneme"] for s in _csv_oku(cikti / "tip_secilen.csv")}
    for model, h in ciftler:
        if model != "tip-pers" and secilenler.get((model, h)) not in adaylar[model]:
            raise ValueError(f"Geçerli seçilmiş tip denemesi yok: {model} h={h}")
    yol = cikti / ("tip.csv" if donem == TEST else "tip_dogrulama.csv")
    satirlar = _csv_oku(yol)
    yeni = 0
    for model, h in ciftler:
        deneme = secilenler[model, h] if model != "tip-pers" else ""
        tahmin_yolu = cikti / "tip_tahminler" / f"{model}_{h}.parquet"
        onceki = [s for s in satirlar if _anahtar(s) == (model, h)]
        if (_rapor_tamam(onceki, donem) and all(s["deneme"] == deneme for s in onceki) and tahmin_yolu.is_file()):
            continue
        sonuc = tahmin(model, h, deneme, (TEST,) if donem == TEST else DOGRULAMA_BOLUMLERI[:2])
        dakika = sonuc.tablo["hedef_dakika_bas"].to_numpy()
        ek = [dict(model=model, ufuk_dk=h, deneme=deneme, bolum=b, alt_kume=k, **_tip_olc(sonuc, maske, olay))
              for b, k, maske, olay in _rapor_maskeleri(dakika, wf, olaylari_al(), donem)]
        _tahminleri_yaz(tahmin_yolu, sonuc.tablo)
        satirlar = [s for s in satirlar if _anahtar(s) != (model, h)] + ek
        _csv_yaz(yol, satirlar)
        yeni += 1
    return yeni


def calistir(ayarlar, asama, *, model=None, ufuk=None, donem="gelistirme", protokol_yolu=PROTOKOL_YOLU,
             tip_yolu=TIP_AYAR_YOLU, lgb_yolu=LGB_AYAR_YOLU,
             secilen_yolu=SECILEN_AYAR_YOLU, hibrit_yolu=HIBRIT_YOLU):
    if asama not in ASAMALAR:
        raise ValueError(f"Bilinmeyen aşama: {asama}")
    donem = TEST if asama == TEST else donem
    wf, tip, ufuklar, sicrama = _asama6_hazirla(ayarlar, donem, asama, ufuk, protokol_yolu, tip_yolu)
    lgb, sabitler = _lgb_ayarlari(lgb_yolu)
    adaylar = _tip_adaylari(tip, lgb)
    modeller = tuple(adaylar) if asama == "ayar" else TIP_MODELLERI
    if model is not None and model not in modeller:
        raise ValueError(f"{asama} aşamasında model seçilemez: {model}")
    ciftler = [(ad, h) for ad in ((model,) if model else modeller) for h in ufuklar]
    girdiler = olaylar = None
    ewma = {}
    c_gwei = tip["tip_c_gwei"]

    def tahmin(model, h, deneme, bolumler):
        nonlocal girdiler
        if girdiler is None:
            girdiler = _tip_verisini_oku(ayarlar, wf, ufuklar, donem)
        veriler, tipler, konum = girdiler
        veri = veriler[h]
        secim = np.flatnonzero(np.isin(veri.bolum, bolumler))
        if model == "tip-LGB":
            return haftalik_tip(veri, secim, h, deneme, adaylar[model][deneme], sabitler, wf, ayarlar,
                                c_gwei=c_gwei, amac=tip["tip_lightgbm"]["amac"])
        if model == "tip-pers":
            deger, yedek = veri.tip_son[secim], np.zeros(len(secim), dtype=bool)
        else:
            if deneme not in ewma:
                ewma[deneme] = tip_ewma(tipler, konum, adaylar[model][deneme], c_gwei)
            deger, yedek = (dizi[secim] for dizi in ewma[deneme])
        return HaftalikSonuc(_tip_tahmin_tablosu(veri, secim, deger, yedek), {})

    def olaylari_al():
        nonlocal olaylar
        if olaylar is None:
            olaylar = _olaylari_oku(ayarlar, wf, sicrama, donem)
        return olaylar

    secilenler = None
    if donem == TEST:
        secilenler = secimleri_oku(ayarlar.ufuklar, secilen_yolu, hibrit_yolu).tip
        secim_haklarini_denetle(secilenler, adaylar)
    cikti = ayarlar.sonuc / (ASAMA7 if donem == TEST else "asama6")
    cikti.mkdir(parents=True, exist_ok=True)
    if asama == "ayar":
        yeni = _tip_ayar_asamasi(cikti, ciftler, adaylar, tahmin, tip["secim"]["bolum"])
    else:
        yeni = _tip_dogrulama(cikti, ciftler, adaylar, tahmin, olaylari_al, wf,
                             donem=donem, secilenler=secilenler)
    print(f"Tip {asama} | yeni koşu={yeni}")
    return yeni


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path, help="İşleme YAML dosyası")
    parser.add_argument("--asama", required=True, choices=ASAMALAR)
    parser.add_argument("--model", choices=TIP_MODELLERI)
    parser.add_argument("--ufuk", type=int, help="Dakika cinsinden tahmin ufku")
    args = parser.parse_args(argv)
    try:
        calistir(ayarlari_oku(args.config, donem=args.asama, kilidi_kontrol_et=True),
                 args.asama, model=args.model, ufuk=args.ufuk)
    except (OSError, ValueError, OverflowError, TamCekimHatasi) as hata:
        print(f"Tip koşusu durdu | {hata}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
