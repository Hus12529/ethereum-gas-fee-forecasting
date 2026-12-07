# Keşif analizi özeti (yalnız geliştirme dönemi)

> **Kapsam:** 2025-12-01 00:00 → 2026-10-06 00:00 UTC (309 gün, 2.214.694 blok, 444.960 dakika). **Test dönemine bakılmadı**: betik yalnız geliştirme klasörünü okur ve test başlangıcından sonraki bir zaman damgası görürse durur (birim testi: `tests/test_eda.py`).
> **Yeniden üretmek:** `.venv/Scripts/python.exe -m src.eda --config config/isleme.yaml` (kod: [src/eda.py](../src/eda.py)). Grafikler `reports/eda/`, sayılar `data/processed/tam/eda/ozet.json`, sıçrama listesi `data/processed/tam/eda/sicramalar.csv`, rejim etiketleri `data/processed/tam/eda/rejimler.csv`. Kayıt: `deneyler/kayit.csv` → `eda-gelistirme-01`.
> **Tarih:** 2026-12-05

## 1. Ücret seviyesi: çok düşük ama oynak

- **Base fee:** ortanca **0,10 gwei**. Değerlerin yarısı 0,05–0,18 gwei arasında. %99'luk dilim 2,9 gwei, en yüksek değer 48,7 gwei (2026-02-06 00:23). Ücret çoğu zaman çok düşük, ara sıra 10–500 kat sıçrıyor.
- **Tip (bahşiş) p50:** ortanca **0,012 gwei**, yani base fee'nin onda biri civarında. %99'luk dilim 1,2 gwei. Tipi sıfır olan dakika yalnız %0,12.
- **Aylık ortanca base fee** (gwei): Ara 0,038 · Oca 0,051 · Şub 0,062 · Mar 0,068 · **Nis 0,185** · May 0,167 · Haz 0,146 · Tem 0,097 · Ağu 0,086 · Eyl 0,086 · Eki (5 gün) 0,110. Nisan ortasında seviye kalıcı olarak yükselmiş, sonra kısmen geri inmiş.
- **Gas limit** dönem boyunca **60 milyon**da sabit (ilk gün yaklaşık hesaptan gelen çok küçük bir sapma var). Bu dönemde gas limit kaynaklı bir rejim değişikliği yok.

Grafik: `reports/eda/1_zaman_serisi.png`.

## 2. Güçlü gün içi ve hafta içi döngü

- **Gün içi:** base fee ortancası en düşük **05:00 UTC** (0,062 gwei), en yüksek **15:00 UTC** (0,268 gwei). Aradaki fark **~4 kat**. Tepe 13–17 UTC arasında; ABD iş saatlerinin başına denk geliyor (bu bir gözlem, neden-sonuç iddiası değil).
- **Hafta içi:** Cumartesi ve Pazar ortanca ~0,068 gwei, hafta içi ~0,11–0,12 gwei. Hafta sonu **~%40 daha düşük**.
- Tip aynı deseni daha da belirgin gösteriyor.

Grafik: `reports/eda/2_gun_hafta_dongusu.png`. **Modelleme için anlamı:** saat ve gün bilgisi tahmin anında kesin bilinir ve güçlü bir ipucudur.

## 3. Ufka göre ne kadar değişiyor?

| Ufuk | Tipik değişim (mutlak log farkının ortancası) | Ücretin 2 katına çıktığı ya da yarıya indiği anların payı |
|---|---|---|
| 5 dk | ~%11 | %0,9 |
| 15 dk | ~%16 | %4,9 |
| 50 dk | ~%23 | %13,4 |

50 dakikada her 7–8 andan birinde ücret 2 kat değişiyor. Uzun ufukta tahminin zor olmasının nedeni bu.

Grafik: `reports/eda/3_degisim_dagilimi.png`.

## 4. Blok doluluğu hızla %50'ye dönüyor

- Ortalama doluluk 0,506, ortanca 0,477. Tam dolu blok (≥%99) %4,2, boş blok %0,04.
- **Öz ilişki** (bir bloğun doluluğunun önceki bloklarla ilişkisi): 1 blok önceyle **−0,19**, 2 blok önceyle −0,04, 5 blok ve ötesi **~0**. Dolu bir bloğun ardından genelde daha boş bir blok geliyor ve birkaç blok içinde iz kalmıyor.
- **Neden önemli:** Bugünkü `mekanistik_yaklasik` son blokların doluluğunun aynen süreceğini varsayıyor. Bu varsayım veriyle çelişiyor; temel modellerin persistence'a kaybetmesinin (kayit.csv `temel-gelistirme-01`) açıklaması bu. Hibrit tasarımına girdi oldu (karar Aşama 3 öncesinde verildi).

