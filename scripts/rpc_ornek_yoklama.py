"""Aşama 1 ön yoklama: farklı tarihlerden küçük eth_feeHistory örnekleri.

Amaç: sağlayıcının ne kadar eski bloklara veri verdiğini, bir istekte en çok
kaç blok döndürdüğünü ve dönen değerlerin tutarlılığını görmek.

Güvenlik: .env içeriği yazdırılmaz; hata mesajlarından adres silinir.
Test kilidi (KURALLAR §3): KILIT_SINIRI'ndan sonraki bloklar için ücret değeri
GÖSTERİLMEZ ve diske YAZILMAZ; yalnızca sayım/bütünlük bilgisi verilir.

Kullanım: .venv/Scripts/python.exe scripts/rpc_ornek_yoklama.py [ENV_DEGISKENI]
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests
from dotenv import dotenv_values

KOK = Path(__file__).resolve().parents[1]
GWEI = 10**9
LONDON_BLOGU = 12_965_000  # EIP-1559'un başladığı blok (2021-08-05)

# Test dönemi Aşama 2'de kesinleşecek (veri çekim tarihinden önceki ~8 hafta).
# Temkinli olmak için bugünden ~10 hafta öncesini sınır alıyoruz.
KILIT_SINIRI = datetime(2026, 9, 24, tzinfo=timezone.utc)

ORNEK_TARIHLER = [  # (etiket, UTC zaman)
    ("London sonrası ilk gün", "2021-08-06T00:00:00"),
    ("Merge öncesi", "2022-06-01T00:00:00"),
    ("Merge sonrası", "2022-09-16T00:00:00"),
    ("2023 ortası", "2023-06-01T00:00:00"),
    ("Dencun sonrası", "2024-03-14T00:00:00"),
    ("Hareketli gün (10 Eki 2025)", "2025-10-10T18:00:00"),
    ("2026 ortası", "2026-06-01T00:00:00"),
]
BLOK_SAYISI = 1024
YUZDELIKLER = [10, 50, 90]


class Rpc:
    def __init__(self, url: str):
        self.url = url
        self.oturum = requests.Session()
        self.istek_sayisi = 0

    def __call__(self, method: str, params: list):
        self.istek_sayisi += 1
        try:
            r = self.oturum.post(self.url, json={"jsonrpc": "2.0", "id": 1,
                                                 "method": method, "params": params}, timeout=30)
        except requests.RequestException as e:
            raise RuntimeError(f"ağ hatası ({type(e).__name__})") from None
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:150].replace(self.url, '<URL>')}")
        veri = r.json()
        if "error" in veri:
            h = veri["error"]
            raise RuntimeError(f"RPC hatası {h.get('code')}: {str(h.get('message'))[:200].replace(self.url, '<URL>')}")
        return veri["result"]

    def blok(self, n: int) -> dict:
        return self("eth_getBlockByNumber", [hex(n), False])


def utc(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def zamana_gore_blok(rpc: Rpc, hedef_ts: int, son: int) -> int:
    """Zaman damgası hedef_ts'ye eşit ya da ondan sonraki ilk blok (ikili arama)."""
    alt, ust = LONDON_BLOGU - 500_000, son
    while alt < ust:
        orta = (alt + ust) // 2
        if int(rpc.blok(orta)["timestamp"], 16) < hedef_ts:
            alt = orta + 1
        else:
            ust = orta
    return alt


