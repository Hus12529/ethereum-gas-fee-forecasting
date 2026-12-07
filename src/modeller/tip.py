"""Tip persistence, blok bazlı EWMA ve LightGBM hedef ölçekleri."""

import numpy as np
import pandas as pd

from ..hedef import bilinen_indeksler
from ..veri.isle import INT64_UST
from .temel import WEI_GWEI, son_dolu_indeksleri


def tip_gecmisi(bloklar, t, gecikme_sn):
    """Dolu blok serisi ve her t için bu serideki son bilinen konum (-1: yok)."""
    dolu = np.flatnonzero(bloklar["gas_used_ratio"] > 0)
    bilinen = bilinen_indeksler(bloklar["ts"], t, gecikme_sn)
    son = son_dolu_indeksleri(dolu, bilinen)
    konum = np.where(son >= 0, np.searchsorted(dolu, son), -1)
    return bloklar["tip_blok_p50"][dolu], konum


def tip_persistence(tipler, konum):
    sonuc = np.zeros(len(konum), dtype=np.int64)
    var = konum >= 0
    sonuc[var] = tipler[konum[var]]
    return sonuc


def tip_ewma(tipler, konum, yari_omur_blok, c_gwei):
    """İlk dolu bloktan başlayarak nedensel EWMA uygular, sonra kesim anlarını seçer."""
    var = konum >= 0
    sonuc = np.zeros(len(konum), dtype=np.int64)
    yedek = np.zeros(len(konum), dtype=bool)
    if var.any():
        alfa = 1 - 2 ** (-1 / yari_omur_blok)
        x = np.log(tipler / WEI_GWEI + c_gwei)
        s = pd.Series(x).ewm(alpha=alfa, adjust=False).mean().to_numpy()
        i = konum[var]
        wei = np.maximum(np.exp(s[i]) - c_gwei, 0) * WEI_GWEI
        sonuc[var], yedek[var] = tip_weiye_yuvarla(wei, tipler[i])
    return sonuc, yedek


def tip_hedefi(y_wei, tip_son, olcek, c_gwei):
    y_gwei = y_wei / WEI_GWEI
    if olcek == "a":
        return np.log(y_gwei + c_gwei) - np.log(tip_son / WEI_GWEI + c_gwei)
    if olcek == "b":
        return y_gwei
    raise ValueError(f"Bilinmeyen tip ölçeği: {olcek}")


def tip_weiye_yuvarla(wei, tip_son):
    yuvarlanan = np.rint(wei)
    yedek = ~np.isfinite(yuvarlanan) | (yuvarlanan < 0) | (yuvarlanan >= INT64_UST + 1)
    tahmin = tip_son.copy()
    tahmin[~yedek] = yuvarlanan[~yedek].astype(np.int64)
    return tahmin, yedek


def tip_geri_cevir(f, tip_son, olcek, c_gwei):
    with np.errstate(over="ignore", invalid="ignore", under="ignore"):
        if olcek == "a":
            carpan = np.exp(f)
            tam = carpan == 1
            tahmin = tip_son.copy()
            yedek = np.zeros(len(f), dtype=bool)
            wei = ((tip_son[~tam] / WEI_GWEI + c_gwei) * carpan[~tam] - c_gwei) * WEI_GWEI
            tahmin[~tam], yedek[~tam] = tip_weiye_yuvarla(wei, tip_son[~tam])
            return tahmin, yedek
        if olcek == "b":
            return tip_weiye_yuvarla(f * WEI_GWEI, tip_son)
    raise ValueError(f"Bilinmeyen tip ölçeği: {olcek}")
