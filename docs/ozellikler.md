# Değişken (özellik) listesi

KURALLAR §2.1 gereği her değişken için **ne anlattığı** ve **tahmin anında ne zaman bilinebildiği** yazılır. Ana küme `docs/protokol.md` §5'te tanımlıdır (v2, 2026-12-05). D grubu yalnız Aşama 4 ablasyonunda kullanılır.

**Ortak kural:**
- `t` = tahmin anı (dakika sonu), `k(t) = t − 12 sn`.
- `n` = `ts ≤ k(t)` olan son blok. Kayan pencerelerin sağ ucu `k(t)`'dir.
- Ücretler gwei'dir, log doğal logaritmadır, `c = 0,001 gwei`.

| Değişken | Ne anlatıyor? | Kaynak | Ne zaman bilinir? | Grup |
|---|---|---|---|---|
| `log_P` | Bilinen son base fee'nin logu | `bloklar.base_fee[n]` | `ts_n + 12 sn ≤ t` | A |
| `log_A_P` | Bir sonraki bloğun kesin ücreti ile son ücret arasındaki log fark | `next_base_fee[n]`, `base_fee[n]` | `n` ile aynı (protokol kuralıyla `n`'den hesaplanır) | A |
| `log_Mh_P` | 4 blok doluluk tepkili çapa ile son ücret arasındaki log fark (her ufuk için ayrı sütun, ama 5/15/50 dk'da değerleri aynı; protokol v2 §4.1) | `next_base_fee[n]`, `gas_used_ratio[n]`, haftalık β_j | `n` ile aynı; β_j son pazartesi `T ≤ t` anında, `ts ≤ T − 12 sn` bloklarından | A |
| `log_degisim_{1,5,30}dk` | Son 1/5/30 dakikadaki log base fee değişimi | `base_fee[n]` ve `ts ≤ k(t) − w` olan son blok | `t` anında | A |
| `oynaklik_{5,30}dk` | `(k(t) − w, k(t)]` penceresinde bloktan bloğa log base fee değişiminin standart sapması (ddof = 0; 2'den az fark varsa boş) | `base_fee` | `t` anında | A |
| `log_tip_son` | Bilinen son boş olmayan bloğun tip p50'si, `log(· + c)` | `tip_blok_p50` | `t` anında | A |
| `log_tip_med_{1,5}dk` | Son 1/5 dakikadaki boş olmayan blokların `tip_blok_p50` ortancası (`tip_pencere_medyan_p50`), `log(· + c)` | `tip_blok_p50` | `t` anında | A |
| `dol_sapma_0…4` | Son 5 bloğun ayrı ayrı `gas_used_ratio − 0,5` değeri | `gas_used_ratio` | `t` anında | B |
| `dol_sapma_ort25` | Son 25 bloğun ortalama `gas_used_ratio − 0,5` değeri | `gas_used_ratio` | `t` anında | B |
| `bilgi_yasi_sn` | `t − ts_n` | `ts` | `t` anında | B |
| `hedef_saat` | Hedef dakika başlangıcının UTC saati (0–23) | takvim | Önceden kesin | C |
| `hedef_haftagunu` | Hedef dakika başlangıcının haftanın günü (0 = pazartesi) | takvim | Önceden kesin | C |
| `log_blob_bf` (yalnız ablasyon) | Bilinen son bloğun blob base fee'si, `log(· + c)` | `blob_base_fee` | `t` anında | D |
| `blob_dol_sapma_ort25` (yalnız ablasyon) | Son 25 bloğun ortalama `blob_gas_used_ratio − 0,5` değeri | `blob_gas_used_ratio` | `t` anında | D |

**Kullanılmayanlar:**
- Tam dakika özetleri (`dakikalar.parquet`): :59 bloğunu içerir, `t` anında bilinmez (sözleşme §2).
- EDA rejim etiketleri: geleceğe bakar.
- Gösterim sütunları.
- Mempool: veri yok (Aşama 1 kararı).
