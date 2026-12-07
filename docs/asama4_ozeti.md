# Aşama 4 özeti: klasik ve öğrenen modeller, değişken katkısı

> **Tarih:** 2026-12-05 · **Kod:** öğrenen modeller `d87bda7`, ARIMA/ETS `f077b0b` · **Veri:** tam çekim, sözleşme v0.2 · **Protokol:** `protokol-v2` · **Durum:** proje sahibi onayladı (2026-12-05), etiket `asama-4-bitti`
> **Düzeltme notu (2026-12-05, onaydan sonra):** Bir yorum denetiminden sonra dört ifade düzeltildi ve **[düzeltme]** ile işaretlendi. Sayılar ve sonuçlar değişmedi; onaylanan sürüm `asama-4-bitti` etiketinde.
> Bu sade bir özet; ayrıntılar bağlantılı dosyalarda. Bütün sonuçlar **yalnız geliştirme verisinden** geliyor. Kilitli test dönemine bakılmadı.
> Sonuç dosyaları `data/processed/sonuclar/asama4/` altında. Deney kayıtları: `ml-ayar-01`, `ml-dogrulama-01`, `ml-ablasyon-01`, `arima-ets-ayar-01`, `arima-ets-dogrulama-01` ([deneyler/kayit.csv](../deneyler/kayit.csv)).

## Ne yapıldı?
1. **Arama listeleri denemelerden önce donduruldu** (`746e036`). Liste, sonuçlar görülmeden yazıldı ve sonradan değiştirilmedi.
   - LightGBM için 20 ayar: [config/ayar_lightgbm.yaml](../config/ayar_lightgbm.yaml).
   - Ridge için 20 ayar, ARIMA/ETS için 14 deneme ve ablasyon kümeleri: [config/ayar_diger.yaml](../config/ayar_diger.yaml).
2. **Öğrenen modeller** → [src/modeller/ogrenen.py](../src/modeller/ogrenen.py), [src/ml_calistir.py](../src/ml_calistir.py). Hepsi aynı haftalık eğitim düzeninde çalışıyor: her pazartesi son 84 günle yeniden eğitim. Modeller:
   - **ML-saf:** LightGBM, ücretin bugünkü değere göre ne kadar değişeceğini öğreniyor.
   - **H0 ve H1 (hibrit):** LightGBM, A çapasının ya da mekanistik M_h çapasının hatasını düzeltmeyi öğreniyor.
   - **LGB-log:** LightGBM, ücretin kendisini log ölçekte öğreniyor.
   - **Ridge:** basit doğrusal model; ML-saf ile aynı hedef ve girdiler.
3. **ARIMA/ETS** → [src/modeller/istatistik.py](../src/modeller/istatistik.py), [src/istatistik_calistir.py](../src/istatistik_calistir.py).
   - Yalnız ücretin kendi dakikalık geçmişine bakan klasik istatistik modelleri.
   - Model ayarları (parametreler) her pazartesi son 84 günle kestiriliyor. Hafta içinde bu ayarlar sabit kalıyor, model yalnız her dakika gelen yeni değerle güncelleniyor.
4. **Ayar seçimi yalnız ayar döneminde yapıldı** (doğrulamanın ilk 8 haftası, protokol §6). Seçilen ayar sonra 225 günün tamamında çalıştırıldı.
5. **Değişken grubu ablasyonu:** ML-saf modeline bilgi grup grup eklenerek her grubun katkısı ölçüldü.
6. **184 birim testi geçiyor.** Her model için "geleceği görme" testleri var. Örnek: tahmin anından sonraki değerleri değiştirmek o anın tahminini değiştirmiyor. Eğitime yalnız sonucu o ana kadar kesinleşmiş örnekler giriyor. ARIMA/ETS tahmin formülü ayrı bir betikle statsmodels'in kendi tahminleriyle de karşılaştırıldı: fark ≤ 1,4×10⁻¹⁴, geleceği değiştirme farkı 0.

