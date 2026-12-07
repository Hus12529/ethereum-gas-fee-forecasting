# Değerlendirme protokolü (v3 — onaylandı, 2026-12-06)

> **Ne bu dosya?** Başarıyı nasıl ölçeceğimizi, sonuçlar görülmeden önce yazıp sabitler (KURALLAR §4). **Proje sahibi 2026-12-05'te onayladı ([YENİ] maddeler dahil); git etiketi `protokol-v1` ile donduruldu.** **v2 (2026-12-05):** D1 denetiminin önerdiği 8 metin düzeltmesi işlendi, proje sahibi onayladı, etiket `protokol-v2`. Bunlar v1'in açık bıraktığı ya da kendi içinde çeliştiği ayrıntılardır; sonuçlara bakılarak seçilmedi, kod değişikliği gerektirmedi. Değişen yerler **[v2]** ile işaretli; liste: [docs/protokol_v2_taslak.md](protokol_v2_taslak.md). **v3 (2026-12-06):** D1/D2 denetimlerinin bulduğu 3 metin netleştirmesi (persistence aralığı formülü, erken durdurma gün sayısı, tip seçimlerinin zamanlaması); sonuçlara bakılarak seçilmedi, base fee nokta sonuçlarını ve başarı ölçütünü değiştirmez; proje sahibi onayladı, etiket `protokol-v3`. Değişen yerler **[v3]** ile işaretli; liste: [docs/protokol_v3_taslak.md](protokol_v3_taslak.md). Sonradan değişirse eski etiket korunur, yeni sürüm (v4…) açılır ve gerekçesi proje karar kaydına yazılır (§4.2).
> **Dayanaklar:** veri sözleşmesi v0.2 ([docs/veri_sozlesmesi.md](veri_sozlesmesi.md)); hibrit tasarım kararı (2026-12-05, onaylı); geliştirme dönemi bulguları ([docs/eda_ozeti.md](eda_ozeti.md)).
> **Kaynak etiketleri:** **[OK]** onaylı hibrit tasarım kararı · **[VS]** onaylı veri sözleşmesi · **[YENİ]** taslakta yeni öneriydi; proje sahibi onayladı · **[v2]** D1 denetimi sonrası metin düzeltmesi (proje sahibi onayladı) · **[v3]** D1/D2 sonrası metin netleştirmesi (proje sahibi onayladı, 2026-12-06).
> **Tarih:** 2026-12-05

## Sade özet

- **Ne tahmin ediliyor?** Her dakikanın sonunda, 5, 15 ve 50 dakika sonraki base fee ve bahşiş (tip). Tanım veri sözleşmesinde.
- **Veri nasıl bölünüyor?**
  - İlk 84 gün yalnız ilk eğitim için kullanılıyor (ısınma).
  - Sonraki 225 gün **doğrulama**: modeller burada kuruluyor, ayarlanıyor ve seçiliyor.
  - Son 56 gün **kilitli test**: en sonda tek bir kez açılacak.
- **Modeller nasıl eğitiliyor?** Her pazartesi 00:00 UTC'de son 84 günün verisiyle yeniden eğitiliyor ve o haftanın tahminlerini yapıyor. Kullanılan veri yalnız o anda sonucu belli olmuş örnekler.
- **Başarı nasıl ölçülüyor?**
  - Ana ölçüt **Skill**: "ücret aynı kalır" tahminine göre hatanın yüzde kaç azaldığı.
  - Hibritin başarılı sayılması için 5 ve 15 dakikada üç rakibi birden şans eseri olmayacak biçimde yenmesi gerekiyor.
- **Ayar hakları eşit.** Her model ailesi her ufuk için en fazla 20 ayar denemesi yapabiliyor. Hibritin iki çeşidi (H0 ve H1) bu 20 denemeyi paylaşıyor.
- **Yeni öneriler.** **[YENİ]** etiketli maddeler ortak kararda olmayan ayrıntılar: ayar dönemi, ayar bütçesi, aralık tahmini, yön doğruluğu, özelliklerin tam tanımı.

