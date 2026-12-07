"""ARIMA/ETS base fee modellerinin ayar ve doğrulama koşuları."""

import argparse
import sys
from dataclasses import replace
from datetime import datetime, timezone
from itertools import product
from pathlib import Path
from time import perf_counter

import numpy as np
import pyarrow as pa
import yaml

from .ml_calistir import (
    DIGER_AYAR_YOLU, DOGRULAMA_BOLUMLERI, HaftalikSonuc, _csv_oku, _csv_yaz, _olc,
    _tahminleri_yaz, _takvim_kilidi, _veriyi_oku,
)
from .modeller.istatistik import DakikaSerisi, Deneme, ETS_TREND, Kestirim, filtrele, kestir, log_tahmin, wei_tahmin
from .test_verisi import ASAMA7, HIBRIT_YOLU, SECILEN_AYAR_YOLU, TEST, donemi_denetle, secimleri_oku
from .veri.isle import DAKIKA_SN, ayarlari_oku
from .veri.tam_cek import TamCekimHatasi
from .walk_forward import HAFTA_SN, PROTOKOL_YOLU, gerekli_egitim_anlari, test_kilidi, wf_ayarlari_oku


MODEL = "ARIMA-ETS"
ASAMALAR = ("ayar", "dogrulama", TEST)


def denemeleri_oku(yol=DIGER_AYAR_YOLU):
    def alan(dugum, ad, tur):
        if not isinstance(dugum, dict) or type(dugum.get(ad)) is not tur or not dugum[ad]:
            raise ValueError(f"ARIMA/ETS ayar alanı eksik veya geçersiz: {ad}")
        return dugum[ad]

    try:
        ayarlar = yaml.safe_load(Path(yol).read_text(encoding="utf-8"))
    except (UnicodeError, yaml.YAMLError) as hata:
        raise ValueError("ARIMA/ETS YAML ayarları geçersiz") from hata
    denemeler = alan(alan(ayarlar, "arima_ets", dict), "denemeler", dict)
    arima = alan(denemeler, "arima", dict)
    p, q = (alan(arima, ad, list) for ad in ("p", "q"))
    for dereceler in (p, q):
        if (any(type(d) is not int or d < 0 for d in dereceler)
                or len(set(dereceler)) != len(dereceler)):
            raise ValueError("ARIMA dereceleri negatif olmayan tekrarsız tamsayılar olmalı")
    ets = alan(denemeler, "ets", list)
    if any(type(ad) is not str or ad not in ETS_TREND for ad in ets):
        raise ValueError(f"Bilinmeyen ETS denemesi: {ets}")
    if len(set(ets)) != len(ets):
        raise ValueError("ETS denemeleri tekrarsız olmalı")
    return {
        **{f"A{i:02d}": Deneme(f"A{i:02d}", arima=(a, 1, b))
           for i, (a, b) in enumerate(product(p, q), start=1)},
        **{f"E{i:02d}": Deneme(f"E{i:02d}", ets=ad) for i, ad in enumerate(ets, start=1)},
    }


class ParametreOnbellegi:
    def __init__(self, yol):
        self.yol = yol
        self.satirlar = {(s["ayar"], int(s["T"])): s for s in _csv_oku(yol)}

    def al(self, deneme, T, egitim, en_az_gecmis_gun):
        anahtar = deneme.kimlik, T
        if anahtar in self.satirlar:
            s = self.satirlar[anahtar]
            parametreler = tuple(map(float.fromhex, s["parametreler"].split()))
            converged = {"": None, "0": False, "1": True}[s["converged"]]
            return Kestirim(parametreler or None, converged, s["kestirim_hatasi"] == "1", int(s["gozlem_sayisi"]))

        bas = perf_counter()
        sonuc = kestir(deneme, egitim, en_az_gecmis_gun)
        sure = perf_counter() - bas
        self.satirlar[anahtar] = dict(
            ayar=deneme.kimlik, T=T,
            parametreler=" ".join(p.hex() for p in (sonuc.parametreler or ())),
            converged="" if sonuc.converged is None else str(int(sonuc.converged)),
            kestirim_hatasi=str(int(sonuc.kestirim_hatasi)), gozlem_sayisi=sonuc.gozlem_sayisi,
        )
        _csv_yaz(self.yol, list(self.satirlar.values()))
        zaman = datetime.fromtimestamp(T, timezone.utc).isoformat()
        durum = ""
        if sonuc.parametreler is None:
            durum = " | kestirim hatası" if sonuc.kestirim_hatasi else " | yetersiz gözlem"
        print(f"{deneme.kimlik} T={zaman} | süre={sure:.2f} sn | converged={sonuc.converged}{durum}", flush=True)
        return sonuc