Grafik: `reports/eda/4_doluluk.png`.

## 5. Sıçramalar: tanım çok önemli

Geçici tanım: dakika sonu base fee, önceki pencerenin (yalnız geçmiş dakikalar) ortancasının en az *k* katı. Aralarında en fazla 10 dakika olan sıçrama dakikaları tek olay sayıldı.

| Pencere | k | Sıçrama dakikası payı | Ayrı olay sayısı |
|---|---|---|---|
| 6 saat | 2 | %12,0 | 1.554 |
| 6 saat | 3 | %6,2 | 890 |
| 6 saat | 5 | %2,8 | 424 |
| 6 saat | 10 | %1,1 | 152 |
| 24 saat | 2 | %18,0 | 1.579 |
| 24 saat | 3 | %10,8 | 1.046 |
| 24 saat | 5 | %5,5 | 618 |
| 24 saat | 10 | %2,1 | 273 |

- Ücret çok düşük olduğu için **göreli** dalgalanma büyük. "2 kat" eşiği dakikaların %12–18'ini sıçrama sayıyor; bunun bir kısmı yalnızca gün içi döngünün yükselişi.
- 6 saat / 2 kat tanımıyla en uzun olay 428 dakika, olay süresinin ortancası 13 dakika.
- **Kesin tanım `docs/protokol.md`'de (Aşama 3) dondurulacak.** Seçenekler: daha yüksek kat, mutlak bir alt sınır (ör. en az X gwei) ya da gün içi döngüden arındırılmış oran. Bu tablo o karara girdi; seçim test sonuçlarından bağımsız yapılacak.

Grafik: `reports/eda/5_sicramalar.png`; olay listesi `sicramalar.csv` (6 saat / 2 kat).

## 6. Rejim etiketleri

| Tarih (UTC) | Olay | Kaynak |
|---|---|---|
| 2025-12-03 21:49 | Fusaka ağ yükseltmesi | beacon zinciri, epoch 411392 |
| 2026-01-25 / 2026-02-08 | base fee seviyesinde artış / düşüş | veriden |
| 2026-04-10 → 04-13 | tip ve base fee seviyesinde kalıcı artış (~2,5 kat) | veriden |
| 2026-04-30 → 05-09 | tip ve base fee seviyesinde kısmi düşüş | veriden |
| 2026-07-18, 08-13, 09-17 | tip seviyesinde artışlar | veriden |
| 2025-12-15 | tip seviyesinde düşüş | veriden |

- "Veriden" etiketler: günlük ortancanın sonraki 14 günü önceki 14 günün ≥2,5 katı ya da ≤1/2,5'i. Bu etiketler **geleceğe baktığı için yalnız betimleme ve raporlama içindir; model girdisi olarak kullanılmaz** (KURALLAR §2).
- Fusaka öncesi yalnız ~3 gün var (ortanca base fee 0,040 gwei, sonrası 0,101). Örnek çok kısa; Fusaka etkisi hakkında sonuç çıkarılmıyor.

## 7. Tip hedefindeki aykırı değerler

En yüksek tip p50 değerleri 3.700–13.500 gwei arasında. Bu bloklar düşük doluluklu (%4–29): içinde az işlem olan ve medyanı tek bir yüksek bahşişli işlemin belirlediği bloklar. Tip hedefinde RMSE'nin çok büyük (~25 gwei), MAE'nin küçük (~0,35 gwei) olmasının nedeni bu. Modellemede log ölçek ya da aykırıya dayanıklı kayıp düşünülmeli (karar Aşama 3–4'te).

## 8. Modelleme için çıkarımlar (öneri, karar değil)

1. Saat ve gün bilgisi güçlü ve sızıntısız bir özellik.
2. Mekanistik model gelecekteki doluluğu sabit tutmamalı; doluluk hızla ~0,5'e (belki saate göre tipik değerine) dönüyor.
3. Seviye kaymaları var; kayan pencereyle yeniden eğitim (walk-forward) gerekli.
4. Sıçrama tanımı protokolde, göreli + mutlak bileşenle ve sonuçlara bakmadan seçilmeli.
5. Tip hedefi gürültülü; log ölçek ve dayanıklı kayıp.
