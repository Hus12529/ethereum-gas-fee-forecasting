# Çerçeve eki: yöntemlerin karşılaştırılması (2026-12-07)

> **Durum:** proje sahibi onayıyla yazıldı (2026-12-07, "Evet, yaz"). **Kaynak:** proje sahibinin çerçeve talebi ve yöntem değerlendirmesi.
> **Ne bu?** Projenin ana amacını "tek bir modelin üstünlüğünü göstermek"ten "yöntemleri ufuklara ve ağ koşullarına göre karşılaştırmak"a genişleten, **tarihli** bir ek.
> **Ne değildir?** [docs/protokol.md](protokol.md) (v3) değişmez. Önceden kayıtlı hibrit hipotezi, başarı ölçütü (§9), ön kayıtlar, seçimler, etiketler ve Aşama 1–7 sonuçları **olduğu gibi** kalır. Bu ek hiçbir sonucu, eşiği ya da hükmü değiştirmez.

## 1. Tarihçe (bu sıra raporda açıkça yazılır)

| Tarih (UTC) | Olay |
|---|---|
| 2026-12-05 | Protokol v1 ve v2 donduruldu (`protokol-v1`, `protokol-v2`). Tek birincil iddia: hibrit H, 5 ve 15 dk'da P, ML-saf ve kendi çapasını birlikte geçer (§9). |
| 2026-12-06 | Protokol v3 (`protokol-v3`); P ağırlıklı eğitim genişletmesinin ön kaydı (`on-kayit-p-agirlik`); test öncesi dondurma (`test-oncesi-dondurma`). |
| 2026-12-06 23:08–23:17 | Kilitli test **bir kez** açıldı (`ef8b6a6`). Sonuç: §9 ortak üstünlük ve pratik üstünlük **sağlanmadı** → [docs/asama7_ozeti.md](asama7_ozeti.md). |
| **2026-12-07** | Proje sahibi, **test sonucunu bilerek**, ana amacın genel karşılaştırma olmasını istedi. Hibrit hipotezi alt hipotez olarak korunacak. Bu ek bu talebin kaydıdır. |

Bu çerçeve **sonuç görüldükten sonra** benimsendi. Raporda hiçbir yerde testten önce kurulmuş gibi sunulmaz.

## 2. Yeni ana amaç ve araştırma soruları

**Ana amaç:** Ethereum base fee (ve tip, toplam maliyet) tahmininde istatistiksel, mekanistik (EIP-1559), makine öğrenmesi ve hibrit yöntemlerin 5, 15 ve 50 dakikalık ufuklarda ve farklı ağ koşullarında karşılaştırılması.

| Soru | İçerik |
|---|---|
| **RQ1** | Hangi yöntem hangi ufukta ne kadar hata yapıyor? |
| **RQ2** | Yöntemlerin güçlü ve zayıf yönleri neler? |
| **RQ3** | Ek model karmaşıklığı ne kazandırıyor? **Önceden kayıtlı hibrit hipotezi (H-hibrit) bu sorunun alt hipotezidir.** |
| **RQ4** | Ağ koşulları (sakin / sıçrama / henüz başlamamış sıçrama / haftalar) performansı nasıl değiştiriyor? |
| **RQ5** | Tek bir tahminin belirsizliği (%80 aralık) ne kadar iyi ölçülüyor? |
| **RQ6** | Tahmin, işlem zamanlamasında ekonomik fayda sağlıyor mu? (ileri aşama) |

**H-hibrit (değişmeden):** "Seçilen hibrit H, 5 ve 15 dk'da P, ML-saf ve kendi düzeltmesiz çapasına karşı altı tek yönlü %95 alt sınırın hepsinde > 0" (protokol §9). Statüsü: **özgün birincil sınama**. Sonucu: **sağlanmadı**. Raporun ilk sonuç tablosudur.

## 3. Her bulgunun statü etiketi

Raporda her iddianın yanında şu dört etiketten biri bulunur:

| Etiket | Anlamı | Örnek |
|---|---|---|
| **Özgün birincil sınama** | Testten önce yazılmış tek başarı ölçütü | protokol §9 hükmü |
| **Önceden belirlenmiş ikincil çıktı** | Testten önce raporlanacağı yazılmış, ama başarı ölçütü olmayan sonuç | protokol §4 modelleri, §11 listesi, [asama6_on_kayit.md](asama6_on_kayit.md) |
| **Test sonrası keşif** | Test açıldıktan sonra eklenen analiz ya da yorum | 26 Ekim haftasına özel yorum |
| **Yeni dönemde sınanacak** | Ön kayıtla, 2026-12-01 sonrası veride (ileri test) yanıtlanacak soru | Aşama 8 deneyleri |

