# Sözlük: terimlerin basit açıklamaları

Projede geçen teknik kelimelerin günlük dilde ne demek olduğu. Yeni bir terim çıktıkça buraya eklenir.

## Ethereum tarafı

| Terim | Basitçe |
|---|---|
| **Gas** | Bir işlemin ne kadar "iş" yaptırdığının ölçüsü. Basit bir transfer 21.000 gas harcar, bir swap daha fazla. Benzinli araçtaki litre gibi düşün. |
| **Gas fiyatı (gwei)** | Bir birim gas için ödenen fiyat. Benzinin litre fiyatı gibi. |
| **wei / gwei / ETH** | Para birimleri. 1 ETH = 1.000.000.000 gwei, 1 gwei = 1.000.000.000 wei. Kuruş ile lira ilişkisinin daha uç bir hali. |
| **İşlem maliyeti** | `harcanan gas × (base fee + bahşiş)`. Ücretler wei ise sonuç da wei çıkar; ETH'ye çevirmek için 10^18'e (1.000.000.000.000.000.000) bölünür. |
| **Base fee (taban ücret)** | Her blokta sistemin kendisinin belirlediği zorunlu ücret. Ödenir ve yakılır (yok edilir). |
| **Priority fee / tip (bahşiş)** | İşleminin önce alınması için doğrulayıcıya verdiğin ekstra ücret. Kimse belirlemez, piyasaya göre değişir. Tahmini en zor kısım. |
| **maxFee** | "En fazla bu kadar öderim" dediğin üst sınır. Ödediğin miktar değil, sınır. |
| **Blok** | Yaklaşık her 12 saniyede bir oluşan işlem paketi. 5 dakika ≈ 25 blok, 50 dakika ≈ 250 blok. |
| **Gas limit / hedef** | Bir bloğa sığabilecek en fazla gas (şu an 60 milyon). Hedef bunun yarısı. |
| **Doluluk oranı** | Bloğun hedefe göre ne kadar dolu olduğu. |
| **EIP-1559** | 2021'den beri geçerli ücret kuralı. Blok hedeften doluysa base fee artar, boşsa azalır. Bir blokta en fazla %12,5 değişir. |
| **Mempool** | Henüz bloğa girmemiş, sırada bekleyen işlemler. Havalimanında check-in kuyruğu gibi. |
| **RPC sağlayıcısı** | Ethereum'dan veri okumamızı sağlayan servis (Alchemy, Infura gibi). Kendi Ethereum bilgisayarımızı (node) kurmadan veri alırız. |
| **API anahtarı** | Bu servise erişim şifren. Kimseyle paylaşılmaz. |
| **eth_feeHistory** | RPC'den "son X bloğun ücret geçmişini ver" diye istediğimiz komut. |
| **Blob / blob ücreti** | L2 ağlarının (Base, Arbitrum vb.) verilerini Ethereum'a yazmak için kullandığı ayrı alan ve ayrı ücreti. |
| **L1 / L2** | L1 Ethereum'un kendisi. L2 onun üstünde çalışan, daha ucuz ağlar. |
| **Fusaka, Glamsterdam** | Ethereum'un büyük güncellemelerinin adları. Fusaka Aralık 2025'te geldi, Glamsterdam'ın tarihi henüz belli değil. Her biri ücretlerin davranışını değiştirebiliyor. |
| **Rejim / rejim kırılması** | Ücretlerin davranışının belirgin şekilde değiştiği dönemler, örneğin büyük bir güncellemeden sonra. |
| **Spike (sıçrama)** | Ücretin kısa sürede çok yükselmesi. Örneğin 10 Ekim 2025'te yaklaşık 30 katına çıktı. |

## Tahmin ve modeller

| Terim | Basitçe |
|---|---|
| **Ufuk (horizon)** | Ne kadar ilerisini tahmin ettiğimiz: 5, 15 ve 50 dakika. |
| **Persistence / naive tahmin** | "Son değer aynen kalır" tahmini. En basit tahmin; diğer modeller önce bunu yenmeli. |
| **Mekanistik model** | Ethereum'un kendi ücret kuralını (EIP-1559) kullanarak yapılan tahmin. Protokolün zaten bildiği bilgi. |
| **EWMA** | Yakın geçmişe daha fazla ağırlık veren hareketli ortalama. |
| **ARIMA / ETS** | Klasik istatistiksel zaman serisi yöntemleri. Geçmiş değerlerin örüntüsünden tahmin yapar. |
| **Ridge** | Basit doğrusal model: "her bilginin katkısını toplayıp tahmin yap." |
| **LightGBM** | Çok sayıda küçük karar ağacını birleştiren güçlü makine öğrenmesi (ML) modeli. Tablo verisinde genelde en iyilerden biri. |
| **Hata düzeltme modeli** | Mekanistik model tahmin yapar, LightGBM o tahminin ne kadar yanıldığını öğrenip düzeltir. Projenin çekirdek fikri. |
| **Chronos-2** | Çok büyük miktarda veriyle önceden eğitilmiş hazır bir zaman serisi modeli. Bizim veriyle eğitmeden doğrudan kullanılır (zero-shot). |
| **LSTM** | Bir tür derin öğrenme (yapay sinir ağı) modeli. Projede en sona bırakıldı. |
| **Değişken (özellik, feature)** | Modele verdiğimiz bilgi parçası: son ücret, doluluk, saat gibi. |
| **Ablasyon** | Bilgileri grup grup ekleyip çıkararak hangisinin işe yaradığını ölçmek. Yemekten malzeme çıkarıp tadın değişip değişmediğine bakmak gibi. |
| **SHAP** | Bir modelin kararında hangi değişkenin ne kadar rol oynadığını gösteren yöntem. |
| **Quantile (yüzdelik) tahmin / tahmin aralığı** | Tek bir sayı yerine aralık vermek: "%80 ihtimalle 0,3 ile 0,6 gwei arasında." |

