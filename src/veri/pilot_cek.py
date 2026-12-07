"""Kilit dışındaki UTC günlerinin pilot Ethereum verisini çeker."""

import argparse
import json
import math
import os
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time as gun_saati, timedelta, timezone
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile

from .rpc import RpcAyarlari, RpcHatasi, RpcIstemcisi, hex_tamsayi, utc_simdi


GUN_BILGISI = "gun_bilgisi.json"
SONRAKI_BASLIK = "basliklar_sonraki.jsonl"


class PilotHatasi(RuntimeError):
    """Pilot çekiminde kullanıcıya gösterilebilen hata."""


@dataclass(frozen=True)
class PilotAyarlari:
    gunler: tuple[date, ...]
    kilit_siniri_utc: datetime
    saglayicilar: dict[str, str]
    blok_sayisi: int
    yuzdelikler: list[int | float]
    rpc: dict[str, RpcAyarlari]
    cikti_klasoru: Path
    kontrol_klasoru: Path
    ikili_arama_alt_blok: int


def gunu_coz(metin):
    gun = date.fromisoformat(metin)
    if metin != gun.isoformat():
        raise ValueError("Tarih YYYY-MM-DD biçiminde olmalı")
    return gun


def ayarlari_oku(yol):
    import yaml

    try:
        with yol.open(encoding="utf-8") as dosya:
            veri = yaml.safe_load(dosya)
        gunler = tuple(gunu_coz(gun) for gun in veri["gunler"])
        kilit = datetime.fromisoformat(veri["kilit_siniri_utc"])
        saglayicilar = {rol: veri["saglayicilar"][rol] for rol in ("fee_history", "basliklar")}
        blok_sayisi = veri["blok_sayisi"]
        yuzdelikler = veri["yuzdelikler"]
        alt_blok = veri["ikili_arama_alt_blok"]
        if (not gunler or kilit.utcoffset() != timedelta(0)
                or len(set(saglayicilar.values())) != len(saglayicilar)
                or type(blok_sayisi) is not int or not 1 <= blok_sayisi <= 1024
                or type(alt_blok) is not int or alt_blok < 1
                or not isinstance(yuzdelikler, list) or not yuzdelikler
                or any(type(x) not in (int, float) or not 0 <= x <= 100 for x in yuzdelikler)
                or yuzdelikler != sorted(yuzdelikler)):
            raise ValueError

        rpc = {}
        for ad in saglayicilar.values():
            degerler = dict(veri["rpc"])
            degerler["istek_araligi_sn"] = degerler["istek_araligi_sn"][ad]
            ayar = RpcAyarlari(**degerler)
            if (type(ayar.en_cok_deneme) is not int or ayar.en_cok_deneme < 1
                    or not all(math.isfinite(x) and x >= 0 for x in (
                        ayar.istek_araligi_sn, ayar.ilk_bekleme_sn, ayar.bekleme_carpani,
                        ayar.en_cok_bekleme_sn, ayar.zaman_asimi_sn))
                    or ayar.bekleme_carpani < 1 or ayar.zaman_asimi_sn == 0):
                raise ValueError
            rpc[ad] = ayar
        return PilotAyarlari(gunler, kilit, saglayicilar, blok_sayisi, yuzdelikler, rpc,
                             Path(veri["cikti_klasoru"]), Path(veri["kontrol_klasoru"]), alt_blok)
    except (OSError, yaml.YAMLError, ValueError, TypeError, KeyError, OverflowError):
        raise PilotHatasi("Pilot yapılandırması okunamadı veya geçersiz") from None


