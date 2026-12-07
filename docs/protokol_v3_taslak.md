# Protokol v3 taslağı: yalnız metin netleştirmeleri

> **Tarih:** 2026-12-06 (UTC) · **Durum:** **onaylandı** (proje sahibi, 2026-12-06) ve `docs/protokol.md`'ye işlendi; etiket `protokol-v3` (v1 ve v2 etiketleri korunur, KURALLAR §4.2).
> **Kapsam:** Üç madde de daha önce denetimlerde bulunmuş metin eksikleridir. Hiçbiri bir sonuca bakılarak seçilmedi; hiçbiri base fee nokta sonuçlarını, başarı ölçütünü, eşiği, ufukları ya da bölmeleri değiştirmez. Kilitli test açılmadı.

| # | Yer | v2 metni | v3 metni | Gerekçe ve kaynak | Sonuçlara etkisi |
|---|---|---|---|---|---|
| 1 | §7 aralık | "Persistence aralığı, eğitim penceresindeki `log(y/P)` dağılımının %10 ve %90 dilimleri `P` ile çarpılarak bulunur." | "Persistence aralığı `[P·exp(q10), P·exp(q90)]`'dır; `q10`, `q90` eğitim penceresindeki `log(y/P)` dağılımının %10 ve %90 dilimleridir." | Harfî okumada log değer doğrudan P ile çarpılır ve negatif ücret sınırı çıkabilir; amaç oran ölçeğidir. D2 önerisi 5 | Aralık kodu henüz yazılmadı; hiçbir sonuç değişmez |
| 2 | §3 erken durdurma | "Model ilk 77 günde eğitilir." | "Model pencerenin son 7 günü dışındaki kısmında eğitilir (tam pencerede 77 gün; veri başlangıcının pencereyi kısalttığı 2026-02-16 modelinde 70 gün)." | Kod kuralı "son 7 gün erken durdurma" diye uyguluyor; 77 gün yalnız tam pencere için doğru. D1 tekrar denetimi, öneri (b) | Kod zaten böyle; sonuç değişmez |
| 3 | §4.3 ve §6 zamanlama | "Hedef ölçeği ... Aşama 4'te yalnız doğrulama verisiyle seçilir." / "Arama listeleri Aşama 4'te, denemeler başlamadan önce yazılır." | Tip için: "Aşama 6'da, ilk tip denemesinden önce `docs/asama6_on_kayit.md` onaylanıp kayda geçirilerek; seçim yalnız doğrulamanın ayar döneminde." | Tip modelleri Aşama 6'ya kaldı; kural (önce yaz, sonra dene) aynı, yalnız aşama adı. D2 önerisi 5 | Tip denemesi yapılmadı; sonuç değişmez |
