# Protokol v2 değişiklik listesi (onaylandı ve işlendi, 2026-12-05)

> **Ne bu dosya?** D1 denetiminin (2026-12-05) önerdiği protokol metni değişikliklerinin listesi. **Proje sahibi 2026-12-05'te onayladı** ("Evet, onaylıyorum"); maddeler `docs/protokol.md`'ye **[v2]** işaretiyle işlendi, etiket `protokol-v2`. `protokol-v1` etiketi korunuyor (KURALLAR §4.2).
> **Önemli:** Hiçbir madde sonuçlara bakılarak seçilmedi. Hepsi v1'in açık bıraktığı ya da kendi içinde çeliştiği uygulama ayrıntıları. Kilitli test hâlâ açılmadı.
> Kaynak: D1 denetimi, bulgu 2 ve 5.

## Değişiklikler

| # | Protokol yeri | v1'de yazan | v2'de yazacak | Neden |
|---|---|---|---|---|
| 1 | §3 yeniden eğitim | "İlk an 2026-02-23 (pazartesi)" | Tahmin anı `t` için model, `t`'den önceki son pazartesi 00:00 UTC'de (`T`) eğitilir. Hedefi doğrulamaya düşen ama `t`'si 2026-02-22 olan satırlar (5/15/50 dk için 4/14/49 satır) **2026-02-16 modeliyle** (77 günlük geçmiş) tahmin edilir. Doğrulama için gerekli eğitim anları 2026-02-16 → 2026-10-05 (34 an). | v1 kendi içinde çelişiyordu: "[T, T+7) kuralı" bu satırları 16 Şubat'a atıyor, "ilk an 23 Şubat" ise o modeli tanımlamıyordu. 23 Şubat modeli bu satırlar için sonradan kesinleşen etiketleri görürdü (sızıntı). |
| 2 | §7 ölçüt kümesi | "hedefi geçerli olan ve `gecmis_yok = 0` olan anlar" | Buna ek olarak tip için: bilgi kesimine kadar en az bir boş olmayan blok bilinmeli. Yoksa tip persistence ve yedeği tanımsızdır; satır tip ölçütü dışında kalır ve sayılır. | Bu durumda hiçbir model tip tahmini üretemez. Pratikte yalnız verinin ilk saniyelerinde olur; doğrulamada 0 satır. |
| 3 | §7 yön doğruluğu | "3 sınıflı yön doğruluğu" (hedef türü belirtilmemiş) | Yön doğruluğu **yalnız base fee** için raporlanır. | Tip 0 olabildiği için `y/P − 1` tanımsız kalabilir; v1'de tip için bir referans kuralı yok. |
| 4 | §11 sıçrama | Medyan "önceki 6 saatin geçerli dakika sonu base fee'leri" | Ek: medyan için en az **180 geçerli dakika** gerekir; daha azsa o dakika işaretlenmez. | Değer zaten `config/protokol.yaml`'da ve kodda vardı, metinde yoktu. Geliştirmede etkisi: eşikle 26.806 dakika / 850 olay; eşik olmasaydı (tek geçerli dakika yeterli) 26.816 / 851 (fark yalnız ısınmanın başında). *(D1 tekrar denetiminde yön hatası düzeltildi.)* |
| 5 | §4.1 / §5 ve `docs/ozellikler.md` | `log_Mh_P` "ufka özel" | Not: 5/15/50 dk ufuklarında `N − 1 ≥ 4` olduğu için M_h üç ufukta **aynıdır**; `log_Mh_P_h` sütunları eşittir. Ufuklar arasındaki Skill farkı hedeflerden gelir. | Formülün beklenen sonucu; ifade yanıltıcıydı. |
| 6 | §4.1 β kestirimi | "eğitim penceresinde `ts ≤ T − 12 sn` olan ardışık blok numaraları"; "geçmiş 7 günden kısaysa" | Bloklar `max(veri_bas, T − 84 gün) ≤ ts ≤ T − 12 sn`; yalnız iki ucu bu kümede olan çiftler. "Geçmiş süresi" `T − max(veri_bas, T − 84 gün)` olarak ölçülür (yalnız ilk hafta yetersiz). | v1'in açık bıraktığı ayrıntı; kod böyle uyguluyor. |
| 7 | §5 oynaklık | "standart sapma" | Nüfus standart sapması (ddof = 0); 2'den az fark varsa boş. | Açık bırakılmıştı. |
| 8 | §3 erken durdurma | "son 7 gün erken durdurma için ayrılır" | Not: eğitim kısmının son örneklerinin etiketleri erken durdurma dönemine taşabilir (≤ 50 dk). Etiketlerin hepsi `T`'de bilindiği için sızıntı değildir. Erken durdurma puanı bağımsız bir performans sonucu olarak **raporlanmaz**. | D1 denetimi bunu v1 kapsamında kabul edilebilir buldu; açıkça yazılması önerildi. |

## Kodda değişiklik gerekiyor mu?
Hayır. Kod zaten bu maddelere göre çalışıyor (madde 1: `src/walk_forward.py` `gerekli_egitim_anlari`; 2: `src/temel_calistir.py`; 4: `src/degerlendirme/sicrama.py`; 6: `src/modeller/capalar.py`; 7: `src/ozellikler.py`). v2 yalnız metni kodla ve kendi içinde tutarlı hâle getirir.
