"""Geçmiş base fee medyanından sıçrama dakikalarını ve olayları çıkarır."""

from bisect import bisect_left, insort
from numbers import Integral
from operator import index

import numpy as np


def sicrama_isaretle(dakika_bas, bf_wei, ayarlar):
    """Protokolün `sicrama` ayarlarıyla işaretleri ve sıfır tabanlı olayları verir."""
    pencere = index(ayarlar["pencere_dk"]) * 60
    en_az_gecerli = index(ayarlar["en_az_gecerli_dk"])
    kat = index(ayarlar["kat"])
    mutlak_artisin_iki_kati = 2 * index(ayarlar["mutlak_artis_wei"])
    birlestir = index(ayarlar["birlestir_dk"]) * 60

    dakikalar = list(map(index, dakika_bas))
    ucretler = [index(bf) if isinstance(bf, Integral) else bf for bf in bf_wei]
    isaret = np.zeros(len(dakikalar), dtype=bool)
    olay_no = np.full(len(dakikalar), -1, dtype=int)
    sirali_gecmis = []
    sol = 0
    son_isaret = None
    olay = -1

    for i, (an, ucret) in enumerate(zip(dakikalar, ucretler, strict=True)):
        if an % 60 or (i > 0 and an <= dakikalar[i - 1]):
            raise ValueError("Dakika başlangıçları artan ve 60'ın katı olmalı")
        while sol < i and dakikalar[sol] < an - pencere:
            eski = ucretler[sol]
            if eski is not None:
                sirali_gecmis.pop(bisect_left(sirali_gecmis, eski))
            sol += 1

        if ucret is None or ucret != ucret:
            ucretler[i] = None
            continue
        adet = len(sirali_gecmis)
        if adet >= en_az_gecerli:
            # İki ortadaki değerin toplamı, yarım wei içeren medyanı da tam temsil eder.
            medyanin_iki_kati = sirali_gecmis[(adet - 1) // 2] + sirali_gecmis[adet // 2]
            ucretin_iki_kati = 2 * ucret
            if (ucretin_iki_kati >= kat * medyanin_iki_kati
                    and ucretin_iki_kati - medyanin_iki_kati >= mutlak_artisin_iki_kati):
                if son_isaret is None or an - son_isaret > birlestir:
                    olay += 1
                son_isaret = an
                isaret[i] = True
                olay_no[i] = olay
        # Geçerli mevcut dakika, ancak sonraki dakikaların penceresine girer.
        insort(sirali_gecmis, ucret)

    return isaret, olay_no


def olay_agirlikli_mae(mutlak_hata, olay_no):
    """Olay başına MAE'leri eşit ağırlıkla ortalar, olay yoksa None döndürür."""
    mutlak_hata = np.asarray(mutlak_hata, dtype=float)
    olay_no = np.asarray(olay_no)
    if mutlak_hata.ndim != 1 or mutlak_hata.shape != olay_no.shape:
        raise ValueError("Hata ve olay numarası dizileri bir boyutlu ve eş uzunlukta olmalı")
    dahil = olay_no >= 0
    if not dahil.any():
        return None
    _, indisler = np.unique(olay_no[dahil], return_inverse=True)
    toplamlar = np.bincount(indisler, weights=mutlak_hata[dahil])
    return float((toplamlar / np.bincount(indisler)).mean())
