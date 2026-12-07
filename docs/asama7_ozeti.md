# Aşama 7 özeti: kilitli test sonuçları (nihai)

> **Tarih:** 2026-12-06 · **Durum:** D3 denetimi kapalı (2026-12-07); proje sahibi onayladı (2026-12-07, etiket `asama-7-bitti`).
> **Kapsam:** kilitli test dönemi 2026-10-06 00:00 → 2026-12-01 00:00 UTC (56 gün, 80.640 hedef dakikası/ufuk). Test **bir kez** açıldı: 2026-12-06 23:08–23:17 UTC, commit `ef8b6a6` (etiket `test-oncesi-dondurma` = `e7938f2`'den sonra yalnız `test_acik` değişti; koşucu denetledi).
> **Kod ve çıktılar:** `src/test_calistir.py` (9 adım, hepsi tek denemede tamam); çıktılar `data/processed/sonuclar/asama7/` (`basari_hukmu.json`, `uclu_karsilastirma.csv`, `bootstrap.csv`, `haftalik_farklar.csv`, `hafta_disarida.csv`, `yon_dogrulugu.csv`, `ablasyon_takvim.csv`, `tip.csv`, `aralik.csv`, `maliyet.csv`, `kosu_ozeti.json`); kayit.csv `asama7-test-01`, `kontrol-girdi-test-01`.
> **Seçimler test öncesi donduruldu;** test sonucuna göre hiçbir ayar değiştirilmedi ve değiştirilmeyecek (KURALLAR §3.3–3.4).

## Sade özet
- **Ana iddia testte sağlanmadı.** Protokol §9: 5 ve 15 dk'da altı alt sınırın hepsi > 0 olmalıydı. Persistence'a ve mekanistik çapaya (A) karşı dört bileşen açıkça pozitif; **saf LightGBM'e karşı iki bileşen açık** (5 dk alt sınır −0,0095, 15 dk −0,0041). Pratik (0,01) eşiğe de ulaşılmadı.
- **Hibritin saf LightGBM'e göre ek üstünlüğü gösterilemedi** (bu eşdeğerlik demek değil): ΔS(H0 − ML-saf) 5 dk −0,0073, 15 dk −0,0005, 50 dk +0,0015. 5 dk'da saf LightGBM biraz önde; 15 ve 50 dk'da fark sıfıra çok yakın. *(Denetim düzeltmesi, 2026-12-07.)*
- **Hibrit H0 persistence'ı açıkça geçiyor:** Skill 0,138 / 0,145 / 0,285 (5/15/50 dk); doğrulamadakinden (0,091 / 0,102 / 0,179) yüksek. H0, H1, ML-saf ve Ridge 9 haftanın 9'unda, üç ufukta da P'yi ve A'yı geçiyor; LGB-log yalnız 7 / 8 / 9 haftada (ilk ve son hafta kısmi). *(Denetim düzeltmesi, 2026-12-07.)*
- **Yalnız EIP-1559 çapası yine zayıf:** A'nın Skill'i 0,031 / 0,014 / 0,003.
- **Test döneminde aşırı bir sıçrama haftası var (26 Ekim – 1 Kasım):** base fee 252,8 gwei'ye çıktı (eğitim penceresindeki en yüksek değer ~24 gwei). Bu hafta toplam hataya baskın; sonuçların bir kısmı bu haftaya duyarlı (aşağıda §4).
- **Bahşiş ve maliyet doğrulamadaki gibi:** EWMA bahşiş hatasını ~%36 azaltıyor; toplam maliyet persistence'tan %22–30 iyi.
- **Kontroller temiz:** test verisi yeniden işlendiğinde parmak izleri aynı; hiçbir base fee modelinde yedek kural yok; girdiler 31 test anında proje kodu kullanılmadan yeniden üretildi (en büyük fark 1,2×10⁻¹²).

## 1. Başarı hükmü (protokol §9; tek yönlü %95 alt sınır, 1 günlük bloklar, 10.000 tekrar, seed 42)

| Karşılaştırma | Ufuk | ΔS | Fark (gwei) | %5 alt sınır | Bileşen |
|---|---|---|---|---|---|
| H0 – P | 5 / 15 | 0,1376 / 0,1445 | 0,0133 / 0,0277 | 0,1145 / 0,1179 | geçti / geçti |
| H0 – A | 5 / 15 | 0,1067 / 0,1308 | 0,0103 / 0,0251 | 0,0878 / 0,1098 | geçti / geçti |
| H0 – ML-saf | 5 | −0,0073 | −0,0007 | −0,0095 | **açık** |
| H0 – ML-saf | 15 | −0,0005 | −0,0001 | −0,0041 | **açık** |
| H0 – ML-saf (bilgi) | 50 | +0,0015 | +0,0005 | −0,0115 | — |

- **Ortak üstünlük: sağlanmadı. Pratik üstünlük: sağlanmadı.**
- 2 ve 3 günlük bloklarla alt sınırlar neredeyse aynı (ML-saf karşısında 5 dk −0,0094/−0,0096, 15 dk −0,0043/−0,0045).
- **Güç notuyla karşılaştırma:** test öncesi saptanabilir fark 5 dk 0,0048, 15 dk 0,0104 idi. 15 dk'daki fark (−0,0005) bu sınırın altında. 5 dk'daki fark (−0,0073) ise sınırdan büyük ama ters yönde (hibrit aleyhine); orada sorun yalnız güç değil. *(Denetim düzeltmesi, 2026-12-07.)*
- **DM duyarlılık testi (bilgi):** H0 – P için tek yönlü p 0,034 (5 dk) / 0,044 (15 dk); H0 – A için 0,034 / 0,040; H0 – ML-saf için 0,94 / 0,56. Altı p'ye Holm uygulanınca hiçbir bileşen tek başına "kanıtlanmış" diye duyurulamıyor. **Bootstrap ile DM neden farklı görünüyor (D3):** iki yöntemin standart hataları neredeyse aynı (H0–P 5 dk: bootstrap 0,00731, Bartlett HAC 0,00725 gwei). Aynı 10.000 bootstrap çekiminde gwei farkı da ΔS de hiçbir çekimde sıfıra inmiyor (gwei farkının %5 dilimi +0,0048). Ayrım, sağa çarpık bootstrap dağılımının alt kuyruğu ile DM'in simetrik normal yaklaşımından geliyor; 56 günlük ve kazancın büyük kısmı tek haftada toplanmış (H0–P kazancının 5 ve 15 dk'da ~%58–61'i, 50 dk'da ~%70'i 26 Ekim haftasında) bir örneklemde normal yaklaşımın kesinliği sınırlı. HAC bandını tanısal olarak 720–4.320 dk arasında değiştirmek p'yi 0,031–0,045 aralığında tutuyor, yani bant tek başına açıklamıyor. 5 dk'da hem gwei farkının hem ΔS'nin bootstrap %5 dilimi pozitif; P hatası pozitifken ΔS'nin işareti gwei farkının işaretiyle aynı. Raporlama: §9 hükmü ön kayıtlı bootstrap ile; DM duyarlılık olarak, altı p'ye Holm sonrası 0/6 ret. *(Denetim düzeltmesi, 2026-12-07.)* Protokolde ana yöntem bootstrap'tir (§10), hüküm onunla verilir.

## 2. Bütün modeller (test, 56 gün, Skill)

| Model | 5 dk | 15 dk | 50 dk |
|---|---|---|---|
| Persistence (P), MAE gwei | 0,0964 | 0,1918 | 0,3389 |
| Mekanistik A | 0,031 | 0,014 | 0,003 |
| Mekanistik M_h | 0,028 | 0,012 | 0,003 |
| ARIMA/ETS | 0,000 | 0,003 | 0,006 |
| Ridge | 0,081 | 0,112 | **0,303** |
| LGB-log | −0,762 | −0,102 | 0,247 |
| ML-saf (LightGBM) | **0,145** | **0,145** | 0,284 |
| **H0 (seçilen hibrit)** | 0,138 | 0,145 | 0,285 |
| H1 | 0,139 | 0,135 | 0,288 |

- **Sakin dakikalar** (73.453): H0 0,128 / 0,193 / 0,387. **Sıçrama dakikaları** (7.187, 206 olay): H0 0,141 / 0,129 / 0,249.
- **Henüz başlamamış sıçramalar:** tutarlı kazanç görülmedi (H0 −0,002 / −0,026 / +0,001; 50 dk Ridge +0,004; olay ağırlıklı H0/P MAE 1,075 / 1,070 gwei). *(Denetim düzeltmesi, 2026-12-07.)* Doğrulamadaki olumsuz bulgu testte de tekrarlandı.
- **LGB-log'un çöküşü (olumsuz bulgu):** 5 dk'da Skill −0,76. 5 dk toplam mutlak hatasının %75'i aşırı sıçrama haftasında (o hafta MAE 1,02 gwei, persistence 0,41); hafta dışında LGB-log 0,048, persistence 0,051 gwei. LGB-log ücret düzeyini doğrudan log ölçekte tahmin ediyor; o haftanın eğitim hedefi en çok ~24 gwei, gerçek değer 252,8 gwei iken en yüksek 5 dk tahmini 7,6 gwei kaldı. Ağaç modelleri eğitimde gördükleri hedef aralığının dışına tahmin üretmekte zorlanır. *(Denetim düzeltmesi, 2026-12-07.)* Çapaya göre oran tahmin eden modeller (ML-saf, H0, H1) bu sorunu yaşamadı. (Olası açıklama; nedensellik iddiası değil.)
- **Yön doğruluğu** (artış/yatay/azalış, ±%5 bant): H0 0,464 / 0,481 / 0,538; persistence 0,271 / 0,210 / 0,166 (persistence hep "yatay" der).
- **Takvim bilgisinin katkısı (ikincil):** ΔS(ML-saf − takvimsiz) 0,002 / 0,007 / 0,012; yalnız 50 dk'da alt sınır pozitif (0,0042).

## 3. Bahşiş, maliyet, aralıklar (test)

| Ufuk | Bahşiş: persistence MAE (gwei) | EWMA Skill | LightGBM Skill |
|---|---|---|---|
| 5 dk | 0,097 | 0,362 | 0,382 |
| 15 dk | 0,103 | 0,368 | 0,361 |
| 50 dk | 0,113 | 0,359 | 0,362 |

- Bahşiş LightGBM'i 3 (5 dk) ve 13 (50 dk) satırda ön kayıtlı yedeğe düştü; EWMA hiç düşmedi. Geçersiz 9 satır (boş hedef blok; sayıldı).
- **Toplam maliyet** (H0 + EWMA, dondurulmuş seçim): Skill 0,267 / 0,216 / 0,304; 21.000 gas'lık transferde ortalama mutlak hata ≈ 2,7 / 4,5 / 6,3 ×10⁻⁶ ETH (persistence 3,6 / 5,7 / 9,1 ×10⁻⁶). ML-saf + EWMA neredeyse aynı (0,272 / 0,218 / 0,302).
- **%80 aralıklar:** basit (persistence) aralık 0,808 / 0,796 / 0,790 kapsıyor; ML-saf 0,781 / 0,773 / 0,762, H0 0,778 / 0,772 / 0,759; öğrenen aralıklar 5/15 dk'da daha geniş, 50 dk'da H0 aralığı P'den biraz dar (0,445 / 0,449 gwei). Sıçramada bütün aralıkların kapsamı %80 hedefinin altında (0,30–0,69). *(Denetim düzeltmesi, 2026-12-07.)* Doğrulamadaki olumsuz bulgu tekrarlandı.

## 4. Haftalık sonuçlar ve aşırı sıçrama haftasına duyarlılık (protokol §11)
- H0, 9 haftanın 9'unda üç ufukta persistence'ı ve çapayı geçiyor. Hafta dışarıda bırakılınca H0 – P en küçük 0,125 / 0,131 / 0,212 (aşırı haftasız).
- **H0 – ML-saf haftalık:** 5 dk 9 haftanın 4'ünde, 15 dk **8'inde**, 50 dk 3'ünde H0 önde.
- **Bir hafta dışarıda:** 5 dk −0,0079 … −0,0058 (işaret hep negatif, sağlam). 15 dk −0,0016 … **+0,0076**: aşırı sıçrama haftası (26 Ekim) çıkarılınca fark +0,0076'ya dönüyor (doğrulamadaki +0,0079'a çok yakın); başka hiçbir hafta işareti değiştirmiyor. 50 dk aynı haftada −0,0066'ya dönüyor.
- **Yorum sınırı:** Sırayla bir haftayı dışarıda bırakma protokolde önceden kayıtlıydı (§11); 26 Ekim haftasını özellikle öne çıkarıp yorumlamak ise sonradan bir okumadır (post-hoc). *(Denetim düzeltmesi, 2026-12-07.)* Hüküm değişmez: başarı ölçütü bütün test dönemi üzerinde tanımlıdır ve sağlanmamıştır. "Aşırı hafta olmasaydı" iddiası kurulmaz; yalnız sonucun tek haftaya duyarlı olduğu raporlanır.

