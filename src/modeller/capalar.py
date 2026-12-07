"""Haftalık doluluk katsayıları ve M_h base fee çapası."""

import numpy as np

from ..veri.isle import INT64_UST
from ..veri.zaman_cikar import SLOT_SN
from ..walk_forward import GUN_SN, pazartesi_tabani


def beta_kestir(ts, gas_used_ratio, T, ayarlar):
    """Yalnız T anında bilinen eğitim bloklarında sabit terimsiz regresyon."""
    gecikme = ayarlar.bilgi_gecikmesi_sn
    if type(gecikme) is not int or gecikme < SLOT_SN:
        raise ValueError("Çapa için geçerli bir işleme bilgi gecikmesi gerekli")
    beta = np.zeros(ayarlar.beta_sayisi, dtype=np.float64)
    bas = max(ayarlar.veri_bas, T - ayarlar.pencere_gun * GUN_SN)
    if T - bas < ayarlar.en_az_gecmis_gun * GUN_SN:
        return beta, "yetersiz_gecmis"
    ilk = np.searchsorted(ts, bas, side="left")
    son = np.searchsorted(ts, T - gecikme, side="right")
    sapma = np.asarray(gas_used_ratio, dtype=np.float64)[ilk:son] - 0.5
    # Yeterli çift bulunmayan j'ler sıfır kalır. Haftanın tamamı ancak
    # hiçbir katsayının paydası pozitif değilse sıfır varyanslı sayılır.
    kestirildi = False
    for j in range(1, min(len(sapma), len(beta) + 1)):
        x, y = sapma[:-j], sapma[j:]
        payda = np.einsum("i,i->", x, x)
        if payda:
            beta[j - 1] = np.einsum("i,i->", x, y) / payda
            kestirildi = True
    return beta, "tamam" if kestirildi else "sifir_varyans"


def haftalik_betalar(ts, gas_used_ratio, T_listesi, ayarlar):
    return {T: beta_kestir(ts, gas_used_ratio, T, ayarlar) for T in T_listesi}


def haftalik_beta_dizileri(t, betalar, beta_sayisi):
    """Haftalık katsayı ve durumları tahmin anlarının sırasına açar."""
    haftalar, ters = np.unique(pazartesi_tabani(t), return_inverse=True)
    if not haftalar.size:
        return np.empty((0, beta_sayisi), dtype=np.float64), np.empty(0, dtype=bool)
    try:
        katsayilar, durumlar = zip(*(betalar[T] for T in haftalar), strict=True)
    except KeyError as hata:
        raise ValueError(f"Tahmin haftasının beta kaydı eksik: {hata.args[0]}") from hata
    return np.asarray(katsayilar, dtype=np.float64)[ters], (np.asarray(durumlar) != "tamam")[ters]


def capa_M_carpanlari(r_n, beta, N):
    """Tek tahmin veya tahmin dizisinde her j için doluluk çarpanını verir."""
    beta = np.asarray(beta, dtype=np.float64)
    oran = np.clip(0.5 + beta * (np.asarray(r_n, dtype=np.float64)[..., None] - 0.5), 0.0, 1.0)
    kullan = np.arange(1, beta.shape[-1] + 1) < np.asarray(N)[..., None]
    return np.where(kullan, 1 + (2 * oran - 1) / 8, 1.0)


def capa_M_ve_tasma(next_base_fee, r_n, beta, N):
    """M_h ve satır bazında taşma maskesi. Taşan satırda sonuç kullanılmaz."""
    carpan = np.prod(capa_M_carpanlari(r_n, beta, N), axis=-1)
    A, carpan = np.broadcast_arrays(np.asarray(next_base_fee, dtype=np.int64), carpan)
    degisen = carpan != 1
    # Çarpan 1 ise A'yı float64'e çevirip wei hassasiyetini kaybetme.
    yuvarlanan = np.rint(A[degisen] * carpan[degisen])
    tasan = ~np.isfinite(yuvarlanan) | (yuvarlanan >= INT64_UST + 1) | (yuvarlanan < -INT64_UST - 1)
    sonuc = A.copy()
    sonuc[degisen] = np.where(tasan, 0, yuvarlanan).astype(np.int64)
    tasma = np.zeros(A.shape, dtype=bool)
    tasma[degisen] = tasan
    return sonuc, tasma


def capa_M_dizi(next_base_fee, r_n, beta, N):
    """Bir veya birden çok M_h değerini int64 wei olarak döndürür."""
    sonuc, tasma = capa_M_ve_tasma(next_base_fee, r_n, beta, N)
    if np.any(tasma):
        raise OverflowError("M_h base fee int64 sınırını aşıyor")
    return sonuc


def capa_M(next_base_fee, r_n, beta, N):
    return int(capa_M_dizi(next_base_fee, r_n, beta, N))
