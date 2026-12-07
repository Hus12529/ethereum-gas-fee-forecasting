# Aşama 6 özeti: bahşiş (tip), toplam maliyet, tahmin aralıkları (doğrulama dönemi)

> **Tarih:** 2026-12-06 · **Durum:** onaylandı (proje sahibi, 2026-12-06; etiket `asama-6-bitti`). Aşama 6 denetim noktası değil.
> **Kapsam:** yalnız geliştirme verisi, doğrulamanın 225 günü. Kilitli teste bakılmadı. Protokol v3; ön kayıt `docs/asama6_on_kayit.md` (ilk tip denemesinden önce onaylandı).
> **Kod ve çıktılar:** Kabul `a60caf7`, 219 test: `src/tip_calistir.py`, `src/aralik_calistir.py`, `src/maliyet.py`, `src/modeller/tip.py`. Çıktılar `data/processed/sonuclar/asama6/`; kayit.csv `tip-ayar-01`, `tip-dogrulama-01`, `aralik-01`, `maliyet-01`, `kontrol-tip-aralik-01`. Seçimler `config/secilen_ayarlar.yaml` (`tip_modelleri`).
> **Önemli uyarı:** Bu sonuçlar ayar ve seçimde kullanılan veriden geliyor; bağımsız değil. Asıl ölçüm Aşama 7'de.