Bu altı sorunun tamamı testten önce aynı tarihte ön kayda girmiş değildir: soru başlıkları bugün yazıldı, onları yanıtlayan çıktıların çoğu önceden belirlenmişti.

## 4. Kanıt haritası

| Soru | Şimdi yazılabilir (önceden belirlenmiş çıktı) | Testte yalnız keşif olarak | Doğrulayıcı yanıt için ileri test |
|---|---|---|---|
| **RQ1** | 9 base fee yöntemi için 5/15/50 dk MAE ve Skill (protokol §4; [asama7_ozeti.md](asama7_ozeti.md) §2); bahşiş rakipleri (§3) | Sıralama kararlılığı, model güven kümesi (bu turda **yapılmayacak**) | Aday kümesi, hedef, ufuk ve çoklu karşılaştırma kuralı önceden dondurulmalı |
| **RQ2** | Yön doğruluğu, LGB-log çöküşü, M_h–A, H1–H0, takvim ablasyonu, yedek kullanımı (§11; özet §2–3) | LGB-log hatasını eğitimdeki ücret aralığıyla ilişkilendirmek (olası açıklama) | Koşul, rakip ve hata farkı önceden tanımlanmış dayanıklılık sorusu |
| **RQ3** | **H-hibrit hükmü**; Ridge–ML-saf (aynı hedef ve girdiler, [asama4_ozeti.md](asama4_ozeti.md)); H0–ML-saf; ayar bütçeleri (protokol §6) | Testten sonra seçilen bir çiftin yorumu; hesaplama maliyeti (ölçülmedi, sayı verilmez) | Tek çift, aynı bilgi, sabit eğitim ve seçim kuralları, eşlenmiş hata farkı |
| **RQ4** | Sakin/sıçrama MAE, olay ağırlıklı MAE, henüz başlamamış olaylar, haftalık sonuçlar, sırayla hafta dışarıda bırakma (§11; özet §2, §4) | Ücret dilimleri, yeni rejim sınırları, 26 Ekim haftasına özel açıklama | Birincil koşul ve yeterli olay sayısı önceden yazılmalı; "avantaj koşula göre değişiyor" iddiası için iki koşuldaki model farklarının farkı sınanmalı |
| **RQ5** | P, ML-saf, H0 için %80 aralık kapsaması ve genişliği ([asama6_on_kayit.md](asama6_on_kayit.md); özet §3) | Yeni aralık skoru, sonradan seçilen dilimlerde kapsama | Tek aday aralık yöntemi, basit P aralığına karşı, ön kayıtlı aralık skoru |
| **RQ6** | 21.000/65.000/150.000 gas senaryolarında **maliyet tahmin hatası** (özet §3). Tasarruf ölçümü **yok** | Eski tahminlerle varsayımları açık "gönder/bekle" simülasyonu | Sabit politika, son süre, gecikme bedeli, dahil edilme varsayımı; gerçek tasarruf iddiası işlem düzeyinde gözlem ister |

**Not:** Sıçrama etiketi hedef dakikanın gerçekleşen ücretini kullanır. Bu etiketle geriye dönük hata ölçülebilir, ama canlı anda yöntem seçmek için kullanılamaz.

## 5. Kilitli testten bugün söylenebilecekler

- **(Özgün birincil sınama)** H-hibrit sağlanmadı. Hibritin saf LightGBM'e göre Skill farkı 5 dk'da −0,0073, 15 dk'da −0,0005.
- **(Önceden belirlenmiş ikincil)** 56 günlük dönemde, ortak geçerli dakikalarda gözlenen en düşük ortalama mutlak hata 5 ve 15 dk'da ML-saf'ta, 50 dk'da Ridge'de. 15 dk'da ML-saf ile H0 arasındaki fark ~0,0001 gwei.
- **(Önceden belirlenmiş ikincil)** Aynı hedef ve girdilerle ML-saf'ın Ridge'e göre Skill farkı +0,064 / +0,033 / −0,019 (5/15/50 dk). Bu farkı model karmaşıklığına bağlamak **test sonrası yorumdur**: iki modelin kaybı ve eğitimi de farklı (Ridge karesel kayıp; LightGBM L1 ve erken durdurma). *(Denetim düzeltmesi, 2026-12-07.)*
- **(Önceden belirlenmiş ikincil)** H0, H1, ML-saf ve Ridge, P'yi ve EIP-1559 kuralını (A) üç ufukta, 9 haftanın 9'unda geçiyor. LGB-log yalnız 7 / 8 / 9 haftada geçiyor ve 5/15 dk tam dönem Skill'i negatif (−0,762 / −0,102). İlk ve son hafta kısmi. *(Denetim düzeltmesi, 2026-12-07.)* EIP-1559 kuralı ve ARIMA/ETS persistence'a çok yakın.
- **(Önceden belirlenmiş ikincil)** Basit %80 aralık, üç ufukta da nominal kapsamaya öğrenen modellerin aralıklarından daha yakın. Sıçramada bütün aralıkların kapsamı %80 hedefinin altında.
- **(Test sonrası keşif)** 15 dk sonucunun 26 Ekim haftasına duyarlılığı (o hafta çıkarılınca +0,0076). Hüküm değişmez.

