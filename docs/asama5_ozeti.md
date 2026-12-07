# Aşama 5 özeti: çekirdek deney (doğrulama dönemi)

> **Tarih:** 2026-12-06 · **Durum:** onaylandı (proje sahibi, 2026-12-06; etiket `asama-5-bitti`). D2 kapalı (engelleyici yok).
> **Kapsam:** yalnız geliştirme verisi, doğrulamanın 225 günü (324.000 dakika/ufuk). Kilitli teste bakılmadı.
> **Kod ve çıktılar:** `src/cekirdek_deney.py` (kabul `4ca4e4b`); `data/processed/sonuclar/asama5/` (`uclu_karsilastirma.csv`, `bootstrap_kesif.csv`, `guc_notu.csv`, `haftalik_farklar.csv`, `hafta_disarida.csv`, `ozet.json`); kayit.csv `cekirdek-deney-01`. Analiz tasarımı sonuçlardan önce proje karar kaydına yazıldı (2026-12-05).
> **Önemli uyarı:** Buradaki güven sınırları **keşif amaçlıdır** (protokol §1). Doğrulama verisi ayar ve seçimde kullanıldı. Asıl karar Aşama 7'de, kilitli testte verilir.

## Sade özet
- **Seçilen hibrit H0:** "bir sonraki bloğun kesin ücreti" (A) ile başlayıp LightGBM'in log ölçekte düzelttiği model. Seçim protokoldeki kuralla yapıldı (5/15 dk ortalaması H0 0,0965, H1 0,0936).
- **Üçlü karşılaştırma (Skill; "ücret aynı kalır" tahminine göre hata azalması):**

| Ufuk | Yalnız mekanistik (A) | Yalnız LightGBM (ML-saf) | Hibrit (H0) |
|---|---|---|---|
| 5 dk | 0,023 | 0,092 | 0,091 |
| 15 dk | 0,007 | 0,094 | 0,102 |
| 50 dk | 0,001 | 0,186 | 0,179 |

- **Ne söylüyor?** Öğrenen modeller persistence'ı açıkça geçiyor; yalnız mekanistik çapa neredeyse geçemiyor. Hibrit ile saf LightGBM ise birbirine çok yakın: 15 dk'da hibrit biraz önde, 5 ve 50 dk'da biraz geride.
- **Çekirdek iddia doğrulamada zayıf görünüyor.** Hibritin saf LightGBM'e karşı farkı (ΔS) 5/15 dk'da −0,0013 / +0,0079. 15 dk farkının keşif alt sınırı pozitif (0,0040), ama protokoldeki pratik eşik olan 0,01'in altında. 5 dk farkı sıfırdan ayırt edilemiyor (alt sınır −0,0048). Bu bir ön okuma; nihai karar Aşama 7'de.
- **Güç notu (testte ne kadar küçük bir farkı görebiliriz?):** 56 günlük test penceresinde, hibrit ile saf LightGBM arasında en az **0,0048 (5 dk)** ve **0,0104 (15 dk)** büyüklüğündeki farklar %80 olasılıkla fark edilebilir. Doğrulamada görülen farklar bu sınırların altında ya da yakınında. Yani test, ML-saf karşısındaki üstünlüğü kanıtlamakta büyük ihtimalle zorlanacak. Pratik eşik (0,01) için 15 dk'da gerçek farkın kabaca 0,02 olması gerekir.
- **Sıçramalar:** Sıçrama dakikalarında öğrenen modellerin kazancı belirgin biçimde küçülüyor (H0 5/15/50 dk: 0,073 / 0,028 / 0,033; dakika ağırlıklı). **[Denetim düzeltmesi]** Her olaya eşit ağırlık verilince H0'ın 15 ve 50 dk'daki küçük sıçrama kazancı **tersine dönüyor** (olay ağırlıklı MAE H0/P: 15 dk 0,4745/0,4637, 50 dk 0,6202/0,6104 gwei); 5 dk'da korunuyor (0,2545/0,2672). Yalnız mekanistik A'nın 5 dk kazancı ise sıçramada sakinden biraz büyük (0,0235 > 0,0218). **Sonradan sıçrama olarak işaretlenen ama tahmin anında henüz başlamamış dakikalardaki ücret tahmin hatasında** öğrenen modeller 15 ve 50 dk'da persistence'tan **kötü** (H0 −0,048 / −0,030). Kazancın çoğu sakin dakikalardan ve başlamış sıçramaların seyrinden geliyor. Olumsuz bulgu olarak raporlanır.
- **Bağımsız kontroller temiz:** `next_base_fee` EIP-1559 kuralıyla doğrulandı: gas limit'in kesin bilindiği bloklarda %100 birebir, bütün bloklarda %92 birebir (kalan farklar tahmini gas limit'ten; göreli ≤ 7,5×10⁻⁸). 31 önceden seçilmiş anda bütün girdiler, proje kodu kullanılmadan yeniden üretildi; en büyük fark ~10⁻¹². Girdilerde geleceğe bakma ya da dürüst geçmiş ihlali bulunmadı.

