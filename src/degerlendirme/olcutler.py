"""Eşleştirilmiş tahmin anlarında wei cinsinden hata ölçütleri."""

from fractions import Fraction
from math import sqrt
from numbers import Integral
from operator import index


def _farklar(gercek, tahmin):
    # Python tamsayıları çıkarma ve kare alma sırasında int64 taşmasını önler.
    farklar = [index(a) - index(b) for a, b in zip(gercek, tahmin, strict=True)]
    if not farklar:
        raise ValueError("Ölçüt için en az bir eşleşen tahmin gerekli")
    return farklar


def mae(gercek, tahmin):
    farklar = _farklar(gercek, tahmin)
    return sum(map(abs, farklar)) / len(farklar)


def rmse(gercek, tahmin):
    farklar = _farklar(gercek, tahmin)
    return sqrt(sum(x * x for x in farklar) / len(farklar))


def skill(mae_model, mae_persistence):
    if mae_persistence == 0:
        return None
    return 1 - mae_model / mae_persistence


def _python_sayisi(deger):
    return index(deger) if isinstance(deger, Integral) else deger


def delta_skill(mae_r, mae_h, mae_p):
    """Hibritin referansa göre MAE kazancını persistence MAE'sine böler."""
    if mae_p == 0:
        return None
    return (_python_sayisi(mae_r) - _python_sayisi(mae_h)) / _python_sayisi(mae_p)


def kapsama(gercek, alt, ust):
    """Kapalı aralıkların kapsama oranını ve girdi birimindeki genişliğini verir."""
    kapsanan = toplam_genislik = adet = 0
    for y, a, u in zip(gercek, alt, ust, strict=True):
        y, a, u = map(_python_sayisi, (y, a, u))
        if a > u:
            raise ValueError("Aralığın alt sınırı üst sınırını aşıyor")
        kapsanan += a <= y <= u
        toplam_genislik += u - a
        adet += 1
    if not adet:
        raise ValueError("Kapsama için en az bir eşleşen aralık gerekli")
    return float(kapsanan / adet), float(toplam_genislik / adet)


def yon_sinifi(deger, referans, bant):
    """Göreli değişimi sınıflandırır ve bandın iki sınırını yatay sayar."""
    referans = _python_sayisi(referans)
    if referans <= 0:
        raise ValueError("Yön referansı pozitif olmalı")
    referans = Fraction(*referans.as_integer_ratio())
    fark = Fraction(*_python_sayisi(deger).as_integer_ratio()) - referans
    esik = referans * bant
    if fark > esik:
        return 1
    if fark < -esik:
        return -1
    return 0


def yon_dogrulugu(gercek, tahmin, referans, bant):
    """Doğruluk oranını ve (gerçek, tahmin) sırasıyla dokuz hücreyi verir."""
    siniflar = (-1, 0, 1)
    karisiklik = {(g, t): 0 for g in siniflar for t in siniflar}
    dogru = adet = 0
    for y, yhat, p in zip(gercek, tahmin, referans, strict=True):
        g, t = yon_sinifi(y, p, bant), yon_sinifi(yhat, p, bant)
        karisiklik[g, t] += 1
        dogru += g == t
        adet += 1
    if not adet:
        raise ValueError("Yön doğruluğu için en az bir eşleşen tahmin gerekli")
    return {"dogruluk": dogru / adet, "karisiklik": karisiklik}


def anlari_eslestir(gercekler, *tahminler):
    """Her (t, değerler) serisini gerçeklerin t sırasına göre hizalar."""
    beklenen = list(gercekler[0])
    beklenen_kume = set(beklenen)
    sirali = []
    for anlar, degerler in ((beklenen, gercekler[1]), *tahminler):
        ciftler = list(zip(anlar, degerler, strict=True))
        esleme = dict(ciftler)
        if len(esleme) != len(ciftler):
            raise ValueError("Tahmin anları tekrarlı")
        if esleme.keys() != beklenen_kume:
            raise ValueError("Değerlendirme serilerinin tahmin anları uyuşmuyor")
        sirali.append([esleme[t] for t in beklenen])
    return tuple(sirali)
