"""Bağımsız kontrol 2 (Aşama 7 test sürümü): test anlarında girdileri ve çapaları blok geçmişinden yeniden üret.

scripts/kontrol_girdi_yeniden_uret.py'nin kopyası; yalnız dönem ve dosya yolları değişti (geliştirme + test
blokları birleştirilir; tahminler Aşama 7 çıktısından).

Proje kodu (ozellikler.py, capalar.py, hedef.py) içe aktarılmaz; tanımlar docs/protokol.md §4.1, §5
ve docs/ozellikler.md'den yeniden yazıldı. Anlar, sonuçlara bakmadan seed 42 ile doğrulama
dakika ızgarasından çekilir. Yalnız geliştirme verisi okunur.
"""
import json
import math
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

kok = sys.argv[1]
GEC = 12
VERI_BAS = int(datetime(2025, 12, 1, tzinfo=timezone.utc).timestamp())
DOG_BAS = int(datetime(2026, 2, 23, tzinfo=timezone.utc).timestamp())
TEST_BAS = int(datetime(2026, 10, 6, tzinfo=timezone.utc).timestamp())
TEST_BIT = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp())
C = 0.001
GUN = 86400

rng = np.random.default_rng(42)
izgara = np.arange(TEST_BAS, TEST_BIT - 50 * 60, 60)  # hedefleri testte kalan tahmin anları
anlar = np.sort(rng.choice(izgara, size=30, replace=False))
anlar = np.concatenate([[TEST_BAS - 4 * 60], anlar])   # 5 dk hedefi teste düşen ilk satır (geliştirme ve test sınırı)

_bc = ["blok", "ts", "base_fee", "next_base_fee", "gas_used_ratio", "tip_blok_p50"]
b = pd.concat([pq.read_table(f"{kok}/data/processed/tam/{d}/bloklar.parquet", columns=_bc).to_pandas()
               for d in ("gelistirme", "test")]).drop_duplicates("blok").sort_values("ts").reset_index(drop=True)
assert (np.diff(b.blok.to_numpy()) == 1).all()
ts = b.ts.to_numpy()
bf = b.base_fee.to_numpy().astype(float)
r = b.gas_used_ratio.to_numpy()
tip = b.tip_blok_p50.to_numpy().astype(float)
oz = pd.concat([pq.read_table(f"{kok}/data/processed/tam/{d}/ozellikler.parquet").to_pandas()
                for d in ("gelistirme", "test")]).drop_duplicates("t").set_index("t")
hd = pd.concat([pq.read_table(f"{kok}/data/processed/tam/{d}/hedefler.parquet", columns=["t", "bilinen_blok"]).to_pandas()
                for d in ("gelistirme", "test")]).drop_duplicates("t").set_index("t")
tah = {h: pd.read_parquet(f"{kok}/data/processed/sonuclar/asama7/tahminler/H0_{h}.parquet").set_index("t")
       for h in (5, 15, 50)}


def son_indeks(s):
    """ts ≤ s olan son bloğun indeksi."""
    return int(np.searchsorted(ts, s, side="right")) - 1


def pazartesi(t):
    gun = t // GUN
    return (gun - (gun + 3) % 7) * GUN   # 1970-01-01 perşembe → haftagünü = (gun+3)%7


beta_onbellek = {}


def betalar(T):
    if T in beta_onbellek:
        return beta_onbellek[T]
    bas = max(VERI_BAS, T - 84 * GUN)
    if T - bas < 7 * GUN:
        beta_onbellek[T] = [0.0] * 4
        return beta_onbellek[T]
    i0 = int(np.searchsorted(ts, bas, side="left"))
    i1 = son_indeks(T - GEC)
    x = r[i0:i1 + 1] - 0.5
    sonuc = []
    for j in range(1, 5):
        pay = float(np.dot(x[:-j], x[j:]))
        payda = float(np.dot(x[:-j], x[:-j]))
        sonuc.append(pay / payda if payda else 0.0)
    beta_onbellek[T] = sonuc
    return sonuc


def oynaklik(n, k, w):
    i0 = int(np.searchsorted(ts, k - w, side="right"))   # (k−w, k] içindeki ilk blok
    lb = np.log(bf[i0:n + 1] / 1e9)
    d = np.diff(lb)
    return float(np.std(d)) if d.size >= 2 else float("nan")


