"""Bağımsız kontrol 1: next_base_fee'yi EIP-1559 kuralından yeniden hesapla (yalnız geliştirme).

isle.py next_base_fee'yi eth_feeHistory dizisinin sonraki öğesinden alır. Burada aynı bloğun
base_fee, gas_used_ratio ve gas_limit değerlerinden protokol kuralıyla yeniden hesaplanır.
gas_used, gasUsedRatio·gas_limit'ten geri çatılır (feeHistory gasUsed vermez).
"""
import json
import sys

import numpy as np
import pyarrow.parquet as pq

yol = sys.argv[1]
b = pq.read_table(yol, columns=["blok", "base_fee", "next_base_fee", "gas_used_ratio",
                                "gas_limit", "gas_limit_kesin"]).to_pandas()
assert (np.diff(b.blok.to_numpy()) == 1).all()

base = [int(x) for x in b.base_fee]
lim = b.gas_limit.to_numpy()
r = b.gas_used_ratio.to_numpy()
used = np.rint(r * lim).astype(np.int64)
hesap = np.empty(len(b), dtype=np.int64)
for i in range(len(b)):
    hedef = int(lim[i]) // 2
    u = int(used[i])
    bf = base[i]
    if u == hedef:
        hesap[i] = bf
    elif u > hedef:
        hesap[i] = bf + max(bf * (u - hedef) // hedef // 8, 1)
    else:
        hesap[i] = bf - bf * (hedef - u) // hedef // 8

veri = b.next_base_fee.to_numpy()
fark = hesap - veri
ardisik = (veri[:-1] == b.base_fee.to_numpy()[1:])
kesin = b.gas_limit_kesin.to_numpy()
goreli = np.abs(fark) / veri
sonuc = {
    "blok_sayisi": int(len(b)),
    "birebir_esit_orani": float((fark == 0).mean()),
    "abs_fark_wei_max": int(np.abs(fark).max()),
    "abs_fark_wei_p999": float(np.quantile(np.abs(fark), 0.999)),
    "abs_fark_1wei_ustu_sayisi": int((np.abs(fark) > 1).sum()),
    "goreli_fark_max": float(goreli.max()),
    "gas_limit_kesin_bloklarda_birebir_orani": float((fark[kesin] == 0).mean()),
    "gas_limit_kesin_blok_sayisi": int(kesin.sum()),
    "next_base_fee_eq_sonraki_base_fee_orani": float(ardisik.mean()),
    "ardisik_uyusmayan": int((~ardisik).sum()),
}
buyuk = np.flatnonzero(np.abs(fark) > 1)[:10]
sonuc["ornek_buyuk_farklar"] = [
    {"blok": int(b.blok[i]), "veri": int(veri[i]), "hesap": int(hesap[i]), "r": float(r[i]),
     "gas_limit": int(lim[i]), "kesin": bool(kesin[i])} for i in buyuk]
print(json.dumps(sonuc, ensure_ascii=False, indent=1))
