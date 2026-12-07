"""Dakikalık log base fee için ARIMA ve ETS durum-uzay modelleri."""

import warnings
from dataclasses import dataclass

import numpy as np
from statsmodels.tools.sm_exceptions import ConvergenceWarning
from statsmodels.tsa.arima.model import ARIMA
from statsmodels.tsa.statespace.exponential_smoothing import ExponentialSmoothing
from statsmodels.tsa.statespace.kalman_filter import MEMORY_CONSERVE, MEMORY_NO_FILTERED_MEAN

from ..veri.isle import DAKIKA_SN
from ..walk_forward import GUN_SN, HAFTA_SN
from .ogrenen import weiye_yuvarla


ETS_TREND = {"basit_ustel_duzeltme": False, "sonumlu_trend": True}


@dataclass(frozen=True)
class Deneme:
    kimlik: str
    arima: tuple[int, int, int] | None = None
    ets: str | None = None

    def model(self, seri):
        if self.arima is not None:
            return ARIMA(seri, order=self.arima, trend="n")
        trend = ETS_TREND[self.ets]
        return ExponentialSmoothing(seri, trend=trend, damped_trend=trend)


@dataclass(frozen=True)
class DakikaSerisi:
    bas: int
    log_wei: np.ndarray

    @classmethod
    def olustur(cls, t, P, capa_var):
        if not len(t):
            return cls(0, np.empty(0))
        bas = int(t[0])
        indis = (t - bas) // DAKIKA_SN
        log_wei = np.full(int(indis[-1]) + 1, np.nan)
        gozlenen = capa_var & (P > 0)
        log_wei[indis[gozlenen]] = np.log(P[gozlenen])
        return cls(bas, log_wei)

    def hafta(self, T, wf):
        """Eğitim ve filtreleme dilimlerinin ortak UTC başlangıcı."""
        bas = max(self.bas, wf.veri_bas, T - wf.pencere_gun * GUN_SN)
        i = (bas - self.bas) // DAKIKA_SN
        egitim_bitis = max(i, (T - self.bas) // DAKIKA_SN)
        hafta_bitis = max(i, (T + HAFTA_SN - self.bas) // DAKIKA_SN)
        return bas, self.log_wei[i:egitim_bitis], self.log_wei[i:hafta_bitis]


@dataclass(frozen=True)
class Kestirim:
    parametreler: tuple[float, ...] | None
    converged: bool | None
    kestirim_hatasi: bool
    gozlem_sayisi: int


def _uydur(deneme, egitim):
    model = deneme.model(egitim)
    if deneme.arima is not None:
        return model.fit(method="statespace", cov_type="none", low_memory=True)

    baslangic = None
    trend = ETS_TREND[deneme.ets]
    if np.isnan(egitim[:1 + trend]).any():
        # Statsmodels'in ETS başlangıç tahmini ilk bir veya iki değeri kullanır.
        # Başlangıç adayını gözlenen dakikalardan kur, asıl serideki boşlukları koru.
        gozlenen = np.flatnonzero(~np.isnan(egitim))
        duzey = egitim[gozlenen[0]]
        egim = 0.
        if trend and len(gozlenen) > 1:
            a, b = gozlenen[:2]
            egim = (egitim[b] - egitim[a]) / (b - a)
            duzey -= a * egim
        baslangic = deneme.model([duzey, duzey + egim]).start_params
    return model.fit(start_params=baslangic, disp=False, cov_type="none", low_memory=True)


def kestir(deneme, egitim, en_az_gecmis_gun):
    adet = int(np.count_nonzero(~np.isnan(egitim)))
    if adet < en_az_gecmis_gun * (GUN_SN // DAKIKA_SN):
        return Kestirim(None, None, False, adet)
    with warnings.catch_warnings(record=True) as uyari:
        warnings.simplefilter("ignore")
        warnings.simplefilter("always", ConvergenceWarning)
        try:
            sonuc = _uydur(deneme, egitim)
            parametreler = tuple(map(float, sonuc.params))
            if not np.all(np.isfinite(parametreler)):
                return Kestirim(None, None, True, adet)
            converged = bool(sonuc.mle_retvals.get("converged", True)) and not uyari
        except Exception:
            return Kestirim(None, None, True, adet)
    return Kestirim(parametreler, converged, False, adet)


def filtrele(deneme, seri, parametreler):
    """Sabit parametrelerle tek yönlü Kalman filtresinin durum ortalamaları."""
    model = deneme.model(seri)
    if deneme.ets is not None:
        # ETS'nin ortak hata varyansı durum ortalamalarını değiştirmez.
        # Birim varyansla filtrelemek bütün seriden varyans hesabını önler.
        model.ssm.filter_concentrated = False
    return model.filter(parametreler, return_ssm=True,
                        conserve_memory=MEMORY_CONSERVE & ~MEMORY_NO_FILTERED_MEAN)


def log_tahmin(filtre, indis, h):
    """Her i anında Z · T**h · a[i|i] ile h dakika sonrasını tahmin et."""
    Z = filtre.design[0, :, 0]
    T = filtre.transition[:, :, 0]
    katsayi = Z @ np.linalg.matrix_power(T, h)
    return np.einsum("i,ij->j", katsayi, filtre.filtered_state[:, indis])


def wei_tahmin(log_deger, P, deneme, capa_var):
    with np.errstate(over="ignore", invalid="ignore", under="ignore"):
        tahmin, yedek = weiye_yuvarla(np.exp(log_deger), P)
    if deneme.arima == (0, 1, 0):
        # Rastgele yürüyüş gözlenen değeri aynen taşır. exp(log(P)) tam wei kaybedebilir.
        ayni = capa_var & (P > 0) & np.isfinite(log_deger)
        tahmin[ayni], yedek[ayni] = P[ayni], False
    return tahmin, yedek