def tip_medyan(n, k, w):
    i0 = int(np.searchsorted(ts, k - w, side="right"))
    sec = slice(i0, n + 1)
    dolu = r[sec] > 0
    v = tip[sec][dolu]
    return math.log(float(np.median(v)) / 1e9 + C) if v.size else float("nan")


satirlar = []
for t in anlar:
    t = int(t)
    k = t - GEC
    n = son_indeks(k)
    assert ts[n] <= k and (n + 1 >= len(ts) or ts[n + 1] > k)
    P = bf[n]
    A = float(b.next_base_fee[n])
    T = pazartesi(t)
    be = betalar(T)
    rn = r[n]
    carpim = 1.0
    for j in range(4):
        rh = min(max(0.5 + be[j] * (rn - 0.5), 0.0), 1.0)
        carpim *= 1 + (2 * rh - 1) / 8
    M = A * carpim
    dolu_n = n
    while r[dolu_n] <= 0:
        dolu_n -= 1
    son25 = r[n - 24:n + 1] - 0.5
    beklenen = {
        "log_P": math.log(P / 1e9),
        "log_A_P": math.log(A / P),
        "log_Mh_P_5": math.log(M / P),
        "log_degisim_1dk": math.log(P / bf[son_indeks(k - 60)]),
        "log_degisim_5dk": math.log(P / bf[son_indeks(k - 300)]),
        "log_degisim_30dk": math.log(P / bf[son_indeks(k - 1800)]),
        "oynaklik_5dk": oynaklik(n, k, 300),
        "oynaklik_30dk": oynaklik(n, k, 1800),
        "log_tip_son": math.log(tip[dolu_n] / 1e9 + C),
        "log_tip_med_1dk": tip_medyan(n, k, 60),
        "log_tip_med_5dk": tip_medyan(n, k, 300),
        **{f"dol_sapma_{j}": r[n - j] - 0.5 for j in range(5)},
        "dol_sapma_ort25": float(son25.mean()),
        "bilgi_yasi_sn": t - ts[n],
    }
    for h in (5, 15, 50):
        hb = t + (h - 1) * 60
        g = datetime.fromtimestamp(hb, tz=timezone.utc)
        beklenen[f"hedef_saat_{h}"] = g.hour
        beklenen[f"hedef_haftagunu_{h}"] = g.weekday()
    satir = oz.loc[t]
    farklar = {}
    for ad, deger in beklenen.items():
        v = float(satir[ad])
        if math.isnan(deger) and math.isnan(v):
            continue
        farklar[ad] = abs(v - deger)
    # log_Mh_P ufuklar arasında aynı olmalı (protokol v2 §4.1)
    farklar["log_Mh_P_15_vs_5"] = abs(float(satir["log_Mh_P_15"]) - float(satir["log_Mh_P_5"]))
    farklar["log_Mh_P_50_vs_5"] = abs(float(satir["log_Mh_P_50"]) - float(satir["log_Mh_P_5"]))
    # bilinen blok ve P_wei / hedef zamanlaması
    farklar["bilinen_blok"] = abs(int(hd.loc[t, "bilinen_blok"]) - int(b.blok[n]))
    for h in (5, 15, 50):
        if t in tah[h].index:
            row = tah[h].loc[t]
            farklar[f"P_wei_{h}"] = abs(int(row.P_wei) - int(b.base_fee[n]))
            farklar[f"hedef_dk_{h}"] = abs(int(row.hedef_dakika_bas) - (t + (h - 1) * 60))
            # hedef: hedef dakikasının son bloğunun base fee'si (dakika sonu)
            j = son_indeks(t + h * 60 - 1)
            farklar[f"y_wei_{h}"] = abs(int(row.y_wei) - int(b.base_fee[j])) if ts[j] >= t + (h - 1) * 60 else -1
    satirlar.append({"t": t, "T": T, "en_buyuk_fark": max(farklar.values()),
                     "en_buyuk_fark_ad": max(farklar, key=farklar.get), **farklar})

df = pd.DataFrame(satirlar)
ozet = {
    "an_sayisi": len(df),
    "en_buyuk_fark_genel": float(df.en_buyuk_fark.max()),
    "sutun_bazinda_max": {c: float(df[c].max()) for c in df.columns
                          if c not in ("t", "T", "en_buyuk_fark", "en_buyuk_fark_ad")},
    "hafta_sayisi": int(df["T"].nunique()),
}
df.to_csv(sys.argv[2], index=False)
print(json.dumps(ozet, ensure_ascii=False, indent=1))
