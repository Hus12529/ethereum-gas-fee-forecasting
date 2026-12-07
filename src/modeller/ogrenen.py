"""Base fee için log hedefleri, LightGBM ve Ridge."""

from dataclasses import dataclass

import lightgbm as lgb
import numpy as np
from sklearn.linear_model import Ridge

from ..veri.isle import INT64_UST
from .temel import WEI_GWEI


ERKEN_DURDURMA_SABIR = 100
MODELLER = ("ML-saf", "H0", "H1", "LGB-log", "Ridge")
TAKVIM = {"hedef_saat": 24, "hedef_haftagunu": 7}


def model_capasi(model, P, A, log_M_P):
    if model in ("ML-saf", "Ridge"):
        return P
    if model == "H0":
        return A
    if model == "H1":
        with np.errstate(over="ignore", invalid="ignore", under="ignore"):
            return P * np.exp(log_M_P)
    if model == "LGB-log":
        # log(y_gwei) için 1 gwei, wei ölçeğindeki geri dönüşüm çapasıdır.
        return np.broadcast_to(WEI_GWEI, P.shape)
    raise ValueError(f"Bilinmeyen model: {model}")


def log_hedef(y_wei, capa):
    with np.errstate(divide="ignore", invalid="ignore", over="ignore", under="ignore"):
        return np.log(y_wei / capa)


def weiye_yuvarla(wei, P):
    """Yarıya-çifte yuvarlar, geçersiz veya taşan tahminlerde tam P'yi kullanır."""
    yuvarlanan = np.rint(wei)
    yedek = ~np.isfinite(yuvarlanan) | (yuvarlanan <= 0) | (yuvarlanan >= INT64_UST + 1)
    sonuc = P.copy()
    sonuc[~yedek] = yuvarlanan[~yedek].astype(np.int64)
    return sonuc, yedek


def tahmini_geri_cevir(f, capa, P):
    with np.errstate(over="ignore", invalid="ignore", under="ignore"):
        carpan = np.exp(f)
        # Tam çapa değişmiyorsa float64 dönüşümü wei hassasiyetini düşürmesin.
        tam = (carpan == 1) & (capa > 0) if np.issubdtype(capa.dtype, np.integer) else np.zeros(f.shape, bool)
        sonuc = P.copy()
        sonuc[tam] = capa[tam]
        yedek = np.zeros(f.shape, dtype=bool)
        sonuc[~tam], yedek[~tam] = weiye_yuvarla(capa[~tam] * carpan[~tam], P[~tam])
    return sonuc, yedek


@dataclass(frozen=True)
class RidgeDonusumu:
    sayisal_sutunlar: tuple[str, ...]
    ortanca: np.ndarray
    ortalama: np.ndarray
    std: np.ndarray

    @classmethod
    def egit(cls, X):
        sayisal = tuple(ad for ad in X if ad not in TAKVIM)
        degerler = X[list(sayisal)].to_numpy(dtype=float)
        dolu = np.any(~np.isnan(degerler), axis=0)
        ortanca = np.zeros(len(sayisal))
        ortanca[dolu] = np.nanmedian(degerler[:, dolu], axis=0)
        dolmus = np.where(np.isnan(degerler), ortanca, degerler)
        ortalama = dolmus.mean(axis=0)
        std = dolmus.std(axis=0)
        std[np.ptp(dolmus, axis=0) == 0] = 1
        return cls(sayisal, ortanca, ortalama, std)

    def donustur(self, X):
        degerler = X[list(self.sayisal_sutunlar)].to_numpy(dtype=float)
        dolmus = np.where(np.isnan(degerler), self.ortanca, degerler)
        takvim = [X[ad].to_numpy()[:, None] == np.arange(adet) for ad, adet in TAKVIM.items() if ad in X]
        return np.column_stack(((dolmus - self.ortalama) / self.std, *takvim))


@dataclass(frozen=True)
class EgitilmisModel:
    model: lgb.Booster | Ridge
    tur: int | None = None
    ridge_donusumu: RidgeDonusumu | None = None


def modeli_egit(model_adi, X_egitim, z_egitim, X_erken, z_erken, ayar, *, lgb_sabitleri=None,
                amac=None, alfa=None):
    if model_adi == "Ridge":
        donusum = RidgeDonusumu.egit(X_egitim)
        model = Ridge(alpha=ayar["alpha"], fit_intercept=True).fit(donusum.donustur(X_egitim), z_egitim)
        return EgitilmisModel(model, ridge_donusumu=donusum)
    if model_adi not in MODELLER:
        raise ValueError(f"Bilinmeyen model: {model_adi}")

    params = {ad: lgb_sabitleri[ad] for ad in ("objective", "deterministic", "num_threads", "seed")}
    params.update(ayar, bagging_freq=int(ayar["bagging_fraction"] < 1), force_col_wise=True, verbosity=-1)
    if amac is not None:
        params["objective"] = amac
    if alfa is not None:
        params["alpha"] = alfa
    egitim = lgb.Dataset(X_egitim, label=z_egitim)
    erken = lgb.Dataset(X_erken, label=z_erken, reference=egitim)
    model = lgb.train(
        params, egitim, num_boost_round=lgb_sabitleri["num_boost_round_en_cok"], valid_sets=[erken],
        callbacks=[lgb.early_stopping(ERKEN_DURDURMA_SABIR, verbose=False)],
    )
    return EgitilmisModel(model, tur=model.best_iteration)


def tahmin_et(nesne, X):
    if nesne.ridge_donusumu is not None:
        return nesne.model.predict(nesne.ridge_donusumu.donustur(X))
    return nesne.model.predict(X, num_iteration=nesne.tur, num_threads=nesne.model.params["num_threads"])
