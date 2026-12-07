# Veri sözleşmesi (v0.2 — onaylandı, 2026-12-04)

> **Ne bu dosya?** Neyi, hangi anda, hangi bilgiyle tahmin ettiğimizi kesin olarak tanımlar. Modeller, ölçütler ve sızıntı kontrolleri bu tanıma dayanır.
> Onaylandıktan sonra değişirse yeni sürüm açılır ve gerekçesi proje karar kaydına yazılır.
> İlgili kurallar: KURALLAR §2 (sızıntı), §3 (test kilidi), §5 (adil karşılaştırma), §6 (birimler, zaman, adlar).
>
> **Sürüm geçmişi:** v0.1 (2026-12-03, taslak) → **v0.2** (2026-12-03, gözden geçirmedeki 6 düzeltme ve 3 ek düzeltme; **proje sahibi 2026-12-04'te onayladı**; proje karar kaydı). Bundan sonraki her değişiklik yeni sürüm (v0.3) olarak açılır.

## 1. Zaman ızgarası
- Bütün zamanlar UTC, Unix saniyesi.
- **Tahmin anı:** her UTC dakikasının bitişi, `t` (ör. 12:01:00).
- **Ufuklar:** `h ∈ {5, 15, 50}` dakika (12 sn'lik slotlarla ~25, 75, 250 blok).
- Mainnet slotları her dakikanın **:11, :23, :35, :47, :59.** saniyelerindedir (zaman damgaları bu saniyelere düşer).

## 2. Bilgi kesimi (sızıntı kuralı)
- **Araştırma varsayımı:** bir blok, zaman damgasından **12 sn sonra** bilinmiş sayılır. Bu gerçek bir erişim garantisi değildir; yayılma gecikmesi için seçilmiş temkinli bir varsayımdır.
- **Bilgi kesimi:** `k(t) = t − 12 sn`. `t` anında yalnız `ts ≤ k(t)` olan bloklar kullanılabilir.
- Bu kural **bütün girdilere** uygulanır: tek tek blok değerleri, kayan pencereler, dakika özetleri, gas limit, takvim dışındaki her şey.
  - **Tam dakika özetleri girdi olarak kullanılamaz.** `[M, M+60)` dakikasının özeti, dakikanın :59 bloğunu içerir; o blok `t = M+60` anında bilinmez.
  - Girdi pencereleri bilgi kesimine göre tanımlanır. Örneğin "son 1 dakika" penceresi `(k(t) − 60, k(t)]` aralığındaki bloklardır.
- Bilinen son blok `n` ise onun `next_base_fee` değeri de bilinir: protokol kuralıyla `n`'den hesaplanır, gelecek bilgisi değildir.
- **Etiketin kullanılabilir zamanı:** geçerli hedef bloğu olan bir `(t, h)` örneğinde `etiket_zamani_h = t + 60·h + 12` (hedef dakikanın bitişi + bilgi gecikmesi).
  - Neden hedef bloğun zamanı değil: bir bloğun dakikanın **son** bloğu olduğu, ancak dakika bitip sonraki slotun boş geçtiği görülünce kesinleşir. Örneğin :59 slotu kaçarsa :47 bloğu hedef olur. Ama bu, :47 + 12 sn'de değil, dakika bittikten sonra bilinir.
  - `T` anında eğitilen bir model yalnız `etiket_zamani ≤ T` olan örnekleri kullanabilir (KURALLAR §2.4).
  - Hedef dakikada blok yoksa `etiket_zamani` null'dır; hedefi eksik örneklerin etiketi yoktur.

## 3. Ne tahmin ediyoruz? (hedef)
- **Hedef dakika aralığı:** `[t + (h−1)·60, t + h·60)`. Örnek: `t = 12:01:00`, `h = 5` → `[12:05:00, 12:06:00)`.
- **Hedef blok:** bu aralıktaki **son** blok (normalde :59 slotu).
- Hedef blok için iki değer:
  1. **`hedef_base_fee_h`:** hedef bloğun `baseFeePerGas` değeri (wei).
  2. **`hedef_tip_blok_p50_h`:** hedef bloğun `tip_blok_p50` değeri (wei). Bu, `eth_feeHistory`'nin 50. yüzdelik `reward` değeridir: bloktaki işlemlerin **gas ağırlıklı etkin** bahşişlerinin ortancası, yani `min(maxPriorityFee, maxFee − baseFee)`.
- Toplam maliyet, **tanımlı maliyet senaryolarıyla** hesaplanır (Aşama 6). Örnek senaryo: 21.000 gas'lık transfer için `21.000 × (base fee + tip) / 10^18` ETH.

## 4. Eksik hedefler ve özel durumlar
Taşınan eski değerler **gerçek hedef sayılmaz**. Eksik hedef işaretlenir, sayısı raporlanır, sessizce silinmez.

| Durum | Hedef | Bayrak | Gösterim sütunu |
|---|---|---|---|
| Hedef dakikada hiç blok yok | `hedef_base_fee_h` ve `hedef_tip_blok_p50_h` **eksik** (null) | `hedef_eksik_bos_dakika_h = 1` | `gosterim_base_fee_h` = önceki son bloğun `next_base_fee`'si; `gosterim_tip_h` = önceki değer |
| Hedef blok boş (`gas_used_ratio = 0`; içinde işlem olmadığı için tip gözlenmemiş) | `hedef_base_fee_h` **geçerli**; `hedef_tip_blok_p50_h` **eksik** | `hedef_eksik_tip_bos_blok_h = 1` | `gosterim_tip_h` = son boş olmayan bloğun değeri |
| Blokta işlem var ve tip p50 gerçekten 0 | **Geçerli hedef (0 korunur)** | — | — |

- Gösterim sütunları yalnız grafik ve açıklama içindir. **Eğitimde ve ölçütte kullanılmaz.**
- **Ölçüt kuralı:** her ölçüt (ufuk × hedef türü) için bütün modeller **aynı geçerli örnek kümesinde** karşılaştırılır. Bu küme, hedefi geçerli olan ve her modelin tahmin ürettiği anlardır. Hiçbir modelin tahmin üretemediği anlarda yedek kural kullanılır (aşağıda); yedek kullanım sayısı raporlanır (KURALLAR §5.3).

## 5. Bilgi durumu: eski bilgi ile geçmiş yokluğu
- **`bilgi_yasi_sn = t − ts(bilinen son blok)`.** Normalde 13–24 sn.
- **Eski bilgi (`bilgi_eski = 1`):** `bilgi_yasi_sn > 36` (en az 2 slot art arda boş). Tahmin üretilir, bayrak raporlanır. Eşik config'den okunur.
- **Geçmiş yok (`gecmis_yok = 1`):** `t` anında `ts ≤ k(t)` olan hiç blok yok (yalnız veri döneminin başında olur). Bu anlarda **persistence dahil hiçbir tahmin üretilemez**. Bu anlar bütün modellerin ölçütünden dışarıda kalır ve sayıları raporlanır.
- **Model girdisi yetersiz:** bir model, kendi girdisi için yeterli geçmiş yoksa (ör. mekanistik `k` bloğu) tahmin üretemez. Bu durumda o model için persistence yedeği kullanılır ve sayılır.

## 6. Mekanistik model ve gas alanları
- **`mekanistik_yaklasik`:** `next_base_fee`'den başlar ve `bf ← bf · (1 + (2·r̂ − 1)/8)` güncellemesini `n − 1` kez uygular. `n` = bilinen blok ile hedef dakikanın son olası slotu arasındaki slot sayısıdır. Kaçan slotlar önceden bilinemediği için slot sayısı kullanılır.
- Formül **yaklaşıktır**: protokolün tamsayı `gasUsed` / `gasLimit` hesabı yerine kayan noktalı `gas_used_ratio` kullanır.
  - **Pilot hata sınırının kapsamı:** 3 geliştirme günü (2024-04-10, 2025-10-10, 2026-09-01) için **tek adımlı** göreli hata ≤ 2,7×10⁻⁸ ölçüldü.
  - Bu sınır başka dönemler için garanti değildir.
  - Çok adımda hata birikebilir. **Kaba hesap (kanıtlanmış bir sınır değildir):** adım başına hatanın pilotta ölçülen düzeyde kaldığı ve hep aynı yönde biriktiği varsayılırsa, 250 adımda göreli hata 250 × 2,7×10⁻⁸ ≈ 7×10⁻⁶ olur. Bu, gelecekteki doluluğu bilmemekten gelen belirsizlik yanında küçük görünmektedir.
  - **Deneysel doğrulama ayrıca raporlanır:** geliştirme verisinde, gerçekleşen `gas_used_ratio` dizisiyle oran tabanlı formül 25, 75 ve 250 adım ileri çalıştırılır ve gerçek base fee ile göreli hatası ölçülür (Aşama 3).
- **`gas_limit`:** yalnız örneklenen başlıklarda kesindir (`gas_limit_kesin = 1`). Aradaki bloklarda **yalnız bir önceki** örnekten ileri taşınır (`gas_limit_kesin = 0`). Sonraki bir örnekten geriye doldurma **yapılmaz**. Girdi olarak kullanıldığında da bilgi kesimi uygulanır: `t` anında yalnız `ts ≤ k(t)` olan bloklardaki değer kullanılır.
- **Alınmayanlar:**
  - Kesin `gasUsed` (yaklaşığı: oran × gas_limit).
  - Blok başına işlem sayısı.
  - Gerekçe: tam başlık 1 yıl için ~53M CU, kotanın üstünde (proje karar kaydı).

## 7. Adlar (karıştırılmaz)
| Ad | Anlamı |
|---|---|
| `tip_blok_p50` | Bir bloğun gas ağırlıklı etkin tip ortancası (feeHistory `reward`, 50. yüzdelik) |
| `tip_pencere_medyan_p50` | Bir penceredeki (ör. son 1 dakika) blokların `tip_blok_p50` değerlerinin ağırlıksız ortancası (girdi; bilgi kesimine göre pencere) |
| `tip_blok_p50_ortanca` | Dakika tablosunda: tam bir UTC dakikasındaki blokların `tip_blok_p50` ortancası (yalnız betimleme) |
| `tahmin_q50_*` | Modelin ortanca (q50) tahmini |
| `base_fee` / `next_base_fee` | Bloğun kendi taban ücreti / bir sonraki bloğun protokolce belirlenen taban ücreti (KURALLAR §6.4) |

## 8. Dönemler ve test kilidi
- Geliştirme: 2025-12-01 00:00 → 2026-10-06 00:00 UTC. **Test: 2026-10-06 00:00 → 2026-12-01 00:00 UTC** (proje karar kaydı).
- **Test üyeliği hedef dakika aralığıyla belirlenir:**
  - `hedef_dakika_bas = t + (h−1)·60`.
  - **Test:** `test_bas ≤ hedef_dakika_bas < test_bit`, yani `2026-10-06 00:00 ≤ hedef_dakika_bas < 2026-12-01 00:00`.
  - **Geliştirme:** `gelistirme_bas ≤ hedef_dakika_bas < test_bas`, yani `2025-12-01 00:00 ≤ hedef_dakika_bas < 2026-10-06 00:00`.
  - İki aralığın dışındaki örnekler hiçbir tabloya girmez.
  - Dakika sınırları hizalı olduğu için bir hedef dakikası iki döneme bölünmez.
- Aynı `t` anı, farklı ufuklarda farklı dönemlere düşebilir; her ufuk kendi tablosuna gider.
- Test dönemindeki örneklerin **girdileri** geliştirme dönemi bloklarını kullanabilir (bilgi kesimi geçmişe bakar). Bu sızıntı değildir.
- Test verisi ayrı klasörlerde işlenir. Aşama 7'ye kadar yalnız bütünlük kontrolü yapılır.
- **Önceki veri erişimleri** (test sınırı belirlenmeden önce dahil): proje karar kaydındaki 2026-12-03 tarihli "önceki veri erişimleri" kaydı.

## 9. Saklanan tablolar
- **Blok tablosu** (`data/processed/tam/<donem>/bloklar.parquet`, her blok bir satır):
  - `blok`, `ts`
  - `base_fee`, `next_base_fee`
  - `gas_used_ratio`
  - `tip_blok_p10/p25/p50/p75/p90`
  - `blob_base_fee`, `blob_gas_used_ratio`
  - `gas_limit`, `gas_limit_kesin`
  - Birimler wei (int64) ve oran.
- **Dakika tablosu** (`dakikalar.parquet`): tam dakika özetleri. **Yalnız betimleme ve görselleştirme içindir, model girdisi değildir** (§2).
- **Hedef tablosu** (`hedefler.parquet`), her `(t, h)` için:
  - `t`, `bilinen_blok`, `bilgi_yasi_sn`, `bilgi_eski`, `gecmis_yok`
  - `hedef_base_fee_h`, `hedef_tip_blok_p50_h`
  - eksiklik bayrakları, gösterim sütunları
  - `hedef_blok_h`, `hedef_dakika_bas_h` (`t + (h−1)·60`), `etiket_zamani_h` (`t + 60·h + 12`; hedef dakikada blok yoksa null; hedef blok boşsa base fee etiketi için dolu, tip etiketi yine eksik)
- **Girdi tablosu** (Aşama 4'te): her `t` için yalnız `ts ≤ k(t)` bloklarından hesaplanan özellikler.

## 10. Elle kontrol edilebilir örnekler
Bu örnekler aynı zamanda kodun birim testleridir. Örneklerde slot zamanları 12:00:11, :23, :35, :47, :59, 12:01:11, ...

**Ö1 — Bilgi kesimi.** `t = 12:01:00`, `k(t) = 12:00:48`.

| Blok zamanı | `t = 12:01:00`'da biliniyor mu? |
|---|---|
| 12:00:47 | Evet (≤ 12:00:48) → bilinen son blok |
| 12:00:59 | Hayır → ilk kez `t = 12:02:00`'da bilinir |

`bilgi_yasi_sn = 13`. "Son 1 dakika" penceresi `(11:59:48, 12:00:48]` aralığıdır: 11:59:59, 12:00:11, :23, :35, :47 blokları.

**Ö2 — Hedef aralığı ve etiket zamanı.** `t = 12:01:00`:

| h | Hedef dakika | Hedef blok (varsa) | Etiket zamanı |
|---|---|---|---|
| 5 | [12:05:00, 12:06:00) | 12:05:59 | 12:06:12 |
| 15 | [12:15:00, 12:16:00) | 12:15:59 | 12:16:12 |
| 50 | [12:50:00, 12:51:00) | 12:50:59 | 12:51:12 |

Son slot kaçtığında etiket zamanı değişmez (`t = 12:01:00`, `h = 5`):

| Hedef dakikadaki son blok | Hedef blok | Etiket zamanı |
|---|---|---|
| 12:05:47 (:59 kaçtı) | 12:05:47 | 12:06:12 (12:05:59 değil) |
| 12:05:11 (:23, :35, :47, :59 kaçtı) | 12:05:11 | 12:06:12 |
| Dakikada blok yok | — | null |

**Ö3 — Boş dakika ve boş blok** (`t = 12:01:00`, `h = 5`):

| Durum | `hedef_base_fee_5` | `hedef_tip_blok_p50_5` | Bayrak |
|---|---|---|---|
| [12:05, 12:06)'da blok yok | null | null | `hedef_eksik_bos_dakika_5 = 1` |
| 12:05:59 bloğu var, `gas_used_ratio = 0` | 12:05:59 bloğunun base fee'si | null | `hedef_eksik_tip_bos_blok_5 = 1` |
| 12:05:59 bloğunda işlem var, tip p50 = 0 | base fee | **0** | — |
| 12:05:59 kaçtı, son blok 12:05:47 | 12:05:47 bloğunun değerleri | 12:05:47 bloğunun tipi | — (dakikada blok var) |

**Ö4 — Test üyeliği** (test başlangıcı 2026-10-06 00:00):

| t | h | Hedef dakika | Dönem |
|---|---|---|---|
| 2026-10-05 23:55 | 5 | [23:59, 00:00) | geliştirme |
| 2026-10-05 23:55 | 15 | [10-06 00:09, 00:10) | test |
| 2026-10-05 23:56 | 5 | [10-06 00:00, 00:01) | test |

**Ö5 — Geçmiş yok / eski bilgi.**
- Veri dönemi 2025-12-01 00:00'da başlıyor ve ilk blok 00:00:11'de.
  - `t = 00:00:00`: geçmiş yok.
  - `t = 00:01:00`: `k = 00:00:48`. 00:00:11, :23, :35, :47 blokları biliniyor; geçmiş var.
- 12:00:35, :47 ve :59 slotları boş geçmiş olsun, bilinen son blok 12:00:23. `t = 12:01:00`'da `bilgi_yasi_sn = 37 > 36` → `bilgi_eski = 1`; tahmin yine de üretilir.
