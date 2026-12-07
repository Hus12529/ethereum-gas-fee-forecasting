# Ethereum Transaction Fee Forecasting (5 / 15 / 50 minutes) — V1

*Türkçe açıklama aşağıda → [Türkçe](#türkçe)*

A student research project that forecasts the Ethereum L1 transaction fee (base fee + effective priority tip) **5, 15 and 50 minutes ahead**, and compares persistence, a mechanistic EIP-1559 model, statistical models (ARIMA/ETS), machine learning (Ridge, LightGBM) and hybrid "mechanistic forecast + LightGBM correction" models under one pre-registered evaluation protocol.

**Read more:** [V1 research report (Turkish)](reports/V1_arastirma_raporu.md) · [result tables](results/v1/) · [figures](reports/figures/) · [one-page summary](reports/figures/linkedin_pano.png)

## In short

- **Data:** one year of Ethereum mainnet blocks (2025-12-01 → 2026-12-01 UTC, ~2.6 million blocks) collected over public JSON-RPC (`eth_feeHistory` + block headers), stored in wei, evaluated on a 1-minute grid.
- **Design:** walk-forward evaluation with weekly retraining on the last 84 days; inputs use only blocks visible at least 12 seconds before the forecast time (leakage tests for every model); hyper-parameters chosen only on the development period.
- **Locked test:** the final 8 weeks (2026-10-06 → 2026-12-01, 56 days, 80,640 target minutes per horizon) were kept closed until all choices were frozen, then opened **once**.
- **Main metric:** `Skill = 1 − MAE_model / MAE_persistence` on the same forecast times (positive = better than "the last value stays").
- **Uncertainty:** paired moving-block bootstrap (1-day blocks, 10,000 resamples) as the pre-registered method; Diebold–Mariano as a sensitivity check.

## Key results (locked test)

![Skill of each method on the locked test](reports/figures/1_skill_modeller.png)

| Model | 5 min | 15 min | 50 min |
|---|---|---|---|
| Persistence — MAE in gwei | 0.0964 | 0.1918 | 0.3389 |
| EIP-1559 rule (mechanistic A) | 0.031 | 0.014 | 0.003 |
| ARIMA/ETS | 0.000 | 0.003 | 0.006 |
| Ridge | 0.081 | 0.112 | **0.303** |
| LightGBM (ML-saf) | **0.145** | **0.145** | 0.284 |
| Hybrid H0 (EIP-1559 + LightGBM correction) | 0.138 | 0.145 | 0.285 |

*Skill vs. persistence; the first row is persistence's own error.*

- **The pre-registered hybrid hypothesis was not supported.** The hybrid clearly beat persistence and the EIP-1559 rule, but its extra advantage over plain LightGBM could not be shown (Skill difference 5 min: −0.0073, one-sided 95% lower bound −0.0095; 15 min: −0.0005, lower bound −0.0041). "Not shown" does not mean "equivalent".
- LightGBM, the hybrids and Ridge beat persistence and the EIP-1559 rule at all three horizons, in 9 of 9 test weeks. A log-level LightGBM variant (LGB-log) collapsed during an extreme spike week (5-min Skill −0.762).
- The EIP-1559 rule alone and ARIMA/ETS stay very close to persistence.
- Tip forecasting (EWMA) cuts tip error by ~36%; total cost forecasts are 22–30% better than persistence. 80% prediction intervals under-cover during spikes.

Negative results are reported as they are.

## Caveats

- **One extreme week.** From 26 Oct to 1 Nov 2026 the base fee reached 252.8 gwei (the highest value in that week's 84-day training window was 24.0 gwei). About 58–61% (5/15 min) and ~70% (50 min) of the hybrid's gain over persistence comes from this week, and the sign of the 15-min hybrid–LightGBM difference flips only when this week is left out. Highlighting this week is a post-hoc reading; the verdict is defined on the whole test period and does not change.
- **Bootstrap vs. Diebold–Mariano.** For hybrid vs. persistence the bootstrap lower bounds are clearly positive, while DM gives one-sided p = 0.034 (5 min) / 0.044 (15 min), and after Holm correction over the six components none can be announced as "proven" on its own. The two standard errors are almost identical; the gap comes from the right-skewed bootstrap distribution vs. DM's symmetric normal approximation in a 56-day sample where most of the gain sits in one week. The verdict uses the pre-registered bootstrap; DM is reported as sensitivity.
- **One exception to the test lock.** On 2026-12-03, before the test boundary was set, a provider connectivity probe printed and recorded a single base fee value (block 26,330,281, ~2026-11-03, ≈ 0.038 gwei) that later fell inside the test period ([docs/saglayici_karsilastirma.md](docs/saglayici_karsilastirma.md)). Apart from this one value, no test-period value, distribution or chart was seen before the test was opened; no model or setting was chosen based on it.
- **Scope.** One network (Ethereum L1), one year, mostly sub-gwei fees, 206 spike events in the test; no mempool or price data; the economic benefit of timing transactions was not measured (cost results are forecast errors, not savings). The "general comparison of methods" framing was adopted after seeing the test result; the test is not used to crown a "best method".

## Figures

| | |
|---|---|
| ![Weekly consistency](reports/figures/2_haftalik_tutarlilik.png) | ![Extreme spike](reports/figures/3_asiri_sicrama.png) |
| ![Tip forecasting](reports/figures/4_bahsis_tahmini.png) | ![Interval coverage](reports/figures/5_aralik_kapsama.png) |

All figures are drawn from the published tables by `scripts/grafikler_v1.py`; no model is run.

## Architecture

```mermaid
flowchart LR
  RPC["JSON-RPC<br/>eth_feeHistory + headers"] --> FETCH["src/veri<br/>fetch + integrity checks"]
  FETCH --> RAW[("data/raw<br/>read-only")]
  RAW --> PROC["src/veri/isle.py<br/>blocks + UTC minutes"]
  PROC --> TGT["src/hedef.py<br/>targets 5/15/50 min,<br/>t − 12 s info cut"]
  TGT --> FEAT["src/ozellikler.py<br/>features"]
  FEAT --> WF["src/walk_forward.py<br/>weekly retrain, 84-day window"]
  WF --> MOD["src/modeller<br/>persistence, EIP-1559, ARIMA/ETS,<br/>Ridge, LightGBM, hybrids, tip"]
  MOD --> EVAL["src/degerlendirme<br/>MAE, Skill, bootstrap, DM, spikes"]
  EVAL --> OUT[("results")]
```

| Folder | Contents |
|---|---|
| `src/veri/` | data fetching (pilot and full year), rate-limited RPC client, integrity checks, processing |
| `src/modeller/` | baseline and mechanistic models (`temel.py`, `capalar.py`), ARIMA/ETS (`istatistik.py`), Ridge/LightGBM/hybrids (`ogrenen.py`), tip models (`tip.py`) |
| `src/degerlendirme/` | metrics, block bootstrap and DM test, spike detection |
| `src/*_calistir.py`, `src/cekirdek_deney.py`, `src/test_*.py` | stage runners (tuning, validation, ablation, core experiment, locked test) |
| `src/yeniden_uretim.py` | separate reproduction of the locked test (see below) |
| `config/` | all settings (none hard-coded), incl. `dondurma_manifesti.json` (freeze manifest) |
| `results/v1/` | final locked-test tables (CSV/JSON; file guide in [results/README.md](results/README.md)); `results/grafik_verisi/` hourly base fee for figures |
| `reports/` | V1 research report, figures, exploratory (development-period) charts |
| `tests/` | 248 unit tests incl. "no look-ahead" tests for every model |
| `scripts/` | independent re-computation checks (written without importing project code), figure scripts, RPC probes |
| `docs/` | protocol, data contract, feature list, stage summaries, pre-registrations |
| `deneyler/kayit.csv` | experiment log (date, commit, command, data/protocol version, result) |
| `.github/workflows/testler.yml` | GitHub Actions: installs from the lock file on Windows, runs the unit tests and the freeze-manifest check |

## Reproduce

Requires Python 3.11.9 (Windows/PowerShell shown). Data is not included (size); it is re-created from the chain. Program output is in Turkish: on a non-Turkish Windows console set `$env:PYTHONIOENCODING="utf-8"` first.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.lock.txt
python -m unittest discover -s tests -t .
copy .env.example .env   # fill in your own RPC endpoints, then fetch:
python -m src.veri.tam_cek --config config/veri_tam.yaml
python -m src.veri.kontrol_tam --config config/veri_tam.yaml
```

**Reproducing the locked test.** The original runner `src.test_calistir` is kept unchanged; as a safeguard against opening the test twice it requires the `test-oncesi-dondurma` git tag of the original development repository, which this snapshot does not contain. Use the separate reproduction instead:

```powershell
python -m src.yeniden_uretim --config config/isleme.yaml --kuru   # checks only
python -m src.yeniden_uretim --config config/isleme.yaml          # full run
```

It (1) verifies against `config/dondurma_manifesti.json` that every code and settings file used by the test run is behaviourally identical to the frozen version (Python syntax trees without comments/docstrings, YAML values; `test_acik` excluded), (2) rebuilds the processed data from raw blocks in its own folder (`data/processed/yeniden_uretim/`), (3) runs the same nine steps with the same functions, and (4) compares the produced tables with `results/v1/` and writes `karsilastirma.json`. Settings are never changed based on results. The other stages are listed with their exact commands in `deneyler/kayit.csv`.

## Notes

- **Language:** code identifiers and documents are in Turkish; [SOZLUK.md](SOZLUK.md) is a glossary.
- **Commit ids** quoted in documents (e.g. the locked-test run `ef8b6a6`) refer to the original development repository; this public repository starts from a clean V1 snapshot. The model code here is identical in behaviour to the code of that test run (checked by the freeze manifest).
- **AI assistance:** AI coding and review assistants were used during development. Every number reported here comes from the code and data pipeline in this repository; working conversations are not included.
- **Next (V2):** a forward test on data after 2026-12-01 with pre-registered comparisons ([docs/cerceve_eki.md](docs/cerceve_eki.md)).

---

## Türkçe

# Ethereum işlem ücreti tahmini (5 / 15 / 50 dakika) — V1

Ethereum işlem maliyetini (base fee + etkin tip) 5, 15 ve 50 dakika sonrası için tahmin eden bir öğrenci araştırma projesi. Basit tahmin (persistence: "son değer aynen kalır"), EIP-1559 kuralına dayanan mekanistik model, istatistiksel modeller (ARIMA/ETS), makine öğrenmesi (Ridge, LightGBM) ve hibrit modeller ("mekanistik tahmin + LightGBM düzeltmesi") tek bir önceden kayıtlı protokolle karşılaştırılıyor.

**Ayrıntılar:** [V1 araştırma raporu](reports/V1_arastirma_raporu.md) · [sonuç tabloları](results/v1/) · [grafikler](reports/figures/) · [tek sayfalık özet](reports/figures/linkedin_pano.png)

### Nasıl çalışıldı?
- **Veri:** Ethereum ana ağında bir yıllık bloklar (2025-12-01 → 2026-12-01 UTC, ~2,6 milyon blok). Açık JSON-RPC uçlarından `eth_feeHistory` ve blok başlıkları çekildi. Ücretler wei olarak saklandı, değerlendirme dakikalık ızgarada yapıldı.
- **Bölmeler:** 84 gün ısınma, 225 gün doğrulama (ayar ve seçim yalnız burada), son 56 gün **kilitli test**.
- **Eğitim:** her pazartesi son 84 günle yeniden eğitim (walk-forward). Girdiler yalnız tahmin anından en az 12 saniye önce görülebilen bloklardan gelir. Her model için "geleceği görme" (sızıntı) testi var.
- **Dondurma:** ölçütler, eşikler ve başarı kuralı sonuçlardan önce [docs/protokol.md](docs/protokol.md) içinde yazılıp sabitlendi. Test dönemi, bütün seçimler dondurulana kadar kapalı tutuldu; sonra **bir kez** açıldı.
- **Ana ölçüt:** `Skill = 1 − MAE_model / MAE_persistence` (aynı tahmin anları). Belirsizlik: eşlenmiş blok bootstrap (1 günlük bloklar, 10.000 tekrar); DM testi duyarlılık için.
- **Denetim:** üç denetim noktası (D1: değerlendirme düzeni, D2: test öncesi ilk sonuçlar, D3: nihai sonuçlar) → [KURALLAR.md](KURALLAR.md) §1.

### Sonuçlar (kilitli test)
- **Önceden kayıtlı hibrit hipotezi sağlanmadı.** Hibrit H0, persistence'ı ve EIP-1559 kuralını açıkça geçti; ama saf LightGBM'e göre ek üstünlüğü gösterilemedi (Skill farkı 5 dk −0,0073, alt sınır −0,0095; 15 dk −0,0005, alt sınır −0,0041). Bu, "eşdeğer" demek değildir.
- 5 ve 15 dk'da en düşük hata saf LightGBM'de (Skill 0,145 / 0,145), 50 dk'da Ridge'de (0,303).
- LightGBM, hibritler ve Ridge persistence'ı ve EIP-1559 kuralını üç ufukta, 9 haftanın 9'unda geçti. Log düzeyli LightGBM türevi (LGB-log) aşırı sıçrama haftasında çöktü (5 dk Skill −0,762).
- Tek başına EIP-1559 kuralı ve ARIMA/ETS persistence'a çok yakın kaldı.
- Bahşiş (tip) tahmininde EWMA hatayı ~%36 azalttı; toplam maliyet tahmini persistence'tan %22–30 iyi. %80 tahmin aralıkları sıçramalarda hedefin altında kaldı.

### Dikkat edilmesi gerekenler
- **Tek bir aşırı hafta:** 26 Ekim – 1 Kasım 2026'da base fee 252,8 gwei'ye çıktı (o haftanın 84 günlük eğitim penceresindeki en yüksek değer 24,0 gwei). Hibritin persistence'a karşı kazancının 5/15 dk'da ~%58–61'i, 50 dk'da ~%70'i bu haftadan geliyor; 15 dk'daki hibrit–LightGBM farkının işareti yalnız bu hafta çıkarılınca değişiyor. Bu haftayı öne çıkarmak test sonrası bir okumadır; hüküm bütün test dönemi üzerinde tanımlıdır ve değişmez.
- **Bootstrap ile DM farkı:** hibrit–persistence için bootstrap alt sınırları açıkça pozitif; DM testinde tek yönlü p 0,034 (5 dk) / 0,044 (15 dk) ve altı bileşene Holm düzeltmesi uygulanınca hiçbiri tek başına "kanıtlanmış" diye duyurulamıyor. İki yöntemin standart hataları neredeyse aynı; ayrım, sağa çarpık bootstrap dağılımı ile DM'in simetrik normal yaklaşımından geliyor (56 gün, kazancın büyük kısmı tek haftada). Hüküm önceden belirlenen bootstrap ile verildi; DM duyarlılık olarak raporlandı.
- **Test kilidindeki tek istisna:** 2026-12-03'te, test sınırı belirlenmeden önce yapılan bir sağlayıcı bağlantı yoklaması, sonradan test dönemine düşen tek bir base fee değerini (blok 26.330.281, ~2026-11-03, ≈ 0,038 gwei) ekrana yazdı ve kaydetti ([docs/saglayici_karsilastirma.md](docs/saglayici_karsilastirma.md)). Bu değer dışında test açılmadan önce test dönemine ait hiçbir değer, dağılım ya da grafik görülmedi; hiçbir seçim bu değere dayanmaz.
- **Kapsam:** tek ağ (Ethereum L1), tek yıl, çoğunlukla 1 gwei altı ücretler, testte 206 sıçrama olayı; mempool ve fiyat verisi yok; işlem zamanlamasının ekonomik faydası ölçülmedi (maliyet sonuçları tasarruf değil, tahmin hatasıdır). "Yöntemlerin genel karşılaştırması" çerçevesi test sonucu görüldükten sonra benimsendi; testten "en iyi yöntem" seçilmez.

### Mimari ve yeniden üretim
Yukarıdaki şemaya ve klasör tablosuna bakın. Kurulum her zaman kilit dosyasından (`requirements.lock.txt`, Python 3.11.9) yapılır; veri depoda yoktur, zincirden yeniden çekilir (komutlar yukarıda ve [src/veri/README.md](src/veri/README.md)).

**Kilitli testin yeniden üretimi:** özgün test koşucusu (`src.test_calistir`) değiştirilmedi. Testin ikinci kez açılmasını önlemek için özgün depodaki `test-oncesi-dondurma` etiketini arıyor; bu etiket temiz kopyada yok. Bunun yerine ayrı yeniden üretim komutu kullanılır: `python -m src.yeniden_uretim --config config/isleme.yaml` (yalnız denetim için `--kuru`). Komut önce `config/dondurma_manifesti.json` ile test koşusunda kullanılan her kod ve ayar dosyasının dondurulmuş haliyle davranış olarak aynı olduğunu denetler, işlenmiş veriyi ham bloklardan kendi klasöründe yeniden kurar, aynı dokuz adımı aynı fonksiyonlarla çalıştırır ve üretilen tabloları `results/v1/` ile karşılaştırır. Hiçbir ayar sonuca göre değiştirilmez.

### Notlar
- Belgelerde geçen commit kodları (ör. test koşusu `ef8b6a6`) özgün geliştirme deposuna aittir; bu depo temiz bir V1 kopyasıyla başlar. Buradaki model kodu o test koşusunun koduyla davranış olarak aynıdır (dondurma manifestiyle denetlenir).
- Geliştirmede yapay zekâ kodlama ve denetim araçlarından yararlanıldı. Burada raporlanan her sayı bu depodaki kod ve veri hattından üretildi; çalışma konuşmaları depoya dahil değildir.
- "İlk" ya da "hiç yapılmamış" iddiası ve nedensellik dili kullanılmaz.
- **Sırada (V2):** 2026-12-01 sonrası veride, önceden kayıtlı karşılaştırmalarla ileri test → [docs/cerceve_eki.md](docs/cerceve_eki.md).

## Lisans
Kod MIT lisansıyla → [LICENSE](LICENSE).