## Ana sonuç: 225 günlük doğrulama dönemi
Her ufukta 324.000 dakika var; bütün modeller **aynı dakikalarda** ölçüldü. Geçersiz satır yok, hiçbir tahmin yedek kurala düşmedi.

**Skill** = "ücret aynı kalır" tahminine (persistence) göre hatanın ne kadar azaldığı. 0,09 ≈ %9 daha az hata; 0 = persistence kadar; eksi = persistence'tan kötü.

| Model | 5 dk | 15 dk | 50 dk |
|---|---|---|---|
| Persistence (MAE, gwei) | 0,0555 | 0,1003 | 0,1629 |
| **ML-saf** (LightGBM) | **0,092** | 0,094 | **0,186** |
| **H0** (A + LightGBM düzeltmesi) | 0,091 | **0,102** | 0,179 |
| **H1** (M_h + LightGBM düzeltmesi) | 0,091 | 0,096 | **0,186** |
| LGB-log | −0,035 | 0,057 | 0,163 |
| Ridge | 0,043 | 0,079 | 0,181 |
| ARIMA/ETS | 0,000 | 0,003 | 0,012 |
| *Aşama 3 karşılaştırması: A çapası* | *0,023* | *0,007* | *0,001* |
| *Aşama 3 karşılaştırması: M_h çapası* | *0,022* | *0,007* | *0,002* |

Her model ve ufuk için seçilen ayarlar:
- **LightGBM modelleri:** ML-saf L04/L18/L08 · H0 L04/L08/L10 · H1 L03/L08/L08 · LGB-log L09/L18/L12.
- **Ridge:** R19/R18/R16.
- **ARIMA/ETS:** 5 dk'da A01, yani ARIMA(0,1,0). Bu modelin tahmini persistence'ın kendisi. 15 ve 50 dk'da A12, yani ARIMA(3,1,2).

Dönem içi ayrım (ayar dönemi / doğrulamanın geri kalanı) ve RMSE: `dogrulama_sonuclari.csv` ile `dogrulama_sonuclari_arima_ets.csv`.

### Ne söylüyor?
- **LightGBM tabanlı üç model (ML-saf, H0, H1) persistence'tan açıkça iyi.** Hata 5 ve 15 dk'da yaklaşık %9–10, 50 dk'da yaklaşık %18–19 azalıyor.
  - Aşama 3'ün düzeltmesiz çapaları (A, M_h) en çok %2 iyiydi.
  - Yani kazancın neredeyse tamamı öğrenen modelden geliyor. **[düzeltme]** Bu, mekanistik bilginin değersiz olduğu anlamına gelmiyor: ML-saf da A ve M_h çapalarını **girdi olarak** görüyor (`log_A_P`, `log_Mh_P`). Asıl soru, mekanistik tahmini girdi yerine **başlangıç noktası (çapa)** yapmanın ek değer katıp katmadığı.
- **Hibrit ile ML-saf arasındaki farklar çok küçük ve yönü ufka göre değişiyor:**
  - 15 dk'da H0 önde (+0,008).
  - 5 dk'da ML-saf biraz önde.
  - 50 dk'da H1 ile ML-saf neredeyse eşit.
  - Bu farkların şans eseri olup olmadığı **henüz bilinmiyor**. Belirsizlik hesabı (bootstrap, Diebold–Mariano testi) Aşama 5'te yapılacak. **[düzeltme]** Aşama 5 yalnız doğrulamadaki belirsizliği ölçer. Hibritin rakiplerini "şans eseri olmayacak biçimde" yenip yenmediğinin **nihai kararı protokol §9 gereği Aşama 7'de, kilitli testte** verilir.
  - Doğrulamaya göre seçilecek hibrit H0 (5 ve 15 dk ortalaması 0,0965; H1 0,0936). H0'ın ML-saf karşısındaki farkı (ΔS) 5/15/50 dk: **−0,0013 / +0,0079 / −0,0071**. Yani 5 dk'da hibrit az farkla geride, 15 dk'da az farkla önde. ML-saf karşısındaki pratik eşik (0,01) doğrulamada nokta tahmin düzeyinde bile tutmuyor. Bu bir ön okuma; testin sonucunu söylemez.
