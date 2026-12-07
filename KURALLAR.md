# Proje kuralları (yöntem ilkeleri)

> **Ne bu dosya?** Ethereum işlem ücreti tahmin projesinde bütün çalışmanın uyduğu bağlayıcı yöntem kuralları. Belgelerdeki "KURALLAR §x" atıfları bu dosyadaki bölümlere gider.
> Kural değişirse eskisi silinmez; yeni sürüm tarih ve gerekçeyle kayda geçer.
> Terimlerin sade açıklamaları: **[SOZLUK.md](SOZLUK.md)**.

---

## 1. Karar verme ve denetim

- **1.1** Bütün kararları proje sahibi verir. Her aşama, sade bir yazılı özet ve proje sahibinin onayıyla kapanır; onay o sürüme aittir (hangi kod, hangi veri olduğu yazılıdır).
- **1.2** Üç bağımsız denetim noktası vardır. Denetim salt okunurdur: kodları ve gerçek çıktıları inceler, dosya değiştirmez. Bulgular **engelleyici** / **öneri** diye ayrılır, her biri kanıtıyla doğrulanıp kabul / kısmen kabul / ret diye gerekçelendirilir.
  - **D1 – Değerlendirme düzeni kurulduğunda** (Aşama 3 sonu): veri hattı, hizalama, birimler, test kilidi, bölmeler, metrik kodu, temel modeller.
  - **D2 – İlk sonuçlar çıktığında** (Aşama 5 sonu, **kilitli test açılmadan önce**): doğrulama dönemindeki model karşılaştırmaları, ablasyon, çekirdek deney.
  - **D3 – Nihai rapordan önce** (Aşama 7 sonu): test sonuçları, anlamlılık, rapordaki iddiaların gerçek çıktılarla tutarlılığı.
- **1.3** Bir uygulama değişikliği kabul edilmeden önce değişen dosyalar, ham verinin bozulmadığı (SHA-256) ve testlerin geçtiği ayrıca kontrol edilir.

---

## 2. Geleceği görme yasağı (en önemli kural)

> **Basitçe:** Model, tahmin yaptığı anda gerçekte bilinemeyecek hiçbir bilgiyi kullanamaz. Kullanırsa sonuçlar sahte biçimde iyi çıkar ve proje çöker. Buna **sızıntı (leakage)** denir.

- **2.1** Her değişken için iki şey yazılır: "Neyi anlatıyor?" ve "Bunu ne zaman öğrenebiliriz?" Bu liste `docs/ozellikler.md` dosyasında tutulur.
- **2.2** Bir değişken t anındaki tahminde ancak t anında **gerçekten biliniyorsa** kullanılır. `.shift(1)` gibi kod hileleri tek başına garanti sayılmaz; zamanlama açıkça kontrol edilir.
- **2.3** Ölçekleyiciler (verileri aynı ölçeğe getiren araçlar) ve modeller **yalnızca eğitim verisine** göre ayarlanır.
- **2.4** Eğitime yalnızca, tahmin anında **sonucu zaten belli olmuş** örnekler girer. Örneğin 50 dakikalık tahmin için son eğitim örneği en az 50 dakika öncesine aittir.
- **2.5** İstatistiksel modellere (ör. SARIMAX) geleceğin gerçekleşmiş değerleri **asla** girdi olarak verilmez.
- **2.6** **Düzeltme modeli için dürüst geçmiş:** LightGBM'in düzeltmeyi öğrendiği mekanistik tahmin hataları, her geçmiş tarihte yalnızca o tarihe kadar bilinen verilerle üretilir.

---

## 3. Test dönemi kilidi

> **Basitçe:** Verinin bir bölümü sınav kâğıdı gibi kilitli kalır. Modeller hazır olmadan kimse ona bakmaz, yoksa "sınav sorularını önceden görmüş" oluruz.

