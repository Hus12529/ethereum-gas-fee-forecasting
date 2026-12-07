"""Ethereum ücret geçmişini ve örnek başlıkları iki ayrı UTC dönemi için çeker."""

import argparse
import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path

from .pilot_cek import (
    PilotHatasi, atomik_yaz, blok_basligi, blok_parcalari, fee_history_yaz, ilk_blok_bul,
    json_oku, json_yaz, parca_ayarlari,
)
from .rpc import RpcAyarlari, RpcHatasi, RpcIstemcisi, UyarlanirHiz, hex_tamsayi
from .zaman_cikar import SLOT_SN, ZamanHatasi


MERGE_BLOK = 15537394
DONEMLER = {
    "gelistirme": ("ilk_blok", "test_ilk_blok"),
    "test": ("test_ilk_blok", "bitis_blok"),
}
ZAMAN_ANAHTARLARI = {
    "ilk_blok": "baslangic_utc",
    "test_ilk_blok": "test_baslangic_utc",
    "bitis_blok": "bitis_utc",
}
SAGLAYICI_ROLLERI = {"fee": "fee_history", "zaman": "basliklar"}
SINIRLAR = "sinirlar.json"
SONRAKI = "sonraki.jsonl"


class TamCekimHatasi(RuntimeError):
    """Ücret veya sağlayıcı adresi içermeyen tam çekim hata bilgisi."""

    def __init__(self, mesaj, *, blok=None):
        super().__init__(mesaj)
        self.blok = blok


@dataclass(frozen=True)
class TamAyarlar:
    donem_utc: dict[str, str]
    saglayicilar: dict[str, str]
    yuzdelikler: list[int]
    blok_sayisi: int
    rpc: dict[str, RpcAyarlari]
    uyarlanir_hiz: UyarlanirHiz
    gas_orani_toleransi: float
    formul_goreli_toleransi: float
    cikti_klasoru: Path
    kontrol_klasoru: Path
    ikili_arama_alt_blok: int

    def hedef_ts(self, sinir):
        return int(datetime.fromisoformat(self.donem_utc[ZAMAN_ANAHTARLARI[sinir]]).timestamp())


def ayarlari_oku(yol):
    import yaml

    try:
        with yol.open(encoding="utf-8") as dosya:
            veri = yaml.safe_load(dosya)
        tarihler = [datetime.fromisoformat(veri[alan]) for alan in ZAMAN_ANAHTARLARI.values()]
        if (any(t.utcoffset() != timedelta(0) or t.microsecond for t in tarihler)
                or not tarihler[0] < tarihler[1] < tarihler[2]):
            raise ValueError
        donem_utc = dict(zip(ZAMAN_ANAHTARLARI.values(),
                             (t.isoformat().replace("+00:00", "Z") for t in tarihler)))
        saglayicilar = {rol: veri["saglayicilar"][rol] for rol in SAGLAYICI_ROLLERI.values()}
        yuzdelikler, boyut = veri["yuzdelikler"], veri["blok_sayisi"]
        alt_blok = veri["ikili_arama_alt_blok"]
        if (len(set(saglayicilar.values())) != len(saglayicilar)
                or type(boyut) is not int or not 1 <= boyut <= 1024
                or type(alt_blok) is not int or alt_blok < MERGE_BLOK
                or not isinstance(yuzdelikler, list) or len(yuzdelikler) != 5
                or any(type(x) is not int or not 0 <= x <= 100 for x in yuzdelikler)
                or yuzdelikler != sorted(set(yuzdelikler))):
            raise ValueError
        rpc = {}
        for ad in saglayicilar.values():
            ayar = dict(veri["rpc"])
            ayar["istek_araligi_sn"] = ayar["istek_araligi_sn"][ad]
            rpc[ad] = RpcAyarlari(**ayar)
            if (type(ayar["en_cok_deneme"]) is not int or ayar["en_cok_deneme"] < 1
                    or any(not math.isfinite(x) or x < 0 for x in ayar.values())
                    or ayar["bekleme_carpani"] < 1 or ayar["zaman_asimi_sn"] == 0):
                raise ValueError
        hiz = UyarlanirHiz(**veri["uyarlanir_hiz"])
        if (not 0 < hiz.alt_sinir_sn <= rpc[saglayicilar["fee_history"]].istek_araligi_sn
                <= hiz.ust_sinir_sn or not math.isfinite(hiz.ust_sinir_sn)
                or not 1 < hiz.artis_carpani or not math.isfinite(hiz.artis_carpani)
                or not 0 < hiz.azalis_carpani < 1
                or type(hiz.basari_esigi) is not int or hiz.basari_esigi < 1):
            raise ValueError
        gas_tol = veri["kontrol"]["gas_orani_toleransi"]
        formul_tol = veri["kontrol"]["formul_goreli_toleransi"]
        if not all(type(x) in (float, int) and 0 < x < 1 for x in (gas_tol, formul_tol)):
            raise ValueError
        return TamAyarlar(donem_utc, saglayicilar, yuzdelikler, boyut, rpc, hiz, gas_tol,
                          formul_tol, Path(veri["cikti_klasoru"]), Path(veri["kontrol_klasoru"]), alt_blok)
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError, OverflowError):
        raise TamCekimHatasi("Tam çekim yapılandırması okunamadı veya geçersiz") from None


