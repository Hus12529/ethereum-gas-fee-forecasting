"""Ham tam çekimin blok ve UTC dakika tablolarını üretir.

Dakika tablosu :59 bloğunu içeren tam dakika özetidir. Yalnızca betimleme
içindir ve model girdisi olarak kullanılamaz (veri sözleşmesi §2).
"""

import argparse
import json
import sys
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from fractions import Fraction
from itertools import groupby, islice
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from .kontrol_tam import basliklari_oku, oran_gecerli, slot_farki_gecerli
from .pilot_cek import json_oku
from .rpc import hex_tamsayi
from .tam_cek import (
    DONEMLER, TamAyarlar, TamCekimHatasi, ayarlari_oku as tam_ayarlari_oku,
    donem_parcalari, fee_boyut_sorunlari, parca_yolu, sinirlari_oku, sonraki_yolu,
)
from .zaman_cikar import SLOT_SN, gas_limit_yaklasik, zaman_damgalari


DAKIKA_SN = 60
INT64_UST = 2**63 - 1
YUZDELIKLER = (10, 25, 50, 75, 90)
TIP_ALANLARI = tuple(f"tip_blok_p{p}" for p in YUZDELIKLER)
BLOK_SEMA = pa.schema([
    ("blok", pa.int64()), ("ts", pa.int64()),
    ("base_fee", pa.int64()), ("next_base_fee", pa.int64()),
    ("gas_used_ratio", pa.float64()),
    *((alan, pa.int64()) for alan in TIP_ALANLARI),
    ("blob_base_fee", pa.int64()), ("blob_gas_used_ratio", pa.float64()),
    ("gas_limit", pa.int64()), ("gas_limit_kesin", pa.bool_()),
])
# :59 bloğunu içeren tam dakika özeti yalnız betimleme içindir ve model girdisi olamaz.
DAKIKA_SEMA = pa.schema([
    ("dakika", pa.int64()), ("base_fee_son", pa.int64()), ("base_fee_ortalama", pa.int64()),
    ("base_fee_en_yuksek", pa.int64()), ("base_fee_en_dusuk", pa.int64()),
    ("gas_used_ratio_ortalama", pa.float64()), ("hedef_ustu_blok_payi", pa.float64()),
    *((f"{alan}_{tur}", pa.int64()) for alan in TIP_ALANLARI for tur in ("son", "ortanca")),
    ("blob_base_fee_son", pa.int64()), ("blok_sayisi", pa.int64()), ("bos_dakika", pa.int8()),
])


@dataclass(frozen=True)
class IslemeAyarlari:
    tam: TamAyarlar
    islenmis: Path
    sonuc: Path
    ufuklar: tuple[int, ...]
    bilgi_gecikmesi_sn: int
    bilgi_eski_esik_sn: int
    mekanistik_k: tuple[int, ...]
    test_acik: bool = False  # YAML'daki kilit; test dönemini işleyen fonksiyonlar bunu denetler.

    def donem_saniyeleri(self, donem):
        bas, bit = DONEMLER[donem]
        return self.tam.hedef_ts(bas), self.tam.hedef_ts(bit)