- **3.1** **Ana test dönemi**, veri çekildiği tarihten önceki son yaklaşık **8 hafta**dır. Aşama 2'de ayrılır ve kilitlenir.
- **3.2** Test verisinde yalnızca dosya bütünlüğü kontrol edilir (eksik blok var mı gibi). Ücret grafikleri ve dağılımları **incelenmez**. Keşif analizi, sıçrama kataloğu ve değişken seçimi yalnızca geliştirme verisinde yapılır.
- **3.3** Ana test, **tek bir nihai değerlendirme** olarak açılır (Aşama 7). Bir hata yüzünden yeniden çalıştırmak gerekirse önceki sonuçlar silinmez, değişiklik ve gerekçe kaydedilir.
- **3.4** Test sonuçlarını gördükten sonra **performansı artırmak için ayar yapılmaz.**
- **3.5** **İleri test (ikinci, gerçekten görülmemiş sınav):**
  - Genişletmeler ve ana testten sonra yapılan her değişiklik, proje başladıktan sonra oluşan yeni haftalarda değerlendirilir.
  - Bu yeni haftalar, değerlendirilecek model ve ayarlar **dondurulduktan sonra** başlar.
  - Tahminler, gerçek sonuç oluşmadan önce **zaman damgasıyla** kaydedilir.
  - Ana çalışmadan seçilen en iyi model **sabit referans** olarak korunur. Genişletmeler onunla aynı anlarda karşılaştırılır.
  - Başlangıç için 4 hafta yeterli. O haftalarda az sıçrama olursa sonuç temkinli yorumlanır.

---

## 4. Değerlendirme kuralları dondurulur

> **Basitçe:** "Başarıyı nasıl ölçeceğiz?" sorusunun cevabı, sonuçları görmeden önce yazılıp sabitlenir. Böylece sonradan işimize gelen ölçütü seçemeyiz.

- **4.1** `docs/protokol.md` dosyasında şunlar yazılıp **git etiketiyle** sabitlenir:
  - ölçütler (Skill_h, MAE, RMSE, kapsama oranı ve genişliği, 3 sınıflı yön doğruluğu)
  - eşikler (ör. ±%5 bandı)
  - eğitim ve test bölmeleri, eğitim penceresi, yeniden eğitim sıklığı
  - her değişkenin ne zaman bilindiği
  - mekanistik modelin ayarlarının nasıl seçildiği
  - tahmin üretilemeyen anlarda kullanılacak yedek kural