def donem_parcalari(ayarlar, sinirlar, donem):
    bas, bit = DONEMLER[donem]
    return blok_parcalari(sinirlar[bas], sinirlar[bit] - 1, ayarlar.blok_sayisi)


def parca_yolu(ayarlar, donem, is_adi, sira):
    uzanti = "json" if is_adi == "fee" else "jsonl"
    return ayarlar.cikti_klasoru / donem / is_adi / f"{is_adi}_{sira:05d}.{uzanti}"


def sonraki_yolu(ayarlar, donem):
    return ayarlar.cikti_klasoru / donem / "zaman" / SONRAKI


def sinirlari_dogrula(ayarlar, bilgi):
    try:
        if (bilgi["donem_utc"] != ayarlar.donem_utc
                or bilgi["parca_ayarlari"] != parca_ayarlari(ayarlar)):
            raise TamCekimHatasi("Kayıtlı UTC sınırları veya parça ayarları yapılandırmayla uyuşmuyor")
        ilk, test, bitis = (bilgi[ad] for ad in ZAMAN_ANAHTARLARI)
        if (any(type(x) is not int for x in (ilk, test, bitis))
                or not ayarlar.ikili_arama_alt_blok <= ilk < test < bitis):
            raise ValueError
        komsular = bilgi["komsu_zamanlari"]
        for sinir in ZAMAN_ANAHTARLARI:
            blok = bilgi[sinir]
            onceki, ts = (komsular[sinir][ad] for ad in ("onceki_blok_ts", "blok_ts"))
            if (type(onceki) is not int or type(ts) is not int
                    or not 0 <= onceki < ayarlar.hedef_ts(sinir) <= ts):
                raise TamCekimHatasi("Komşu zaman damgaları UTC sınırını çevrelemiyor", blok=blok)
            fark = ts - onceki
            if blok != MERGE_BLOK and (fark < SLOT_SN or fark % SLOT_SN):
                raise TamCekimHatasi("Sınırdaki komşu blokların zaman farkı slotlara uymuyor", blok=blok)
        for bas, son in DONEMLER.values():
            blok_farki = bilgi[son] - 1 - bilgi[bas]
            zaman_farki = komsular[son]["onceki_blok_ts"] - komsular[bas]["blok_ts"]
            if (zaman_farki < SLOT_SN * blok_farki or zaman_farki % SLOT_SN
                    or (blok_farki == 0 and zaman_farki != 0)):
                raise TamCekimHatasi("Dönem uçlarının zaman farkı slotlara uymuyor", blok=bilgi[son] - 1)
    except (KeyError, TypeError, ValueError):
        raise TamCekimHatasi("Kayıtlı blok sınırları veya komşu zaman damgaları geçersiz") from None


def sinirlari_oku(ayarlar):
    try:
        bilgi = json_oku(ayarlar.cikti_klasoru / SINIRLAR)
    except (OSError, ValueError):
        raise TamCekimHatasi("sinirlar.json okunamadı veya eksik") from None
    sinirlari_dogrula(ayarlar, bilgi)
    return bilgi


def sinirlari_bul(ayarlar, istek):
    alt = ayarlar.ikili_arama_alt_blok
    zincir_sonu = hex_tamsayi(istek("eth_blockNumber", []))
    if zincir_sonu is None or zincir_sonu < alt:
        raise TamCekimHatasi("İkili arama için zincir sonu alınamadı")
    zamanlar = {}

    def zaman_oku(blok):
        if blok not in zamanlar:
            ts = hex_tamsayi(blok_basligi(istek, blok).get("timestamp"))
            if ts is None:
                raise TamCekimHatasi(f"{blok}: başlık zaman damgası eksik veya geçersiz")
            zamanlar[blok] = ts
        return zamanlar[blok]

    if alt == MERGE_BLOK and ayarlar.hedef_ts("ilk_blok") < zaman_oku(alt):
        raise TamCekimHatasi("Başlangıç Merge öncesinde")
    bilgi = {"donem_utc": ayarlar.donem_utc, "parca_ayarlari": parca_ayarlari(ayarlar),
             "komsu_zamanlari": {}}
    for sinir in ZAMAN_ANAHTARLARI:
        blok = ilk_blok_bul(zaman_oku, ayarlar.hedef_ts(sinir), alt, zincir_sonu + 1)
        if blok > zincir_sonu:
            raise TamCekimHatasi("Zincir sonu istenen UTC sınırına ulaşmadı")
        bilgi[sinir] = blok
        bilgi["komsu_zamanlari"][sinir] = {"onceki_blok_ts": zaman_oku(blok - 1),
                                         "blok_ts": zaman_oku(blok)}
        alt = blok
    sinirlari_dogrula(ayarlar, bilgi)
    return bilgi


