"""Tam çekimin ham dosyalarını okuyup değerleri göstermeden bütünlüğü denetler."""

import argparse
import json
import sys
from collections import Counter
from itertools import pairwise
from pathlib import Path

from .kontrol import sonuc
from .pilot_cek import json_oku, json_yaz
from .rpc import hex_tamsayi
from .tam_cek import (
    DONEMLER, MERGE_BLOK, TamCekimHatasi, ayarlari_oku, donem_parcalari, fee_boyut_sorunlari,
    hata_mesaji, parca_yolu, sinirlari_oku, sonraki_yolu,
)
from .zaman_cikar import SLOT_SN, ZamanHatasi, zaman_damgalari


def blok_sonucu(bloklar):
    return sonuc(len(bloklar), bloklar=sorted(bloklar))


def sozluk(nesne):
    return nesne if isinstance(nesne, dict) else {}


def dizi(nesne, alan):
    deger = nesne.get(alan)
    return deger if isinstance(deger, list) else []


def fee_oku(yol):
    try:
        kayit = sozluk(json_oku(yol))
        return kayit, sozluk(kayit.get("result"))
    except (OSError, ValueError):
        return {}, {}


def basliklari_oku(yol):
    try:
        with yol.open(encoding="utf-8") as dosya:
            return [sozluk(json.loads(satir)) for satir in dosya]
    except (OSError, ValueError):
        return []


def fee_dizisi(veri, ilk):
    if hex_tamsayi(veri.get("oldestBlock")) != ilk:
        return []
    return [hex_tamsayi(fee) for fee in dizi(veri, "baseFeePerGas")]


def ek_fee(ucretler, n):
    return ucretler[-1] if len(ucretler) == n + 1 else None


def kapsama_ekle(olaylar, veri):
    ilk = hex_tamsayi(veri.get("oldestBlock"))
    n = len(dizi(veri, "gasUsedRatio"))
    if ilk is not None and n:
        olaylar[ilk] += 1
        olaylar[ilk + n] -= 1


def kapsam_sonucu(olaylar, ilk, son, fazla_dosya):
    # Kapsam için blok başına bir sayaç yerine parça giriş ve çıkışlarını tara.
    olaylar[ilk] += 0
    olaylar[son + 1] += 0
    adet = eksik = tekrar = aralik_disi = 0
    bloklar = []
    for a, b in pairwise(sorted(olaylar)):
        adet += olaylar[a]
        beklenen = int(ilk <= a <= son)
        if adet == beklenen:
            continue
        bloklar.extend(range(a, b))
        if not beklenen:
            aralik_disi += adet * (b - a)
        elif not adet:
            eksik += b - a
        else:
            tekrar += (adet - 1) * (b - a)
    return sonuc(eksik + tekrar + aralik_disi + fazla_dosya, bloklar=bloklar,
                 eksik_blok_sayisi=eksik, tekrar_sayisi=tekrar, aralik_disi_sayisi=aralik_disi,
                 fazla_dosya_sayisi=fazla_dosya)


def oran_gecerli(oran):
    return type(oran) in (int, float) and 0 <= oran <= 1


def baslik_orani_eslesiyor(baslik, oran, tolerans):
    limit = hex_tamsayi(baslik.get("gasLimit"))
    used = hex_tamsayi(baslik.get("gasUsed"))
    return (bool(limit) and used is not None and used <= limit and oran_gecerli(oran)
            and abs(used / limit - oran) <= tolerans)


def formul_sapti(fee, oran, sonraki, tolerans_kesri):
    # (7 + 2r) / 8 çarpanı ve göreli hata testi. Wei tamsayı kalır.
    pay, payda = oran.as_integer_ratio()
    tahmin = fee * (7 * payda + 2 * pay)
    gercek = sonraki * 8 * payda
    tol_pay, tol_payda = tolerans_kesri
    return abs(tahmin - gercek) * tol_payda > gercek * tol_pay


def slot_farki_gecerli(onceki, simdiki):
    return simdiki > onceki and (simdiki - onceki) % SLOT_SN == 0


def donemler_arasi_kontrol(ayarlar, sinirlar):
    parcalar = list(donem_parcalari(ayarlar, sinirlar, "gelistirme"))
    ilk, son = parcalar[-1]
    _, son_veri = fee_oku(parca_yolu(ayarlar, "gelistirme", "fee", len(parcalar)))
    _, ilk_veri = fee_oku(parca_yolu(ayarlar, "test", "fee", 1))
    gelistirme_ek = ek_fee(fee_dizisi(son_veri, ilk), son - ilk + 1)
    test_ilk = sinirlar["test_ilk_blok"]
    test_ucretleri = fee_dizisi(ilk_veri, test_ilk)
    fee_eslesti = gelistirme_ek and test_ucretleri and gelistirme_ek == test_ucretleri[0]
    basliklar = basliklari_oku(sonraki_yolu(ayarlar, "gelistirme"))
    oranlar = dizi(ilk_veri, "gasUsedRatio")
    oran_eslesti = (len(basliklar) == 1 and hex_tamsayi(basliklar[0].get("number")) == test_ilk
                    and hex_tamsayi(ilk_veri.get("oldestBlock")) == test_ilk
                    and oranlar and baslik_orani_eslesiyor(basliklar[0], oranlar[0], ayarlar.gas_orani_toleransi))
    return {
        "donemler_arasi_base_fee": blok_sonucu([] if fee_eslesti else [test_ilk]),
        "donemler_arasi_gas_orani": blok_sonucu([] if oran_eslesti else [test_ilk]),
    }


