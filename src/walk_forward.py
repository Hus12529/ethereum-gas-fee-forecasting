"""Hedef dönemleri ve haftalık eğitim için bilgi kesimi."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from fractions import Fraction
from math import isfinite
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import yaml

from .veri.isle import DAKIKA_SN


PROTOKOL_YOLU = Path(__file__).resolve().parents[1] / "config" / "protokol.yaml"
GUN_SN = 24 * 60 * DAKIKA_SN
HAFTA_GUN = 7
HAFTA_SN = HAFTA_GUN * GUN_SN
EPOK_HAFTAGUNU = date(1970, 1, 1).weekday()
DONEM_SINIRLARI = ("veri_bas", "dogrulama_bas", "ayar_bit", "test_bas", "test_bit")
BOLUMLER = ("isinma", "ayar", "dogrulama_kalan", "test", "disarida")


@dataclass(frozen=True)
class WfAyarlari:
    veri_bas: int
    dogrulama_bas: int
    ayar_bit: int
    test_bas: int
    test_bit: int
    egitim_haftagunu: int
    pencere_gun: int
    erken_durdurma_gun: int
    beta_sayisi: int
    en_az_gecmis_gun: int
    c_gwei: Fraction
    degisim_dk: tuple[int, ...]
    oynaklik_dk: tuple[int, ...]
    tip_medyan_dk: tuple[int, ...]
    doluluk_son_blok: int
    doluluk_ort_blok: int
    bilgi_gecikmesi_sn: int | None = None  # İşleme ayarından gelir.


def _alan(veri, ad, tur):
    deger = veri.get(ad)
    if type(deger) is not tur:
        raise ValueError(f"Protokol alanı eksik veya yanlış türde: {ad}")
    return deger


def _pozitif_sayi(veri, ad):
    deger = _alan(veri, ad, int)
    if deger < 1:
        raise ValueError(f"Protokol alanı pozitif olmalı: {ad}")
    return deger


def _dakika_pencereleri(veri, ad):
    pencere = _alan(veri, ad, list)
    if not pencere or any(type(w) is not int or w < 1 for w in pencere) or len(set(pencere)) != len(pencere):
        raise ValueError(f"Pencereler pozitif ve tekrarsız tamsayılar olmalı: {ad}")
    return tuple(pencere)


def _utc_dakika(veri, ad):
    an = datetime.fromisoformat(_alan(veri, ad, str))
    if an.utcoffset() != timedelta(0) or an.second or an.microsecond:
        raise ValueError(f"Dönem sınırı UTC dakika başı olmalı: {ad}")
    return int(an.timestamp())


def wf_ayarlari_oku(yol):
    """Dönem, eğitim, çapa ve özellik ayarlarını doğrular."""
    try:
        veri = yaml.safe_load(Path(yol).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as hata:
        raise ValueError("Protokol ayarları okunamadı") from hata
    if not isinstance(veri, dict):
        raise ValueError("Protokol ayarları bir eşleme olmalı")

    donem = _alan(veri, "donemler", dict)
    wf = _alan(veri, "walk_forward", dict)
    capa = _alan(veri, "capa", dict)
    ozellik = _alan(veri, "ozellikler", dict)
    sinirlar = [_utc_dakika(donem, f"{ad}_utc") for ad in DONEM_SINIRLARI]
    if any(a >= b for a, b in zip(sinirlar, sinirlar[1:])):
        raise ValueError("Dönem sınırları artan sırada olmalı")

    haftagunu = _alan(wf, "egitim_haftagunu", int)
    if haftagunu != 0:
        raise ValueError("Haftalık eğitim günü pazartesi olmalı")
    pencere = _pozitif_sayi(wf, "pencere_gun")
    erken = _pozitif_sayi(wf, "erken_durdurma_gun")
    gecmis = _pozitif_sayi(capa, "en_az_gecmis_gun")
    if erken >= pencere or gecmis > pencere:
        raise ValueError("Erken durdurma veya çapa geçmişi eğitim penceresine uymuyor")

    try:
        c = Fraction(_alan(ozellik, "c_gwei", str))
        if not 0 < float(c) or not isfinite(float(c)):
            raise ValueError
    except (ValueError, ZeroDivisionError, OverflowError) as hata:
        raise ValueError("c_gwei sonlu ve pozitif bir kesir olmalı") from hata
    return WfAyarlari(
        *sinirlar, haftagunu, pencere, erken, _pozitif_sayi(capa, "beta_sayisi"), gecmis, c,
        _dakika_pencereleri(ozellik, "degisim_dk"), _dakika_pencereleri(ozellik, "oynaklik_dk"),
        _dakika_pencereleri(ozellik, "tip_medyan_dk"), _pozitif_sayi(ozellik, "doluluk_son_blok"),
        _pozitif_sayi(ozellik, "doluluk_ort_blok"),
    )


def utc_haftagunu(t):
    return (np.asarray(t, dtype=np.int64) // GUN_SN + EPOK_HAFTAGUNU) % HAFTA_GUN


def pazartesi_tabani(t):
    """Unix saniyesi veya dizisi için son pazartesi 00:00 UTC."""
    t = np.asarray(t, dtype=np.int64)
    return t - t % GUN_SN - utc_haftagunu(t) * GUN_SN


def egitim_anlari(bas, bit):
    """[bas, bit) aralığındaki pazartesileri sıralı döndürür."""
    ilk = int(pazartesi_tabani(bas))
    if ilk < bas:
        ilk += HAFTA_SN
    return list(range(ilk, bit, HAFTA_SN))


def gerekli_egitim_anlari(t_dizisi):
    return np.unique(pazartesi_tabani(t_dizisi)).tolist()


def _etiket_biliniyor(etiket_zamani, T):
    if isinstance(etiket_zamani, (pa.Array, pa.ChunkedArray)):
        return pc.fill_null(pc.less_equal(etiket_zamani, T), False).to_numpy(zero_copy_only=False)
    etiket = np.ma.asarray(etiket_zamani)
    dolu = ~np.ma.getmaskarray(etiket)
    if etiket.dtype.kind == "O":
        dolu &= etiket.data != None  # PyArrow dışında Python None içeren diziler.
    return np.less_equal(etiket.data, T, where=dolu, out=np.zeros(etiket.shape, dtype=bool))


def _zaman_maskesi(t, etiket_zamani, T, ayarlar):
    return ((np.asarray(t) >= T - ayarlar.pencere_gun * GUN_SN)
            & _etiket_biliniyor(etiket_zamani, T))


def egitim_maskesi(t, etiket_zamani, hedef_gecerli, T, ayarlar):
    if isinstance(hedef_gecerli, (pa.Array, pa.ChunkedArray)):
        hedef_gecerli = pc.fill_null(hedef_gecerli, False).to_numpy(zero_copy_only=False)
    return _zaman_maskesi(t, etiket_zamani, T, ayarlar) & np.ma.asarray(hedef_gecerli, dtype=bool).filled(False)


def erken_durdurma_bolumu(t, T, ayarlar):
    egitim = np.asarray(t) < T - ayarlar.erken_durdurma_gun * GUN_SN
    return egitim, ~egitim


def sizinti_kontrol(t, etiket_zamani, T, ayarlar):
    if not np.all(_zaman_maskesi(t, etiket_zamani, T, ayarlar)):
        raise ValueError("Eğitim satırının etiketi eksik, henüz bilinmiyor veya tahmin anı pencere dışında")


def bolum_etiketi(hedef_dakika_bas, ayarlar):
    dakika = np.asarray(hedef_dakika_bas)
    sinirlar = [getattr(ayarlar, ad) for ad in DONEM_SINIRLARI]
    return np.select(
        [(a <= dakika) & (dakika < b) for a, b in zip(sinirlar, sinirlar[1:])],
        BOLUMLER[:-1], default=BOLUMLER[-1],
    )


def test_kilidi(T_listesi, ayarlar, test_acik):
    if not test_acik and np.any(np.asarray(T_listesi) >= ayarlar.test_bas):
        raise ValueError("Test kilitli: test döneminde eğitim yapılamaz")


def bolum_ozeti(t, hedef_dakika_bas, ayarlar):
    bolum = bolum_etiketi(hedef_dakika_bas, ayarlar)
    ozet = {ad: int(np.count_nonzero(bolum == ad)) for ad in BOLUMLER}
    dogrulama = (bolum == "ayar") | (bolum == "dogrulama_kalan")
    ozet["dogrulama_basindan_once_egitim"] = int(
        np.count_nonzero(dogrulama & (pazartesi_tabani(t) < ayarlar.dogrulama_bas))
    )
    return ozet