def ayarlari_oku(yol, *, donem=None, kilidi_kontrol_et=False):
    try:
        with yol.open(encoding="utf-8") as dosya:
            veri = yaml.safe_load(dosya)
    except (OSError, yaml.YAMLError):
        raise ValueError("İşleme YAML dosyası okunamadı veya geçersiz") from None
    if not isinstance(veri, dict):
        raise ValueError("İşleme YAML dosyası bir ayar sözlüğü olmalı")
    if kilidi_kontrol_et and donem == "test" and veri.get("test_acik") is not True:
        raise ValueError("Test kilitli. Çalıştırmak için test_acik: true gerekir.")
    eski_esigi = veri.get("bilgi_eski_esik_sn")
    if type(eski_esigi) is not int or eski_esigi < SLOT_SN:
        raise ValueError("bilgi_eski_esik_sn en az 12 olan bir tamsayı olmalı")
    try:
        varsayilan_tam_yolu = Path(__file__).resolve().parents[2] / "config" / "veri_tam.yaml"
        tam_yolu = Path(veri.get("tam_config", varsayilan_tam_yolu))
        test_bas = datetime.fromisoformat(veri["test_baslangic_utc"])
        ufuklar = veri["ufuklar"]
        gecikme = veri["bilgi_gecikmesi_sn"]
        pencereler = veri.get("mekanistik_k", [1, 5, 25, 100])
        ham, islenmis, sonuc = (Path(veri[f"{ad}_klasoru"]) for ad in ("ham", "islenmis", "sonuc"))
        if (test_bas.utcoffset() != timedelta(0) or test_bas.microsecond
                or ufuklar != [5, 15, 50] or any(type(h) is not int for h in ufuklar)
                or type(gecikme) is not int or gecikme < SLOT_SN
                or not isinstance(pencereler, list) or not pencereler
                or any(type(k) is not int or k < 1 for k in pencereler)
                or len(set(pencereler)) != len(pencereler)
                or type(veri.get("test_acik", False)) is not bool):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError("İşleme ayarları eksik veya geçersiz") from None

    tam = replace(tam_ayarlari_oku(tam_yolu), cikti_klasoru=ham)
    if int(test_bas.timestamp()) != tam.hedef_ts("test_ilk_blok"):
        raise ValueError("test_baslangic_utc işleme ayarı tam çekim yapılandırmasıyla uyuşmuyor")
    if tuple(tam.yuzdelikler) != YUZDELIKLER:
        raise ValueError("Tam çekim yüzdelikleri blok şemasıyla uyuşmuyor")
    return IslemeAyarlari(tam, islenmis, sonuc, tuple(ufuklar), gecikme, eski_esigi, tuple(pencereler),
                          veri.get("test_acik", False))


def hex_int64(deger, alan, blok):
    sayi = hex_tamsayi(deger)
    if sayi is None:
        raise ValueError(f"{blok}: {alan} geçerli bir RPC tamsayısı değil")
    if sayi > INT64_UST:
        raise OverflowError(f"{blok}: {alan} int64 sınırını aşıyor")
    return sayi