def donemi_kontrol_et(ayarlar, sinirlar, donem):
    bas, bit = DONEMLER[donem]
    ilk, sonraki = sinirlar[bas], sinirlar[bit]
    bas_zaman, bit_zaman = (sinirlar["komsu_zamanlari"][ad] for ad in (bas, bit))
    parcalar = list(donem_parcalari(ayarlar, sinirlar, donem))
    olaylar = Counter()
    sorun = {ad: set() for ad in (
        "fee_history_boyut", "parca_siniri_base_fee", "zaman", "kaynak_base_fee",
        "kaynak_gas_orani", "gas_orani_gecerliligi", "yuzdelik_sirasi", "mekanistik_formul",
    )}
    gecersiz_fee, gecersiz_ek, gecersiz_baslik = [], [], set()
    onceki_zaman, onceki_ek = bas_zaman["onceki_blok_ts"], None
    tol_kesri = ayarlar.formul_goreli_toleransi.as_integer_ratio()
    fee_yollari, zaman_yollari = set(), set()

    for sira, (a, b) in enumerate(parcalar, 1):
        fee_yolu = parca_yolu(ayarlar, donem, "fee", sira)
        zaman_yolu = parca_yolu(ayarlar, donem, "zaman", sira)
        fee_yollari.add(fee_yolu)
        zaman_yollari.add(zaman_yolu)
        n = b - a + 1
        kayit, veri = fee_oku(fee_yolu)
        kapsama_ekle(olaylar, veri)
        sekil = sorun["fee_history_boyut"]
        sekil.update(fee_boyut_sorunlari(veri, a, b, len(ayarlar.yuzdelikler)))
        if (hex_tamsayi(kayit.get("istenen_blockCount")) != n
                or hex_tamsayi(kayit.get("istenen_newestBlock")) != b
                or kayit.get("yuzdelikler") != ayarlar.yuzdelikler
                or kayit.get("saglayici") != ayarlar.saglayicilar["fee_history"]):
            sekil.add(a)

        ucretler = fee_dizisi(veri, a)
        ek = ek_fee(ucretler, n)
        if sira > 1 and (not onceki_ek or not ucretler or onceki_ek != ucretler[0]):
            sorun["parca_siniri_base_fee"].add(a)
        if not ek:
            gecersiz_ek.append(b + 1)
        onceki_ek = ek
        oranlar = dizi(veri, "gasUsedRatio")
        oduller = dizi(veri, "reward")
        for i, blok in enumerate(range(a, b + 1)):
            fee = ucretler[i] if i < len(ucretler) else None
            takip = ucretler[i + 1] if i + 1 < len(ucretler) else None
            oran = oranlar[i] if i < len(oranlar) else None
            if not fee:
                gecersiz_fee.append(blok)
            if not oran_gecerli(oran):
                sorun["gas_orani_gecerliligi"].add(blok)
            elif fee and takip and formul_sapti(fee, oran, takip, tol_kesri):
                sorun["mekanistik_formul"].add(blok)
            if i < len(oduller) and isinstance(oduller[i], list) and len(oduller[i]) == len(ayarlar.yuzdelikler):
                yuzdeler = [hex_tamsayi(x) for x in oduller[i]]
                if None in yuzdeler or any(x > y for x, y in pairwise(yuzdeler)):
                    sorun["yuzdelik_sirasi"].add(blok)

        basliklar = basliklari_oku(zaman_yolu)
        numaralar = [hex_tamsayi(baslik.get("number")) for baslik in basliklar]
        zaman_sorunlari = sorun["zaman"]
        try:
            zamanlar = zaman_damgalari(a, b, basliklar)
        except ZamanHatasi as hata:
            zaman_sorunlari.add(hata.blok)
            onceki_zaman = None
        else:
            if (a != MERGE_BLOK and onceki_zaman is not None
                    and not slot_farki_gecerli(onceki_zaman, zamanlar[a])):
                zaman_sorunlari.add(a)
            if a == ilk and zamanlar[a] != bas_zaman["blok_ts"]:
                zaman_sorunlari.add(a)
            if b == sonraki - 1 and zamanlar[b] != bit_zaman["onceki_blok_ts"]:
                zaman_sorunlari.add(b)
            zaman_sorunlari.update(y for x, y in pairwise(numaralar) if x >= y)
            onceki_zaman = zamanlar[b]

        for blok, baslik in zip(numaralar, basliklar):
            if blok is None or not a <= blok <= b:
                continue
            i = blok - a
            baslik_fee = hex_tamsayi(baslik.get("baseFeePerGas"))
            if not baslik_fee:
                gecersiz_baslik.add(blok)
            if not baslik_fee or i >= len(ucretler) or ucretler[i] != baslik_fee:
                sorun["kaynak_base_fee"].add(blok)
            if i >= len(oranlar) or not baslik_orani_eslesiyor(baslik, oranlar[i], ayarlar.gas_orani_toleransi):
                sorun["kaynak_gas_orani"].add(blok)

    yol = sonraki_yolu(ayarlar, donem)
    son_basliklar = basliklari_oku(yol)
    son_baslik = son_basliklar[0] if len(son_basliklar) == 1 else {}
    if hex_tamsayi(son_baslik.get("number")) != sonraki:
        sorun["zaman"].add(sonraki)
        son_baslik = {}
    son_zaman = hex_tamsayi(son_baslik.get("timestamp"))
    if (son_zaman != bit_zaman["blok_ts"]
            or (onceki_zaman is not None and not slot_farki_gecerli(onceki_zaman, son_zaman))):
        sorun["zaman"].add(sonraki)
    son_fee = hex_tamsayi(son_baslik.get("baseFeePerGas"))
    if not son_fee:
        gecersiz_baslik.add(sonraki)
    if not onceki_ek or onceki_ek != son_fee:
        sorun["parca_siniri_base_fee"].add(sonraki)

    ham = ayarlar.cikti_klasoru / donem
    fazla_fee = set((ham / "fee").glob("fee_*.json")) - fee_yollari
    for yol in fazla_fee:
        _, veri = fee_oku(yol)
        kapsama_ekle(olaylar, veri)
    fazla_zaman = set((ham / "zaman").glob("zaman_*.jsonl")) - zaman_yollari
    fazla_zaman_bloklari = {
        blok for yol in fazla_zaman for baslik in basliklari_oku(yol)
        if (blok := hex_tamsayi(baslik.get("number"))) is not None
    }
    kontroller = {ad: blok_sonucu(bloklar) for ad, bloklar in sorun.items()}
    kontroller["fee_history_kapsam"] = kapsam_sonucu(olaylar, ilk, sonraki - 1, len(fazla_fee))
    kontroller["zaman"]["fazla_dosya_sayisi"] = len(fazla_zaman)
    kontroller["zaman"]["sayi"] += len(fazla_zaman)
    kontroller["zaman"]["gecti"] = kontroller["zaman"]["sayi"] == 0
    kontroller["zaman"]["bloklar"] = sorted(sorun["zaman"] | fazla_zaman_bloklari)
    kontroller["gecersiz_base_fee"] = sonuc(
        len(gecersiz_fee) + len(gecersiz_ek) + len(gecersiz_baslik),
        fee_history_bloklari=gecersiz_fee, fee_history_ek_bloklari=gecersiz_ek,
        baslik_bloklari=sorted(gecersiz_baslik),
    )
    return kontroller


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path, help="Tam çekim YAML dosyası")
    parser.add_argument("--donem", choices=(*DONEMLER, "hepsi"), default="hepsi")
    args = parser.parse_args(argv)
    donemler = DONEMLER if args.donem == "hepsi" else (args.donem,)
    try:
        ayarlar = ayarlari_oku(args.config)
        if ayarlar.kontrol_klasoru.resolve().is_relative_to(ayarlar.cikti_klasoru.resolve()):
            raise TamCekimHatasi("Kontrol çıktı klasörü ham klasörün dışında olmalı")
        ayarlar.kontrol_klasoru.mkdir(parents=True, exist_ok=True)
        sinir_sorunlari = []
        try:
            sinirlar = sinirlari_oku(ayarlar)
        except TamCekimHatasi as hata:
            print(hata, file=sys.stderr)
            sinirlar = None
            if hata.blok is not None:
                sinir_sorunlari.append(hata.blok)
        gecis = donemler_arasi_kontrol(ayarlar, sinirlar) if sinirlar else None
        basarili = True
        for donem in donemler:
            if sinirlar is None:
                kontroller = {"sinirlar": sonuc(1, bloklar=sinir_sorunlari)}
            else:
                kontroller = donemi_kontrol_et(ayarlar, sinirlar, donem)
                kontroller.update(gecis)
            gecti = all(k["gecti"] for k in kontroller.values())
            rapor = {"donem": donem, "gecti": gecti, "kontroller": kontroller}
            json_yaz(ayarlar.kontrol_klasoru / f"kontrol_{donem}.json", rapor, degistir=True)
            print(f"{donem} | {'geçti' if gecti else 'kaldı'}")
            for ad, kontrol in kontroller.items():
                print(f"  {ad} | {'geçti' if kontrol['gecti'] else 'kaldı'} | {kontrol['sayi']}")
            basarili = basarili and gecti
    except Exception as hata:
        print(f"Kontrol durdu | {hata_mesaji(hata)}", file=sys.stderr)
        return 1
    return int(not basarili)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