## Sade özet
- **Bahşiş tahmini "son bahşiş aynen kalır"dan belirgin biçimde iyi:** basit EWMA (son ~30 bloğun ağırlıklı ortalaması, log ölçekte) hatayı ~%33 azaltıyor; LightGBM de aynı düzeyde (fark yok denecek kadar küçük). EWMA haftaların 34/33/34'ünde (5/15/50 dk) persistence'ı geçiyor. **Yorum:** bloktaki ortanca bahşiş çok gürültülü; tek bloğun değeri yerine yakın blokların ortalamasını almak gürültünün çoğunu siliyor. Karmaşık model ek bir şey katmıyor.
- **Toplam maliyette hatanın çoğu bahşişten geliyor:** bahşiş MAE'si (~0,21–0,24 gwei) base fee MAE'sinden (~0,05–0,13 gwei) büyük. Bu yüzden toplam maliyette hibrit (H0) ile saf LightGBM arasındaki fark kayboluyor (Skill 0,307 / 0,307 5 dk'da).
- **Toplam maliyet tahmini persistence'tan ~%28–31 iyi.** 21.000 gas'lık bir transferde ortalama mutlak hata ≈ 5–7 milyonda bir ETH (persistence ≈ 7–10 milyonda bir).
- **%80 aralıklar hedefe yakın ama biraz dar; basit aralık modellerden kötü değil:** "ücret aynı kalır" aralığı (P × geçmiş oranların %10–%90 dilimleri) %78,6–79,1 kapsıyor ve **daha dar**; kuantil LightGBM aralıkları %77,2–79,0 kapsıyor. Sıçrama dakikalarında bütün aralıklar çok dar kalıyor (kapsama %28–70); modeller orada persistence aralığından daha iyi kapsıyor ama daha geniş. **Olumsuz bulgu:** öğrenen modellerin aralığı genel olarak basit aralıktan iyi değil.
- **Bağımsız kontrol temiz:** bahşiş persistence'ı, bahşiş hedefi ve seçilen EWMA 90/90 satırda; persistence aralığı 900 sınırda proje kodu kullanılmadan birebir yeniden üretildi.

## 1. Bahşiş (225 gün, tümü; Skill = tip persistence'a göre hata azalması)

| Ufuk | Tip persistence MAE (gwei) | EWMA (E03, H=30 blok) MAE / Skill | LightGBM (seçilen) MAE / Skill |
|---|---|---|---|
| 5 dk | 0,315 | 0,210 / **0,334** | 0,209 / 0,336 (b-L07) |
| 15 dk | 0,327 | 0,218 / **0,333** | 0,220 / 0,329 (a-L03) |
| 50 dk | 0,349 | 0,236 / **0,325** | 0,233 / 0,331 (b-L07) |

- **Sakin / sıçrama** (EWMA): sakin 0,303 / 0,303 / 0,355; sıçrama 0,442 / 0,431 / 0,182 (704 olay). Olay ağırlıklı MAE'de de EWMA persistence'tan iyi (5 dk 0,43'e karşı 0,85 gwei).
- **Ayar dönemi ile kalan dönem:** Skill ayar döneminde ~0,385, kalan 169 günde ~0,28 (EWMA ve LGB benzer). Kazanç sürüyor ama küçülüyor.
- **RMSE çok büyük (~24–26 gwei) ve modeller onu pek düşürmüyor:** tek yüksek bahşişli işlemin belirlediği aykırı bloklar (keşif özeti §7) tahmin edilemiyor. Rapor MAE'yi esas alır; bu sınır açıkça yazılır.
- **Sayaçlar:** geçersiz 91 satır (boş hedef blok ya da dakika; ölçüt dışı, sayıldı). LightGBM yedeği 8 / 0 / 104 satır (ham ölçekte negatif tahmin → persistence, ön kayıt §1). EWMA yedeği 0.
- **Seçim:** EWMA üç ufukta da E03. Maliyet için "seçilen tip modeli" kuralına (ayar dönemi MAE'si düşük olan; 2026-12-06) göre üç ufukta da EWMA seçildi; LightGBM'li çiftler bilgi amaçlı raporlandı.

## 2. Toplam maliyet (gas başına base fee + tip; 225 gün, tümü, ortak 323.909 satır)

| Çift | 5 dk MAE (gwei) / Skill | 15 dk | 50 dk |
|---|---|---|---|
| P + tip persistence (referans) | 0,348 / 0 | 0,402 / 0 | 0,486 / 0 |
| **H0 + EWMA** | 0,241 / **0,307** | 0,289 / **0,280** | 0,350 / **0,281** |
| ML-saf + EWMA | 0,241 / 0,307 | 0,290 / 0,279 | 0,349 / 0,283 |
| A + tip persistence | 0,346 / 0,007 | 0,400 / 0,004 | 0,485 / 0,002 |

- **ETH karşılığı** (ortalama mutlak hata, H0 + EWMA): 21.000 gas → 5,1 / 6,1 / 7,3 ×10⁻⁶ ETH; 150.000 gas → 3,6 / 4,3 / 5,2 ×10⁻⁵ ETH (5/15/50 dk). Skill üç senaryoda aynıdır (gas sabit çarpan). USD karşılığı veride yok.
- **Sıçramada** H0 + EWMA Skill 0,36 / 0,27 / 0,08.
- **Sınır:** `tip_blok_p50` bloğun ortanca bahşişidir, "bloğa girmek için gereken bahşiş" değildir; maliyet tahmini bu anlamda okunmalıdır.

## 3. %80 tahmin aralıkları (base fee; 225 gün; hedef kapsama 0,80)

| Ufuk | Persistence aralığı kapsama / genişlik (gwei) | ML-saf | H0 |
|---|---|---|---|
| 5 dk | 0,786 / 0,134 | 0,772 / 0,144 | 0,773 / 0,142 |
| 15 dk | 0,789 / 0,204 | 0,786 / 0,242 | 0,790 / 0,244 |
| 50 dk | 0,791 / 0,314 | 0,785 / 0,339 | 0,775 / 0,319 |

- **Sakin dakikalar:** persistence 0,80–0,82, modeller 0,78–0,81 kapsıyor.
- **Sıçrama dakikaları:** persistence 0,59 / 0,45 / 0,28; ML-saf 0,70 / 0,58 / 0,43; H0 0,70 / 0,59 / 0,39. Hiçbiri %80'e yaklaşmıyor; aralıklar sıçramada belirsizliği küçümsüyor.
- **Haftalık kapsama** 0,61–0,95 arasında oynuyor (kısmi ilk hafta hariç).
- Yedek, sınır yer değiştirmesi ve geçersiz aralık hiç yok. Aralık ölçütü başarı iddiasına girmez (protokol §7).

## 4. Yorum sınırları
- Sonuçlar seçimde kullanılan doğrulama verisinden; bağımsız değil. Bahşiş ve aralık için bootstrap belirsizliği hesaplanmadı; tutarlılık haftalık sonuçlarla gösterildi (EWMA 34 haftanın 33–34'ünde pozitif).
- Nedensellik iddiası yok. "Basit yöntem yetiyor" bu veri ve bu hedef tanımı içindir.
- Toplam maliyette H0 ile ML-saf'ın eşit görünmesi, çekirdek iddianın (base fee) sınamasını değiştirmez; yalnız kullanıcı açısından base fee farkının bahşiş gürültüsü yanında küçük kaldığını gösterir.

## Sırada
1. ~~Proje sahibi onayı~~ → `asama-6-bitti` (2026-12-06).
2. Aşama 7'ye geçiş onayı. İlk iş: kilitli test koşucusu (test verisine bakmadan yazılır, sentetik veriyle sınanır), ardından test açılmadan önce `test-oncesi-dondurma` etiketi (seçimler + kuantil + takvim + çalıştırılacak kod; D2 önerisi 5).
3. Aşama 7: test tek seferde açılır; D3 denetimi nihai rapordan önce.
