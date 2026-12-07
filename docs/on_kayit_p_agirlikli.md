# Ön kayıt: P ağırlıklı eğitim (tek aday, genişletme)

> **Kayıt tarihi:** 2026-12-06 (UTC) · **Onay:** proje sahibi, 2026-12-06 · **Etiket:** `on-kayit-p-agirlik` (bu dosyanın ilk hali)
> **Kaynak:** Aşama 5 sonrası yöntem değerlendirmesindeki ön kayıt taslağı (6 madde). Maddeler aşağıya **değiştirilmeden** alındı.
> **Ne bu?** Doğrulama döneminde görülen bir bulgudan (gwei hatasının ~%80'i ücretin yüksek olduğu dakikalardan geliyor) doğan yeni fikrin, **denenmeden önce** yazılı ve tarihli hale getirilmesi. Amaç, ileride "sonuca bakılarak uyduruldu" denmesini önlemek.
> **Ne değildir?** Protokol v2'yi değiştirmez. v2 kilitli testte tek birincil çalışmadır; hükmü kendi tablosunda korunur. Bu çalışma bir **genişletmedir** (KURALLAR §10.1, §3.5): geliştirme koşusu Aşama 7 bittikten sonra yapılır.

## Maddeler

1. **Statü:** v2 kilitli testte tek birincil çalışma. P ağırlıklı eğitim, gerekçesiyle (yüksek P'li dakikaların gwei hatasındaki payı; Aşama 5 değerlendirmesinde görüldü) şimdi kayda alınır; geliştirme koşusu Aşama 7 tamamlanınca.
2. **Tek aday:** her haftanın ana eğitim satırlarında ağırlık `P / (ana eğitim satırlarının ortalama P'si)`; aynı normalizasyon erken durdurma satırlarına. Eğitim/erken durdurma ölçüsü ağırlıklı log-L1; ayar seçimi ve puanlama eşit dakika ağırlıklı gwei-MAE. Kısmi çapa, birleştirme ve ağırlık katsayısı taraması kapsam dışı.
3. **Adil rakip ve bütçe:** H0 ve ML-saf aynı ağırlıklar, özellikler, bilgi kesimi, bölmeler, tohum, erken durdurma. Her model ve ufuk için mevcut listeden **L01–L10** (10 ayar). Seçim ilk 56 geliştirme gününde en düşük gwei-MAE; eşitlikte küçük kimlik.
4. **Veri ve durma:** kalan 169 gün ve tam 225 gün "yeniden kullanılmış geliştirme sonucu" diye yayımlanır. Sonuç ne olursa olsun ikinci aday, yeni liste ya da ikinci seçim turu yok. Geliştirme koşusu zaman kutusu 2 iş günü (sınır 3).
5. **İleri test:** kod, seçimler, değerlendirme betiği, kesin UTC başlangıç/bitiş ve kayıt biçimi gözlemden önce etiketlenir; 28 gün; haftalık yeniden eğitim yalnız o anda bilinen veriyle; kesintiler raporlanır.
6. **Başarı ve raporlama:** ağırlıklı H0 için 5 ve 15 dk'da P, ağırlıklı ML-saf ve A'ya karşı altı tek yönlü %95 alt sınırın hepsi > 0 ise ortak üstünlük; ağırlıklı ML-saf'a karşı iki alt sınır ≥ 0,01 ise pratik üstünlük. v2 bootstrap yöntemi. Bütün denemeler, 50 dk, sakin/sıçrama, gwei farkları ve Aşama 7 sabit referansı aynı raporda; v2 sonucu kendi tablosunda ve hükmüyle korunur.

## Açık bırakılanlar (ileri test başlamadan önce, ayrı kayıtla kapatılır)
- **Canlı kayıt mı, geriye dönük mü?** KURALLAR §3.5 tahminlerin sonuç oluşmadan zaman damgasıyla kaydedilmesini ister; bu 28 gün sürekli açık bir makine ve RPC erişimi gerektirir. Kurulamazsa kod ve takvim önceden dondurulur, sabit 28 günlük yeni dönem sonunda bir kez işlenir ve "önceden belirlenmiş yeni dönemde geriye dönük değerlendirme" diye yayımlanır; §3.5 ileri testinin yapılmadığı açıkça yazılır.
- **Kesin UTC başlangıç ve bitiş** (madde 5) ileri test etiketinde yazılır.
- Bu ön kayıttan sonra başka genişletme adayları (ör. mempool) eklenirse, her biri ayrı ve tarihli ön kayıtla, ileri test başlamadan önce yazılır; birden fazla aday aynı ileri testte sınanırsa çoklu karşılaştırma bu kayıtlarda önceden belirtilir. Bu ön kaydın 6 maddesi değişmez.