## 1. Üçlü karşılaştırma, sakin ve sıçrama ayrımı (225 gün, Skill)

Sıçrama tanımı protokol §11'deki gibi: doğrulamada 20.462 sıçrama dakikası (%6,3), **704 olay**; sakin 303.538 dakika. "Önceden" alt kümesi, sonradan sıçrama olarak işaretlenen ve tahmin anında olayı henüz başlamamış hedef dakikalardır (ölçülen şey bu dakikalardaki ücret tahmin hatasıdır; sıçrama olup olmayacağının sınıflandırılması değil) (5/15/50 dk: 2.747 / 6.457 / 12.950 dakika; 704 olayın hepsinden en az bir dakika).

| Alt küme | Ufuk | P MAE (gwei) | A | M_h | ML-saf | **H0** | H1 | Ridge | LGB-log | ARIMA/ETS |
|---|---|---|---|---|---|---|---|---|---|---|
| Tümü | 5 | 0,0555 | 0,023 | 0,022 | 0,092 | **0,091** | 0,091 | 0,043 | −0,035 | 0,000 |
| | 15 | 0,1003 | 0,007 | 0,007 | 0,094 | **0,102** | 0,096 | 0,079 | 0,057 | 0,003 |
| | 50 | 0,1629 | 0,001 | 0,002 | 0,186 | **0,179** | 0,186 | 0,181 | 0,163 | 0,012 |
| Sakin | 5 | 0,0329 | 0,022 | 0,023 | 0,104 | **0,105** | 0,106 | 0,055 | 0,046 | 0,000 |
| | 15 | 0,0566 | 0,008 | 0,009 | 0,156 | **0,168** | 0,160 | 0,120 | 0,128 | 0,007 |
| | 50 | 0,0973 | 0,002 | 0,003 | 0,309 | **0,294** | 0,309 | 0,290 | 0,289 | 0,017 |
| Sıçrama | 5 | 0,3914 | 0,024 | 0,021 | 0,078 | **0,073** | 0,073 | 0,029 | −0,136 | 0,000 |
| | 15 | 0,7489 | 0,006 | 0,006 | 0,024 | **0,028** | 0,024 | 0,035 | −0,023 | −0,001 |
| | 50 | 1,1366 | −0,000 | 0,000 | 0,029 | **0,033** | 0,030 | 0,042 | 0,004 | 0,005 |
| Sıçrama, önceden | 5 | 0,3894 | 0,017 | 0,013 | 0,010 | **0,016** | 0,016 | −0,028 | 0,018 | 0,000 |
| | 15 | 0,6909 | 0,004 | 0,002 | −0,047 | **−0,048** | −0,048 | −0,038 | −0,044 | −0,007 |
| | 50 | 0,9595 | 0,000 | 0,000 | −0,038 | **−0,030** | −0,037 | −0,030 | −0,041 | −0,003 |

Olaya eşit ağırlık veren MAE'ler ve RMSE `uclu_karsilastirma.csv`'de. Hiçbir modelde yedek kural kullanılmadı, ortak kümeden satır düşmedi.

## 2. Keşif amaçlı belirsizlik (protokol §9–10 yöntemiyle, doğrulamada)

Eşlenmiş hareketli blok bootstrap: 1 günlük bloklar, 10.000 tekrar, seed 42, bütün modellere aynı blok seçimi. Alt sınır = tek yönlü %95.

| Karşılaştırma | Ufuk | ΔS | Fark (gwei) | %5 alt sınır | DM p (tek yönlü) |
|---|---|---|---|---|---|
| H0 – P | 5 / 15 / 50 | 0,091 / 0,102 / 0,179 | 0,0051 / 0,0102 / 0,0291 | 0,078 / 0,082 / 0,155 | < 0,001 (üçü) |
| H0 – ML-saf | 5 / 15 / 50 | −0,0013 / +0,0079 / −0,0071 | −0,0001 / +0,0008 / −0,0012 | −0,0048 / **+0,0040** / −0,0122 | 0,73 / 0,001 / 0,99 |
| H0 – A | 5 / 15 / 50 | 0,068 / 0,095 / 0,178 | 0,0038 / 0,0095 / 0,0289 | 0,056 / 0,075 / 0,154 | < 0,001 (üçü) |
| M_h – A (ikincil) | 5 / 15 / 50 | −0,0008 / +0,0002 / +0,0006 | ≈ 0 | −0,0014 / −0,0001 / +0,0005 | 0,97 / 0,16 / < 0,001 |
| H1 – H0 (ikincil) | 5 / 15 / 50 | +0,0002 / −0,0060 / +0,0074 | ≈ 0 / −0,0006 / +0,0012 | −0,0024 / −0,0109 / +0,0029 | 0,46 / 0,98 / 0,008 |