- **Ridge 50 dk'da LightGBM'e yakın (0,181; seçilen hibrit H0'ın 0,179'unun biraz önünde).** Bu, 50 dk'daki kazancın büyük bölümünün basit, doğrusal bir örüntüyle yakalanabildiğini düşündürüyor. Ablasyonda takvim bilgisinin 50 dk'da belirgin katkı göstermesi de bununla uyumlu (aşağıda).
- **ARIMA/ETS persistence'a çok yakın kaldı** (olumsuz bulgu). **[Denetim düzeltmesi, 2026-12-06]** Bu sonuç yalnız denenen tek değişkenli `log P` (`t − 12 sn` kesimli seri) modelleri için geçerlidir: modelin ilerlettiği seri ile puanlandığı hedef (dakikanın son bloğu) neredeyse her dakikada bir blok farklı. Klasik model ailesine genellenmez.
  - Ücretin yalnız kendi geçmişine bakan klasik modeller tahmine neredeyse hiç ek bilgi katmıyor.
  - Ayar döneminde 14 denemenin hepsi persistence'ın ±%1,1'i içinde kaldı.
  - 5 dk'da hiçbir deneme persistence'ı geçemedi.
- **LGB-log 5 dk'da persistence'tan kötü** (olumsuz bulgu).
  - Ayar döneminde de neredeyse sıfırdı (Skill 0,001).
  - Ücretin kendisini log ölçekte öğrenmek, "değişimi öğrenmeye" göre kısa ufukta dezavantajlı görünüyor.

## Değişken grubu ablasyonu (ML-saf, 225 gün, Skill)

| Bilgi kümesi | 5 dk | 15 dk | 50 dk |
|---|---|---|---|
| A: yalnız ücret geçmişi | 0,088 | 0,094 | 0,164 |
| A+B: + blok doluluğu | **0,095** | **0,101** | 0,163 |
| A+B+C: + saat ve gün (ana küme) | 0,092 | 0,094 | **0,186** |
| A+B+C+D: + blob ücreti | 0,092 | 0,098 | 0,185 |

- **Kazancın çoğunu ücret geçmişi (A) taşıyor.** Yalnız A ile bile Skill 0,09–0,16. ARIMA/ETS de yalnız ücret geçmişine bakıyor ama aynı kazancı sağlayamıyor. Fark büyük olasılıkla girdilerin biçiminden geliyor: kısa ve uzun değişimler, oynaklık, bahşiş ve bir sonraki bloğun bilinen ücreti (A çapası).
- **Blok doluluğu (B) 5 ve 15 dk'da küçük ek bilgi katıyor** (+0,007).
- **Saat ve gün (C) yalnız 50 dk'da ek bilgi katıyor** (+0,023). 5 ve 15 dk'da etkisi hafif eksi.
- **Blob ücreti (D) tutarlı bir katkı göstermiyor.**
- **ETH fiyatı denenemedi:** veride yok, yeni bir veri kaynağı gerekiyor. yol haritasındaki D grubu bu nedenle eksik kaldı.

**Ablasyonun sınırları:**
- Ayarlar yalnız ana küme (A+B+C) için seçildi. Diğer kümeler için ayrı arama yapılmadı. Bu, ana kümeyi biraz kayırabilir.
- Farklar küçük ve belirsizlikleri hesaplanmadı.
- Buradaki "katkı" yalnız "tahmine ek bilgi katıyor" anlamına geliyor, neden-sonuç ilişkisi değil.

## Dikkat edilmesi gerekenler (olumsuz ve açık noktalar)
- **Belirsizlik yok:** Bütün farklar tek bir nokta tahmini. Güven aralıkları ve anlamlılık testleri Aşama 5'te hesaplanacak.
- **50 dk'daki büyük kazanç (Skill yaklaşık 0,18) ayrıca sorgulanmalı.**
  - Basit Ridge'in de aynı düzeyde olması, takvime bağlı basit bir örüntüye işaret ediyor.
  - Sızıntı testleri geçiyor ama bu sonuç henüz bağımsız olarak denetlenmedi. D2 denetiminde özellikle sorulacak.