- **4.2** Protokol değişirse eski etiket korunur. Yeni sürüm (v2, v3...) oluşturulur ve gerekçesi kayda geçer.
- **4.3** **Ana başarı ölçütü** şudur: `Skill_h = 1 − (modelin hatası / "son değer aynen kalır" tahmininin hatası)`. Pozitif çıkarsa model basit tahminden iyidir.
- **4.4** MAPE ve sMAPE ana ölçüt olarak **kullanılmaz** (ücretler 1 gwei'nin altındayken anlamsız sonuç veriyorlar). Düz R² de başlık ölçütü olmaz.

---

## 5. Adil karşılaştırma

- **5.1** Tüm modeller **aynı test anlarında** ölçülür.
- **5.2** Modellere benzer ayar bütçesi verilir. Birine 100 deneme, diğerine 1 deneme hakkı tanınmaz.
- **5.3** **Başarısız tahminler saklanmaz.** Modelin tahmin üretemediği anlar kaydedilir. Zor örnekler sessizce çıkarılmaz; o anlarda yedek kural uygulanır.
- **5.4** Sonuçlar sakin dönemler ve sıçrama dönemleri için **ayrı ayrı** de raporlanır. Sıçrama sonuçlarında kaç dakika olduğunun yanında kaç ayrı olay olduğu da yazılır.

---

## 6. İsimler, birimler, zaman

- **6.1** Ücretler **wei** olarak saklanır, **gwei** olarak gösterilir (1 gwei = 1.000.000.000 wei). İşlem maliyeti **ETH** cinsinden hesaplanır; USD karşılığı yalnızca sunumda gösterilir.
- **6.2** Bütün zamanlar **UTC**'dir (Türkiye saati değil). Satırları eşleştirmek için blok numarası kullanılır.
- **6.3** **İki farklı "p50" karıştırılmaz:**
  - "Bloktaki tip p50": o bloktaki işlemlerin ödediği bahşişin ortası (gas'a göre ağırlıklı). Dosyada `tip_blok_p50` olarak adlandırılır.
  - "Tahmin p50": modelin olası gelecekler için verdiği orta tahmin. Dosyada `tahmin_q50` olarak adlandırılır.
- **6.4** "Son base fee" (`lastBaseFee`) ile "bir sonraki bloğun base fee'si" (`nextBaseFee`) ayrı adlarla tutulur.

---

## 7. Tekrarlanabilirlik: aynı komut, aynı sonuç

- **7.1** Ham veri (`data/raw/`) **değiştirilmez**, salt okunurdur. İşlenmiş veri her zaman kodla yeniden üretilebilir.
- **7.2** Rastgelelik tohumu (seed) sabittir. Python sürümü (3.11.9) ve doğrudan kullanılan kütüphanelerin sürümleri `requirements.txt` dosyasında sabitlenir; tüm alt bağımlılıklarıyla tam ortam `requirements.lock.txt` dosyasındadır ve **kurulum her zaman bu kilit dosyasından** yapılır. Yeni paket eklenince ikisi birlikte güncellenir. Ayarlar kodun içine gömülmez, `config/` klasöründeki dosyalarda tutulur.
- **7.3** Her deney `deneyler/kayit.csv` dosyasına yazılır: tarih, git commit kodu, çalıştırılan komut, veri ve protokol sürümü, ayarlar, sonuç.
- **7.4** Her şey **git** ile sürümlenir. Her aşama sonunda bir etiket konur (ör. `asama-1-bitti`).

---

## 8. Güvenlik ve gizlilik

- **8.1** API anahtarları **yalnızca** `.env` dosyasında durur. `.env` git'e girmez (`.gitignore` dosyasında listelidir). Paylaşım için anahtarsız `.env.example` tutulur.
- **8.2** Anahtarlar koda, deney kayıtlarına ya da GitHub'a **asla** yazılmaz.
- **8.3** Ücretli servislerde harcama sınırını proje sahibi belirler; o sınırı aşacak iş başlatılmaz.
- **8.4** Kodun ve sonuçların yayımlanması yalnızca proje sahibinin açık kararıyla yapılır.

---

## 9. Dürüst raporlama

- **9.1** Olumsuz sonuçlar da yazılır. "Basit tahmin kazandı" da geçerli bir bulgudur.
- **9.2** Literatür yeniden kontrol edilmeden "ilk", "hiç yapılmamış" gibi iddialar kullanılmaz. "Bildiğimiz kadarıyla" denir.
- **9.3** Nedensellik dili kullanılmaz. "X ücreti artırıyor" yerine "X tahmine ek bilgi katıyor" denir.
- **9.4** Sonuçlar sayıyla birlikte belirsizliğiyle verilir (güven aralığı ya da anlamlılık testi).

---

## 10. Kapsam disiplini

- **10.1** **Minimum kapsam** (Aşama 0–7) bitmeden genişletmeye geçilmez.
- **10.2** Her aşamanın bir zaman kutusu vardır (yol haritası). Süre 1,5 katını aşarsa durulur. Kapsam daraltılır ve karar kayda geçer.
- **10.3** Chronos-2 en fazla **1–2 gün** alır. Sığmazsa bırakılır.
- **10.4** Yazım ilk günden başlar. Her aşamanın sade özeti, tezin ham metnine dönüşür.
- **10.5** Kabul edilmiş engelleyici bir denetim bulgusu çözülmeden bir sonraki aşamaya geçilmez.
