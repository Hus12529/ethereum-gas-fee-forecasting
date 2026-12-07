"""Tahmin anında bilinen bloklardan dakikalık model girdilerini üretir."""

import argparse
import csv
import sys
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .hedef import HEDEF_BLOK_ALANLARI, bilinen_indeksler, blok_dizileri, blok_gecmisini_oku
from .modeller.capalar import capa_M_carpanlari, haftalik_beta_dizileri, haftalik_betalar
from .modeller.temel import WEI_GWEI, slot_sayisi, son_dolu_indeksleri
from .veri.isle import DAKIKA_SN, ayarlari_oku
from .veri.pilot_cek import atomik_yaz
from .veri.tam_cek import DONEMLER, TamCekimHatasi
from .walk_forward import GUN_SN, PROTOKOL_YOLU, gerekli_egitim_anlari, test_kilidi, utc_haftagunu, wf_ayarlari_oku


BLOB_ALANLARI = ("blob_base_fee", "blob_gas_used_ratio")
HEDEF_GIRDI_ALANLARI = ("t", "bilinen_blok", "gecmis_yok")


def _blok_alanlari(d_grubu):
    return HEDEF_BLOK_ALANLARI + (BLOB_ALANLARI if d_grubu else ())


def _log_ucret(wei, c=0):
    gwei = wei / WEI_GWEI + c
    return np.log(gwei, where=gwei > 0, out=np.full(gwei.shape, np.nan))


def _bilinen_degerler(degerler, indeks):
    sonuc = np.full(indeks.shape, np.nan)
    var = indeks >= 0
    sonuc[var] = degerler[indeks[var]]
    return sonuc


def _birikimli(degerler, dtype=None):
    sonuc = np.empty(len(degerler) + 1, dtype=dtype or np.float64)
    sonuc[0] = 0
    np.cumsum(degerler, out=sonuc[1:])
    return sonuc


def _oynakliklar(log_bf, ts, kesim, bit, pencereler):
    # Farkın dizideki indeksi, çiftin ilk bloğunun indeksidir.
    fark = np.diff(log_bf)
    eksik = ~np.isfinite(fark)
    fark[eksik] = 0
    toplam = _birikimli(fark)
    kare = _birikimli(fark**2)
    eksik_toplam = _birikimli(eksik, dtype=np.int64)
    for w in pencereler:
        bas = np.searchsorted(ts, kesim - w * DAKIKA_SN, side="right")
        adet = bit - bas - 1
        yeterli = adet >= 2
        a, b = bas[yeterli], bit[yeterli] - 1
        n = adet[yeterli]
        var = (kare[b] - kare[a]) / n - ((toplam[b] - toplam[a]) / n)**2
        gecerli = eksik_toplam[b] == eksik_toplam[a]
        sonuc = np.full(len(kesim), np.nan)
        sonuc[yeterli] = np.where(gecerli, np.sqrt(np.maximum(var, 0)), np.nan)
        yield f"oynaklik_{w}dk", sonuc


def _tip_pencere_medyan_p50(dolu_tip, bas, bit):
    adet = bit - bas
    medyan = np.full(len(bas), np.nan)
    # Aynı sayıda dolu bloğu olan pencereleri tek bir NumPy işlemiyle ölç.
    for n in np.unique(adet[adet > 0]):
        secim = adet == n
        indeksler = bas[secim, None] + np.arange(n)
        medyan[secim] = np.median(dolu_tip[indeksler], axis=1)
    return medyan


def _doluluk_ortalama(oran, bit, n):
    toplam = _birikimli(oran - 0.5)
    gecerli = bit >= n
    secilen = bit[gecerli]
    sonuc = np.full(len(bit), np.nan)
    sonuc[gecerli] = (toplam[secilen] - toplam[secilen - n]) / n
    return sonuc


def ozellikleri_kur(bloklar, anlar, ufuklar, betalar, ayarlar_isleme, ayarlar_wf, *, d_grubu=False):
    """Her t için yalnız gecikmeli blok geçmişi ve önceden bilinen takvimi kullanır."""
    diziler = blok_dizileri(bloklar, _blok_alanlari(d_grubu))
    return _ozellik_dizilerinden_kur(
        diziler, anlar, ufuklar, betalar, ayarlar_isleme.bilgi_gecikmesi_sn, ayarlar_wf, d_grubu,
    )


