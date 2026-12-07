# Aşama 3 özeti — ölçme kurallarını dondurma ve basit modeller

> **Tarih:** 2026-12-05 · **Commit:** `0b9ffb8` (kod `7295ec9`) · **Veri:** tam çekim, sözleşme v0.2 · **Protokol:** `protokol-v2` (v1 korunuyor) · **Durum:** D1 kapalı, proje sahibi onayladı (2026-12-05), etiket `asama-3-bitti`
> Sade özet; ayrıntılar bağlantılı dosyalarda. Bütün sonuçlar **yalnız geliştirme verisinden**; kilitli teste bakılmadı.

## Ne yapıldı?
1. **Ölçme kuralları donduruldu.** [docs/protokol.md](protokol.md) yazıldı, proje sahibi onayladı, `protokol-v1` etiketiyle sabitlendi. Dönemler: 84 gün ısınma, 225 gün doğrulama (ilk 8 haftası ayar dönemi), 56 gün kilitli test. Özellik listesi: [docs/ozellikler.md](ozellikler.md).
2. **Ölçüt ve belirsizlik kodu:** Skill, MAE, RMSE, aralık kapsaması, 3 sınıflı yön doğruluğu, eşlenmiş blok bootstrap, Diebold–Mariano, Holm, saptanabilir fark, sıçrama işaretleme → `src/degerlendirme/`.
3. **Haftalık eğitim iskeleti (walk-forward):** Her pazartesi 00:00 UTC'de son 84 günle eğitim. Eğitime yalnız etiketi o ana kadar kesinleşmiş örnekler girer. Son 7 gün erken durdurma için ayrılır. Test dönemi kilidi koda gömülü → `src/walk_forward.py`.
4. **Basit modeller:** persistence ("ücret aynı kalır"), A (bir sonraki bloğun kesin ücreti), M_h (son bloğun doluluğuna 4 blok boyunca tepki veren çapa, haftalık β katsayılarıyla) ve eski sabit doluluk modeli → `src/modeller/`, `src/temel_calistir.py`. Tip persistence artık bilinen son **boş olmayan** bloğu kullanıyor.
5. **Model girdileri (özellikler):** protokol §5'in ana kümesi; her değer yalnız tahmin anından 12 sn önceye kadar bilinen bloklardan → `src/ozellikler.py`.
6. **149 birim testi geçiyor.** Bunlar arasında iki "geleceği görme" testi var: gelecekteki blokları değiştirmek girdileri ve β'yı değiştirmiyor.

## Sonuçlar (doğrulama dönemi, 225 gün, ufuk başına 324.000 dakika)

Skill = "ücret aynı kalır" tahminine göre hatanın ne kadar azaldığı (0,02 ≈ %2 daha az hata).

| Model | 5 dk | 15 dk | 50 dk |
|---|---|---|---|
| Persistence (MAE, gwei) | 0,0555 | 0,1003 | 0,1629 |
| A — Skill | 0,023 | 0,007 | 0,001 |
| M_h — Skill | 0,022 | 0,007 | 0,002 |
| Eski sabit doluluk modeli (k=100) — Skill | −0,35 | −1,51 | çok negatif |

- **Basit çapalar "ücret aynı kalır" tahmininden yalnız çok az iyi.** Hibritin katkısı Aşama 4–5'teki LightGBM düzeltmesinden gelmek zorunda. Bu sonuçlar düzeltmesiz.
- **M_h ile A arasındaki fark ufka göre değişiyor ve çok küçük.** M_h − A Skill farkı 5/15/50 dk: −0,0008 / +0,0002 / +0,0006. D1 denetimindeki keşif amaçlı bootstrap (1.440 dk blok, 10.000 tekrar), tek yönlü %95 alt sınırları −0,0014 / −0,0001 / +0,0005 buldu. Yani 50 dk'da M_h küçük ama pozitif bir fark gösteriyor; 5 dk'da hafif geride (doğrulama dönemi, keşif amaçlı; ana iddia değil).
- **Eski sabit doluluk modeli her ufukta kaybediyor** (bilinen olumsuz bulgu; olumsuz referans olarak raporlanacak). D1 düzeltmesinden sonra 0 wei'ye yuvarlanan tahminleri de persistence yedeğine geçiyor (50 dk, k=1: 43.962 yedek).
- **EIP-1559 formülünün kendi hatası önemsiz:** gerçekleşen dolulukla 250 blok ileri çalıştırıldığında, örneklenen 22.830 başlangıçta en büyük göreli hata 1,8×10⁻⁶.
- **β₁ ≈ −0,15…−0,26:** doluluk bir sonraki blokta tersine dönme eğiliminde (keşif analizindeki −0,19 ile uyumlu).

## Protokolün açık bıraktığı ayrıntılar (uygulama yorumları)
Protokol metni değişmedi; aşağıdakiler kodda nasıl uygulandığını gösterir ve D1'de denetçiye soruldu:
- Isınma döneminde ölçüt raporlanmıyor; eski "bütün geliştirme" raporu yalnız sayaç içeriyor.
- Hedefi doğrulamanın ilk dakikalarına düşüp tahmin anı 22 Şubat pazarında olan birkaç satır (en çok 49 dk) 16 Şubat modeliyle tahmin edilecek. 23 Şubat modeli bu anlardan sonra kesinleşen etiketleri gördüğü için kullanılamıyor.
- β "yetersiz geçmiş" süresi veri başlangıcına göre ölçülüyor (yalnız ilk hafta β = 0).
- Görülen blokların hepsi boşsa tip tahmini yok, satır tip ölçütünün dışında ve sayılıyor (pratikte yalnız verinin ilk saniyeleri).
- Oynaklık standart sapması ddof = 0.

## Bitti ölçütü (yol haritası)
"Protokol etiketli, iki basit modelin doğrulama sonuçları hazır" → karşılandı. D1 denetimi yapıldı (3 engelleyici + 3 öneri, hepsi kabul ve düzeltildi; tekrar denetimde engelleyici yok), protokol v2 onaylandı, D1 düzeltmelerinden sonra 152 test geçiyor. **Proje sahibi Aşama 3'ü 2026-12-05'te onayladı.**