## 5. Kontroller
- **Bütünlük:** test verisi ham bloklardan yeniden işlendi; `bloklar`, `dakikalar`, `hedefler` SHA-256 Aşama 2 dosyalarıyla aynı. 80.640 dakikanın hepsi her ufukta geçerli (eksik hedef 0, geçmişsiz 0).
- **Yedek:** base fee modellerinde ve aralıklarda 0; bahşiş LightGBM'inde 3 / 0 / 13.
- **Bağımsız yeniden üretim** (`scripts/kontrol_girdi_test.py`, proje kodu içe aktarılmadan; seed 42 ile 31 test anı, 7 hafta): bütün özellikler, P/A/M_h, bilinen blok, hedef ve hedef dakikası; en büyük fark 1,2×10⁻¹². Skill'ler tahmin dosyalarından ayrıca hesaplandı (fark 0). Test bloklarında `next_base_fee[i] = base_fee[i+1]` %100.
- **Aynı kodun geliştirme verisinde kontrolü** (kayit `asama7-gelistirme-kontrol-01`): 108 ortak satırda MAE farkı 0, Skill farkı ≤1,1×10⁻¹⁶; 45 bootstrap satırı ve haftalık farklar aynı. İki alan farkı: `tumu` satırlarında olay ağırlıklı MAE artık dolu (önce boştu); `sakin` satırlarının olay sayısı 704 → 0 (etiket değişikliği). *(Denetim düzeltmesi, 2026-12-07.)*

## 6. Yorum
- Rapor sorusu "çapanın ek değeri ne kadar, nerede?" idi. Cevap: **kilitli testte, aynı bilgiyi girdi olarak alan saf LightGBM'e göre mekanistik çapanın ek değeri gösterilemedi**; 5 dk'da küçük bir dezavantaj, 15 dk'da fark sıfıra çok yakın ve alt sınır negatif (aşırı haftaya duyarlı), 50 dk'da da sıfıra yakın. *(Denetim düzeltmesi, 2026-12-07.)*
- H0, H1, ML-saf ve Ridge'in persistence'a ve kural tabanlı tahmine karşı kazancı testte de güçlü ve tutarlı (LGB-log hariç). *(Denetim önerisi, 2026-12-07.)*
- "Ek üstünlük gösterilemedi", "eşdeğer" demek değildir. Nedensellik iddiası yok.

## Sırada
1. D3 denetimi → bulgular doğrulanıp karar verilir (tamamlandı).
2. Proje sahibi onayı → `asama-7-bitti`; paylaşılacak durum raporu güncellenir.
3. Geliştirme önerilerinin değerlendirilmesi (bütün yeni fikirler ön kayıt + ileri test).
