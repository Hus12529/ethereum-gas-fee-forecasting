"""Sözleşme §6: oran tabanlı base fee formülünün çok adımlı göreli hatası (yalnız geliştirme).

Gerçekleşen gas_used_ratio dizisiyle bf_{i+1} = bf_i · (1 + (2 r_i − 1)/8) güncellemesi
k ∈ {25, 75, 250} blok ileri çalıştırılır; tahmin, gerçek base_fee[i+k] ile karşılaştırılır.
Başlangıç blokları sabit adımla seçilir. Log çarpanlar pencere içinde ikili (pairwise) toplanır.

Kullanım: .venv/Scripts/python.exe scripts/cok_adim_hata.py [adim]
"""

import json
import sys
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

KOK = Path(__file__).resolve().parents[1]
BLOKLAR = KOK / "data" / "processed" / "tam" / "gelistirme" / "bloklar.parquet"
ADIMLAR = (25, 75, 250)


def main(argv):
    adim = int(argv[1]) if len(argv) > 1 else 97
    tablo = pq.read_table(BLOKLAR, columns=["blok", "base_fee", "gas_used_ratio"])
    blok = tablo["blok"].to_numpy()
    if np.any(np.diff(blok) != 1):
        raise SystemExit("Blok numaraları ardışık değil")
    bf = tablo["base_fee"].to_numpy().astype(np.float64)
    r = tablo["gas_used_ratio"].to_numpy()
    log_f = np.log1p((2 * r - 1) / 8)
    sonuc = {"blok_sayisi": int(len(bf)), "baslangic_adimi": adim}
    for k in ADIMLAR:
        baslar = np.arange(0, len(bf) - k, adim)
        pencere = np.lib.stride_tricks.sliding_window_view(log_f, k)[baslar]
        tahmin = bf[baslar] * np.exp(pencere.sum(axis=1))
        gercek = bf[baslar + k]
        hata = np.abs(tahmin - gercek) / gercek
        isaretli = (tahmin - gercek) / gercek
        sonuc[f"k{k}"] = {
            "ornek": int(len(baslar)),
            "medyan": float(np.median(hata)),
            "p90": float(np.quantile(hata, 0.9)),
            "p99": float(np.quantile(hata, 0.99)),
            "en_buyuk": float(hata.max()),
            "ortalama_isaretli": float(isaretli.mean()),
        }
    print(json.dumps(sonuc, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(sys.argv)