class _Kosucu:
    def __init__(self, ayarlar, wf, ufuklar, cikti, *, donem="gelistirme"):
        self.ayarlar = ayarlar
        self.wf = wf
        self.ufuklar = ufuklar
        self.cikti = cikti
        self.donem = donem
        self.veriler = None
        self.seri = None
        self.onbellek = ParametreOnbellegi(cikti / "arima_ets_parametreler.csv")

    def tahminleri_al(self, deneme, ufuklar, asama):
        if self.veriler is None:
            self.veriler = _veriyi_oku(self.ayarlar, self.wf, self.ufuklar, donem=self.donem)
            veri = self.veriler[self.ufuklar[0]]
            self.seri = DakikaSerisi.olustur(veri.t, veri.P, veri.capa_var)

        veriler = {h: self.veriler[h] for h in ufuklar}
        secimler = {}
        for h, veri in veriler.items():
            if asama == "ayar":
                maske = (veri.bolum == "ayar") & veri.gecerli
            elif asama == TEST:
                maske = veri.bolum == TEST
            else:
                maske = np.isin(veri.bolum, DOGRULAMA_BOLUMLERI[:2])
            secimler[h] = np.flatnonzero(maske)
        anlar = {h: veri.t[secimler[h]] for h, veri in veriler.items()}
        P = {h: veri.P[secimler[h]] for h, veri in veriler.items()}
        capa_var = {h: veri.capa_var[secimler[h]] for h, veri in veriler.items()}
        tahminler = {h: p.copy() for h, p in P.items()}
        yedekler = {h: np.zeros(len(t), dtype=bool) for h, t in anlar.items()}

        T_listesi = gerekli_egitim_anlari(np.concatenate(list(anlar.values())))
        test_kilidi(T_listesi, self.wf, test_acik=self.ayarlar.test_acik)
        kestirimler = {}
        for T in T_listesi:
            bas, egitim, hafta_serisi = self.seri.hafta(T, self.wf)
            kestirim = self.onbellek.al(deneme, T, egitim, self.wf.en_az_gecmis_gun)
            kestirimler[T] = kestirim
            filtre = None
            if kestirim.parametreler is not None:
                try:
                    filtre = filtrele(deneme, hafta_serisi, kestirim.parametreler)
                except (FloatingPointError, OverflowError, np.linalg.LinAlgError):
                    pass  # Filtre sayısal hata verirse o haftanın tahminleri yedeklenir.
            for h, t in anlar.items():
                ilk, son = np.searchsorted(t, (T, T + HAFTA_SN))
                hafta = slice(ilk, son)
                if filtre is None:
                    yedekler[h][hafta] = True
                elif ilk < son:
                    indis = (t[hafta] - bas) // DAKIKA_SN
                    x = log_tahmin(filtre, indis, h)
                    tahminler[h][hafta], yedekler[h][hafta] = wei_tahmin(x, P[h][hafta], deneme, capa_var[h][hafta])

        tablolar = {}
        for h, veri in veriler.items():
            i = secimler[h]
            tablolar[h] = pa.table({
                "t": anlar[h], "hedef_dakika_bas": veri.dakika[i], "y_wei": veri.y.take(i),
                "P_wei": pa.array(P[h], mask=~capa_var[h]),
                "tahmin_wei": pa.array(tahminler[h], mask=~capa_var[h]),
                "yedek": yedekler[h], "gecerli": veri.gecerli[i],
            })
        return tablolar, kestirimler