def blok_parcalarini_oku(tam, sinirlar, donem):
    """Ham parçaların bloklarını doğrular ve her parçayı blok sırasıyla verir."""
    bas, bit = DONEMLER[donem]
    ilk_zaman = sinirlar["komsu_zamanlari"][bas]
    son_zaman = sinirlar["komsu_zamanlari"][bit]
    onceki_ts, onceki_ek = ilk_zaman["onceki_blok_ts"], None
    beklenen = {"fee": set(), "zaman": set()}
    for sira, (ilk, son) in enumerate(donem_parcalari(tam, sinirlar, donem), 1):
        fee_yolu = parca_yolu(tam, donem, "fee", sira)
        zaman_yolu = parca_yolu(tam, donem, "zaman", sira)
        beklenen["fee"].add(fee_yolu)
        beklenen["zaman"].add(zaman_yolu)
        try:
            kayit = json_oku(fee_yolu)
            veri = kayit["result"]
            if (not isinstance(veri, dict) or fee_boyut_sorunlari(veri, ilk, son, len(YUZDELIKLER))
                    or kayit.get("yuzdelikler") != list(YUZDELIKLER)
                    or hex_tamsayi(kayit.get("istenen_blockCount")) != son - ilk + 1
                    or hex_tamsayi(kayit.get("istenen_newestBlock")) != son):
                raise ValueError
        except OSError:
            raise ValueError(f"{fee_yolu.name}: ücret parçası eksik veya okunamadı") from None
        except (TypeError, KeyError, ValueError):
            raise ValueError(
                f"{fee_yolu.name}: feeHistory kapsamı, blok sırası veya dizi boyutu geçersiz"
                " (eksik ya da tekrarlı blok olabilir)"
            ) from None

        basliklar = basliklari_oku(zaman_yolu)
        if not basliklar:
            raise ValueError(f"{zaman_yolu.name}: zaman parçası eksik veya okunamadı")
        zamanlar = zaman_damgalari(ilk, son, basliklar)
        limitler = gas_limit_yaklasik(ilk, son, basliklar)
        if (not slot_farki_gecerli(onceki_ts, zamanlar[ilk])
                or (sira == 1 and zamanlar[ilk] != ilk_zaman["blok_ts"])):
            raise ValueError(f"{ilk}: parça başlangıcının zaman damgası uyuşmuyor")
        onceki_ts = zamanlar[son]
        ucretler = [hex_int64(x, "base_fee" if i <= son - ilk else "next_base_fee", ilk + i)
                    for i, x in enumerate(veri["baseFeePerGas"])]
        if onceki_ek is not None and ucretler[0] != onceki_ek:
            raise ValueError(f"{ilk}: komşu ücret parçalarının base fee değerleri uyuşmuyor")
        onceki_ek = ucretler[-1]
        if not all(ucretler):
            raise ValueError(f"{ilk}: parçada sıfır base fee var")

        satirlar = []
        for i, blok in enumerate(range(ilk, son + 1)):
            oran, blob_oran = veri["gasUsedRatio"][i], veri["blobGasUsedRatio"][i]
            if (not oran_gecerli(oran) or type(blob_oran) not in (int, float)
                    or not 0 <= blob_oran < float("inf")):
                raise ValueError(f"{blok}: geçersiz gas oranı")
            limit, kesin = limitler[blok]
            if limit > INT64_UST:
                raise OverflowError(f"{blok}: gas_limit int64 sınırını aşıyor")
            satirlar.append(dict(
                blok=blok, ts=zamanlar[blok], base_fee=ucretler[i], next_base_fee=ucretler[i + 1],
                gas_used_ratio=oran, blob_gas_used_ratio=blob_oran,
                gas_limit=limit, gas_limit_kesin=kesin,
                blob_base_fee=hex_int64(veri["baseFeePerBlobGas"][i], "blob_base_fee", blok),
                **{alan: hex_int64(x, alan, blok) for alan, x in zip(TIP_ALANLARI, veri["reward"][i])},
            ))
        yield satirlar

    if onceki_ts != son_zaman["onceki_blok_ts"]:
        raise ValueError("Dönemin son bloğunun zaman damgası sınır kaydıyla uyuşmuyor")
    sonraki = basliklari_oku(sonraki_yolu(tam, donem))
    blok = sinirlar[bit]
    if (len(sonraki) != 1 or hex_tamsayi(sonraki[0].get("number")) != blok
            or hex_tamsayi(sonraki[0].get("timestamp")) != son_zaman["blok_ts"]):
        raise ValueError("sonraki.jsonl eksik veya bitiş sınırıyla uyuşmuyor")
    if hex_int64(sonraki[0].get("baseFeePerGas"), "next_base_fee", blok) != onceki_ek:
        raise ValueError("sonraki.jsonl ile dönemin son next_base_fee değeri uyuşmuyor")
    for ad, uzanti in (("fee", "json"), ("zaman", "jsonl")):
        klasor = tam.cikti_klasoru / donem / ad
        if set(klasor.glob(f"{ad}_*.{uzanti}")) - beklenen[ad]:
            raise ValueError(f"{ad}: fazla parça dosyası var (tekrarlı veya dönem dışı)")


