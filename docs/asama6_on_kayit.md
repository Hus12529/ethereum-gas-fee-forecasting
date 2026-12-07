# Aşama 6 ön kaydı: bahşiş (tip) modelleri, maliyet senaryoları, tahmin aralıkları

> **Tarih:** 2026-12-06 (UTC) · **Durum:** **onaylandı** (proje sahibi, 2026-12-06). İlk tip denemesinden önce commit edildi; etiket `protokol-v3` ile aynı commit.
> **Neden?** D2 önerisi 5 ve protokol v2 §4.3, §6: tip hedef ölçeği, adaylar ve deneme bütçesi **ilk tip denemesinden önce** yazılır. Aralık ve maliyet hesabının ayrıntıları da sonuçlardan önce sabitlenir.
> **Şimdiye kadar görülen tip bilgisi (yalnız geliştirme):** keşif özeti (`docs/eda_ozeti.md`): tip p50 ortancası 0,012 gwei, %99 dilimi 1,2 gwei, tek yüksek bahşişli işlemin belirlediği aykırı bloklar (3.700–13.500 gwei); tip persistence MAE ~0,35 gwei, RMSE ~25 gwei (Aşama 2). Hiçbir tip modeli denenmedi. Kilitli teste bakılmadı.
> **Protokolü değiştirmez;** protokolün açık bıraktığı ayrıntıları doldurur. Protokol metnindeki zamanlama ifadesi protokol v3'te netleştirildi (`docs/protokol_v3_taslak.md`).

## 1. Tip hedefi ve ölçüt (protokol v2 §4.3, §7, §8 aynen)
- Hedef: `hedef_tip_blok_p50_h` (wei), h ∈ {5, 15, 50}. Geçerli küme: §7 + v2 tip koşulu (en az bir boş olmayan bilinen blok). Boş hedef blok ya da boş hedef dakika eksik sayılır (sözleşme v0.2).
- Ana ölçüt: tip Skill_h = 1 − MAE_model / MAE_tip-persistence (gwei, aynı anlar). İkincil: MAE, RMSE (aykırılara çok duyarlı olduğu ayrıca yazılır). Yön doğruluğu tip için yok (v2).
- Yedek: geçersiz tahmin (NaN, sonsuz, < 0, taşma) → tip persistence, sayılır. 0 geçerli bir tahmindir.
- Alt kümeler: tümü / sakin / sıçrama (protokol §11'in base fee sıçrama tanımıyla aynı dakikalar).

## 2. Modeller ve bütçe (her ufuk için; protokol §6 "en çok 20 deneme")
| Model | Tanım | Denemeler |
|---|---|---|
| **Tip persistence** (referans) | bilinen son boş olmayan bloğun `tip_blok_p50` değeri (§4.3) | 0 |
| **Tip EWMA** | `ts ≤ t − 12 sn` boş olmayan blokların `log(tip_blok_p50 + c)` değerlerinin üstel ağırlıklı ortalaması (yarı ömür blok sayısı H); tahmin `exp(EWMA) − c`, 0'ın altı 0'a, wei'ye yuvarlanır. c = 0,001 gwei (§5 ile aynı). Öğrenme yok; ortalama veri başından sürekli güncellenir | 5: H ∈ {3, 10, 30, 100, 300} blok |
| **Tip LightGBM** | özellikler protokol §5 ana kümesi (A, A-tip, B, C; ML-saf ile aynı); walk-forward, pencere, erken durdurma, seed protokol §2–3 ve §6 ile aynı; amaç L1. İki hedef ölçeği: **(a)** `log(y + c) − log(tip_son + c)`, tahmin `(tip_son + c)·exp(ŷ) − c`; **(b)** `y` (gwei, ham). Ayar listesi `config/ayar_lightgbm.yaml`'ın ilk 10 satırı (L01–L10) | 20: 2 ölçek × L01–L10 |

- **Seçim:** her model ve ufuk için ayar dönemi (doğrulamanın ilk 8 haftası) tip gwei-MAE'si en düşük deneme; eşitlikte küçük kimlik (EWMA'da küçük H, LightGBM'de önce ölçek a, sonra küçük L). Seçilen deneme 225 günün tamamında çalıştırılır.
- **Neden bu adaylar?** Keşif özeti aykırı değerlerin RMSE'yi şişirdiğini gösterdi; L1 kaybı ve log ölçek aykırıya dayanıklıdır. Ham ölçek (b), log dönüşümünün MAE açısından zararlı olup olmadığını görmek için tek karşı adaydır. EWMA, yol haritasındaki basit istatistiksel adaydır.
- Tip için hibrit yok (§4.3). Tip için tahmin aralığı protokolde tanımlı değil; bu aşamada raporlanmaz.

## 3. Toplam maliyet senaryoları (yol haritası Aşama 6; sözleşme v0.2 "tanımlı senaryo")
- Senaryolar: **21.000 gas** (ETH transferi), **65.000 gas** (ERC-20 transferi, yaklaşık), **150.000 gas** (basit swap, yaklaşık). Bunlar tanımlı senaryolardır, "tipik işlem" iddiası değildir.
- Gerçek maliyet `G · (hedef_base_fee_h + hedef_tip_blok_p50_h) / 10¹⁸` ETH; tahmin aynı formülle tahminlerden. Yalnız iki hedefin de geçerli olduğu anlar.
- Karşılaştırılan çiftler (base fee + tip): (P + tip persistence) referans; (H0 + seçilen tip modeli); (ML-saf + seçilen tip modeli); (A + tip persistence).
- Ölçüt: maliyet MAE (ETH) ve Skill. **Not:** G sabit çarpan olduğu için Skill üç senaryoda aynıdır; senaryolar yalnız ETH büyüklüğünü göstermek içindir. USD karşılığı veride yok, yalnız sunumda kaynakla.
- Sınır: `tip_blok_p50` bloğun ortanca bahşişidir; "işlemin bloğa girmesi için gereken bahşiş" değildir. Rapor bunu açıkça yazar.

## 4. %80 tahmin aralıkları (protokol v2 §7; persistence formülü protokol v3 §7)
- **Base fee** için, h ∈ {5, 15, 50}: ML-saf ve H0 için aynı seçilmiş ayarlarla (`config/secilen_ayarlar.yaml`, `config/hibrit_secim.yaml`) LightGBM kuantil modelleri (`objective = quantile`, α = 0,1 ve 0,9), kendi hedef ölçeklerinde (ML-saf `log(y/P)`, H0 `log(y/A)`); sınırlar `çapa · exp(q̂)`. Erken durdurma kendi kuantil kaybıyla.
- **Persistence aralığı:** her haftanın eğitim penceresindeki `log(y/P)` dağılımının %10 ve %90 dilimleri `q10`, `q90`; aralık `[P·exp(q10), P·exp(q90)]` (protokol v3 §7).
- Alt sınır üst sınırdan büyük çıkarsa ikisi yer değiştirir ve sayılır. Raporlanan: kapsama oranı (hedef %80) ve ortalama genişlik (gwei); tümü / sakin / sıçrama. Başarı iddiasına girmez (§7).

## 5. Kod ve iş bölümü (öneri)
- Uygulama: tip EWMA, tip LightGBM (mevcut `src/modeller/ogrenen.py` desenine ek), kuantil modeller ve persistence aralığı, maliyet hesabı, testler. Her gerçek veri koşusu `deneyler/kayit.csv`'ye yazılır.
- Aşama 6 sonunda: tip seçimleri + kuantil uygulaması + haftalık takvim + çalıştırılacak kod tek git etiketiyle dondurulur (D2 önerisi 5).