def _ozellik_dizilerinden_kur(bloklar, anlar, ufuklar, betalar, gecikme, ayarlar, d_grubu):
    anlar = np.asarray(anlar, dtype=np.int64)
    ts, doluluk = bloklar["ts"], bloklar["gas_used_ratio"]
    son = bilinen_indeksler(ts, anlar, gecikme)
    kesim = anlar - gecikme
    var = son >= 0
    i = son[var]
    bilgi_yasi = np.zeros(len(anlar), dtype=np.int64)
    bilgi_yasi[var] = anlar[var] - ts[i]
    bilinen = pa.array(bloklar["blok"]).take(pa.array(son, mask=~var))
    log_bf = _log_ucret(bloklar["base_fee"])
    log_P = _bilinen_degerler(log_bf, son)
    log_A_P = _bilinen_degerler(_log_ucret(bloklar["next_base_fee"]), son) - log_P
    sutunlar = {"t": anlar, "bilinen_blok": bilinen, "log_P": log_P, "log_A_P": log_A_P}

    for w in ayarlar.degisim_dk:
        eski = bilinen_indeksler(ts, anlar - w * DAKIKA_SN, gecikme)
        sutunlar[f"log_degisim_{w}dk"] = log_P - _bilinen_degerler(log_bf, eski)
    sutunlar.update(_oynakliklar(log_bf, ts, kesim, son + 1, ayarlar.oynaklik_dk))

    c = float(ayarlar.c_gwei)
    tip = bloklar["tip_blok_p50"]
    dolu = np.flatnonzero(doluluk > 0)
    son_tip = son_dolu_indeksleri(dolu, son)
    sutunlar["log_tip_son"] = _log_ucret(_bilinen_degerler(tip, son_tip), c)
    dolu_ts, dolu_tip = ts[dolu], tip[dolu]
    bit_tip = np.searchsorted(dolu_ts, kesim, side="right")
    for w in ayarlar.tip_medyan_dk:
        bas_tip = np.searchsorted(dolu_ts, kesim - w * DAKIKA_SN, side="right")
        medyan = _tip_pencere_medyan_p50(dolu_tip, bas_tip, bit_tip)
        sutunlar[f"log_tip_med_{w}dk"] = _log_ucret(medyan, c)

    for j in range(ayarlar.doluluk_son_blok):
        sutunlar[f"dol_sapma_{j}"] = _bilinen_degerler(doluluk, son - j) - 0.5
    n = ayarlar.doluluk_ort_blok
    sutunlar[f"dol_sapma_ort{n}"] = _doluluk_ortalama(doluluk, son + 1, n)
    sutunlar["bilgi_yasi_sn"] = pa.array(bilgi_yasi, mask=~var)

    beta, _ = haftalik_beta_dizileri(anlar[var], betalar, ayarlar.beta_sayisi)
    for h in ufuklar:
        N = slot_sayisi(anlar[var], h, ts[i])
        log_Mh_P = log_A_P.copy()
        log_Mh_P[var] += np.log(capa_M_carpanlari(doluluk[i], beta, N)).sum(axis=-1)
        hedef = anlar + (h - 1) * DAKIKA_SN
        sutunlar[f"log_Mh_P_{h}"] = log_Mh_P
        sutunlar[f"hedef_saat_{h}"] = (hedef % GUN_SN // (60 * DAKIKA_SN)).astype(np.int8)
        sutunlar[f"hedef_haftagunu_{h}"] = utc_haftagunu(hedef).astype(np.int8)
    if d_grubu:
        sutunlar["log_blob_bf"] = _log_ucret(_bilinen_degerler(bloklar["blob_base_fee"], son), c)
        sutunlar[f"blob_dol_sapma_ort{n}"] = _doluluk_ortalama(bloklar["blob_gas_used_ratio"], son + 1, n)
    return pa.table(sutunlar)


def ozellikleri_yaz(ayarlar, donem, *, protokol_yolu=PROTOKOL_YOLU, d_grubu=False):
    """Test dönemi yalnız ayar dosyasında test_acik: true ise işlenir (veri açılmadan önce denetlenir)."""
    if donem == "test" and ayarlar.test_acik is not True:
        raise ValueError("Test kilitli. Çalıştırmak için test_acik: true gerekir.")
    gecikme = ayarlar.bilgi_gecikmesi_sn
    wf = replace(wf_ayarlari_oku(protokol_yolu), bilgi_gecikmesi_sn=gecikme)
    dizin = ayarlar.islenmis / donem
    hedef_girdisi = pq.read_table(dizin / "hedefler.parquet", columns=list(HEDEF_GIRDI_ALANLARI))
    anlar = hedef_girdisi["t"].to_numpy()
    if hedef_girdisi["t"].null_count or np.any(anlar % DAKIKA_SN) or np.any(np.diff(anlar) <= 0):
        raise ValueError("Özellik anları sıralı, tekrarsız UTC dakika başları olmalı")
    T_listesi = gerekli_egitim_anlari(anlar)
    test_kilidi(T_listesi, wf, test_acik=ayarlar.test_acik)
    alanlar = _blok_alanlari(d_grubu)
    bloklar = blok_dizileri(blok_gecmisini_oku(ayarlar, donem, alanlar), alanlar)
    betalar = haftalik_betalar(bloklar["ts"], bloklar["gas_used_ratio"], T_listesi, wf)
    tablo = _ozellik_dizilerinden_kur(bloklar, anlar, ayarlar.ufuklar, betalar, gecikme, wf, d_grubu)
    bilinen = tablo["bilinen_blok"].combine_chunks()
    gecmis_yok = bilinen.is_null().cast(pa.int8())
    if (not bilinen.equals(hedef_girdisi["bilinen_blok"].combine_chunks())
            or not gecmis_yok.equals(hedef_girdisi["gecmis_yok"].combine_chunks())):
        raise ValueError("Hedef tablosunun bilgi kümesi blok geçmişiyle uyuşmuyor")

    hedef = dizin / ("ozellikler_d.parquet" if d_grubu else "ozellikler.parquet")
    with TemporaryDirectory(dir=hedef.parent) as klasor:
        gecici = Path(klasor) / hedef.name
        pq.write_table(tablo, gecici, write_statistics=False)
        gecici.replace(hedef)
    ayarlar.sonuc.mkdir(parents=True, exist_ok=True)

    def beta_yaz(dosya):
        yazar = csv.writer(dosya)
        yazar.writerow(["T", *(f"beta_{j + 1}" for j in range(wf.beta_sayisi)), "durum"])
        yazar.writerows((T, *beta, durum) for T, (beta, durum) in betalar.items())

    atomik_yaz(ayarlar.sonuc / f"betalar_{donem}.csv", beta_yaz, degistir=True)
    sayac = {"ozellik_satiri": len(tablo)}
    for ad, sutun in zip(tablo.column_names, tablo.columns, strict=True):
        if pa.types.is_floating(sutun.type):
            sayac[f"{ad}_nan"] = np.count_nonzero(np.isnan(sutun.to_numpy()))
        elif sutun.null_count:
            sayac[f"{ad}_null"] = sutun.null_count
    return sayac


def main(argv=None, *, protokol_yolu=PROTOKOL_YOLU):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path, help="İşleme YAML dosyası")
    parser.add_argument("--donem", required=True, choices=DONEMLER)
    parser.add_argument("--d-grubu", action="store_true", help="D grubunu ozellikler_d.parquet dosyasına ekle")
    args = parser.parse_args(argv)
    try:
        ayarlar = ayarlari_oku(args.config, donem=args.donem, kilidi_kontrol_et=True)
        sayac = ozellikleri_yaz(ayarlar, args.donem, protokol_yolu=protokol_yolu, d_grubu=args.d_grubu)
    except (OSError, ValueError, OverflowError, TamCekimHatasi) as hata:
        print(f"Özellik üretimi durdu | {hata}", file=sys.stderr)
        return 1
    print(" | ".join(f"{ad}={sayi}" for ad, sayi in sayac.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
