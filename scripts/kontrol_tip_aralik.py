"""Aşama 6 bağımsız kontrolü (proje kodu içe aktarılmadan).

Ham işlenmiş tablolardan (bloklar, hedefler) yeniden hesaplar ve Aşama 6 çıktılarıyla karşılaştırır:
1. Tip persistence (`ts ≤ t − 12 sn` son boş olmayan bloğun tip p50'si) ve tip hedefi
   (hedef dakikanın son bloğu; boşsa eksik) — seed 42 ile seçilen satırlarda.
2. Seçilen EWMA denemesi: boş olmayan bloklar üzerinde açık döngüyle EWMA.
3. Persistence aralığı: seçilen 3 haftada eğitim penceresinden `log(y/P)` kuantilleri.
Yalnız geliştirme verisi. Değer yazdırmaz; yalnız uyuşma sayıları ve en büyük farklar.

Kullanım: .venv/Scripts/python.exe scripts/kontrol_tip_aralik.py
"""
from __future__ import annotations

import csv
import math
import sys
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import yaml

KOK = Path(__file__).resolve().parents[1]
ISLENMIS = KOK / "data/processed/tam/gelistirme"
SONUC = KOK / "data/processed/sonuclar/asama6"
GECIKME = 12
GUN = 86400
UFUKLAR = (5, 15, 50)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    tip_ayar = yaml.safe_load((KOK / "config/ayar_tip.yaml").read_text(encoding="utf-8"))
    c = tip_ayar["tip_c_gwei"]
    b = pq.read_table(ISLENMIS / "bloklar.parquet",
                      columns=["ts", "base_fee", "gas_used_ratio", "tip_blok_p50"]).to_pandas()
    ts, bf = b["ts"].to_numpy(), b["base_fee"].to_numpy()
    dolu = b["gas_used_ratio"].to_numpy() > 0
    tip = b["tip_blok_p50"].to_numpy()
    di = np.flatnonzero(dolu)
    rng = np.random.default_rng(42)
    secilen = {r["model"] + "_" + r["ufuk_dk"]: r["deneme"]
               for r in csv.DictReader(open(SONUC / "tip_secilen.csv", encoding="utf-8"))}
    sorun = 0

    # EWMA: her yarı ömür için açık döngü (bir kez)
    ewma_cache: dict[int, np.ndarray] = {}

    def ewma(H: int) -> np.ndarray:
        if H not in ewma_cache:
            a = 1 - 2 ** (-1 / H)
            x = np.log(tip[di] / 1e9 + c)
            s = np.empty_like(x)
            onceki = x[0]
            for k in range(len(x)):
                onceki = x[0] if k == 0 else (1 - a) * onceki + a * x[k]
                s[k] = onceki
            ewma_cache[H] = s
        return ewma_cache[H]

    H_of = {d["id"]: d["yari_omur_blok"] for d in tip_ayar["tip_ewma"]["denemeler"]}
    for h in UFUKLAR:
        pers = pq.read_table(SONUC / f"tip_tahminler/tip-pers_{h}.parquet").to_pandas()
        ew = pq.read_table(SONUC / f"tip_tahminler/tip-EWMA_{h}.parquet").to_pandas()
        if not np.array_equal(pers["t"].to_numpy(), ew["t"].to_numpy()):
            print(f"h={h}: tip-pers ve tip-EWMA t dizileri farklı"); sorun += 1
        sec = rng.choice(len(pers), size=30, replace=False)
        H = H_of[secilen[f"tip-EWMA_{h}"]]
        s = ewma(H)
        uy_son = uy_y = uy_ew = 0
        for r in sec:
            t = int(pers["t"].iat[r]); dk = int(pers["hedef_dakika_bas"].iat[r])
            j = np.searchsorted(ts, t - GECIKME, side="right") - 1
            kd = np.searchsorted(di, j, side="right") - 1          # son dolu blok konumu
            beklenen_son = int(tip[di[kd]]) if kd >= 0 else None
            son = pers["tip_son_wei"].iat[r]
            uy_son += (beklenen_son is None and (son is None or (isinstance(son, float) and math.isnan(son)))) or \
                      (beklenen_son is not None and int(son) == beklenen_son)
            # hedef: [dk, dk+60) içindeki son blok; boşsa eksik
            i1 = np.searchsorted(ts, dk + 60, side="left") - 1
            if i1 >= 0 and ts[i1] >= dk:
                beklenen_y = int(tip[i1]) if dolu[i1] else None
            else:
                beklenen_y = None
            y = pers["y_wei"].iat[r]
            y_bos = y is None or (isinstance(y, float) and math.isnan(y))
            uy_y += (beklenen_y is None and y_bos) or (beklenen_y is not None and not y_bos and int(y) == beklenen_y)
            if kd >= 0:
                beklenen_ew = int(np.rint(max(math.exp(s[kd]) - c, 0) * 1e9))
                uy_ew += int(ew["tahmin_wei"].iat[r]) == beklenen_ew
            else:
                uy_ew += 1
        print(f"h={h}: tip_son {uy_son}/30, hedef {uy_y}/30, EWMA({secilen[f'tip-EWMA_{h}']}, H={H}) {uy_ew}/30")
        sorun += (uy_son < 30) + (uy_y < 30) + (uy_ew < 30)

    # Persistence aralığı
    hd = pq.read_table(ISLENMIS / "hedefler.parquet").to_pandas()
    t_all = hd["t"].to_numpy()
    j_all = np.searchsorted(ts, t_all - GECIKME, side="right") - 1
    P_all = np.where(j_all >= 0, bf[np.maximum(j_all, 0)], 0)
    q = tip_ayar["aralik"]["kuantiller"]
    for h in UFUKLAR:
        ar = pq.read_table(SONUC / f"aralik_tahminler/pers_{h}.parquet").to_pandas()
        haftalar = np.unique((ar["t"].to_numpy() - 4 * GUN) // (7 * GUN) * (7 * GUN) + 4 * GUN)
        y_all = hd[f"hedef_base_fee_{h}"].to_numpy(dtype=float)
        etiket = t_all + 60 * h + GECIKME
        en_buyuk = 0
        kontrol = 0
        for T in rng.choice(haftalar, size=3, replace=False):
            pencere = (t_all >= T - 84 * GUN) & (etiket <= T) & (hd["gecmis_yok"].to_numpy() == 0) \
                      & np.isfinite(y_all) & (y_all > 0) & (P_all > 0)
            z = np.log(y_all[pencere] / P_all[pencere])
            q10, q90 = np.quantile(z, q)
            satir = ar[(ar["t"] >= T) & (ar["t"] < T + 7 * GUN)].head(50)
            for _, r in satir.iterrows():
                P = int(r["P_wei"])
                for sinir, qq in (("alt_wei", q10), ("ust_wei", q90)):
                    beklenen = int(np.rint(P * math.exp(qq)))
                    en_buyuk = max(en_buyuk, abs(int(r[sinir]) - beklenen))
                    kontrol += 1
        print(f"h={h}: persistence aralığı {kontrol} sınır, en büyük fark {en_buyuk} wei")
        sorun += en_buyuk > 1
    print("SONUÇ:", "temiz" if sorun == 0 else f"{sorun} sorun")
    return 0 if sorun == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
