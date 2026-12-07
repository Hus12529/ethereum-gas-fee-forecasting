# Ethereum işlem ücreti tahmini: 5, 15 ve 50 dakika ufuklarında yöntemlerin karşılaştırılması ve ön kayıtlı hibrit sınaması

**V1 araştırma raporu** · Aralık 2026 · Öğrenci araştırma projesi

> Bu rapor kilitli test sonuçlarına dayanır. Her bulgunun yanında statüsü yazılıdır (§1.3). Sayılar `results/v1/` klasöründeki tablolardan alındı; grafikler `scripts/grafikler_v1.py` ile bu tablolardan üretildi.

---

## Özet

**Önceden kayıtlı ana hipotez kilitli testte sağlanmadı.** Hipoteze göre EIP-1559 kuralına dayanan mekanistik tahmini LightGBM ile düzelten hibrit model (H0), 5 ve 15 dakika ufuklarında hem "son değer aynen kalır" tahminini (persistence) hem saf LightGBM'i hem de kendi düzeltmesiz çapasını birlikte geçmeliydi. Hibrit, persistence'ı ve EIP-1559 kuralını açık farkla geçti. Ancak saf LightGBM'e göre ek üstünlüğü gösterilemedi: Skill farkı 5 dakikada −0,0073, 15 dakikada −0,0005 (tek yönlü %95 alt sınırlar −0,0095 ve −0,0041).

Bir yıllık Ethereum ana ağ verisinde (2025-12-01 → 2026-12-01, yaklaşık 2,6 milyon blok) dokuz yöntem aynı protokolle karşılaştırıldı. Son 56 gün kilitli test olarak ayrıldı ve bütün seçimler dondurulduktan sonra bir kez açıldı. 5 ve 15 dakikada en düşük hata saf LightGBM'de (Skill 0,145 / 0,145), 50 dakikada Ridge'de (0,303). Tek başına EIP-1559 kuralı (0,031 / 0,014 / 0,003) ve ARIMA/ETS persistence'a çok yakın kaldı. Bahşiş (tip) tahmininde EWMA hatayı yaklaşık %36 azalttı; toplam maliyet tahmini persistence'tan %22–30 iyi. %80 tahmin aralıkları sıçrama dakikalarında hedefin altında kaldı. Test döneminde base fee'nin 252,8 gwei'ye çıktığı bir hafta toplam hataya baskın; bazı sonuçlar bu haftaya duyarlı.

Not: "yöntemlerin genel karşılaştırması" çerçevesi test sonuçları görüldükten sonra benimsendi (§1.2). Ön kayıtlı hipotez ve başarı ölçütü değiştirilmedi.

![Kilitli testte yöntemlerin başarısı](figures/1_skill_modeller.png)

---

## 1. Giriş

### 1.1 Problem
Ethereum'da bir işlemin ücreti, her blokta protokol kuralıyla (EIP-1559) belirlenen **base fee** ile kullanıcının eklediği **bahşişin (tip)** toplamıdır. Base fee bir sonraki blok için kesin olarak hesaplanabilir, ama 5–50 dakika (25–250 blok) sonrası belirsizdir. Proje şu soruyu sorar: bu ufuklarda ücret ne kadar iyi tahmin edilebilir ve hangi yöntem nerede işe yarar?

### 1.2 Tarihçe ve araştırma soruları
| Tarih (UTC) | Olay |
|---|---|
| 2026-12-05 | Protokol v1 ve v2 donduruldu. Tek birincil iddia: hibrit H, 5 ve 15 dk'da persistence'ı, saf LightGBM'i ve kendi çapasını birlikte geçer. |
| 2026-12-06 | Protokol v3 (yalnız metin netleştirmeleri); P ağırlıklı eğitim genişletmesinin ön kaydı; test öncesi dondurma. |
| 2026-12-06 23:08–23:17 | Kilitli test **bir kez** açıldı. |
| 2026-12-07 | Test sonucu bilinerek ana amaç "yöntemlerin karşılaştırılması" olarak genişletildi; hibrit hipotezi alt hipotez olarak değişmeden korundu. |