- **Ayar dönemi iyimserliği:** Bazı modellerde ayar dönemindeki Skill, doğrulamanın geri kalanından belirgin yüksek. Örnek: LGB-log 15 dk'da ayar döneminde 0,094, geri kalanda 0,052. Seçim yalnız ayar döneminde yapıldığı için bu beklenen bir durum. Bu yüzden ana tablo 225 günün tamamını gösteriyor.
- **İki dönem arasında koşullar farklı:** Persistence'ın hatası doğrulamanın geri kalanında ayar dönemine göre yaklaşık iki kat (5 dk: 0,030 → 0,064 gwei). **[düzeltme]** Bunun bir kısmı ücret düzeyinin yükselmesinden gelebilir; gwei cinsinden hatanın iki katına çıkması tek başına göreli oynaklığın iki katına çıktığını göstermez. Hibrit–ML-saf farkı da döneme göre değişiyor: 5 dk'da ayar döneminde −0,010, geri kalanda +0,0001; 15 dk'da −0,001 → +0,009. Geri kalan 169 gün de hibrit seçiminde kullanıldığı için bağımsız bir sınav değil.
- **ARIMA/ETS'de hesabın tam oturmadığı haftalar:** ARIMA(3,1,2) 34 haftanın 9'unda "yakınsamadı" uyarısı verdi. Bulunan ayarlar sayısal olarak geçerliydi ve kullanıldı; bu haftalar sayılıp kaydedildi. A01'deki 4 uyarının tahmine etkisi yok, çünkü tahmin zaten son değerin aynısı.
- **Sakin dönem / sıçrama ayrımı henüz yapılmadı** (protokol §5.4 gereği Aşama 5'te).

## Protokolün açık bıraktığı ayrıntılar (uygulama yorumları)
- **Ölçüt birimi:** Öğrenen modellerin ve ARIMA/ETS'nin nihai tahmini tam wei'ye yuvarlanıyor. Yuvarlanınca 0 ya da daha küçük, sonsuz ya da tanımsız çıkan tahmin persistence yedeğine düşüyor ve sayılıyor. Bu koşularda böyle bir yedek hiç olmadı.
- **Erken durdurma:** LightGBM'de sabır 100 tur, eğitim penceresinin son 7 günü erken durdurma için ayrıldı. Ridge'de erken durdurma yok.
- **ARIMA/ETS deneme kimlikleri:** yaml sırasından türetiliyor (A01–A12 = ARIMA(p,1,q), E01 = basit üstel düzeltme, E02 = sönümlü trend). Mevsimsel terim yok, çünkü 1.440 dakikalık günlük döngü bu yöntemlerle kestirilemeyecek kadar uzun.

## Bitti ölçütü (yol haritası Aşama 4)
- **ARIMA/ETS, Ridge, LightGBM kuruldu ve doğrulandı:** ✔
- **Değişken grubu ablasyonu yapıldı:** ✔ (ETH fiyatı veri olmadığı için yok)
- **Hepsi yalnız doğrulama döneminde, test kilitli:** ✔
- **Nihai kontrol (sızıntı, adil karşılaştırma, ablasyon):**
  - Kod okundu ve sızıntı testleri geçiyor.
  - Bütün modeller aynı dakikalarda ölçüldü; persistence MAE'leri ve satır sayıları dosyalar arasında birebir aynı.
  - Ayar hakları protokole uygun: her model ailesi ufuk başına en çok 20 deneme. H0 ve H1 bu 20 denemeyi paylaşıyor (10'ar). ARIMA/ETS'de 14 deneme var.
  - Bağımsız denetim D2'de (Aşama 5 sonu) yapılacak.

**Proje sahibi Aşama 4'ü 2026-12-05'te onayladı.**

**Sıradaki (onaydan sonra), Aşama 5:**
1. Hibrit seçimi.
2. Bootstrap ve DM testiyle anlamlılık.
3. Sakin / sıçrama ayrımı.
4. Ardından D2 denetimi; test hâlâ kilitli.