## Değerlendirme

| Terim | Basitçe |
|---|---|
| **Eğitim / doğrulama / test** | Eğitim: modelin öğrendiği veri. Doğrulama: ayar yaparken baktığımız veri. Test: en sonda bir kez açılan, kilitli "sınav kâğıdı". |
| **Sızıntı (leakage)** | Modelin yanlışlıkla gelecekten bilgi görmesi. Sonuçları sahte biçimde iyi gösterir. En büyük tehlike. |
| **Walk-forward (ileri yürüyen doğrulama)** | Modeli geçmişle eğitip hemen sonrasında sınamak, sonra pencereyi ileri kaydırıp tekrarlamak. Gerçek hayattaki kullanımı taklit eder. |
| **İleri test (prospektif test)** | Model donduktan sonra oluşan, henüz kimsenin görmediği yeni haftalarda yapılan sınav. |
| **MAE** | Ortalama mutlak hata: tahmin gerçek değerden ortalama ne kadar uzak? |
| **RMSE** | MAE'ye benzer, ama büyük hataları daha çok cezalandırır. |
| **Skill_h (beceri skoru)** | `1 − (modelin hatası / "son değer aynen kalır" tahmininin hatası)`. 0,20 çıkarsa model basit tahminden %20 daha az hata yapıyor demektir. 0 ya da negatifse model basit tahmini yenemiyor. **Ana başarı ölçütümüz.** |
| **MASE** | Skill_h'ye benzeyen, literatürde yaygın bir ölçüt. Paydası eğitim verisinden hesaplanır. |
| **MAPE** | Yüzde hata. Ücretler 1 gwei'nin altındayken anlamsız sonuç verdiği için ana ölçüt olarak kullanmıyoruz. |
| **Yön doğruluğu (3 sınıf)** | "Ücret artacak mı, azalacak mı, yoksa ±%5 içinde mi kalacak?" sorusunu yüzde kaç doğru bildik? |
| **Balanced accuracy** | Sınıflar dengesizken (ör. çoğu zaman "sabit") yanıltmayan doğruluk ölçüsü. |
| **Kapsama oranı** | "%80 aralık" dediğimiz aralık gerçekte yüzde kaç tuttu? İdeali yaklaşık %80. |
| **Pinball loss** | Tahmin aralıklarının ne kadar iyi olduğunu ölçen hata türü. |
| **Diebold-Mariano testi / bootstrap** | İki modelin farkının gerçek mi yoksa şans eseri mi olduğunu sınayan istatistik yöntemleri. |
| **Sakin dönem / sıçrama dönemi** | Sonuçları normal günler ve ani yükseliş anları için ayrı ayrı ölçeriz. |

## Araçlar ve çalışma düzeni

| Terim | Basitçe |
|---|---|
| **Python** | Kodu yazdığımız programlama dili. |
| **git / commit / etiket (tag)** | Projenin "kayıt noktaları" sistemi. Commit tek bir kayıt, etiket önemli bir kayda verilen isim (ör. "asama-3-bitti"). Her şeyi geri alabiliriz. |
| **.env** | Gizli anahtarların durduğu, paylaşılmayan dosya. |
| **.gitignore** | git'e "bu dosyaları kaydetme" dediğimiz liste. `.env` burada. |
| **requirements.txt** | Projenin kullandığı kütüphaneler ve sürümleri. |
| **Parquet** | Büyük tabloları hızlı ve küçük boyutta saklayan dosya formatı. |
| **Seed** | Rastgele işlemlerin her seferinde aynı sonucu vermesini sağlayan sabit sayı. |
| **Streamlit** | Python ile kolayca etkileşimli web sayfası (demo) yapmaya yarayan araç. |
| **Protokol** | "Başarıyı nasıl ölçeceğiz?" kurallarının yazılı ve dondurulmuş hali. |
| **Denetim (engelleyici / öneri)** | Denetim notları. Engelleyici: düzeltilmeden ilerlenmez. Öneri: yapılırsa iyi olur. |