---

## 1. Dönemler ve bölmeler

| Bölüm | Hedef dakikası başlangıcı (UTC) | Süre | Kullanım |
|---|---|---|---|
| Isınma | 2025-12-01 00:00 → 2026-02-23 00:00 | 84 gün | Yalnız eğitim verisi; hiçbir ölçüt raporlanmaz **[OK]** |
| Doğrulama | 2026-02-23 00:00 → 2026-10-06 00:00 | 225 gün (≈32 hafta) | Ayar, aday seçimi, ablasyon, güç notu **[OK]** |
| ↳ Ayar dönemi | 2026-02-23 00:00 → 2026-04-20 00:00 | ilk 8 hafta | Yalnız ayar denemelerinin karşılaştırıldığı alt dönem **[YENİ]** |
| Kilitli test | 2026-10-06 00:00 → 2026-12-01 00:00 | 56 gün | Aşama 7'de tek nihai değerlendirme **[VS]** |

- Dönem üyeliği hedef dakikasının başlangıcıyla belirlenir: `hedef_dakika_bas = t + (h−1)·60` **[VS §8]**.
- Doğrulamadaki güven aralıkları keşif amaçlıdır. Ana iddia yalnız Aşama 7'de kurulur **[OK]**.

## 2. Bilgi kesimi ve eğitim örnekleri

- **Girdiler:** `t` anında yalnız `ts ≤ t − 12 sn` olan bloklar kullanılır. Takvim bilgisi bu kuralın dışındadır, çünkü tahmin anında kesin bilinir **[VS §2]**.
- **Etiketler:**
  - `T` anında eğitilen bir model yalnız `etiket_zamani_h = t + 60·h + 12 ≤ T` olan örneklerle eğitilir **[VS §2, OK]**.
  - Hedefi eksik olan örnekler eğitime girmez.
- **Eğitim penceresi:** `T − 84 gün ≤ t` ve `etiket_zamani_h ≤ T` **[OK]**.
- **Ölçekleme ve kestirim:** Ölçekleyiciler, mekanistik katsayılar ve model parametreleri yalnız bu pencereden kestirilir **[KURALLAR §2.3, §2.6]**.

## 3. İleri yürüyen (walk-forward) düzen

