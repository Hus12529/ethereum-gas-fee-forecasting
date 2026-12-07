"""Yalnızca tahmin anında bilinen bloklarla çalışan temel modeller."""

from dataclasses import dataclass
from decimal import Decimal, Overflow, ROUND_HALF_EVEN, localcontext
from math import fsum

import numpy as np

from ..veri.isle import DAKIKA_SN, INT64_UST
from ..veri.zaman_cikar import SLOT_SN


PERSISTENCE_CESITLERI = ("son_base_fee", "next_base_fee")
TAHMIN_BASE_FEE = "tahmin_q50_base_fee"
TAHMIN_TIP = "tahmin_q50_tip_blok_p50"
WEI_GWEI = 10**9


@dataclass(frozen=True)
class TahminGirdisi:
    t: int
    bilinen_ts: int | None
    base_fee: int | None
    next_base_fee: int | None
    tip_son_dolu_p50: int | None
    gas_used_ratio: tuple[float, ...]  # Bilinen bloklar, eskiden yeniye.


def persistence(girdi, h, cesit):
    """Ufuktan bağımsız iki persistence çeşidini ve son dolu blok tipini verir."""
    if cesit not in PERSISTENCE_CESITLERI:
        raise ValueError("Bilinmeyen persistence çeşidi")
    base_fee = girdi.base_fee if cesit == "son_base_fee" else girdi.next_base_fee
    return {TAHMIN_BASE_FEE: base_fee, TAHMIN_TIP: girdi.tip_son_dolu_p50}


def son_dolu_indeksleri(dolu, bilinen):
    """Sıralı dolu blok indeksleri içinde bilinen son dolu bloğu bulur."""
    sira = np.searchsorted(dolu, bilinen, side="right") - 1
    return np.r_[-1, dolu][sira + 1]


def slot_sayisi(t, h, bilinen_ts):
    """Hedef dakikadaki son olası slot ile bilinen slotun farkı, skaler veya dizi."""
    zaman_gecersiz = bilinen_ts > t - SLOT_SN
    if isinstance(zaman_gecersiz, np.ndarray):
        zaman_gecersiz = np.any(zaman_gecersiz)
    if type(h) is not int or h < 1 or zaman_gecersiz:
        raise ValueError("Ufuk veya bilinen blok zamanı geçersiz")
    # Slot fazı bilinen bloktan gelir. Gerçekleşecek kaçan slotlar bilinemez.
    # Hedef dakikada kapanıştan kesin olarak önceki son slotu seç.
    hedef_son_saniye = t + h * DAKIKA_SN - 1
    return (hedef_son_saniye - bilinen_ts) // SLOT_SN


def mekanistik_yaklasik(girdi, h, pencere_k):
    """Taban ücretini protokolün tamsayı hesabı yerine gas_used_ratio ile yaklaştırır.

    Tam pencere yoksa taban ücreti tahmini boş kalır.
    """
    if type(pencere_k) is not int or pencere_k < 1:
        raise ValueError("Mekanistik pencere pozitif tamsayı olmalı")
    sonuc = {TAHMIN_BASE_FEE: None, TAHMIN_TIP: girdi.tip_son_dolu_p50}
    if girdi.bilinen_ts is None or girdi.next_base_fee is None or len(girdi.gas_used_ratio) < pencere_k:
        return sonuc
    oran = fsum(girdi.gas_used_ratio[-pencere_k:]) / pencere_k
    if not 0 <= oran <= 1:
        raise ValueError("Mekanistik doluluk oranı [0, 1] aralığında olmalı")
    n = slot_sayisi(girdi.t, h, girdi.bilinen_ts)
    with localcontext() as ctx:
        ctx.prec = 40
        carpan = (7 + 2 * Decimal(str(oran))) / 8
        try:
            # next_base_fee, bilinen bloktan bir slot sonraki bloğun ücretidir (1. güncelleme
            # zaten yapılmış). Hedef blok n slot sonra olduğundan geriye n - 1 güncelleme kalır.
            # (Düzeltme, 2026-12-03: önceki sürüm n güncelleme uyguluyordu.)
            tahmin = (Decimal(girdi.next_base_fee) * carpan**(n - 1)).to_integral_value(rounding=ROUND_HALF_EVEN)
        except Overflow:
            raise OverflowError("Mekanistik base fee int64 sınırını aşıyor") from None
    if tahmin > INT64_UST:
        raise OverflowError("Mekanistik base fee int64 sınırını aşıyor")
    sonuc[TAHMIN_BASE_FEE] = int(tahmin)
    return sonuc