def fee_boyut_sorunlari(veri, ilk, son, yuzdelik_sayisi):
    n = son - ilk + 1
    sorunlar = set()
    if hex_tamsayi(veri.get("oldestBlock")) != ilk:
        sorunlar.add(ilk)
    boyutlar = {"baseFeePerGas": n + 1, "gasUsedRatio": n, "reward": n,
                "baseFeePerBlobGas": n + 1, "blobGasUsedRatio": n}
    for alan, boyut in boyutlar.items():
        dizi = veri.get(alan)
        if not isinstance(dizi, list) or len(dizi) != boyut:
            sorunlar.add(ilk)
    reward = veri.get("reward")
    if isinstance(reward, list):
        sorunlar.update(ilk + i for i, satir in enumerate(reward[:n])
                        if not isinstance(satir, list) or len(satir) != yuzdelik_sayisi)
    return sorunlar


def fee_parcasi_yaz(yol, ilk, son, ayarlar, istek):
    def tam_istek(method, params):
        veri = istek(method, params)
        if not isinstance(veri, dict) or fee_boyut_sorunlari(veri, ilk, son, len(ayarlar.yuzdelikler)):
            raise TamCekimHatasi(f"{ilk}–{son}: feeHistory blok aralığı veya dizi boyutu geçersiz")
        return veri

    fee_history_yaz(yol, ilk, son, ayarlar, tam_istek)


def zaman_parcasi_yaz(yol, ilk, son, istek):
    basliklar, zamanlar = {}, {}

    def al(blok):
        if blok not in basliklar:
            baslik = blok_basligi(istek, blok).copy()
            islemler = baslik.pop("transactions", None)
            ts = hex_tamsayi(baslik.get("timestamp"))
            if not isinstance(islemler, list) or ts is None:
                raise TamCekimHatasi(f"{blok}: başlık zaman damgası veya işlem listesi geçersiz")
            baslik["transactions_sayisi"] = len(islemler)
            basliklar[blok], zamanlar[blok] = baslik, ts
        return zamanlar[blok]

    def bol(a, b):
        bas_ts = al(a)
        fark = al(b) - bas_ts
        en_kisa = SLOT_SN * (b - a)
        if fark < en_kisa or fark % SLOT_SN:
            raise ZamanHatasi(b, "başlıklar arasındaki zaman farkı slotlara uymuyor")
        if fark != en_kisa and b - a > 1:
            orta = (a + b) // 2
            bol(a, orta)
            bol(orta, b)

    bol(ilk, son)

    def yaz(dosya):
        for blok in sorted(basliklar):
            dosya.write(json.dumps(basliklar[blok], ensure_ascii=False) + "\n")

    atomik_yaz(yol, yaz)


@contextmanager
def rpc_ac(ayarlar, is_adi):
    from requests import Session

    ad = ayarlar.saglayicilar[SAGLAYICI_ROLLERI[is_adi]]
    env_yolu = Path(__file__).resolve().parents[2] / ".env"
    with Session() as oturum:
        yield RpcIstemcisi(ad, ayarlar.rpc[ad], env_yolu, gonder=oturum.post,
                           uyarlanir_hiz=ayarlar.uyarlanir_hiz if is_adi == "fee" else None)


def kayit_ac(ayarlar, is_adi):
    yol = ayarlar.cikti_klasoru / "kayit" / f"{is_adi}_istekleri.jsonl"
    yol.parent.mkdir(parents=True, exist_ok=True)
    return yol.open("a", encoding="utf-8", newline="\n")