def _rapor(tablo, maske, kestirimler, *, ayar_icin=False):
    turlar = {T: None for T, k in kestirimler.items() if k.parametreler is not None}
    rapor = _olc(HaftalikSonuc(tablo, turlar), maske, ayar_icin=ayar_icin)
    haftalar = [kestirimler[T] for T in gerekli_egitim_anlari(tablo["t"].to_numpy()[maske])]
    return dict(**rapor, kestirim_hatasi_hafta=sum(k.kestirim_hatasi for k in haftalar),
                yakinsamayan_hafta=sum(k.converged is False for k in haftalar))


def _ayar_asamasi(kosucu, haklar, denenmek_istenenler):
    yol = kosucu.cikti / "ayar_denemeleri_arima_ets.csv"
    secim_yolu = kosucu.cikti / "secilen_ayarlar_arima_ets.csv"
    kayitlar = {(s["ayar"], int(s["ufuk_dk"])): s for s in _csv_oku(yol)}
    secimler = {int(s["ufuk_dk"]): s for s in _csv_oku(secim_yolu)}
    yeni = 0
    for ad in denenmek_istenenler:
        ufuklar = [h for h in kosucu.ufuklar if (ad, h) not in kayitlar]
        if not ufuklar:
            continue
        tablolar, kestirimler = kosucu.tahminleri_al(haklar[ad], ufuklar, "ayar")
        for h, tablo in tablolar.items():
            maske = np.ones(len(tablo), dtype=bool)
            kayitlar[ad, h] = dict(model=MODEL, ufuk_dk=h, ayar=ad,
                                  **_rapor(tablo, maske, kestirimler, ayar_icin=True))
            _csv_yaz(yol, list(kayitlar.values()))
            yeni += 1

    for h in kosucu.ufuklar:
        if not all((ad, h) in kayitlar for ad in haklar):
            continue
        adaylar = [kayitlar[ad, h] for ad in haklar]
        secilen = min((s for s in adaylar if s["mae_wei"] not in (None, "")),
                     key=lambda s: float(s["mae_wei"]), default=None)
        if secilen is None:
            raise ValueError(f"Ayar için ölçülebilir satır yok: {MODEL} h={h}")
        secimler[h] = {ad: secilen[ad] for ad in ("model", "ufuk_dk", "ayar", "mae_gwei")}
    if secimler:
        _csv_yaz(secim_yolu, list(secimler.values()))
    return yeni


def _dogrulama_asamasi(kosucu, haklar, denenmek_istenenler, *, secilenler=None):
    test = kosucu.donem == TEST
    if secilenler is None:
        secim_yolu = kosucu.cikti / "secilen_ayarlar_arima_ets.csv"
        secilenler = {int(s["ufuk_dk"]): s["ayar"] for s in _csv_oku(secim_yolu)}
    bolumler_rapor = (TEST,) if test else DOGRULAMA_BOLUMLERI
    yol = kosucu.cikti / ("test_sonuclari_arima_ets.csv" if test else "dogrulama_sonuclari_arima_ets.csv")
    satirlar = _csv_oku(yol)
    bekleyen = {}
    tahmin_yollari = {}
    for h in kosucu.ufuklar:
        ad = secilenler.get(h)
        if ad not in haklar:
            raise ValueError(f"Geçerli seçilmiş ayar bulunamadı: {MODEL} h={h}")
        if ad not in denenmek_istenenler:
            continue
        tahmin_yollari[h] = kosucu.cikti / "tahminler" / f"{MODEL}_{h}.parquet"
        onceki = [s for s in satirlar if int(s["ufuk_dk"]) == h and s["ayar"] == ad]
        if (len(onceki) == len(bolumler_rapor)
                and {s["bolum"] for s in onceki} == set(bolumler_rapor) and tahmin_yollari[h].is_file()):
            continue
        bekleyen.setdefault(ad, []).append(h)

    yeni = 0
    for ad, ufuklar in bekleyen.items():
        tablolar, kestirimler = kosucu.tahminleri_al(haklar[ad], ufuklar, TEST if test else "dogrulama")
        for h, tablo in tablolar.items():
            if test:
                maskeler = {TEST: np.ones(len(tablo), dtype=bool)}
            else:
                bolumler = kosucu.veriler[h].bolum
                bolumler = bolumler[np.isin(bolumler, DOGRULAMA_BOLUMLERI[:2])]
                maskeler = {bolum: bolumler == bolum for bolum in DOGRULAMA_BOLUMLERI[:2]}
                maskeler["dogrulama_tumu"] = np.ones(len(tablo), dtype=bool)
            ek = [dict(model=MODEL, ufuk_dk=h, ayar=ad, bolum=bolum_adi, **_rapor(tablo, maske, kestirimler))
                  for bolum_adi, maske in maskeler.items()]
            _tahminleri_yaz(tahmin_yollari[h], tablo)
            satirlar = [s for s in satirlar if int(s["ufuk_dk"]) != h] + ek
            _csv_yaz(yol, satirlar)
            yeni += 1
    return yeni


