"""LightGBM ayar listesini protokol §6'ya göre bir kez üretir.

Yöntem: §6'daki uzayın tam ızgarası, protokolde yazılan sırayla (itertools.product)
kurulur; numpy.random.default_rng(seed) ile yerine koymadan 20 kombinasyon çekilir ve
ÇEKİLİŞ SIRASIYLA yazılır (H0 ve H1 listedeki ilk 10 ayarı dener). Uzay ve seed
config/protokol.yaml'dan değil, protokol metninden birebir alınmıştır; çıktı
config/ayar_lightgbm.yaml'a yazılır ve commit edilir. Tekrar çalıştırmak aynı listeyi verir.

Kullanım: python -m src.ayar_listesi [--cikti config/ayar_lightgbm.yaml] [--kontrol]
"""

import argparse
import itertools
from pathlib import Path

import numpy as np
import yaml

KOK = Path(__file__).resolve().parents[1]
CIKTI = KOK / "config" / "ayar_lightgbm.yaml"
PROTOKOL = KOK / "config" / "protokol.yaml"

# Protokol v2 §6, yazıldığı sırayla.
UZAY = {
    "num_leaves": [15, 31, 63, 127],
    "learning_rate": [0.02, 0.05, 0.1],
    "min_data_in_leaf": [50, 200, 1000],
    "feature_fraction": [0.7, 0.9, 1.0],
    "bagging_fraction": [0.7, 1.0],
    "lambda_l2": [0, 1, 10],
}
KOMBINASYON_SAYISI = 20
HIBRIT_ILK = 10


def ayar_listesi(seed):
    izgara = list(itertools.product(*UZAY.values()))
    secilen = np.random.default_rng(seed).choice(len(izgara), size=KOMBINASYON_SAYISI, replace=False)
    liste = []
    for sira, i in enumerate(secilen.tolist(), start=1):
        ayar = dict(zip(UZAY, izgara[i]))
        liste.append({"id": f"L{sira:02d}", "izgara_sirasi": int(i), **ayar})
    return len(izgara), liste


def belge(seed):
    izgara_boyu, liste = ayar_listesi(seed)
    return {
        "protokol": "protokol-v2 §6",
        "uretim": "python -m src.ayar_listesi (tam ızgara itertools.product sırasıyla; "
                  "numpy default_rng(seed).choice(..., replace=False); çekiliş sırası korunur)",
        "seed": seed,
        "izgara_boyu": izgara_boyu,
        "uzay": UZAY,
        "sabitler": {
            "objective": "l1",
            "num_boost_round_en_cok": 2000,
            "erken_durdurma": "eğitim penceresinin son 7 günü (protokol §3); sabır 100 tur",
            "bagging_freq": "bagging_fraction < 1 ise 1, değilse 0",
            "deterministic": True,
            "num_threads": 4,
            "seed": seed,
        },
        "haklar": {
            "ML-saf": "L01–L20",
            "LGB-log": "L01–L20",
            "H0": f"L01–L{HIBRIT_ILK:02d}",
            "H1": f"L01–L{HIBRIT_ILK:02d}",
        },
        "ayarlar": liste,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cikti", type=Path, default=CIKTI)
    p.add_argument("--kontrol", action="store_true", help="Yazma; dosyanın yeniden üretimle aynı olduğunu doğrula")
    a = p.parse_args(argv)
    seed = yaml.safe_load(PROTOKOL.read_text(encoding="utf-8"))["seed"]
    metin = "# Üretildi: python -m src.ayar_listesi — elle değiştirme (protokol §6).\n" + yaml.safe_dump(
        belge(seed), allow_unicode=True, sort_keys=False)
    if a.kontrol:
        if a.cikti.read_text(encoding="utf-8") != metin:
            raise SystemExit(f"{a.cikti} yeniden üretimle aynı değil")
        print("Ayar listesi yeniden üretimle aynı.")
        return
    a.cikti.write_text(metin, encoding="utf-8")
    print(f"{a.cikti} yazıldı ({KOMBINASYON_SAYISI} ayar).")


if __name__ == "__main__":
    main()