def dakika_satiri(dakika, bloklar):
    n = len(bloklar)
    satir = dict(dakika=dakika, blok_sayisi=n, bos_dakika=int(n == 0))
    if not n:
        return satir
    son = bloklar[-1]
    ucretler = [b["base_fee"] for b in bloklar]
    oranlar = [b["gas_used_ratio"] for b in bloklar]
    satir.update(
        base_fee_son=son["base_fee"], base_fee_ortalama=round(Fraction(sum(ucretler), n)),
        base_fee_en_yuksek=max(ucretler), base_fee_en_dusuk=min(ucretler),
        gas_used_ratio_ortalama=sum(oranlar) / n,
        hedef_ustu_blok_payi=sum(x > 0.5 for x in oranlar) / n,
        blob_base_fee_son=son["blob_base_fee"],
    )
    # Çift sayıdaki gözlemin ortancasını tamsayı wei'ye yuvarla.
    for alan in TIP_ALANLARI:
        degerler = sorted(b[alan] for b in bloklar)
        satir[f"{alan}_son"] = son[alan]
        satir[f"{alan}_ortanca"] = round(Fraction(degerler[(n - 1) // 2] + degerler[n // 2], 2))
    return satir


def dakika_satirlari(bloklar, bas_ts, bit_ts):
    """Sınırlara değen bütün UTC dakikalarını boş olanlar dâhil verir."""
    gruplar = groupby(bloklar, lambda b: b["ts"] // DAKIKA_SN * DAKIKA_SN)
    grup = next(gruplar, None)
    for dakika in range(bas_ts // DAKIKA_SN * DAKIKA_SN, bit_ts, DAKIKA_SN):
        if grup is not None and grup[0] == dakika:
            yield dakika_satiri(dakika, list(grup[1]))
            grup = next(gruplar, None)
        else:
            yield dakika_satiri(dakika, [])
    if grup is not None:
        raise ValueError("Dönem dışında blok bulundu")


def isle(ayarlar, donem):
    sinirlar = sinirlari_oku(ayarlar.tam)
    bas, bit = ayarlar.donem_saniyeleri(donem)
    hedef = ayarlar.islenmis / donem
    hedef.mkdir(parents=True, exist_ok=True)
    sayac = dict(blok_satiri=0, dakika_satiri=0, bos_dakika=0, gas_limit_kesin=0)
    with TemporaryDirectory(dir=hedef) as klasor:
        gecici = Path(klasor)
        with (pq.ParquetWriter(gecici / "bloklar.parquet", BLOK_SEMA, write_statistics=False) as blok_yaz,
              pq.ParquetWriter(gecici / "dakikalar.parquet", DAKIKA_SEMA, write_statistics=False) as dakika_yaz):
            def bloklar():
                for parca in blok_parcalarini_oku(ayarlar.tam, sinirlar, donem):
                    if not bas <= parca[0]["ts"] <= parca[-1]["ts"] < bit:
                        raise ValueError("Dönem dışında blok bulundu")
                    blok_yaz.write_table(pa.Table.from_pylist(parca, schema=BLOK_SEMA))
                    sayac["blok_satiri"] += len(parca)
                    sayac["gas_limit_kesin"] += sum(s["gas_limit_kesin"] for s in parca)
                    yield from parca

            dakikalar = dakika_satirlari(bloklar(), bas, bit)
            while satirlar := list(islice(dakikalar, 8192)):
                dakika_yaz.write_table(pa.Table.from_pylist(satirlar, schema=DAKIKA_SEMA))
                sayac["dakika_satiri"] += len(satirlar)
                sayac["bos_dakika"] += sum(s["bos_dakika"] for s in satirlar)
        for ad in ("bloklar.parquet", "dakikalar.parquet"):
            (gecici / ad).replace(hedef / ad)
    return sayac


def cli_ayristir(aciklama, argv):
    parser = argparse.ArgumentParser(description=aciklama)
    parser.add_argument("--config", required=True, type=Path, help="İşleme YAML dosyası")
    parser.add_argument("--donem", required=True, choices=DONEMLER)
    return parser.parse_args(argv)


def main(argv=None):
    args = cli_ayristir(__doc__, argv)
    try:
        sayac = isle(ayarlari_oku(args.config), args.donem)
    except (OSError, ValueError, OverflowError, TamCekimHatasi) as hata:
        print(f"İşleme durdu | {hata}", file=sys.stderr)
        return 1
    print(" | ".join(f"{ad}={sayi}" for ad, sayi in sayac.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
