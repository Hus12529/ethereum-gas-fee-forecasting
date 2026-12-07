"""Dakikalık hedefleri ve 12 sn gecikmeli tahmin bilgi kümesini kurar."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from .veri.isle import DAKIKA_SN, INT64_UST, ayarlari_oku, cli_ayristir
from .veri.tam_cek import TamCekimHatasi
from .veri.zaman_cikar import SLOT_SN


HEDEF_BLOK_ALANLARI = ("blok", "ts", "base_fee", "next_base_fee", "tip_blok_p50", "gas_used_ratio")


def blok_gecmisini_oku(ayarlar, donem, alanlar=HEDEF_BLOK_ALANLARI):
    """Test girdileri ve gösterim değerleri için geliştirme geçmişini ekler."""
    donemler = ("gelistirme", "test") if donem == "test" else ("gelistirme",)
    tablolar = [
        pq.read_table(ayarlar.islenmis / ad / "bloklar.parquet", columns=list(alanlar))
        for ad in donemler
    ]
    return pa.concat_tables(tablolar)


def blok_dizileri(tablo, alanlar):
    diziler = {}
    for alan in alanlar:
        sutun = tablo[alan]
        if sutun.null_count:
            raise ValueError(f"Blok geçmişinde {alan} eksik")
        diziler[alan] = sutun.combine_chunks().to_numpy(zero_copy_only=True)
    if np.any(np.diff(diziler["ts"]) <= 0) or np.any(np.diff(diziler["blok"]) != 1):
        raise ValueError("Blok geçmişi eksik, tekrarlı veya sıra dışı")
    return diziler


def bilinen_indeksler(zamanlar, tahmin_anlari, gecikme_sn):
    """Sıralı Unix saniyelerinden bilinen son bloğun indeksini verir. Yoksa -1."""
    if type(gecikme_sn) is not int or gecikme_sn < SLOT_SN:
        raise ValueError("Bilgi gecikmesi en az 12 saniye olmalı")
    return np.searchsorted(zamanlar, np.asarray(tahmin_anlari) - gecikme_sn, side="right") - 1


def bilinen_pencere(zamanlar, t, gecikme_sn, pencere_sn):
    """(t - gecikme - pencere, t - gecikme] için [bas, bit) indekslerini verir."""
    if pencere_sn < 0:
        raise ValueError("Pencere süresi negatif olamaz")
    bit = int(bilinen_indeksler(zamanlar, t, gecikme_sn)) + 1
    bas = int(np.searchsorted(zamanlar, t - gecikme_sn - pencere_sn, side="right"))
    return bas, bit


def hedefleri_kur(tablo, ufuklar, ilk_dakika, donem_bas, donem_bit, gecikme_sn, bilgi_eski_esik_sn):
    """Her ufku hedef dakikasının başlangıcına göre bağımsız olarak döneme atar."""
    if (not ilk_dakika <= donem_bas < donem_bit
            or any(x % DAKIKA_SN for x in (ilk_dakika, donem_bas, donem_bit))):
        raise ValueError("Hedef üretimi için UTC dönem sınırları dakika başlangıcı olmalı")
    bloklar = blok_dizileri(tablo, HEDEF_BLOK_ALANLARI)
    zamanlar = bloklar["ts"]
    bas = max(ilk_dakika, donem_bas - (max(ufuklar) - 1) * DAKIKA_SN)
    bit = donem_bit - (min(ufuklar) - 1) * DAKIKA_SN
    anlar = np.arange(bas, bit, DAKIKA_SN, dtype=np.int64)
    donemde = np.zeros(anlar.shape, dtype=bool)
    for h in ufuklar:
        dakika_bas = anlar + (h - 1) * DAKIKA_SN
        donemde |= (donem_bas <= dakika_bas) & (dakika_bas < donem_bit)
    anlar = anlar[donemde]
    bilinen = bilinen_indeksler(zamanlar, anlar, gecikme_sn)
    gecmis_yok = bilinen < 0
    bilinen_indeks = pa.array(bilinen, mask=gecmis_yok)
    an_sutunu = pa.array(anlar)
    zaman_sutunu = pa.array(zamanlar)
    blok_sutunu = pa.array(bloklar["blok"])
    bilgi_yasi = pc.subtract(an_sutunu, zaman_sutunu.take(bilinen_indeks))
    # int64 olarak saklanan yaş, int64 üst sınırını aşan bir eşikten büyük olamaz.
    esik = min(bilgi_eski_esik_sn, INT64_UST)
    bilgi_eski = pc.fill_null(pc.greater(bilgi_yasi, esik), False)
    sutunlar = {
        "t": an_sutunu,
        "bilinen_blok": blok_sutunu.take(bilinen_indeks),
        "bilgi_yasi_sn": bilgi_yasi,
        "bilgi_eski": bilgi_eski.cast(pa.int8()),
        "gecmis_yok": pa.array(gecmis_yok, type=pa.int8()),
    }
    dolu = np.flatnonzero(bloklar["gas_used_ratio"] > 0)
    dolu_blok_indeksleri = pa.array(dolu)
    base_fee = pa.array(bloklar["base_fee"])
    next_base_fee = pa.array(bloklar["next_base_fee"])
    tip = pa.array(bloklar["tip_blok_p50"])
    # İlk öğe, son blok indeksi -1 olan dakikaları da güvenle sorgulamayı sağlar.
    bos_bloklar = np.r_[False, bloklar["gas_used_ratio"] == 0]
    for h in ufuklar:
        dakika_bas = anlar + (h - 1) * DAKIKA_SN
        dakika_bit = dakika_bas + DAKIKA_SN
        donem_disi = (dakika_bas < donem_bas) | (dakika_bas >= donem_bit)
        ilkler = np.searchsorted(zamanlar, dakika_bas, side="left")
        sonlar = np.searchsorted(zamanlar, dakika_bit, side="left") - 1
        dakika_bos = sonlar < ilkler
        blok_bos = ~dakika_bos & bos_bloklar[sonlar + 1]

        hedef_yok = donem_disi | dakika_bos
        hedef_indeks = pa.array(sonlar, mask=hedef_yok)
        tip_indeks = pa.array(sonlar, mask=hedef_yok | blok_bos)
        onceki_indeks = pa.array(sonlar, mask=donem_disi | (sonlar < 0))
        dolu_sirasi = np.searchsorted(dolu, sonlar, side="right") - 1
        dolu_indeks = pa.array(dolu_sirasi, mask=donem_disi | (dolu_sirasi < 0))
        hedef_base_fee = base_fee.take(hedef_indeks)

        sutunlar[f"hedef_base_fee_{h}"] = hedef_base_fee
        sutunlar[f"hedef_tip_blok_p50_{h}"] = tip.take(tip_indeks)
        sutunlar[f"hedef_eksik_bos_dakika_{h}"] = pa.array(dakika_bos, mask=donem_disi, type=pa.int8())
        sutunlar[f"hedef_eksik_tip_bos_blok_{h}"] = pa.array(blok_bos, mask=donem_disi, type=pa.int8())
        sutunlar[f"gosterim_base_fee_{h}"] = pc.if_else(
            pa.array(dakika_bos), next_base_fee.take(onceki_indeks), hedef_base_fee,
        )
        sutunlar[f"gosterim_tip_{h}"] = tip.take(dolu_blok_indeksleri.take(dolu_indeks))
        sutunlar[f"hedef_blok_{h}"] = blok_sutunu.take(hedef_indeks)
        sutunlar[f"hedef_dakika_bas_{h}"] = pa.array(dakika_bas, mask=donem_disi)
        sutunlar[f"etiket_zamani_{h}"] = pa.array(dakika_bit + gecikme_sn, mask=hedef_yok)
    return pa.table(sutunlar)


def hedefleri_yaz(ayarlar, donem):
    gecmis = blok_gecmisini_oku(ayarlar, donem)
    bas, bit = ayarlar.donem_saniyeleri(donem)
    ilk_dakika = ayarlar.tam.hedef_ts("ilk_blok")
    hedefler = hedefleri_kur(
        gecmis, ayarlar.ufuklar, ilk_dakika, bas, bit, ayarlar.bilgi_gecikmesi_sn, ayarlar.bilgi_eski_esik_sn,
    )
    hedef = ayarlar.islenmis / donem / "hedefler.parquet"
    with TemporaryDirectory(dir=hedef.parent) as klasor:
        gecici = Path(klasor) / hedef.name
        pq.write_table(hedefler, gecici, write_statistics=False)
        gecici.replace(hedef)

    sayac = {"hedef_satiri": len(hedefler)}
    for alan in hedefler.column_names:
        if alan in ("bilgi_eski", "gecmis_yok") or alan.startswith("hedef_eksik_"):
            sayac[alan] = sum(x == 1 for x in hedefler[alan].to_pylist())
    return sayac


def main(argv=None):
    args = cli_ayristir(__doc__, argv)
    try:
        sayac = hedefleri_yaz(ayarlari_oku(args.config), args.donem)
    except (OSError, ValueError, OverflowError, TamCekimHatasi) as hata:
        print(f"Hedef üretimi durdu | {hata}", file=sys.stderr)
        return 1
    print(" | ".join(f"{ad}={sayi}" for ad, sayi in sayac.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