def cli_ayarlari(aciklama, argv):
    parser = argparse.ArgumentParser(description=aciklama)
    parser.add_argument("--config", required=True, type=Path, help="Pilot YAML dosyası")
    parser.add_argument("--gun", action="extend", nargs="+", metavar="YYYY-MM-DD",
                        help="İşlenecek UTC günleri. Varsayılan olarak YAML listesini kullanır.")
    args = parser.parse_args(argv)
    ayarlar = ayarlari_oku(args.config)
    try:
        gunler = tuple(map(gunu_coz, args.gun)) if args.gun else ayarlar.gunler
    except ValueError:
        raise PilotHatasi("Gün YYYY-MM-DD biçiminde geçerli bir tarih olmalı") from None
    return ayarlar, tuple(dict.fromkeys(gunler))


def gun_sinirlari(gun):
    bas = datetime.combine(gun, gun_saati.min, timezone.utc)
    try:
        bitis = bas + timedelta(days=1)
    except OverflowError:
        raise PilotHatasi(f"{gun}: ertesi gün hesaplanamadı") from None
    return bas, bitis


def kilidi_dogrula(gun, kilit):
    bas, bitis = gun_sinirlari(gun)
    if bas >= kilit or bitis > kilit:
        raise PilotHatasi(f"{gun}: gün test kilidiyle kesişiyor")
    return int(bas.timestamp()), int(bitis.timestamp())


def blok_parcalari(ilk, son, parca_boyutu):
    """Kapsayıcı ilk ve son blok numarasını parça sınırlarına böler."""
    for bas in range(ilk, son + 1, parca_boyutu):
        yield bas, min(bas + parca_boyutu - 1, son)


def ilk_blok_bul(zaman_oku, hedef_ts, alt, ust):
    """Yarı açık aralıkta hedef saniyeye ulaşan ilk bloğu bulur."""
    while alt < ust:
        orta = (alt + ust) // 2
        if zaman_oku(orta) < hedef_ts:
            alt = orta + 1
        else:
            ust = orta
    return alt


def blok_basligi(istek, blok):
    baslik = istek("eth_getBlockByNumber", [hex(blok), False])
    if not isinstance(baslik, dict) or hex_tamsayi(baslik.get("number")) != blok:
        raise PilotHatasi(f"{blok}: istenen blok başlığı alınamadı")
    return baslik


def gun_bilgisi_bul(gun, bas_ts, bitis_ts, alt_blok, istek):
    zincir_sonu = hex_tamsayi(istek("eth_blockNumber", []))
    if zincir_sonu is None or zincir_sonu < alt_blok:
        raise PilotHatasi("İkili arama için zincir sonu alınamadı")

    zamanlar = {}

    def zaman_oku(blok):
        if blok not in zamanlar:
            ts = hex_tamsayi(blok_basligi(istek, blok).get("timestamp"))
            if ts is None:
                raise PilotHatasi(f"{blok}: blok zaman damgası eksik veya geçersiz")
            zamanlar[blok] = ts
        return zamanlar[blok]

    ilk = ilk_blok_bul(zaman_oku, bas_ts, alt_blok, zincir_sonu + 1)
    sonraki = ilk_blok_bul(zaman_oku, bitis_ts, ilk, zincir_sonu + 1)
    if not ilk < sonraki <= zincir_sonu:
        raise PilotHatasi(f"{gun}: günün tam blok aralığı bulunamadı")
    bilgi = {
        "gun": gun.isoformat(), "ilk_blok": ilk, "son_blok": sonraki - 1,
        "onceki_blok_ts": zaman_oku(ilk - 1), "ilk_blok_ts": zaman_oku(ilk),
        "son_blok_ts": zaman_oku(sonraki - 1), "sonraki_blok_ts": zaman_oku(sonraki),
    }
    if not zaman_sinirlari_gecerli(bilgi, bas_ts, bitis_ts):
        raise PilotHatasi(f"{gun}: UTC gün sınırları bloklarla doğrulanamadı")
    return bilgi


def zaman_sinirlari_gecerli(bilgi, bas_ts, bitis_ts):
    onceki, ilk, son, sonraki = (
        bilgi.get(anahtar) for anahtar in ("onceki_blok_ts", "ilk_blok_ts", "son_blok_ts", "sonraki_blok_ts")
    )
    return (all(type(x) is int for x in (onceki, ilk, son, sonraki))
            and 0 <= onceki < bas_ts <= ilk <= son < bitis_ts <= sonraki)