def sonraki_base_fee(bf: int, gas_used: int, gas_limit: int) -> int:
    """EIP-1559 formülü (elastisite 2, değişim paydası 8)."""
    hedef = gas_limit // 2
    if gas_used == hedef:
        return bf
    if gas_used > hedef:
        return bf + max(bf * (gas_used - hedef) // hedef // 8, 1)
    return bf - bf * (hedef - gas_used) // hedef // 8


def ornek_al(rpc: Rpc, etiket: str, baslangic: int, kayit: list) -> None:
    en_yeni = baslangic + BLOK_SAYISI - 1
    bas_ts = int(rpc.blok(baslangic)["timestamp"], 16)
    kilitli = datetime.fromtimestamp(bas_ts, timezone.utc) >= KILIT_SINIRI
    print(f"\n-- {etiket}: bloklar {baslangic}–{en_yeni} (başlangıç {utc(bas_ts)} UTC)"
          + ("  [TEST KİLİDİ: değerler gizli]" if kilitli else ""))
    t0 = time.perf_counter()
    fh = rpc("eth_feeHistory", [hex(BLOK_SAYISI), hex(en_yeni), YUZDELIKLER])
    sure = time.perf_counter() - t0

    eski = int(fh["oldestBlock"], 16)
    n_bf, n_gur, n_rw = len(fh["baseFeePerGas"]), len(fh["gasUsedRatio"]), len(fh.get("reward") or [])
    beklenen = (BLOK_SAYISI + 1, BLOK_SAYISI, BLOK_SAYISI)
    tamam = (eski == baslangic) and (n_bf, n_gur, n_rw) == beklenen
    print(f"   yanıt {sure*1000:.0f} ms | oldestBlock={eski} | baseFee {n_bf}, gasUsedRatio {n_gur}, "
          f"reward {n_rw} → {'eksiksiz ✓' if tamam else 'BEKLENENDEN FARKLI ✗'}")

    # Tutarlılık: feeHistory baseFee == blok başlığı; son eleman == EIP-1559 formülü
    kontroller = []
    for i in (0, BLOK_SAYISI // 2, BLOK_SAYISI - 1):
        b = rpc.blok(baslangic + i)
        kontroller.append(int(b["baseFeePerGas"], 16) == int(fh["baseFeePerGas"][i], 16))
    son = rpc.blok(en_yeni)
    hesap = sonraki_base_fee(int(son["baseFeePerGas"], 16), int(son["gasUsed"], 16), int(son["gasLimit"], 16))
    formul_ok = hesap == int(fh["baseFeePerGas"][-1], 16)
    sonraki = rpc.blok(en_yeni + 1)
    gercek_ok = int(sonraki["baseFeePerGas"], 16) == int(fh["baseFeePerGas"][-1], 16)
    print(f"   başlıkla eşleşme {sum(kontroller)}/3 | fazladan son değer = formül: "
          f"{'✓' if formul_ok else '✗'} | = gerçek sonraki blok: {'✓' if gercek_ok else '✗'}")

    son_ts = int(son["timestamp"], 16)
    ort_aralik = (son_ts - bas_ts) / (BLOK_SAYISI - 1)
    print(f"   bitiş {utc(son_ts)} UTC | ortalama blok aralığı {ort_aralik:.2f} sn")

    ozet = {"etiket": etiket, "baslangic": baslangic, "oldestBlock": eski, "eksiksiz": tamam,
            "baslik_eslesme": sum(kontroller), "formul_ok": formul_ok, "gercek_ok": gercek_ok,
            "ort_blok_araligi_sn": round(ort_aralik, 3), "baslangic_utc": utc(bas_ts),
            "kilitli": kilitli}
    if not kilitli:
        bf = [int(x, 16) / GWEI for x in fh["baseFeePerGas"][:-1]]
        p50 = [int(r[1], 16) / GWEI for r in fh["reward"]]
        print(f"   base fee (gwei): medyan {statistics.median(bf):.3f}, min {min(bf):.3f}, maks {max(bf):.3f}"
              f" | tip_blok_p50 medyan {statistics.median(p50):.3f} gwei"
              f" | doluluk ort. {statistics.mean(fh['gasUsedRatio']):.2f}")
        ozet["ham_yanit"] = fh
    kayit.append(ozet)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ad = sys.argv[1] if len(sys.argv) > 1 else "ETH_RPC_URL"
    url = (dotenv_values(KOK / ".env").get(ad) or "").strip()
    if not url:
        print(f"{ad} boş; çıkılıyor.")
        return 1
    rpc = Rpc(url)
    host = urlsplit(url).hostname
    print(f"Sağlayıcı: {host} ({ad})")
    son = int(rpc("eth_blockNumber", []), 16)
    print(f"Son blok: {son}")

    kayit: list = []
    hatalar = 0
    for etiket, zaman in ORNEK_TARIHLER:
        ts = int(datetime.fromisoformat(zaman).replace(tzinfo=timezone.utc).timestamp())
        try:
            ornek_al(rpc, etiket, zamana_gore_blok(rpc, ts, son), kayit)
        except RuntimeError as e:
            hatalar += 1
            print(f"\n-- {etiket}: BAŞARISIZ → {e}")
            kayit.append({"etiket": etiket, "hata": str(e)})

    # Yakın tarih: yalnızca bütünlük (değerler gizli)
    try:
        ornek_al(rpc, "Yakın tarih (son ~1024 blok)", son - BLOK_SAYISI - 1, kayit)
    except RuntimeError as e:
        hatalar += 1
        print(f"\n-- Yakın tarih: BAŞARISIZ → {e}")

    print("\n== Sınır denemeleri ==")
    for adet in (1025, 2048):
        try:
            fh = rpc("eth_feeHistory", [hex(adet), hex(20_000_000), [50]])
            print(f"   blockCount={adet}: {len(fh['gasUsedRatio'])} blok döndü")
        except RuntimeError as e:
            print(f"   blockCount={adet}: reddedildi → {e}")
    try:
        fh = rpc("eth_feeHistory", [hex(10), hex(LONDON_BLOGU - 100), [50]])
        print(f"   London öncesi (blok {LONDON_BLOGU-100}): base fee değerleri "
              f"{sorted(set(fh['baseFeePerGas']))[:3]} ...")
    except RuntimeError as e:
        print(f"   London öncesi: reddedildi → {e}")

    cikti_klasoru = KOK / "data" / "raw" / "yoklama"
    cikti_klasoru.mkdir(parents=True, exist_ok=True)
    cikti = cikti_klasoru / f"feehistory_yoklama_{datetime.now(timezone.utc):%Y%m%dT%H%MZ}.json"
    cikti.write_text(json.dumps({"saglayici_host": host, "son_blok": son, "kilit_siniri": KILIT_SINIRI.isoformat(),
                                 "ornekler": kayit}, ensure_ascii=False), encoding="utf-8")
    print(f"\nHam yanıtlar (kilitsiz örnekler): {cikti.relative_to(KOK)}")
    print(f"Toplam istek: {rpc.istek_sayisi} | başarısız örnek: {hatalar}")
    return 0 if hatalar == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
