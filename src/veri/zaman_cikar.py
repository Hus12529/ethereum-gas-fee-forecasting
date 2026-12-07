"""Örnek başlıklardan zaman damgalarını ve gas limitlerini çıkarır."""

from collections.abc import Mapping
from itertools import pairwise

from .rpc import hex_tamsayi


SLOT_SN = 12


class ZamanHatasi(ValueError):
    def __init__(self, blok, neden):
        super().__init__(f"{blok}: {neden}")
        self.blok = blok


def ornekleri_oku(a, b, ornek_basliklar, alan, *, alt_sinir=0):
    if a > b:
        raise ZamanHatasi(a, "blok aralığı geçersiz")
    basliklar = ornek_basliklar.values() if isinstance(ornek_basliklar, Mapping) else ornek_basliklar
    ornekler = {}
    for baslik in basliklar:
        if not isinstance(baslik, Mapping):
            raise ZamanHatasi(a, "başlık nesnesi geçersiz")
        blok = hex_tamsayi(baslik.get("number"))
        if blok is None:
            raise ZamanHatasi(a, "başlık blok numarası geçersiz")
        if not a <= blok <= b or blok in ornekler:
            raise ZamanHatasi(blok, "başlık aralık dışında veya tekrarlı")
        deger = hex_tamsayi(baslik.get(alan))
        if deger is None or deger < alt_sinir:
            raise ZamanHatasi(blok, f"{alan} eksik veya geçersiz")
        ornekler[blok] = deger
    if a not in ornekler:
        raise ZamanHatasi(a, "ilk örnek başlık eksik")
    return ornekler


def zaman_damgalari(a, b, ornek_basliklar) -> dict[int, int]:
    """RPC başlıklarından kapsayıcı aralığın UTC Unix saniyelerini kurar."""
    ornekler = ornekleri_oku(a, b, ornek_basliklar, "timestamp")
    if b not in ornekler:
        raise ZamanHatasi(b, "son örnek başlık eksik")

    zamanlar = {a: ornekler[a]}
    # İkiye bölmenin sonunda arada örnek kalmayan aralıkları doğrula.
    for ilk, son in pairwise(sorted(ornekler)):
        fark = ornekler[son] - ornekler[ilk]
        if fark < SLOT_SN * (son - ilk) or fark % SLOT_SN:
            raise ZamanHatasi(son, "zaman farkı blok adedine ve slot süresine uymuyor")
        if son - ilk > 1 and fark != SLOT_SN * (son - ilk):
            raise ZamanHatasi(ilk + 1, "kaçan slotun yerini belirlemek için ara örnek eksik")
        for blok in range(ilk + 1, son):
            zamanlar[blok] = ornekler[ilk] + SLOT_SN * (blok - ilk)
        zamanlar[son] = ornekler[son]
    return zamanlar


def gas_limit_yaklasik(a, b, ornek_basliklar) -> dict[int, tuple[int, bool]]:
    """Gas limitini önceki örnekten taşır ve doğrudan gözlemleri işaretler."""
    ornekler = ornekleri_oku(a, b, ornek_basliklar, "gasLimit", alt_sinir=1)
    sonuc = {}
    limit = ornekler[a]
    for blok in range(a, b + 1):
        kesin = blok in ornekler
        if kesin:
            limit = ornekler[blok]
        sonuc[blok] = (limit, kesin)
    return sonuc