- **Yeniden eğitim anı:** her **pazartesi 00:00 UTC** **[OK; gün seçimi YENİ]**.
- `[T, T+7 gün)` aralığındaki tahmin anları için `T`'de eğitilen model kullanılır. Yani tahmin anı `t` için `T`, `t`'den önceki (ya da `t`'ye eşit) son pazartesi 00:00 UTC'dir; bu kural istisnasızdır.
- **[v2] Doğrulamanın ilk sınırı:** Hedefi doğrulamaya düşen ama tahmin anı 2026-02-22 (pazar) olan satırlar (5/15/50 dk için 4/14/49 satır) **2026-02-16 modeliyle** tahmin edilir; bu modelin kullanılabilir geçmişi 77 gündür. 2026-02-23 modeli bu satırlar için sonradan kesinleşen etiketleri göreceğinden kullanılamaz. Doğrulama için gerekli eğitim anları: 2026-02-16 → 2026-10-05 (34 an). (v1'deki "ilk an 2026-02-23" ifadesi bu satırlarla çelişiyordu.)
  - Test başlangıcı (2026-10-06, salı) bu haftanın içine düşer. Ayrı bir istisna uygulanmaz: o hafta 2026-10-05'te eğitilen modelle tahmin edilir.
- **Aşama 7'de** aynı haftalık takvim test boyunca otomatik sürer **[YENİ, açık yazılır]**:
  - Her pazartesi, o ana kadar sonucu belli olmuş test etiketleri de eğitime girer. Gerçek kullanımda da böyle olurdu ve sızıntı değildir (§2).
  - Ayarlar ve takvim test açılmadan dondurulur; test sonuçları görüldükten sonra ayar yapılmaz (KURALLAR §3.4).
- **Erken durdurma:** Ağaç modellerinde eğitim penceresinin kronolojik olarak son 7 günü (tahmin anı `t`'ye göre) erken durdurma için ayrılır. Model pencerenin son 7 günü dışındaki kısmında eğitilir (tam pencerede 77 gün; veri başlangıcının pencereyi kısalttığı 2026-02-16 modelinde 70 gün) **[YENİ; v3 netleştirme]**.
  - **[v2]** Eğitim kısmının son örneklerinin etiketleri erken durdurma dönemine taşabilir (≤ 50 dk). Etiketlerin hepsi `T`'de bilindiği için sızıntı değildir. Erken durdurma puanı bağımsız bir performans sonucu olarak raporlanmaz.

## 4. Modeller

### 4.1 Base fee için kural tabanlı çapalar (öğrenmesiz)

- **P (persistence):** bilinen son bloğun base fee'si (`son_base_fee`). Skill'in paydası **[KURALLAR §4.3]**.
- **A:** bilinen son bloğun `next_base_fee` değeri. Bu, bir sonraki bloğun protokolce kesin belirlenen ücreti **[OK]**.
- **M_h (kısa süreli doluluk tepkili çapa)** **[OK; ayrıntı YENİ]**:
  - **Tanımlar:**
    - `n` = bilinen son blok, `r_n` = onun doluluk oranı (`gas_used_ratio`).
    - `N` = `slot_sayisi(t, h, ts_n)`: bilinen bloktan hedef dakikanın son olası slotuna kadar olan slot sayısı (mevcut kod).
  - **Formül:**
    - `log M_h = log A + Σ_{j=1}^{min(4, N−1)} log(1 + (2·r̂_j − 1)/8)`.
    - Burada `r̂_j = kırp(0,5 + β_j·(r_n − 0,5), 0, 1)`.
    - 4. bloktan sonra `r̂ = 0,5` alınır (çarpan 1).
    - Hedef bloğun kendi doluluğu çarpıma girmez.
  - **β_j'nin kestirimi:** j = 1…4 için ayrı ayrı, sabit terimsiz en küçük kareler. Regresyon `(r_{i+j} − 0,5)` ~ `(r_i − 0,5)` biçiminde. Kullanılan bloklar, eğitim penceresinde `ts ≤ T − 12 sn` olan ardışık blok numaraları. Negatif katsayıya izin verilir. Katsayılar her pazartesi yeniden kestirilir.
    - **[v2]** Bloklar `max(veri_bas, T − 84 gün) ≤ ts ≤ T − 12 sn` (veri_bas = 2025-12-01 00:00 UTC); yalnız iki ucu bu kümede olan `(i, i+j)` çiftleri kullanılır. Bir j için `Σ (r_i − 0,5)² = 0` ise o `β_j = 0`.
    - **[v2]** Her tahmin anı `t`, kendi haftasının (`t`'den önceki son pazartesi) β'sını kullanır; eğitim satırları da dahil (KURALLAR §2.6).
  - **Yetersiz geçmiş:** Geçmiş 7 günden kısaysa `β_j = 0` alınır (`M_h = A`) ve bu durum sayılır. **[v2]** Geçmiş süresi `T − max(veri_bas, T − 84 gün)` olarak ölçülür. Yalnız ısınmanın ilk haftasında olur, ölçüte girmez.
  - **[v2] Ufuklar:** 5/15/50 dk ufuklarında `N − 1 ≥ 4` olduğu için M_h üç ufukta **aynıdır**. Ufuklar arasındaki Skill farkı hedeflerden gelir.
- **Eski sabit-k mekanistik model** (`mekanistik_yaklasik`, k ∈ {1, 5, 25, 100}): olumsuz referans olarak raporlanır **[OK]**.

### 4.2 Öğrenen modeller (base fee)

Hepsi her ufuk için ayrı LightGBM modeli, log ölçekte **L1 (medyan) kaybı** kullanır. Tahmin gwei'ye geri çevrilir **[OK]**.

| Model | Öğrendiği | Tahmin | Rolü |
|---|---|---|---|
| **ML-saf** | `log(y/P)` | `P·exp(f)` | Ana ML referansı **[OK]** |
| **H0** | `log(y/A)` | `A·exp(f)` | Hibrit adayı **[OK]** |
| **H1** | `log(y/M_h)` | `M_h·exp(f)` | Hibrit adayı **[OK]** |
| **LGB-log** | `log y` | `exp(f)` | İkincil ablasyon **[OK]** |
| Ridge, ARIMA/ETS | Aşama 4'te tanımlanır | | Klasik karşılaştırma (yol haritası) |

- **Aynı bilgi:** Bütün öğrenen modeller aynı özellik kümesini alır (§5) **[OK]**.
- **Hibrit seçimi** **[OK; eşitlik eşiği YENİ]**:
  - Doğrulamanın 225 gününün tamamında, 5 ve 15 dakikalık Skill'lerin eşit ağırlıklı ortalaması yüksek olan aday seçilir.
  - Ortalamalar arasındaki fark 0,001'den küçükse eşitlik sayılır ve basit olan **H0** seçilir.
  - Seçilen aday, ayarları ve takvim Aşama 7'den önce dondurulur.

### 4.3 Tip

- **Tip persistence:** bilinen son **boş olmayan** bloğun `tip_blok_p50` değeri **[YENİ]**.
  - Boş blokta tip gözlenmez (sözleşme §4). Mevcut kod son bloğun değerini alıyor; Aşama 3'te düzeltilecek.
  - Etkisi çok küçük: geliştirmede blokların ~%0,04'ü boş.
- **Hibrit yok:** Tipe ait bir mekanistik kural olmadığı için hibrit tasarlanmaz. İstatistiksel ve ML modelleri ayrı değerlendirilir **[OK]**.
- **Model ayrıntıları:** Hedef ölçeği ve aykırı değere dayanıklılık (ör. `log(tip + c)`) yalnız doğrulamanın ayar döneminde seçilir. Bu seçimler de §6'daki bütçeye dahildir. **[v3]** Tip modelleri Aşama 6'da kuruldu: adaylar, ölçekler ve bütçe ilk tip denemesinden önce [docs/asama6_on_kayit.md](asama6_on_kayit.md) ile kaydedildi (2026-12-06).

## 5. Özellikler (bütün öğrenen modellerde aynı) **[OK; tam tanım YENİ]**

Her özellik `t` anında yalnız `ts ≤ k(t) = t − 12 sn` bloklarından hesaplanır. Ücretler gwei'dir; log, doğal logaritmadır. Ayrıntılı tablo: [docs/ozellikler.md](ozellikler.md). **[v2]** Standart sapma nüfus standart sapmasıdır (ddof = 0); pencerede 2'den az fark varsa değer boştur. `log(M_h/P)` üç ufukta aynıdır (§4.1).

| Grup | Özellikler |
|---|---|
| A: ücret geçmişi | `log P`, `log(A/P)`, `log(M_h/P)`; `w` ∈ {1, 5, 30} dk için `log(P / bf[k(t) − w])` (`bf[s]` = `ts ≤ s` olan son bloğun base fee'si); `(k(t) − 5 dk, k(t)]` ve `(k(t) − 30 dk, k(t)]` pencerelerinde blokdan bloğa log base fee değişiminin standart sapması |
| A (tip) | `log(tip_son + c)`; son 1 ve 5 dakikalık pencerede `tip_pencere_medyan_p50` için `log(· + c)`. `c = 0,001 gwei` |
| B: doluluk | Son 5 bloğun `r − 0,5` değerleri (ayrı ayrı); son 25 bloğun ortalama `r − 0,5` değeri |
| B: bilgi durumu | `bilgi_yasi_sn` |
| C: takvim | Hedef dakika başlangıcının UTC saati (0–23) ve haftanın günü (0–6) |

- **D grubu** (blob ücreti vb.) ana kümede yok. Yalnız Aşama 4'teki değişken grubu ablasyonunda eklenir.
- **Takvim ablasyonu:** C grubu çıkarılarak ayrıca raporlanır **[OK]**.

## 6. Ayar bütçesi **[OK ilkesi; sayılar YENİ]**

- **Arama uzayı:** Ağaç modellerinde sabit bir uzaydan seed 42 ile 20 ayar kombinasyonu bir kez çekilir; liste dosyaya yazılır. Uzay:
  - `num_leaves` ∈ {15, 31, 63, 127}
  - `learning_rate` ∈ {0,02; 0,05; 0,1}
  - `min_data_in_leaf` ∈ {50, 200, 1000}
  - `feature_fraction` ∈ {0,7; 0,9; 1,0}
  - `bagging_fraction` ∈ {0,7; 1,0}
  - `lambda_l2` ∈ {0, 1, 10}
  - en çok 2.000 ağaç ve erken durdurma.
- **Kimin kaç hakkı var (her ufuk için):**
  - **ML-saf:** 20 ayarın tamamı.
  - **LGB-log:** 20 ayarın tamamı.
  - **Hibrit ailesi:** toplam 20 hak. **H0** ilk 10 ayarı, **H1** aynı ilk 10 ayarı dener.
  - Not: Bu düzen hibrit aleyhine temkinli. ML-saf 20 ayar arasından seçerken her hibrit adayı 10 ayar arasından seçiyor.
- **Seçim:** Her model ve ufuk için ayar, yalnız **ayar döneminde** (doğrulamanın ilk 8 haftası, haftalık yeniden eğitimle) gwei-MAE'si en düşük olan kombinasyondur. Seçilen ayar sonra 225 günün tamamında çalıştırılır.
- **Diğer modeller:** Ridge, ARIMA/ETS ve tip modelleri de en çok 20 deneme hakkına sahiptir. Arama listeleri denemeler başlamadan önce yazılır (Ridge, ARIMA/ETS: Aşama 4; **[v3]** tip modelleri: Aşama 6, [docs/asama6_on_kayit.md](asama6_on_kayit.md)).
- **Tohum ve tekrarlanabilirlik:** seed 42. LightGBM `deterministic=True` ve sabit iş parçacığı sayısıyla çalışır.

## 7. Ölçütler **[KURALLAR §4.1; ayrıntı YENİ]**

Her ufuk ve hedef türü için, bütün modeller **aynı geçerli örnek kümesinde** ölçülür. Bu küme, hedefi geçerli olan ve `gecmis_yok = 0` olan anlardır **[VS §4]**.
- **[v2] Tip için ek koşul:** bilgi kesimine kadar en az bir boş olmayan blok bilinmelidir. Yoksa tip persistence ve yedeği tanımsızdır; satır tip ölçütü dışında kalır ve sayılır (pratikte yalnız veri döneminin ilk saniyelerinde).

- **MAE (gwei)** ve **Skill_h = 1 − MAE_model / MAE_P** (ana ölçüt). P, aynı anlardaki son-değer persistence'ıdır.
- **RMSE (gwei):** ikincil ölçüt; aykırı değerlerden çok etkilenir.
- **Aralık kapsaması ve genişliği:**
  - %80 aralık `[q10, q90]` olarak tanımlanır.
  - Aralığı veren modeller: ML-saf ve seçilen hibrit (aynı ayarlarla eğitilmiş q10/q90 kuantil LightGBM'leri) ile persistence aralığı. **[v3]** Persistence aralığı `[P·exp(q10), P·exp(q90)]`'dır; `q10`, `q90` eğitim penceresindeki `log(y/P)` dağılımının %10 ve %90 dilimleridir.
  - Raporlanan: kapsama oranı (hedef %80) ve ortalama genişlik (gwei).
  - Bu ölçüt başarı iddiasına girmez.
- **3 sınıflı yön doğruluğu** (**[v2]** yalnız base fee için raporlanır; tip 0 olabildiği için `y/P − 1` tanımsız kalabilir):
  - Gerçek sınıf `y/P − 1` değerine göre belirlenir: > +%5 **artış**, < −%5 **azalış**, arası **yatay**.
  - Tahmin sınıfı `ŷ/P − 1` ile aynı kurala göre belirlenir.
  - Doğruluk oranı ve sınıf sayıları verilir. Persistence her zaman "yatay" der.
- **MAPE/sMAPE ve düz R²** başlık ölçütü değildir **[KURALLAR §4.4]**.
- **Birim:** wei'de hesap, gwei'de gösterim; Skill boyutsuzdur.

## 8. Yedek kural ve eksikler **[VS §4–5]**

- `gecmis_yok = 1` olan anlar bütün modellerin ölçütünden çıkar ve sayılır.
- Bir model kendi girdisi için yeterli geçmişe sahip değilse ya da sayısal taşma veya geçersiz değer (NaN, sonsuz, ≤ 0) üretirse, o anda **son-değer persistence** kullanılır. Bu yedek kullanımı model başına sayılır ve raporlanır.
- Tip için yedek, tip persistence'ıdır (§4.3).
- Eksik tip (boş hedef blok) ile gerçek sıfır tip ayrı tutulur. Gösterim sütunları eğitimde ve ölçütte kullanılmaz.

## 9. Başarı ölçütü (base fee) **[OK]**

- **Fark tanımı:** Seçilen hibrit **H** ve referans **R** için `ΔS_h(R) = (MAE_R,h − MAE_H,h) / MAE_P,h`.
- **Ortak üstünlük:** Aşama 7 testinde, **h = 5 ve h = 15** için altı alt sınırın **hepsi > 0** olmalı:
  - R = P (persistence; bu durumda ΔS = Skill),
  - R = ML-saf,
  - R = H'nin düzeltmesiz çapası (H0 seçildiyse A, H1 seçildiyse M_h).

  Alt sınır, tek yönlü %95 alt güven sınırıdır.
- **Pratik üstünlük:** Ek olarak ML-saf karşısındaki iki alt sınır da **≥ 0,01** ise bu eşiğe ulaşılmış sayılır.
- Bu tek bir kesişim–birleşim iddiasıdır. Her bileşen tek yönlü %5'te sınanır. Bileşenlerden biri ayrıca "kanıtlanmış" diye duyurulacaksa **Holm** düzeltmesi uygulanır.
- **Başarı sağlanmazsa:** Hangi ufukta, hangi referansa karşı, hangi eşiğin açık kaldığı yazılır. Gwei cinsinden fark, ΔS ve alt sınır verilir.

## 10. Belirsizlik **[OK; uygulama ayrıntısı YENİ]**

- **Ana yöntem: eşlenmiş hareketli blok bootstrap.**
  - Bloklar, test döneminin UTC dakika ızgarası (80.640 dakika) üzerinde tanımlanır. Her model ve ufuk, seçilen bloklara düşen kendi geçerli dakikalarını kullanır.
  - Uzunluğu 1.440 dakika olan bloklar, rastgele başlangıç noktalarıyla (dairesel olmayan) seçilir. Toplam uzunluk 80.640 dakikaya ulaşana kadar çekilir; fazlası kesilir.
  - **Aynı blok seçimi** bütün modellere ve ufuklara uygulanır.
  - 10.000 tekrar, seed 42. Her tekrarda `MAE_P` paydası yeniden hesaplanır.
  - Alt sınır, bootstrap dağılımının %5'lik dilimidir.
- **Duyarlılık kontrolleri:**
  - 48 ve 72 saatlik bloklar.
  - Eşlenmiş mutlak hata farklarında Diebold–Mariano testi (Bartlett HAC, 1.440 dakika bant).
- **Güç (saptanabilir fark) notu:**
  - Test açılmadan önce (Aşama 5 sonu, D2'den önce) doğrulama tahminleriyle hazırlanır.
  - Doğrulamadaki her 56 günlük pencere için (7 gün adımla) ΔS'nin bootstrap standart hatası hesaplanır.
  - Bu hataların medyanı `SE_56` olarak alınır. Saptanabilir en küçük fark ≈ `2,49 · SE_56` (tek yönlü %5 anlamlılık, %80 güç).
  - Not, sonuçtan bağımsız olarak yayımlanır.

## 11. Sıçrama ve alt kümeler **[OK]**

- **Sıçrama dakikası:** hedef dakika base fee'si `B` için iki koşul birlikte aranır:
  - `B ≥ 3·m`,
  - `B − m ≥ 0,10 gwei`.

  Burada `m`, önceki 6 saatin geçerli dakika sonu base fee'lerinin medyanıdır (yalnız geçmiş). **[v2]** Medyan için en az **180 geçerli dakika** gerekir; daha azsa o dakika işaretlenmez.
- Aralarında en fazla 10 dakika olan işaretli dakikalar tek olay sayılır.
- Geliştirmede bu tanım dakikaların %6,02'sini ve 850 olayı veriyor (EDA ile ölçüldü).
- **Sakin dakika:** sıçrama olmayan dakika.
- **Sıçrama ve sakin alt kümeleri için yayımlananlar:** dakika MAE'si, dakika ve olay sayısı, her olaya eşit ağırlık veren MAE.
- **"Önceden yakalama" yorumu:** yalnız tahmin anında henüz başlamamış olaylar üzerinden yapılır.
- **Sonuç yönünden bağımsız yayımlananlar:**
  - 50 dakika ufku,
  - takvim ablasyonu,
  - haftalık eşlenmiş MAE farkları,
  - sırayla bir haftayı dışarıda bırakma sonuçları,
  - LGB-log,
  - M_h–A ve H1–H0 karşılaştırmaları (ikincil ablasyon).

## 12. Kayıt ve sürüm

- Her çalıştırma `deneyler/kayit.csv`'ye yazılır: commit, komut, protokol sürümü, ayarlar, sonuç **[KURALLAR §7.3]**.
- Ayar listeleri, seçilen ayarlar ve hibrit seçimi `config/` altında dosyaya yazılıp commit edilir. Aşama 7 öncesi son hâl git etiketiyle dondurulur.
- **Protokol sürümü:** `protokol-v3` (2026-12-06; D1/D2 sonrası 3 metin netleştirmesi). Önceki: `protokol-v2` (2026-12-05), `protokol-v1` (2026-12-05). Değişiklik olursa `protokol-v4`… (KURALLAR §4.2).

## Ek: Aşama 3'te yapılacak doğrulamalar (protokol değil, iş listesi)

1. Tip persistence'ının boş blok düzeltmesi (§4.3) ve testi.
2. Ölçüt kodu: Skill, MAE, RMSE, kapsama, yön doğruluğu, bootstrap ve DM (birim testleriyle).
3. Walk-forward iskeleti: haftalık eğitim anları, eğitim penceresi ve etiket zamanı kontrolü (birim testleriyle).
4. A ve M_h çapalarının doğrulama dönemindeki düzeltmesiz sonuçları.
5. Sözleşme §6'daki çok adımlı oran formülü hatasının deneysel ölçümü (gerçekleşen doluluklarla 25/75/250 adım).
6. D1 denetimi (test dosyaları açılmadan).
