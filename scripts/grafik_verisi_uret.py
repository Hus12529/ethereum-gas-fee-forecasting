"""Grafikler için küçük, toplulaştırılmış veri dosyası üretir.

İşlenmiş dakika tablolarından (data/processed/tam/{gelistirme,test}/dakikalar.parquet) saatlik
base fee özetini çıkarır: her UTC saati için dakika sonu base fee'nin medyanı ve en yüksek değeri
(gwei). Çıktı `results/grafik_verisi/saatlik_base_fee.csv` (yaklaşık 8.800 satır).

Kullanım: python scripts/grafik_verisi_uret.py [islenmis_klasoru]
"""
import csv
import sys
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

KOK = Path(__file__).resolve().parents[1]
GWEI = 1e9
SAAT = 3600


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    islenmis = Path(argv[0]) if argv else KOK / "data" / "processed" / "tam"
    satirlar = []
    for donem in ("gelistirme", "test"):
        tablo = pq.read_table(islenmis / donem / "dakikalar.parquet", columns=["dakika", "base_fee_son"])
        dakika = tablo["dakika"].to_numpy()
        ucret = tablo["base_fee_son"].to_numpy(zero_copy_only=False).astype(np.float64)
        gecerli = ~np.isnan(ucret)
        dakika, ucret = dakika[gecerli], ucret[gecerli]
        saat = dakika - dakika % SAAT
        sinirlar = np.flatnonzero(np.diff(saat)) + 1
        for parca_saat, parca in zip(np.split(saat, sinirlar), np.split(ucret, sinirlar)):
            satirlar.append((int(parca_saat[0]), donem, float(np.median(parca)) / GWEI,
                             float(parca.max()) / GWEI, len(parca)))
    hedef = KOK / "results" / "grafik_verisi"
    hedef.mkdir(parents=True, exist_ok=True)
    with (hedef / "saatlik_base_fee.csv").open("w", encoding="utf-8", newline="") as dosya:
        yazici = csv.writer(dosya, lineterminator="\n")
        yazici.writerow(["saat_utc_unix", "donem", "medyan_gwei", "en_yuksek_gwei", "dakika_sayisi"])
        for s in satirlar:
            yazici.writerow([s[0], s[1], f"{s[2]:.6f}", f"{s[3]:.6f}", s[4]])
    print(f"{len(satirlar)} saat yazıldı: {hedef / 'saatlik_base_fee.csv'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