def parcali_dosyalar(klasor, sira):
    return klasor / f"fee_history_{sira:04d}.json", klasor / f"basliklar_{sira:04d}.jsonl"


def atomik_yaz(yol, yaz, *, degistir=False):
    """Tam dosyayı tek adımda görünür yapar; ham dosyalar için çakışmayı reddeder."""
    gecici = None
    try:
        with NamedTemporaryFile(mode="w", dir=yol.parent, prefix=yol.name + ".",
                                suffix=".tmp", encoding="utf-8", newline="\n", delete=False) as dosya:
            gecici = Path(dosya.name)
            yaz(dosya)
            dosya.flush()
            os.fsync(dosya.fileno())
        if degistir:
            os.replace(gecici, yol)
        else:
            try:
                if os.name == "nt":
                    os.rename(gecici, yol)  # Windows'ta hedef varsa hata verir.
                else:
                    os.link(gecici, yol)  # POSIX rename hedefi ezebildiği için.
            except FileExistsError:
                if not yol.is_file():
                    raise
    finally:
        if gecici is not None:
            gecici.unlink(missing_ok=True)


def json_oku(yol):
    with yol.open(encoding="utf-8") as dosya:
        return json.load(dosya)


def json_yaz(yol, veri, *, degistir=False):
    def yaz(dosya):
        json.dump(veri, dosya, ensure_ascii=False, indent=2)
        dosya.write("\n")

    atomik_yaz(yol, yaz, degistir=degistir)


def gun_bilgisi_oku(yol, gun, ayarlar):
    try:
        bilgi = json_oku(yol)
        ilk, son = bilgi["ilk_blok"], bilgi["son_blok"]
        if (bilgi["gun"] != gun.isoformat() or type(ilk) is not int or type(son) is not int
                or not ayarlar.ikili_arama_alt_blok <= ilk <= son):
            raise ValueError
    except (OSError, ValueError, TypeError, KeyError):
        raise PilotHatasi(f"{gun}: gun_bilgisi.json eksik veya geçersiz") from None
    if bilgi.get("parca_ayarlari") != parca_ayarlari(ayarlar):
        raise PilotHatasi(f"{gun}: kayıtlı parça ayarları yapılandırmayla uyuşmuyor")
    return bilgi


def parca_ayarlari(ayarlar):
    return {"blok_sayisi": ayarlar.blok_sayisi, "yuzdelikler": ayarlar.yuzdelikler,
            "saglayicilar": ayarlar.saglayicilar}


def fee_history_yaz(yol, ilk, son, ayarlar, istek):
    params = [hex(son - ilk + 1), hex(son), ayarlar.yuzdelikler]
    result = istek("eth_feeHistory", params)
    if not isinstance(result, dict):
        raise PilotHatasi(f"{ilk}–{son}: feeHistory sonuç nesnesi alınamadı")
    json_yaz(yol, {
        "istenen_blockCount": params[0], "istenen_newestBlock": params[1],
        "yuzdelikler": params[2], "saglayici": ayarlar.saglayicilar["fee_history"],
        "cekim_zamani_utc": utc_simdi(), "result": result,
    })


def basliklari_yaz(yol, ilk, son, istek):
    def yaz(dosya):
        for blok in range(ilk, son + 1):
            baslik = blok_basligi(istek, blok).copy()
            islemler = baslik.pop("transactions", None)
            if not isinstance(islemler, list):
                raise PilotHatasi(f"{blok}: blok işlem listesi alınamadı")
            # Boyutu azaltmak için işlem hash'leri yerine yalnızca işlem sayısı saklanır.
            baslik["transactions_sayisi"] = len(islemler)
            dosya.write(json.dumps(baslik, ensure_ascii=False) + "\n")

    atomik_yaz(yol, yaz)


