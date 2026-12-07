"""Aşama 2 öncesi: küçük bir geliştirme aralığında gerçek hız / hata / kota ölçümü.

- dRPC eth_feeHistory: istekler arası 2,0 / 1,0 / 0,5 sn aralıklarla (her aşamada en çok
  N istek; ilk 429'da o aşama durur).
- Alchemy eth_getBlockByNumber: 0,10 ve 0,07 sn aralıklarla.
Ücret değeri yazdırılmaz ve kaydedilmez; yalnızca sayım, süre, hata. Adres yazdırılmaz.
Kullanım: .venv/Scripts/python.exe scripts/hiz_olcumu.py
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rpc_ornek_yoklama import KOK, Rpc  # noqa: E402

BASLANGIC_BLOK = 24_650_000  # ~2026-03 (geliştirme dönemi; test sınırı 2026-10-06'dan önce)
CU = {"drpc_feeHistory": 15, "alchemy_getBlock": 20}  # belge değerleri (dRPC değeri arama özetinden)


def asama(rpc: Rpc, ad: str, aralik: float, n: int, istek) -> dict:
    sureler, hatalar, t0 = [], [], time.perf_counter()
    for i in range(n):
        s = time.perf_counter()
        try:
            istek(i)
            sureler.append((time.perf_counter() - s) * 1000)
        except RuntimeError as e:
            hatalar.append(str(e)[:12])
            if "429" in str(e):
                break
        kalan = aralik - (time.perf_counter() - s)
        if kalan > 0:
            time.sleep(kalan)
    toplam = time.perf_counter() - t0
    tamam = len(sureler)
    r = {"asama": ad, "aralik_sn": aralik, "istek": tamam + len(hatalar), "basarili": tamam,
         "hata": len(hatalar), "hata_turleri": sorted(set(hatalar)),
         "hiz_istek_sn": round((tamam + len(hatalar)) / toplam, 2),
         "medyan_ms": round(statistics.median(sureler)) if sureler else None}
    print(f"  {ad:28s} aralık {aralik:.2f} sn | {r['istek']} istek, {tamam} başarılı, {len(hatalar)} hata "
          f"{r['hata_turleri']} | {r['hiz_istek_sn']} istek/sn | medyan {r['medyan_ms']} ms")
    return r


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    env = dotenv_values(KOK / ".env")
    alc, drpc = Rpc(env["ETH_RPC_URL"].strip()), Rpc(env["ETH_RPC_URL_2"].strip())
    sonuc = []
    print("dRPC eth_feeHistory (1024 blok/istek):")
    blok = BASLANGIC_BLOK
    for aralik, n in ((2.0, 20), (1.0, 20), (0.5, 20)):
        def fh(i, b0=blok):
            drpc("eth_feeHistory", [hex(1024), hex(b0 + 1024 * (i + 1)), [10, 50, 90]])
        sonuc.append(asama(drpc, "dRPC feeHistory", aralik, n, fh))
        blok += 1024 * 25
        time.sleep(30)  # aşamalar arası sınırın sıfırlanması için
    print("Alchemy eth_getBlockByNumber:")
    for aralik, n in ((0.10, 300), (0.07, 300)):
        def gb(i, b0=blok):
            alc("eth_getBlockByNumber", [hex(b0 + i * 37), False])
        sonuc.append(asama(alc, "Alchemy getBlockByNumber", aralik, n, gb))
        blok += 300 * 37
    cu = {"dRPC": drpc.istek_sayisi * CU["drpc_feeHistory"], "Alchemy": alc.istek_sayisi * CU["alchemy_getBlock"]}
    print(f"Toplam istek: dRPC {drpc.istek_sayisi}, Alchemy {alc.istek_sayisi} | tahmini CU: {cu}")
    cikti = KOK / "data" / "processed" / "olcum" / f"hiz_olcumu_{datetime.now(timezone.utc):%Y%m%dT%H%MZ}.json"
    cikti.parent.mkdir(parents=True, exist_ok=True)
    cikti.write_text(json.dumps({"asamalar": sonuc, "tahmini_cu": cu}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Çıktı: {cikti.relative_to(KOK)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
