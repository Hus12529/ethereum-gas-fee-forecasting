# Sonuç tabloları

## `v1/` — kilitli test (2026-10-06 → 2026-12-01, 56 gün)
Kilitli test koşusunun (özgün depoda commit `ef8b6a6`, 2026-12-06 23:08–23:17 UTC) çıktıları, değiştirilmeden. Tahmin dosyaları (parquet) boyut nedeniyle dahil değil.

| Dosya | İçerik |
|---|---|
| `basari_hukmu.json` | Ön kayıtlı başarı ölçütünün (protokol §9) hükmü ve açık kalan bileşenler |
| `uclu_karsilastirma.csv` | Bütün base fee modelleri: MAE, RMSE, Skill; tümü / sakin / sıçrama / henüz başlamamış sıçrama |
| `bootstrap.csv` | ΔS, gwei farkı, bootstrap alt sınırı (1/2/3 günlük bloklar), DM istatistiği ve p değeri |
| `haftalik_farklar.csv` | Haftalık eşlenmiş farklar (ΔS ve gwei) |
| `hafta_disarida.csv` | Sırayla bir haftayı dışarıda bırakma |
| `test_sonuclari.csv`, `test_sonuclari_arima_ets.csv` | Öğrenen modeller ve ARIMA/ETS: seçilen ayar, MAE, Skill, eğitim ve yedek sayıları |
| `ablasyon.csv`, `ablasyon_takvim.csv` | Takvim değişkenlerinin katkısı (ML-saf, A+B ve A+B+C) |
| `yon_dogrulugu.csv` | Artış / yatay / azalış yön doğruluğu (±%5 bant) |
| `tip.csv` | Bahşiş modelleri: persistence, EWMA, LightGBM |
| `maliyet.csv` | Toplam maliyet (base fee + bahşiş), gas senaryoları |
| `aralik.csv` | %80 tahmin aralıkları: kapsama oranı ve genişlik |
| `betalar_test.csv`, `arima_ets_parametreler.csv` | Haftalık çapa katsayıları ve ARIMA/ETS parametreleri |
| `ozet.json`, `kosu_ozeti.json` | Satır sayıları, yedek sayıları; koşunun adımları ve zamanları |

Birimler: `_wei` ile biten sütunlar wei, `_gwei` ile bitenler gwei. Skill = 1 − MAE_model / MAE_persistence. Bu tablolar `python -m src.yeniden_uretim` ile yeniden üretilip karşılaştırılabilir.

## `grafik_verisi/`
`saatlik_base_fee.csv`: her UTC saati için dakika sonu base fee'nin medyanı ve en yüksek değeri (gwei), bir yıl. `scripts/grafik_verisi_uret.py` ile işlenmiş veriden üretildi; grafikler (`scripts/grafikler_v1.py`) bunu kullanır.