def isi_yurut(ayarlar, sinirlar, is_adi, istemci_ac, rpc=None, rpc_baslama=None):
    hedefler = []
    for donem, (_, bit) in DONEMLER.items():
        for sira, (ilk, son) in enumerate(donem_parcalari(ayarlar, sinirlar, donem), 1):
            hedefler.append((parca_yolu(ayarlar, donem, is_adi, sira), ilk, son, True))
        if is_adi == "zaman":
            hedefler.append((sonraki_yolu(ayarlar, donem), sinirlar[bit], sinirlar[bit], False))
    toplam = sum(parca for _, _, _, parca in hedefler)
    eksikler = [hedef for hedef in hedefler if not hedef[0].is_file()]
    tamam = toplam - sum(parca for _, _, _, parca in eksikler)
    yeni = 0
    is_baslama = time.monotonic()
    toplam_baslama = is_baslama if rpc_baslama is None else rpc_baslama
    ilerleme_yolu = ayarlar.cikti_klasoru / f"ilerleme_{is_adi}.json"

    def ilerleme(*, ekrana=False):
        simdi = time.monotonic()
        kalan_dosya = len(eksikler) - yeni
        kalan_sn = (simdi - is_baslama) / yeni * kalan_dosya if yeni else (None if kalan_dosya else 0)
        ozet = {
            "tamamlanan_parca": tamam, "toplam_parca": toplam,
            "istek_sayisi": rpc.istek_sayisi if rpc is not None else 0,
            "yeniden_deneme_sayisi": rpc.yeniden_deneme_sayisi if rpc is not None else 0,
            "gecen_sure_sn": round(simdi - toplam_baslama, 3),
            "tahmini_kalan_sure_sn": round(kalan_sn, 3) if kalan_sn is not None else None,
        }
        json_yaz(ilerleme_yolu, ozet, degistir=True)
        if ekrana:
            print(f"{is_adi} | {tamam}/{toplam} parça | {ozet['istek_sayisi']} istek"
                  f" | {ozet['yeniden_deneme_sayisi']} yeniden deneme", flush=True)

    try:
        if eksikler:
            ilerleme(ekrana=True)
            with ExitStack() as kaynaklar:
                if rpc is None:
                    rpc = kaynaklar.enter_context(istemci_ac(ayarlar, is_adi))
                kayit = kaynaklar.enter_context(kayit_ac(ayarlar, is_adi))
                istek = partial(rpc.istek, kayit=kayit)
                for yol, ilk, son, parca in eksikler:
                    yol.parent.mkdir(parents=True, exist_ok=True)
                    if not yol.is_file():
                        if is_adi == "fee":
                            fee_parcasi_yaz(yol, ilk, son, ayarlar, istek)
                        else:
                            zaman_parcasi_yaz(yol, ilk, son, istek)
                    yeni += 1
                    tamam += parca
                    ilerleme(ekrana=yeni % 25 == 0 and yeni < len(eksikler))
    finally:
        ilerleme(ekrana=True)


def hata_mesaji(hata):
    if isinstance(hata, (TamCekimHatasi, PilotHatasi, RpcHatasi, ZamanHatasi)):
        return str(hata)
    return type(hata).__name__


def tam_cek(ayarlar, is_secimi, *, istemci_ac=rpc_ac):
    isler = ("fee", "zaman") if is_secimi == "hepsi" else (is_secimi,)
    with ExitStack() as kaynaklar:
        ayarlar.cikti_klasoru.mkdir(parents=True, exist_ok=True)
        yol = ayarlar.cikti_klasoru / SINIRLAR
        zaman_rpc, zaman_baslama = None, None
        if not yol.is_file():
            # Ücret işi de ortak UTC sınırları bulunmadan başlayamaz.
            zaman_baslama = time.monotonic()
            zaman_rpc = kaynaklar.enter_context(istemci_ac(ayarlar, "zaman"))
            with kayit_ac(ayarlar, "zaman") as kayit:
                bilgi = sinirlari_bul(ayarlar, partial(zaman_rpc.istek, kayit=kayit))
            json_yaz(yol, bilgi)
        sinirlar = sinirlari_oku(ayarlar)
        hatalar = {}
        with ThreadPoolExecutor(max_workers=len(isler)) as havuz:
            gorevler = {
                ad: havuz.submit(isi_yurut, ayarlar, sinirlar, ad, istemci_ac,
                                 zaman_rpc if ad == "zaman" else None,
                                 zaman_baslama if ad == "zaman" else None)
                for ad in isler
            }
            for ad, gorev in gorevler.items():
                try:
                    gorev.result()
                except Exception as hata:
                    hatalar[ad] = hata_mesaji(hata)
        return hatalar


def main(argv=None, *, istemci_ac=rpc_ac):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path, help="Tam çekim YAML dosyası")
    parser.add_argument("--is", dest="is_secimi", choices=("fee", "zaman", "hepsi"), default="hepsi")
    args = parser.parse_args(argv)
    try:
        ayarlar = ayarlari_oku(args.config)
        hatalar = tam_cek(ayarlar, args.is_secimi, istemci_ac=istemci_ac)
    except Exception as hata:
        print(f"Hazırlık durdu | {hata_mesaji(hata)}", file=sys.stderr)
        return 1
    for ad, mesaj in hatalar.items():
        print(f"{ad} işi durdu | {mesaj}", file=sys.stderr)
    return int(bool(hatalar))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
