"""Eşlenmiş hata serileri için protokol ayarları ve belirsizlik hesapları."""

from fractions import Fraction
from math import erfc, isfinite, sqrt
from operator import index
from pathlib import Path
from statistics import NormalDist

import numpy as np
import yaml


def _alan(ayarlar, ad, *turler):
    deger = ayarlar.get(ad)
    if type(deger) not in turler:
        raise ValueError(f"Protokol alanı eksik ya da yanlış türde: {ad}")
    return deger


def _tamsayi_alani(ayarlar, ad, en_az):
    deger = _alan(ayarlar, ad, int)
    if deger < en_az:
        raise ValueError(f"Protokol alanı en az {en_az} olmalı: {ad}")
    return deger


def _olasilik(deger, ad):
    if not 0 < deger < 1:
        raise ValueError(f"Olasılık 0 ile 1 arasında olmalı: {ad}")


def protokol_ayarlari_oku(yol):
    """`config/protokol.yaml` ayarlarını okur, doğrular ve yön bandını Fraction yapar."""
    try:
        ayarlar = yaml.safe_load(Path(yol).read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as hata:
        raise ValueError("Protokol ayarları okunamadı") from hata
    if not isinstance(ayarlar, dict):
        raise ValueError("Protokol ayarları bir eşleme olmalı")

    _tamsayi_alani(ayarlar, "seed", 0)
    bootstrap = _alan(ayarlar, "bootstrap", dict)
    _tamsayi_alani(bootstrap, "blok_dk", 1)
    _tamsayi_alani(bootstrap, "tekrar", 1)
    duyarlilik = _alan(bootstrap, "duyarlilik_blok_dk", list)
    if not duyarlilik or any(type(blok) is not int or blok < 1 for blok in duyarlilik):
        raise ValueError("Duyarlılık blokları pozitif tamsayılar olmalı")
    _olasilik(_alan(bootstrap, "alfa", int, float), "bootstrap.alfa")
    pratik_esik = _alan(ayarlar, "pratik_esik", int, float)
    if not 0 <= pratik_esik < float("inf"):
        raise ValueError("Pratik eşik sonlu ve negatif olmayan bir sayı olmalı")
    _tamsayi_alani(ayarlar, "dm_bant_dk", 0)
    _olasilik(_alan(ayarlar, "guc", int, float), "guc")
    kuantiller = _alan(ayarlar, "aralik_kuantilleri", list)
    if (len(kuantiller) != 2 or any(type(q) not in (int, float) for q in kuantiller)
            or not 0 <= kuantiller[0] < kuantiller[1] <= 1):
        raise ValueError("Aralık kuantilleri 0 ile 1 arasında iki artan sayı olmalı")

    bant_metni = _alan(ayarlar, "yon_bandi", str)
    try:
        bant = Fraction(bant_metni)
    except (ValueError, ZeroDivisionError) as hata:
        raise ValueError("Yön bandı geçerli bir kesir olmalı") from hata
    if not 0 <= bant < 1:
        raise ValueError("Yön bandı 0 dahil ve 1 hariç olmalı")
    ayarlar["yon_bandi"] = bant

    sicrama = _alan(ayarlar, "sicrama", dict)
    pencere = _tamsayi_alani(sicrama, "pencere_dk", 1)
    if _tamsayi_alani(sicrama, "en_az_gecerli_dk", 1) > pencere:
        raise ValueError("En az geçerli dakika sayısı pencere uzunluğunu aşıyor")
    _tamsayi_alani(sicrama, "kat", 1)
    _tamsayi_alani(sicrama, "mutlak_artis_wei", 0)
    _tamsayi_alani(sicrama, "birlestir_dk", 0)
    return ayarlar


def blok_baslangiclari(n, blok, tekrar, seed):
    """Tüm karşılaştırmalarda yeniden kullanılacak dairesel olmayan blokları çeker."""
    n, blok, tekrar = map(index, (n, blok, tekrar))
    if not 0 < blok <= n or tekrar < 1:
        raise ValueError("Blok uzunluğu 1 ile n arasında, tekrar sayısı pozitif olmalı")
    blok_sayisi = (n + blok - 1) // blok
    return np.random.default_rng(seed).integers(0, n - blok + 1, size=(tekrar, blok_sayisi))


def bootstrap_delta_skill(hata_p, hata_r, hata_h, gecerli, baslangiclar, blok):
    """Sabit UTC ızgarasından seçilen bloklarla ΔSkill dağılımını ve NaN sayısını verir."""
    hatalar = np.asarray([hata_p, hata_r, hata_h], dtype=float)
    gecerli = np.asarray(gecerli)
    if gecerli.ndim != 1 or gecerli.dtype.kind != "b" or hatalar.shape != (3, gecerli.size):
        raise ValueError("Hata serileri ve bool geçerli dakika maskesi bir boyutlu ve eş uzunlukta olmalı")

    n = gecerli.size
    blok = index(blok)
    if not 0 < blok <= n:
        raise ValueError("Blok uzunluğu 1 ile n arasında olmalı")
    blok_sayisi = (n + blok - 1) // blok
    baslangiclar = np.asarray(baslangiclar)
    if (baslangiclar.ndim != 2 or baslangiclar.shape[1] != blok_sayisi
            or baslangiclar.dtype.kind not in "iu"
            or np.any(baslangiclar < 0) or np.any(baslangiclar > n - blok)):
        raise ValueError("Blok başlangıçlarının boyutu, türü veya aralığı geçersiz")
    baslangiclar = baslangiclar.astype(np.intp, copy=False)
    uzunluklar = np.full(blok_sayisi, blok, dtype=np.intp)
    uzunluklar[-1] = n - (blok_sayisi - 1) * blok
    bitisler = baslangiclar + uzunluklar

    # Her blok toplamı iki kümülatif toplamın farkıdır.
    birikimli = np.zeros((3, n + 1))
    np.cumsum(np.where(gecerli, hatalar, 0.0), axis=1, out=birikimli[:, 1:])
    toplam_p, toplam_r, toplam_h = (birikimli[:, bitisler] - birikimli[:, baslangiclar]).sum(axis=2)
    dagilim = np.full(baslangiclar.shape[0], np.nan)
    np.divide(toplam_r - toplam_h, toplam_p, out=dagilim, where=toplam_p != 0)
    return dagilim, int(np.count_nonzero(np.isnan(dagilim)))


def bootstrap_skill(hata_p, hata_m, gecerli, baslangiclar, blok):
    return bootstrap_delta_skill(hata_p, hata_p, hata_m, gecerli, baslangiclar, blok)


def alt_sinir(dagilim, alfa):
    dagilim = np.asarray(dagilim, dtype=float)
    degerler = dagilim[~np.isnan(dagilim)]
    if not degerler.size:
        raise ValueError("Alt sınır için en az bir geçerli bootstrap tekrarı gerekli")
    return float(np.quantile(degerler, alfa))


def dm_testi(hata_r, hata_h, bant, dakika=None):
    """Geçerli hataların zaman sırasıyla tek yönlü Bartlett HAC testi.

    `dakika` verilirse (geçerli gözlemlerin artan UTC dakika numaraları), gecikmeler gözlem
    sırasıyla değil gerçek dakika uzaklığıyla kurulur: eksik dakikalar sıfır ağırlıklı
    boşluk olarak ızgaraya yerleştirilir (genlik modülasyonlu seri) ve γ_k yalnız aralarında
    tam k dakika olan geçerli çiftlerden, 1/T ile hesaplanır. Verilmezse seri boşluksuz sayılır.
    (D1 denetimi bulgu 3, 2026-12-05.)
    """
    bant = index(bant)
    hata_r, hata_h = (np.asarray(hata, dtype=float) for hata in (hata_r, hata_h))
    if hata_r.ndim != 1 or hata_r.shape != hata_h.shape:
        raise ValueError("DM hata serileri bir boyutlu ve eş uzunlukta olmalı")
    n = hata_r.size
    if dakika is not None:
        dakika = np.asarray(dakika)
        if (dakika.shape != hata_r.shape or not np.issubdtype(dakika.dtype, np.integer)
                or np.any(np.diff(dakika) <= 0)):
            raise ValueError("DM dakikaları hatalarla eş uzunlukta, artan tamsayılar olmalı")
    if not 0 <= bant < n:
        raise ValueError("DM bandı negatif olmamalı ve gözlem sayısından küçük olmalı")
    fark = hata_r - hata_h
    if not np.all(np.isfinite(fark)):
        raise ValueError("DM hata farkları sonlu olmalı")
    if np.all(fark == fark[0]):
        raise ValueError("DM HAC varyansı pozitif olmalı")
    ortalama = float(fark.mean())
    merkezli = fark - ortalama
    if dakika is not None:
        izgara = np.zeros(int(dakika[-1] - dakika[0]) + 1)
        izgara[dakika - dakika[0]] = merkezli
        merkezli = izgara

    # Sıfır dolgusu, FFT otokorelasyonunun seri uçlarını birbirine bağlamasını önler.
    fft_uzunlugu = 1 << (2 * merkezli.size - 1).bit_length()
    donusum = np.fft.rfft(merkezli, n=fft_uzunlugu)
    kovaryans = np.fft.irfft(donusum * donusum.conj(), n=fft_uzunlugu)[:bant + 1] / n
    agirlik = 1 - np.arange(1, bant + 1) / (bant + 1)
    varyans = float(kovaryans[0] + 2 * np.dot(agirlik, kovaryans[1:]))
    if not isfinite(varyans) or varyans <= 0:
        raise ValueError("DM HAC varyansı pozitif ve sonlu olmalı")
    istatistik = ortalama / sqrt(varyans / n)
    return {"ortalama_fark": ortalama, "istatistik": istatistik,
            "p_tek_yonlu": erfc(istatistik / sqrt(2)) / 2}


def saptanabilir_fark(se, alfa, guc):
    normal = NormalDist()
    return (normal.inv_cdf(1 - alfa) + normal.inv_cdf(guc)) * se


def holm(p_degerleri, alfa):
    """Holm'un ardışık eşiklerini uygular ve kararları girdi sırasına döndürür."""
    p_degerleri = list(p_degerleri)
    if any(not 0 <= p <= 1 for p in p_degerleri):
        raise ValueError("p değerleri 0 ile 1 arasında olmalı")
    ret = [False] * len(p_degerleri)
    sirali_indisler = sorted(range(len(p_degerleri)), key=p_degerleri.__getitem__)
    for kalan, i in zip(range(len(ret), 0, -1), sirali_indisler):
        if p_degerleri[i] > alfa / kalan:
            break
        ret[i] = True
    return ret