**Kullanılmayacak ifadeler:** testten "en iyi yöntem" ya da "en iyi grup" seçmek; "eşdeğer" demek (ek üstünlük gösterilememesi eşdeğerlik değildir); "ilk kez", "hiç yapılmamış"; nedensellik dili.

## 6. Nihai rapor için

- **Sürüm ayrımı (proje sahibi, 2026-12-07):** mevcut proje ve sonuçları (Aşama 0–7, D3 ve V1 raporu) **V1** olarak tamamlanır. **Başlık değişikliği ve Aşama 8 geliştirmeleri V2 kapsamında** yapılır.
- **V2 başlığı (proje sahibinin tercihi, 2026-12-07):** *Ethereum Gas Fee Forecasting: A Comparative Analysis of Statistical, Mechanistic, Machine Learning and Hybrid Models.* Ön kayıtlı hibrit sınaması alt başlıkta ya da özetin ilk bulgu cümlesinde görünür kalmalı (ör. *… yöntemlerin karşılaştırılması ve ön kayıtlı hibrit üstünlüğü sınaması*).
- **Özetin ilk bulgu cümlesi** H-hibrit sonucudur. Özette, genel karşılaştırma çerçevesinin test sonuçları görüldükten sonra benimsendiği yazılır. Ekonomik fayda, deney tamamlanana kadar "gelecek çalışma" olarak geçer.
- **Rapor sırası:** araştırma soruları ve tarihçe (§1) → dondurulmuş deney düzeni → ilk sonuç tablosu olarak §9 hükmü ve altı bileşeni → ufuk, yöntem, ağ koşulu ve tahmin aralıkları → keşif yorumları → (varsa) ayrı Aşama 8 sonuçları → yorum sınırları.
- Nihai metin D3 denetiminden sonra yazılır.

## 7. Aşama 8 ile bağlantı (öneri; ayrı onay gerekir)

Bu bölümdeki her şey **V2** kapsamındadır; V1 tamamlanmadan başlamaz.

Aşama 8'e geçiş ve içeriği bu ekle onaylanmış sayılmaz; her deney kendi ön kaydıyla başlar. Ortak görüşteki öneri:

1. **84 günlük canlı kayıt:** bütün dondurulmuş yöntemler aynı anlarda izlenir. Tek birincil **kestirim** sorusu: 15 dk'da Ridge–ML-saf farkı (alternatif: H0–ML-saf). Çiftin test sonucu bilinirken seçildiği kayda geçer; önceden çifte özgü güç notu hazırlanır.
2. **P ağırlıklı eğitim:** [on_kayit_p_agirlikli.md](on_kayit_p_agirlikli.md) **aynen**, tam 28 gün.
3. **Ekonomik simülasyon:** tek "şimdi gönder / 15 dk bekle" politikası, gecikme bedeli düşülmüş ETH tasarrufu.

Resmî bir "en iyi yöntem" iddiası istenirse ayrı ön kayıt gerekir (ör. 15 dk'da P, A, ARIMA/ETS, Ridge, ML-saf, H0 arasında 15 çift, Holm, aile düzeyi %5). Bu, Aşama 8'in birincil deneyi olarak önerilmiyor.

**Sabit operasyonel referans** (yol haritası Aşama 7 maddesi): öneri ML-saf (5/15 dk'da en düşük hata, hibritten basit). Aşama 7 kapanışında proje sahibi onaylar. Bu bir **operasyonel** seçimdir; aynı 56 günlük test hem seçimin hem de genel üstünlüğün kanıtı sayılmaz.

## 8. Sürüm

Bu ek tarihli ve eklemelidir. Değişirse eski metin silinmez; değişiklik bu bölüme ve proje karar kaydına tarih ve gerekçeyle yazılır.

- 2026-12-07: ilk hali (proje sahibi onayı).
- 2026-12-07: V1/V2 ayrımı eklendi (başlık değişikliği ve geliştirmeler V2).