Araştırma soruları (başlıklar test sonrası yazıldı; onları yanıtlayan çıktıların çoğu önceden belirlenmişti):
- **RQ1** Hangi yöntem hangi ufukta ne kadar hata yapıyor?
- **RQ2** Yöntemlerin güçlü ve zayıf yönleri neler?
- **RQ3** Ek model karmaşıklığı ne kazandırıyor? (Ön kayıtlı hibrit hipotezi bu sorunun alt hipotezidir.)
- **RQ4** Ağ koşulları (sakin / sıçrama / haftalar) performansı nasıl değiştiriyor?
- **RQ5** Tahmin aralıkları belirsizliği ne kadar iyi ölçüyor?
- **RQ6** Tahmin, işlem zamanlamasında ekonomik fayda sağlıyor mu? (V1'de ölçülmedi; gelecek çalışma.)

### 1.3 Bulguların statü etiketleri
- **Özgün birincil sınama:** testten önce yazılmış tek başarı ölçütü (protokol §9).
- **Önceden belirlenmiş ikincil çıktı:** testten önce raporlanacağı yazılmış ama başarı ölçütü olmayan sonuç.
- **Test sonrası keşif:** test açıldıktan sonra eklenen analiz ya da yorum.
- **Yeni dönemde sınanacak:** 2026-12-01 sonrası veride, ön kayıtla yanıtlanacak soru (V2).

---

## 2. Veri

- **Kaynak:** Ethereum ana ağı, açık JSON-RPC uçları. Ücret geçmişi `eth_feeHistory` ile (base fee, blok doluluğu, bahşiş yüzdelikleri), zaman damgaları örneklenmiş blok başlıklarıyla alındı. Ham yanıtlar özgün biçimde saklandı ve değiştirilmedi.
- **Dönem:** 2025-12-01 00:00 → 2026-12-01 00:00 UTC. Geliştirme 309 gün (2.214.694 blok), kilitli test 56 gün (401.927 blok).
- **Bütünlük:** her iki dönemde 12 kontrolün 12'si geçti (eksik blok, sıra, EIP-1559 tutarlılığı vb.). Test bloklarında `next_base_fee[i] = base_fee[i+1]` eşleşmesi %100.
- **İşleme:** bloklar UTC dakika ızgarasına toplandı. Hedef, tahmin anından 5/15/50 dakika sonraki dakikanın son bloğunun base fee'sidir. Ücretler tamsayı wei olarak saklandı, gwei olarak raporlandı.
- **Bilgi kesimi:** `t` anındaki tahmin yalnız zaman damgası `t − 12 sn` veya öncesi olan blokları kullanır (bir blokluk yayılma payı). Takvim bilgisi (saat, haftanın günü) tahmin anında kesin bilindiği için bu kuralın dışındadır.
- **Geliştirme dönemindeki gözlemler** ([docs/eda_ozeti.md](../docs/eda_ozeti.md)): ortanca base fee 0,10 gwei; güçlü gün içi döngü (05:00 UTC'de en düşük, 15:00 UTC'de en yüksek, ~4 kat); hafta sonu ~%40 düşük; nadir ama 10–500 katlık sıçramalar.

---

## 3. Yöntemler

### 3.1 Base fee modelleri
| Model | Açıklama |
|---|---|
| **P (persistence)** | Son bilinen base fee aynen kalır. Referans. |
| **A (EIP-1559 kuralı)** | Kesin bilinen bir sonraki base fee; sonrası için doluluk hedefte varsayılır. Öğrenmesiz. |
| **M_h** | A'nın, doluluğun kendine dönüşünü haftalık katsayılarla hesaba katan sürümü. Öğrenmesiz. |
| **ARIMA/ETS** | Dakikalık log base fee üzerinde tek değişkenli istatistiksel modeller. |
| **Ridge** | Aynı girdilerle doğrusal model, `log(y/P)` hedefi. |
| **ML-saf (LightGBM)** | `log(y/P)` öğrenir; tahmin `P·exp(f)`. Ana ML referansı. |
| **H0 (hibrit)** | `log(y/A)` öğrenir; tahmin `A·exp(f)`. Seçilen hibrit. |
| **H1 (hibrit)** | `log(y/M_h)` öğrenir; tahmin `M_h·exp(f)`. |
| **LGB-log** | Doğrudan `log y` öğrenir (ablasyon). |

Öğrenen bütün modeller aynı girdileri kullanır: ücret geçmişi (son base fee, A ve M_h'ye oranlar, 1/5/30 dakikalık değişimler, oynaklık), blok doluluğu, bilginin yaşı ve takvim. Değişkenlerin ne anlattığı ve ne zaman bilindiği [docs/ozellikler.md](../docs/ozellikler.md) dosyasında.

### 3.2 Eğitim düzeni
- **İleri yürüyen (walk-forward) değerlendirme:** her pazartesi 00:00 UTC'de son 84 günle yeniden eğitim; o haftanın tahminleri bu modelle yapılır. Eğitime yalnız sonucu tahmin anında kesinleşmiş örnekler girer.
- **Bölmeler:** ilk 84 gün yalnız eğitim (ısınma); sonraki 225 gün doğrulama (ilk 8 haftası ayar dönemi); son 56 gün kilitli test.
- **Ayar bütçesi:** ağaç modellerinde sabit bir uzaydan seed 42 ile çekilmiş 20 ayar. ML-saf ve LGB-log 20'sini, hibrit ailesi toplam 20 hak (H0 ve H1 aynı ilk 10 ayarı) dener; bu düzen hibrit aleyhine temkinlidir. Ridge, ARIMA/ETS ve tip modelleri de en çok 20 deneme. Seçim yalnız ayar dönemindeki gwei-MAE ile.
- **Hibrit seçimi:** H0 ile H1 arasındaki seçim test açılmadan önce doğrulamada yapıldı (H0).

### 3.3 Bahşiş, maliyet ve aralıklar
- **Bahşiş:** persistence, log ölçekte EWMA (5 yarı ömür adayı) ve LightGBM (iki hedef ölçeği × 10 ayar). Adaylar ilk denemeden önce ön kayda alındı ([docs/asama6_on_kayit.md](../docs/asama6_on_kayit.md)).
- **Toplam maliyet:** base fee + bahşiş tahmini; 21.000 / 65.000 / 150.000 gas senaryolarında ETH cinsinden.
- **%80 tahmin aralıkları:** ML-saf ve H0 için kuantil LightGBM (%10 ve %90), persistence için eğitim penceresindeki log değişimlerin kuantilleri.

---

## 4. Değerlendirme düzeni

- **Ana ölçüt:** `Skill = 1 − MAE_model / MAE_persistence`, aynı tahmin anlarında. Pozitif değer persistence'tan iyi demektir. MAPE ve R² başlık ölçütü değildir (ücretler 1 gwei'nin altındayken yanıltıcı).
- **Başarı ölçütü (protokol §9):** hibrit H ve referans R için `ΔS = (MAE_R − MAE_H) / MAE_P`. 5 ve 15 dakikada R ∈ {P, ML-saf, H'nin çapası} için altı tek yönlü %95 alt sınırın hepsi > 0 olmalı. Ek olarak ML-saf karşısındaki iki alt sınır ≥ 0,01 ise önceden belirlenmiş araştırma eşiği aşılmış sayılır.
- **Belirsizlik:** eşlenmiş hareketli blok bootstrap (1.440 dakikalık bloklar, 10.000 tekrar, seed 42; aynı blok seçimi bütün modellere). Duyarlılık: 48 ve 72 saatlik bloklar ve Diebold–Mariano (DM) testi.
- **Sıçrama tanımı:** hedef dakika base fee'si önceki 6 saatin medyanının en az 3 katı ve medyandan en az 0,10 gwei yüksekse sıçrama dakikası; aralarında ≤ 10 dakika olanlar tek olay. Sonuçlar sakin ve sıçrama dakikaları için ayrı, olay sayısıyla birlikte verilir.
- **Test kilidi:** test dönemine, bütün seçimler dondurulana kadar yalnız bütünlük kontrolü yapıldı. Tek istisna §8'de.
- **Bağımsız kontroller:** girdiler, rastgele seçilmiş 31 test anında proje kodu kullanılmadan ham bloklardan yeniden üretildi (en büyük fark 1,2×10⁻¹²). Test verisi yeniden işlendiğinde parmak izleri (SHA-256) aynı. Hiçbir base fee modelinde yedek kurala düşülmedi. Üç denetim noktasında (değerlendirme düzeni, test öncesi ilk sonuçlar, nihai sonuçlar) salt okunur gözden geçirme yapıldı.

---

## 5. Sonuçlar

### 5.1 Ön kayıtlı başarı ölçütü — *özgün birincil sınama*

| Karşılaştırma | Ufuk | ΔS | Fark (gwei) | %5 alt sınır | Bileşen |
|---|---|---|---|---|---|
| H0 – P | 5 / 15 | 0,1376 / 0,1445 | 0,0133 / 0,0277 | 0,1145 / 0,1179 | geçti / geçti |
| H0 – A | 5 / 15 | 0,1067 / 0,1308 | 0,0103 / 0,0251 | 0,0878 / 0,1098 | geçti / geçti |
| H0 – ML-saf | 5 | −0,0073 | −0,0007 | −0,0095 | **açık** |
| H0 – ML-saf | 15 | −0,0005 | −0,0001 | −0,0041 | **açık** |
| H0 – ML-saf (bilgi) | 50 | +0,0015 | +0,0005 | −0,0115 | — |

- **Ortak üstünlük sağlanmadı; araştırma eşiği (0,01) aşılmadı.** 48 ve 72 saatlik bloklarla alt sınırlar neredeyse aynı.
- Test öncesi güç notunda saptanabilir fark 5 dk 0,0048, 15 dk 0,0104 idi. 15 dk farkı (−0,0005) bu sınırın altında. 5 dk farkı (−0,0073) sınırdan büyük ama ters yönde; orada sorun yalnız istatistiksel güç değil.
- "Ek üstünlük gösterilemedi" demek "eşdeğer" demek değildir.

### 5.2 Bütün yöntemler — *önceden belirlenmiş ikincil çıktı*

| Model | 5 dk | 15 dk | 50 dk | Doğrulamada (5 / 15 / 50) |
|---|---|---|---|---|
| Persistence, MAE (gwei) | 0,0964 | 0,1918 | 0,3389 | — |
| EIP-1559 kuralı (A) | 0,031 | 0,014 | 0,003 | 0,023 / 0,007 / 0,001 |
| ARIMA/ETS | 0,000 | 0,003 | 0,006 | 0,000 / 0,003 / 0,012 |
| Ridge | 0,081 | 0,112 | **0,303** | 0,043 / 0,079 / 0,180 |
| LGB-log | −0,762 | −0,102 | 0,247 | −0,035 / 0,057 / 0,163 |
| ML-saf (LightGBM) | **0,145** | **0,145** | 0,284 | 0,092 / 0,094 / 0,186 |
| **H0 (seçilen hibrit)** | 0,138 | 0,145 | 0,285 | 0,091 / 0,102 / 0,179 |
| H1 | 0,139 | 0,135 | 0,288 | 0,091 / 0,096 / 0,186 |

- Öğrenen modellerin (LGB-log hariç) persistence'a ve EIP-1559 kuralına karşı kazancı testte doğrulamadakinden yüksek.
- 50 dakikada sıralama doğrulamaya göre değişti: doğrulamada ML-saf (0,186) Ridge'in (0,180) önündeydi, testte Ridge önde (0,303 – 0,284).
- Aynı hedef ve girdilerle ML-saf'ın Ridge'e göre Skill farkı +0,064 / +0,033 / −0,019. Bu farkı model karmaşıklığına bağlamak test sonrası yorumdur; iki modelin kaybı ve eğitimi de farklı (Ridge karesel kayıp, LightGBM L1 ve erken durdurma).
- **Yön doğruluğu** (artış / yatay / azalış, ±%5 bant): H0 0,464 / 0,481 / 0,538; persistence hep "yatay" dediği için 0,271 / 0,210 / 0,166.
- **Takvim bilgisinin katkısı:** ΔS(ML-saf − takvimsiz) 0,002 / 0,007 / 0,012; yalnız 50 dakikada alt sınır pozitif (0,0042).

### 5.3 Ağ koşulları ve haftalık tutarlılık — *önceden belirlenmiş ikincil çıktı*
- **Sakin dakikalar** (73.453): H0 Skill 0,128 / 0,193 / 0,387. **Sıçrama dakikaları** (7.187 dakika, 206 olay): 0,141 / 0,129 / 0,249.
- **Henüz başlamamış sıçramalar:** tutarlı kazanç yok (H0 −0,002 / −0,026 / +0,001). Doğrulamadaki olumsuz bulgu testte de tekrarlandı: modeller sıçramayı başlamadan önce yakalayamıyor.
- **Haftalık:** H0, H1, ML-saf ve Ridge, 9 haftanın 9'unda, üç ufukta da P'yi ve A'yı geçti. LGB-log yalnız 7 / 8 / 9 haftada. İlk ve son hafta kısmi.
- **H0 – ML-saf haftalık:** H0, 5 dk'da 9 haftanın 4'ünde, 15 dk'da 8'inde, 50 dk'da 3'ünde önde.
- **Sırayla bir hafta dışarıda bırakma:** 5 dk farkı her durumda negatif (−0,0079 … −0,0058). 15 dk farkı yalnız 26 Ekim haftası çıkarılınca pozitife dönüyor (+0,0076); başka hiçbir hafta işareti değiştirmiyor.

![Haftalık tutarlılık](figures/2_haftalik_tutarlilik.png)

### 5.4 Bahşiş ve toplam maliyet — *önceden belirlenmiş ikincil çıktı*

| Ufuk | Bahşiş persistence MAE (gwei) | EWMA Skill | LightGBM Skill |
|---|---|---|---|
| 5 dk | 0,097 | 0,362 | 0,382 |
| 15 dk | 0,103 | 0,368 | 0,361 |
| 50 dk | 0,113 | 0,359 | 0,362 |

- Maliyet hesabında ön kayıtlı kurala göre (ayar döneminde hatası düşük olan) EWMA seçildi. Bahşiş LightGBM'i 3 (5 dk) ve 13 (50 dk) satırda ön kayıtlı yedeğe düştü; EWMA hiç düşmedi.
- **Toplam maliyet** (H0 + EWMA): Skill 0,267 / 0,216 / 0,304. 21.000 gas'lık bir transferde ortalama mutlak hata ≈ 2,7 / 4,5 / 6,3 ×10⁻⁶ ETH (persistence 3,6 / 5,7 / 9,1 ×10⁻⁶).
- Bu bir **tahmin hatası** ölçümüdür; işlem zamanlamasından sağlanan tasarruf ölçülmedi.

![Bahşiş tahmini](figures/4_bahsis_tahmini.png)

### 5.5 Tahmin aralıkları — *önceden belirlenmiş ikincil çıktı*
- %80 aralıkların kapsama oranı: persistence aralığı 0,808 / 0,796 / 0,790; ML-saf 0,781 / 0,773 / 0,762; H0 0,778 / 0,772 / 0,759. Basit aralık nominal değere daha yakın.
- Sıçrama dakikalarında bütün aralıkların kapsaması %80'in altında (0,30–0,69). Doğrulamadaki olumsuz bulgu tekrarlandı.

![Aralık kapsaması](figures/5_aralik_kapsama.png)

---

## 6. Keşif yorumları — *test sonrası keşif*

### 6.1 Aşırı sıçrama haftası (26 Ekim – 1 Kasım 2026)
Bu hafta base fee 252,8 gwei'ye çıktı. O haftanın eğitim penceresindeki (önceki 84 gün) en yüksek değer 24,0 gwei idi. H0'ın persistence'a karşı kazancının 5 ve 15 dakikada ~%58–61'i, 50 dakikada ~%70'i bu haftadan geliyor. 15 dakikadaki hibrit–LightGBM farkının işareti yalnız bu hafta çıkarıldığında değişiyor. Bu haftayı öne çıkarmak test sonrası bir okumadır; hüküm bütün test dönemi üzerinde tanımlıdır ve değişmez. "O hafta olmasaydı" iddiası kurulmaz.

![Aşırı sıçrama](figures/3_asiri_sicrama.png)

### 6.2 LGB-log'un çöküşü
LGB-log 5 dakikada Skill −0,762 verdi. Toplam mutlak hatasının %75'i aşırı haftada (o hafta MAE 1,02 gwei, persistence 0,41); hafta dışında 0,048 gwei, persistence 0,051. Model ücret düzeyini doğrudan log ölçekte tahmin ediyor; gerçek değer 252,8 gwei iken en yüksek 5 dakika tahmini 7,6 gwei'de kaldı. Olası açıklama: ağaç modelleri eğitimde gördükleri hedef aralığının dışına tahmin üretmekte zorlanır. Son değere göre oran tahmin eden modeller (ML-saf, H0, H1) bu sorunu yaşamadı. Bu bir nedensellik iddiası değildir.

### 6.3 Bootstrap ile DM testi neden farklı görünüyor?
DM testinde H0 – P için tek yönlü p 0,034 (5 dk) ve 0,044 (15 dk); altı p'ye Holm düzeltmesi uygulanınca hiçbir bileşen tek başına "kanıtlanmış" diye duyurulamıyor. Bootstrap alt sınırları ise açıkça pozitif. İki yöntemin standart hataları neredeyse aynı (H0–P 5 dk: bootstrap 0,00731, HAC 0,00725 gwei). Ayrım, sağa çarpık bootstrap dağılımının alt kuyruğu ile DM'in simetrik normal yaklaşımından geliyor. Kazancın büyük kısmının tek haftada toplandığı 56 günlük bir örneklemde normal yaklaşımın kesinliği sınırlıdır. HAC bandını 720–4.320 dakika arasında değiştirmek p'yi 0,031–0,045 aralığında tutuyor. Hüküm protokolde önceden belirlenen bootstrap ile verildi; DM duyarlılık analizi olarak raporlandı.

---

## 7. Sınırlılıklar
- **Tek test dönemi:** 56 gün, 206 sıçrama olayı. Sonuçların bir kısmı tek bir aşırı haftaya duyarlı.
- **Tek ağ, tek dönem:** yalnız Ethereum L1, 2025-12 → 2026-12; gas limit dönem boyunca 60 milyon, ücretler çoğunlukla 1 gwei'nin altında. Başka rejimlere genelleme sınanmadı.
- **Veri:** mempool (bekleyen işlemler) ve fiyat verisi kullanılmadı.
- **Sıçrama etiketi** hedef dakikanın gerçekleşen ücretini kullanır; geriye dönük hata ölçümü içindir, canlı anda yöntem seçmek için kullanılamaz.
- **Ekonomik fayda ölçülmedi;** maliyet sonuçları tahmin hatasıdır, tasarruf değildir.
- **Çerçeve** (yöntemlerin genel karşılaştırması) test sonucu görüldükten sonra benimsendi. Testten "en iyi yöntem" seçilmez; aynı 56 gün hem seçimin hem üstünlüğün kanıtı sayılamaz.
- Hesaplama maliyeti ölçülmedi.

## 8. Test kilidindeki tek istisna
Proje başında (2026-12-03), test dönemi sınırı belirlenmeden önce RPC sağlayıcı erişimini denemek için yapılan bir yoklama, sonradan test dönemine düşen tek bir bloğun (26.330.281, ~2026-11-03) base fee değerini (≈ 0,038 gwei) ekrana yazdı ve sağlayıcı karşılaştırma notuna kaydetti ([docs/saglayici_karsilastirma.md](../docs/saglayici_karsilastirma.md)). Bu tek değer dışında test dönemine ait hiçbir değer, dağılım ya da grafik test açılmadan önce görülmedi. Hiçbir model ya da ayar seçimi bu değere dayanmaz.

## 9. Sonuç ve sonraki adımlar
Kilitli testte öğrenen modeller, 5–50 dakika ufuklarında hem persistence'tan hem tek başına EIP-1559 kuralından açıkça daha iyi tahmin yaptı. Ön kayıtlı hibrit hipotezi ise sağlanmadı: EIP-1559 çapasının, aynı bilgiyi girdi olarak alan saf LightGBM'e göre ek değeri gösterilemedi. 50 dakikada doğrusal bir model (Ridge) en düşük hatayı verdi. Belirsizlik aralıkları ve sıçramaları önceden yakalama zayıf kaldı.

V2'de (ayrı ön kayıtlarla, 2026-12-01 sonrası yeni veride): bütün dondurulmuş yöntemlerin canlı ileri testi, P ağırlıklı eğitimin ön kayıtlı denemesi ([docs/on_kayit_p_agirlikli.md](../docs/on_kayit_p_agirlikli.md)) ve tek bir "şimdi gönder / bekle" politikasının ekonomik simülasyonu planlanıyor ([docs/cerceve_eki.md](../docs/cerceve_eki.md)).

## 10. Yeniden üretilebilirlik
- Kod, ayarlar ve testler bu depoda; kurulum `requirements.lock.txt` ile (Python 3.11.9).
- Kilitli test sonuçları ham veriden `python -m src.yeniden_uretim --config config/isleme.yaml` ile ayrı bir klasörde yeniden üretilebilir. Komut önce kodun ve ayarların dondurma anındakiyle aynı olduğunu denetler (`config/dondurma_manifesti.json`), sonra üretilen tabloları `results/v1/` ile karşılaştırır.
- Ayrıntılı aşama özetleri: [docs/](../docs/); ölçütler ve kurallar: [docs/protokol.md](../docs/protokol.md); deney kayıtları: [deneyler/kayit.csv](../deneyler/kayit.csv).
- Geliştirmede yapay zekâ kodlama ve denetim araçlarından yararlanıldı. Raporlanan her sayı bu depodaki kod ve veri hattından üretildi.