- **Protokol §9 ölçütüne göre ön okuma** (5 ve 15 dk'da altı alt sınırın hepsi > 0 olmalı): doğrulamada **sağlanmıyor**. Açık kalan bileşen: 5 dk'da ML-saf karşısında (alt sınır −0,0048). 15 dk'nın üç bileşeni de pozitif. Pratik eşik (≥ 0,01) iki ufukta da sağlanmıyor.
- 2 ve 3 günlük bloklarla sonuçlar neredeyse aynı (`bootstrap_kesif.csv`).
- Holm (bilgi amaçlı, 5 ve 15 dk'nın altı DM testi): "5 dk, ML-saf karşısında" dışındaki beş bileşende fark yok hipotezi reddediliyor.

## 3. Güç (saptanabilir fark) notu (protokol §10; sonuçtan bağımsız yayımlanır)

Doğrulamada 7 gün adımlı 25 adet 56 günlük pencere; her pencerede aynı bootstrap ile ΔS'nin standart hatası; medyanı `SE_56`. Saptanabilir fark ≈ 2,49 · SE_56 (tek yönlü %5, %80 güç).

| Karşılaştırma | 5 dk SE_56 | 5 dk saptanabilir fark | 15 dk SE_56 | 15 dk saptanabilir fark |
|---|---|---|---|---|
| H0 – P | 0,0131 | 0,033 | 0,0202 | 0,050 |
| H0 – ML-saf | 0,0019 | **0,0048** | 0,0042 | **0,0104** |
| H0 – A | 0,0126 | 0,031 | 0,0203 | 0,050 |

- 56 günlük pencerelerde ΔS(H0 – ML-saf) 5 dk'da −0,0104 … +0,0034, 15 dk'da −0,0012 … +0,0128 arasında değişiyor. Aşama 4 yorum denetimindeki aralıklar böylece yeniden üretildi.
- Persistence ve A karşısındaki farklar (≈ 0,07–0,10) saptanabilir farkın açıkça üstünde.
- **[Ek, 2026-12-06]** Geliştirme verisinden kestirilen 56 günlük standart hata (15 dk, H0 – ML-saf) 0,004184'tür. Hibritin saf LightGBM'e karşı gerçek 15 dakika Skill farkı +0,008 ise, normal yaklaşımla tek yönlü %95 alt sınırın sıfırı geçme olasılığı yaklaşık %61, önceden belirlenmiş 0,01 pratik üstünlük eşiğine ulaşma olasılığı yaklaşık %1,7'dir. Bu senaryoda varsayılan gerçek fark zaten pratik eşiğin altındadır. Hesap yalnız 15 dakika bileşeni içindir. Başarı kuralı ve eşik korunur.
- **[Ek, 2026-12-06, proje sahibi kararı: eşik için seçenek B]** 0,01 eşiği ve protokol değişmez. Raporda bu eşik "önceden belirlenen 0,01 Skill **araştırma eşiği**" diye anılır (protokoldeki adı "pratik üstünlük"); "pratik açıdan anlamlı" ifadesi kullanılmaz. **Ekonomik karşılığı küçüktür:** 0,01 × MAE_P, gas başına 5 dk'da ≈ 0,00056 gwei, 15 dk'da ≈ 0,0010 gwei eder; 15 dk için 21.000 gas'lık bir transferde ≈ 2,1×10⁻⁸ ETH, 150.000 gas'lık bir işlemde ≈ 1,5×10⁻⁷ ETH. Bu bir tasarruf iddiası değildir. Eşik istatistiksel olarak iddialıdır (ML-saf karşısında alt sınırın 0,01'i %80 olasılıkla geçmesi için gerçek farkın ≈ 0,015 / 0,020 olması gerekir), ekonomik olarak küçüktür. Asıl engel eşik değil: 5 dk'da fark sıfırdan bile ayırt edilemiyor (alt sınır −0,0048), yani eşiği 0'a indirmek de sonucu değiştirmezdi.

## 4. Haftalık farklar ve hafta dışarıda bırakma (protokol §11)

- H0, 34 haftanın 34'ünde (5 dk) ve 33'ünde (15/50 dk) persistence'ı geçiyor. 34 haftanın ikisi kısmi (doğrulamanın ilk pazar satırları ve son hafta).
- H0, ML-saf'ı 5 dk'da 34 haftanın 16'sında, 15 dk'da 26'sında, 50 dk'da 12'sinde geçiyor.
- Bir hafta dışarıda bırakılınca ΔS(H0 – ML-saf) 5 dk −0,0017 … +0,0003, 15 dk +0,0063 … +0,0090, 50 dk −0,0084 … −0,0037. **[Denetim düzeltmesi]** 15 ve 50 dk'da işaret hiçbir hafta çıkarılınca değişmiyor. 5 dk'da ise 16 Mart haftası çıkarılınca fark −0,0013'ten +0,0003'e dönüyor: 5 dk'da farkın küçük olduğu sağlam, hangi modelin önde olduğu tek bir haftaya duyarlı.

## 5. Dürüst geçmiş ve bağımsız kontroller (KURALLAR §2.6)

- **`next_base_fee`:** 2.214.694 geliştirme bloğunda EIP-1559 kuralıyla yeniden hesaplandı. Bütün bloklarda %92,09 birebir, en büyük fark 231 wei; gas limit'in kesin bilindiği 78.936 blokta %100 birebir. Diğerlerinde fark yalnız tahmini gas limit'ten geliyor (göreli ≤ 7,5×10⁻⁸). Yani bu bir formül ve hizalama kontrolüdür; kesin gas limit olmadan her blok için bit düzeyinde eşitlik iddia edilmez. `next_base_fee[i] = base_fee[i+1]` %100 (`scripts/kontrol_eip1559.py`, kayit `kontrol-eip1559-01`).
- **Girdilerin yeniden üretimi:** Önceden seed 42 ile seçilen 30 doğrulama anı ve ilk pazar satırı (22 farklı hafta) için bütün özellikler, P/A/M_h, bilinen blok, hedef ve hedef dakikası, proje kodu kullanılmadan `ts ≤ t − 12 sn` bloklarından yeniden üretildi. En büyük fark 9,9×10⁻¹³ (`scripts/kontrol_girdi_yeniden_uret.py`, kayit `kontrol-girdi-01`).
- **Düzeltmenin öğrendiği hatalar:** H0'ın çapası A, her satırda o anda bilinen bloktan alınıyor; H1'in çapası M_h, her satırda kendi haftasının β'sını kullanıyor (eğitim satırları dahil). Yeniden üretimde 22 haftanın her birinde bu doğrulandı.
- Çekirdek deney kodunun ürettiği çapa başarıları Aşama 3 ile (A 0,0226 / 0,0070 / 0,0011; M_h 0,0218 / 0,0072 / 0,0017), öğrenen modellerinki Aşama 4 ile birebir aynı.

## 6. Yorum sınırları
- Bu sonuçlar ayar ve seçimde kullanılan veriden geliyor; bağımsız değil.
- "Ek üstünlük gösterilemedi" ile "iki yöntem eşdeğer" aynı şey değil. Doğrulamada 5 dk'da fark sıfırdan ayırt edilemiyor; 15 dk'da küçük ama pozitif.
- Nedensellik iddiası yok: "çapa, tahmine ek bilgi katıyor/katmıyor" denir.
- 50 dk ana iddiada değil; olduğu gibi raporlandı (ML-saf orada biraz önde).
- **[Denetim düzeltmesi] ARIMA/ETS sonucunun sınırı:** ARIMA/ETS, `t − 12 sn` kesimli `log P` serisini h adım ilerletiyor. Bu serinin hedef andaki değeri (dakikanın :47 civarındaki bloğu) ile puanlandığı hedef (dakikanın son bloğu) 324.000 dakikanın 322.783'ünde farklı. Puanlama aynı gerçek hedef üzerinde ve adil, ama zayıf sonuç yalnız denenen tek değişkenli `log P` modelleri için geçerlidir; "klasik istatistik modelleri işe yaramaz" diye genellenmez.

## Sırada
1. ~~D2 denetimi~~ **kapalı** (2026-12-06, engelleyici yok, 5 öneri işlendi).
2. Ek yöntem değerlendirmesi bitti. Proje sahibinin kararları (2026-12-06): iddia ve 0,01 değişmez; eşik için seçenek B (yukarıda §3); P ağırlıklı eğitim ön kayda alındı → `docs/on_kayit_p_agirlikli.md` (koşu Aşama 7'den sonra, ileri testte).
3. Aşama 5 onaylandı, etiket `asama-5-bitti`. Aşama 6 (bahşiş, maliyet senaryoları, tahmin aralıkları) ayrıca onay gerektirir.
