"""Pilot dosyalarını okuyup ücret değerlerini göstermeden bütünlüğü ölçer."""

import json
import sys
from collections import Counter
from collections.abc import Sequence

from .pilot_cek import (
    GUN_BILGISI, SONRAKI_BASLIK, PilotHatasi, blok_parcalari, cli_ayarlari,
    gun_bilgisi_oku, gun_sinirlari, json_oku, json_yaz, parcali_dosyalar,
    zaman_sinirlari_gecerli,
)
from .rpc import hex_tamsayi


def sonraki_base_fee(base_fee, gas_used, gas_limit):
    """London sonrası EIP-1559 hesabı. Girdi ve çıktı tamsayı wei."""
    hedef = gas_limit // 2
    if gas_used == hedef:
        return base_fee
    if gas_used > hedef:
        return base_fee + max(base_fee * (gas_used - hedef) // hedef // 8, 1)
    return base_fee - base_fee * (hedef - gas_used) // hedef // 8


def sonuc(sorun_sayisi, **ayrinti):
    return {"gecti": sorun_sayisi == 0, "sayi": sorun_sayisi, **ayrinti}


def kapsam_kontrolu(sayac, ilk, son, dosya_hatalari):
    eksik = sum(blok not in sayac for blok in range(ilk, son + 1))
    tekrar = sum(adet - 1 for adet in sayac.values())
    aralik_disi = sum(adet for blok, adet in sayac.items() if not ilk <= blok <= son)
    return sonuc(eksik + tekrar + aralik_disi + dosya_hatalari,
                 eksik_blok_sayisi=eksik, tekrar_sayisi=tekrar, aralik_disi_sayisi=aralik_disi,
                 dosya_hatasi_sayisi=dosya_hatalari)


def fee_history_oku(klasor, parcalar, ayarlar):
    kapsam = Counter()
    ucretler, ek_ucretler = {}, {}
    beklenen = {fee for fee, _ in parcalar}
    dosya_hatalari = len(set(klasor.glob("fee_history_*.json")) - beklenen)

    for (yol, _), (ilk, son) in parcalar.items():
        ek_ucretler[son + 1] = None
        try:
            kayit = json_oku(yol)
            veri = kayit["result"]
            eski = hex_tamsayi(veri["oldestBlock"])
            base_fee = veri.get("baseFeePerGas")
            doluluk = veri.get("gasUsedRatio")
            reward = veri.get("reward")
            if eski is None or not isinstance(doluluk, list):
                raise ValueError
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            dosya_hatalari += 1
            continue

        n = len(doluluk)
        kapsam.update(range(eski, eski + n))
        degerler = base_fee if isinstance(base_fee, list) else []
        for i, blok in enumerate(range(eski, eski + n)):
            ucretler.setdefault(blok, hex_tamsayi(degerler[i]) if i < len(degerler) else None)
        if len(degerler) == n + 1 and eski + n == son + 1:
            ek_ucretler[son + 1] = hex_tamsayi(degerler[-1])

        if (eski != ilk or n != son - ilk + 1 or len(degerler) != n + 1
                or not isinstance(reward, list) or len(reward) != n
                or any(not isinstance(satir, list) or len(satir) != len(ayarlar.yuzdelikler)
                       for satir in reward)
                or hex_tamsayi(kayit.get("istenen_blockCount")) != son - ilk + 1
                or hex_tamsayi(kayit.get("istenen_newestBlock")) != son
                or kayit.get("yuzdelikler") != ayarlar.yuzdelikler
                or kayit.get("saglayici") != ayarlar.saglayicilar["fee_history"]):
            dosya_hatalari += 1
    return kapsam, dosya_hatalari, ucretler, ek_ucretler


def basliklari_oku(klasor, parcalar, sonraki):
    beklenen = {baslik: aralik for (_, baslik), aralik in parcalar.items()}
    beklenen[klasor / SONRAKI_BASLIK] = (sonraki, sonraki)
    dosya_hatalari = len(set(klasor.glob("basliklar_*.jsonl")) - beklenen.keys())
    kapsam = Counter()
    basliklar = {}

    for yol, (ilk, son) in beklenen.items():
        numaralar = []
        try:
            with yol.open(encoding="utf-8") as dosya:
                for satir in dosya:
                    try:
                        baslik = json.loads(satir)
                    except ValueError:
                        baslik = None
                    blok = hex_tamsayi(baslik.get("number")) if isinstance(baslik, dict) else None
                    numaralar.append(blok)
                    if blok is not None:
                        kapsam[blok] += 1
                        basliklar.setdefault(blok, baslik)
        except (OSError, UnicodeError):
            dosya_hatalari += 1
            continue

        if numaralar != list(range(ilk, son + 1)):
            dosya_hatalari += 1
    return kapsam, dosya_hatalari, basliklar


def zaman_kontrolu(gun, bilgi, zamanlar, ilk, son):
    bas, bitis = gun_sinirlari(gun)
    bas_ts, bitis_ts = int(bas.timestamp()), int(bitis.timestamp())
    sorunlar = []
    onceki = bilgi.get("onceki_blok_ts")
    for blok in range(ilk, son + 2):
        ts = zamanlar[blok]
        if ts is None or (type(onceki) is int and ts <= onceki):
            sorunlar.append(blok)
        if ts is not None:
            onceki = ts

    sinir_gecerli = (zaman_sinirlari_gecerli(bilgi, bas_ts, bitis_ts)
                    and zamanlar[ilk] == bilgi.get("ilk_blok_ts")
                    and zamanlar[son] == bilgi.get("son_blok_ts")
                    and zamanlar[son + 1] == bilgi.get("sonraki_blok_ts"))
    return sonuc(len(sorunlar) + int(not sinir_gecerli),
                 bloklar=sorunlar, gun_sinirlari_gecerli=sinir_gecerli)


def sonraki_ucret_kontrolu(basliklar, baslik_ucretleri, ek_ucretler, ilk, son):
    formul_hatalari = []
    for blok in range(ilk, son + 1):
        baslik = basliklar.get(blok, {})
        base_fee = baslik_ucretleri[blok]
        used = hex_tamsayi(baslik.get("gasUsed"))
        limit = hex_tamsayi(baslik.get("gasLimit"))
        if (base_fee is None or used is None or limit is None or limit < 2 or used > limit
                or sonraki_base_fee(base_fee, used, limit) != baslik_ucretleri[blok + 1]):
            formul_hatalari.append(blok)

    ek_hatalari = [blok for blok, fee in ek_ucretler.items()
                  if fee is None or fee != baslik_ucretleri[blok]]
    return sonuc(len(formul_hatalari) + len(ek_hatalari),
                 formul_kaynak_bloklari=formul_hatalari, fee_history_sonraki_bloklari=ek_hatalari)


def gunu_kontrol_et(gun, ayarlar):
    klasor = ayarlar.cikti_klasoru / gun.isoformat()
    bilgi = gun_bilgisi_oku(klasor / GUN_BILGISI, gun, ayarlar)
    ilk, son = bilgi["ilk_blok"], bilgi["son_blok"]
    parcalar = {parcali_dosyalar(klasor, sira): aralik for sira, aralik in
                enumerate(blok_parcalari(ilk, son, ayarlar.blok_sayisi), 1)}
    fee_kapsam, fee_dosya_hatasi, fee_ucretleri, ek_ucretler = fee_history_oku(klasor, parcalar, ayarlar)
    baslik_kapsam, baslik_dosya_hatasi, basliklar = basliklari_oku(klasor, parcalar, son + 1)

    bloklar = range(ilk, son + 2)
    baslik_ucretleri = {blok: hex_tamsayi(basliklar.get(blok, {}).get("baseFeePerGas")) for blok in bloklar}
    zamanlar = {blok: hex_tamsayi(basliklar.get(blok, {}).get("timestamp")) for blok in bloklar}
    farkli = [blok for blok in range(ilk, son + 1) if fee_ucretleri.get(blok) is None
              or fee_ucretleri[blok] != baslik_ucretleri[blok]]
    fee_gecersiz = sum(not fee_ucretleri.get(blok) for blok in range(ilk, son + 1))
    ek_gecersiz = sum(not deger for deger in ek_ucretler.values())
    baslik_gecersiz = sum(not deger for deger in baslik_ucretleri.values())

    kontroller = {
        "fee_history_kapsam": kapsam_kontrolu(fee_kapsam, ilk, son, fee_dosya_hatasi),
        "baslik_kapsam": kapsam_kontrolu(baslik_kapsam, ilk, son + 1, baslik_dosya_hatasi),
        "zaman": zaman_kontrolu(gun, bilgi, zamanlar, ilk, son),
        "base_fee_eslesmesi": sonuc(len(farkli), bloklar=farkli),
        "sonraki_base_fee": sonraki_ucret_kontrolu(basliklar, baslik_ucretleri, ek_ucretler, ilk, son),
        "gecersiz_base_fee": sonuc(fee_gecersiz + ek_gecersiz + baslik_gecersiz,
                                    fee_history_sayisi=fee_gecersiz, fee_history_ek_sayisi=ek_gecersiz,
                                    baslik_sayisi=baslik_gecersiz),
    }
    return {"gun": gun.isoformat(), "gecti": all(k["gecti"] for k in kontroller.values()),
            "kontroller": kontroller}


def main(argv: Sequence[str] | None = None) -> int:
    basarili = True
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows konsolunda Türkçe karakterler
        sys.stderr.reconfigure(encoding="utf-8")
    try:
        ayarlar, gunler = cli_ayarlari(__doc__, argv)
        if ayarlar.kontrol_klasoru.resolve().is_relative_to(ayarlar.cikti_klasoru.resolve()):
            raise PilotHatasi("Kontrol çıktı klasörü ham pilot klasörünün dışında olmalı")
        ayarlar.kontrol_klasoru.mkdir(parents=True, exist_ok=True)
        for gun in gunler:
            try:
                rapor = gunu_kontrol_et(gun, ayarlar)
            except PilotHatasi as hata:
                print(hata, file=sys.stderr)
                rapor = {"gun": gun.isoformat(), "gecti": False,
                         "kontroller": {"gun_bilgisi": sonuc(1)}}
            json_yaz(ayarlar.kontrol_klasoru / f"kontrol_{gun}.json", rapor, degistir=True)
            print(f"{gun} | {'geçti' if rapor['gecti'] else 'kaldı'}")
            for ad, kontrol in rapor["kontroller"].items():
                print(f"  {ad} | {'geçti' if kontrol['gecti'] else 'kaldı'} | {kontrol['sayi']}")
            basarili = basarili and rapor["gecti"]
    except PilotHatasi as hata:
        print(hata, file=sys.stderr)
        return 1
    except OSError as hata:
        print(f"Kontrol dosya işlemi başarısız ({type(hata).__name__})", file=sys.stderr)
        return 1
    return 0 if basarili else 1


if __name__ == "__main__":
    sys.exit(main())