def gunu_cek(gun, ayarlar, fee_history, basliklar):
    bas_ts, bitis_ts = kilidi_dogrula(gun, ayarlar.kilit_siniri_utc)
    simdi = time.monotonic()
    istemciler = (fee_history, basliklar)
    ilk_istek_sayisi = sum(rpc.istek_sayisi for rpc in istemciler)
    ilk_tekrar_sayisi = sum(rpc.yeniden_deneme_sayisi for rpc in istemciler)
    klasor = ayarlar.cikti_klasoru / gun.isoformat()
    klasor.mkdir(parents=True, exist_ok=True)

    with (klasor / "istek_kaydi.jsonl").open("a", encoding="utf-8", newline="\n") as kayit:
        fee_istek = partial(fee_history.istek, kayit=kayit)
        baslik_istek = partial(basliklar.istek, kayit=kayit)
        bilgi_yolu = klasor / GUN_BILGISI
        if not bilgi_yolu.is_file():
            bilgi = gun_bilgisi_bul(gun, bas_ts, bitis_ts, ayarlar.ikili_arama_alt_blok, baslik_istek)
            bilgi["parca_ayarlari"] = parca_ayarlari(ayarlar)
            json_yaz(bilgi_yolu, bilgi)
        bilgi = gun_bilgisi_oku(bilgi_yolu, gun, ayarlar)
        if not zaman_sinirlari_gecerli(bilgi, bas_ts, bitis_ts):
            raise PilotHatasi(f"{gun}: kayıtlı UTC gün sınırları geçersiz")

        ilk, son = bilgi["ilk_blok"], bilgi["son_blok"]
        parcalar = list(blok_parcalari(ilk, son, ayarlar.blok_sayisi))
        for sira, (parca_ilk, parca_son) in enumerate(parcalar, 1):
            fee_yolu, baslik_yolu = parcali_dosyalar(klasor, sira)
            if not fee_yolu.is_file():
                fee_history_yaz(fee_yolu, parca_ilk, parca_son, ayarlar, fee_istek)
            if not baslik_yolu.is_file():
                basliklari_yaz(baslik_yolu, parca_ilk, parca_son, baslik_istek)
        if not (klasor / SONRAKI_BASLIK).is_file():
            basliklari_yaz(klasor / SONRAKI_BASLIK, son + 1, son + 1, baslik_istek)

    ozet = {
        "parca_sayisi": len(parcalar), "blok_sayisi": son - ilk + 1,
        "istek_sayisi": sum(rpc.istek_sayisi for rpc in istemciler) - ilk_istek_sayisi,
        "yeniden_deneme_sayisi": sum(rpc.yeniden_deneme_sayisi for rpc in istemciler) - ilk_tekrar_sayisi,
        "sure_sn": round(time.monotonic() - simdi, 3),
    }
    json_yaz(klasor / "cekim_ozeti.json", ozet, degistir=True)
    return ozet


def main(argv: Sequence[str] | None = None) -> int:
    try:
        ayarlar, gunler = cli_ayarlari(__doc__, argv)
        for gun in gunler:
            kilidi_dogrula(gun, ayarlar.kilit_siniri_utc)
        from requests import Session

        env_yolu = Path(__file__).resolve().parents[2] / ".env"
        with Session() as oturum:
            istemciler = {
                rol: RpcIstemcisi(ad, ayarlar.rpc[ad], env_yolu, gonder=oturum.post)
                for rol, ad in ayarlar.saglayicilar.items()
            }
            for gun in gunler:
                ozet = gunu_cek(gun, ayarlar, **istemciler)
                print(f"{gun} | {json.dumps(ozet)}")
    except (PilotHatasi, RpcHatasi) as hata:
        print(hata, file=sys.stderr)
        return 1
    except OSError as hata:
        print(f"Pilot dosya işlemi başarısız ({type(hata).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