def calistir(ayarlar, asama, *, deneme=None, ufuk=None, donem="gelistirme", protokol_yolu=PROTOKOL_YOLU,
             diger_yolu=DIGER_AYAR_YOLU, secilen_yolu=SECILEN_AYAR_YOLU, hibrit_yolu=HIBRIT_YOLU):
    if asama not in ASAMALAR:
        raise ValueError(f"Bilinmeyen aşama: {asama}")
    donem = TEST if asama == TEST else donem
    donemi_denetle(ayarlar, donem)
    if asama == TEST and deneme is not None:
        raise ValueError("Test denemeleri yalnız dondurulmuş ayarlardan alınır")
    istenen_ufuklar = (ufuk,) if isinstance(ufuk, int) else ufuk
    if istenen_ufuklar is not None and not set(istenen_ufuklar) <= set(ayarlar.ufuklar):
        raise ValueError(f"Bilinmeyen ufuk: {istenen_ufuklar}")
    ufuklar = tuple(h for h in ayarlar.ufuklar if istenen_ufuklar is None or h in istenen_ufuklar)
    wf = replace(wf_ayarlari_oku(protokol_yolu), bilgi_gecikmesi_sn=ayarlar.bilgi_gecikmesi_sn)
    _takvim_kilidi(ayarlar, donem, asama, ufuklar, wf)

    haklar = denemeleri_oku(diger_yolu)
    istenen_denemeler = (deneme,) if isinstance(deneme, str) else deneme
    if istenen_denemeler is not None and not set(istenen_denemeler) <= haklar.keys():
        raise ValueError(f"Bilinmeyen deneme: {istenen_denemeler}")
    denenmek_istenenler = [ad for ad in haklar if istenen_denemeler is None or ad in istenen_denemeler]
    secilenler = None
    if asama == TEST:
        secimler = secimleri_oku(ayarlar.ufuklar, secilen_yolu, hibrit_yolu).base
        secilenler = {h: secimler[MODEL, h] for h in ufuklar}
    cikti = ayarlar.sonuc / (ASAMA7 if asama == TEST else "asama4")
    cikti.mkdir(parents=True, exist_ok=True)
    kosucu = _Kosucu(ayarlar, wf, ufuklar, cikti, donem=donem)
    if asama == "ayar":
        yeni = _ayar_asamasi(kosucu, haklar, denenmek_istenenler)
    else:
        yeni = _dogrulama_asamasi(kosucu, haklar, denenmek_istenenler, secilenler=secilenler)
    print(f"{MODEL} | {asama} | ufuk={len(ufuklar)} | yeni koşu={yeni}")
    return yeni


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path, help="İşleme YAML dosyası")
    parser.add_argument("--asama", required=True, choices=ASAMALAR)
    parser.add_argument("--deneme", nargs="+", action="extend", help="Deneme kimlikleri (ör. A01 E02)")
    parser.add_argument("--ufuk", type=int, nargs="+", action="extend", help="Dakika cinsinden tahmin ufukları")
    args = parser.parse_args(argv)
    try:
        calistir(ayarlari_oku(args.config, donem=args.asama, kilidi_kontrol_et=True),
                 args.asama, deneme=args.deneme, ufuk=args.ufuk)
    except (OSError, ValueError, OverflowError, TamCekimHatasi) as hata:
        print(f"{MODEL} durdu | {hata}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
