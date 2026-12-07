# Veri sağlayıcısı karşılaştırması (Aşama 1)

**Tarih:** 2026-12-03 · **Durum:** Alchemy ücretsiz paket proje sahibince seçildi (2026-12-03).
Fiyatlar ve sınırlar resmî sayfalardan alındı. Bazı sayfalarda birbiriyle çelişen rakamlar var; bunlar aşağıda işaretlendi. Hesap açmadan önce sağlayıcının fiyat sayfası mutlaka kontrol edilmeli.

## İhtiyacımız
- **Ana dönem:** Aralık 2025'ten bugüne. Yaklaşık 2,65 milyon blok, `eth_feeHistory` ile çağrı başına 1024 blok, yani **yaklaşık 2.600 çağrı**.
- **Karşılaştırma için eski dönem (isteğe bağlı):** London'dan (Ağustos 2021) bugüne yaklaşık 13,6 milyon blok, **yaklaşık 13.300 çağrı**.
- **Blok zaman damgaları:** `eth_feeHistory` zaman damgası döndürmez. Her blok için ayrıca `eth_getBlockByNumber` gerekir. Asıl maliyet buradan çıkar (aşağıya bakın).

## Karşılaştırma

| Sağlayıcı | Ücretsiz paket | `eth_feeHistory` maliyeti | `eth_getBlockByNumber` maliyeti | Eski veri (arşiv) | Not |
|---|---|---|---|---|---|
| **Alchemy** | Süresiz ücretsiz paket, **ayda 30 milyon CU**, saniyede 300 CU ([Free tier details](https://www.alchemy.com/support/free-tier-details), [Pricing](https://www.alchemy.com/pricing)). Bazı eski sayfalarda 300 milyon CU yazıyor; güncel değer olarak 30 milyon kabul edildi | **10 CU** ([CU costs](https://www.alchemy.com/docs/reference/compute-unit-costs)) | 20 CU | Ücretsiz pakette de serbest ([Archive data](https://www.alchemy.com/docs/what-is-archive-data-on-ethereum)) | Ücretli plana geçiş için kart gerekiyor; **ücretsiz pakette kalınacak** |
| **Infura** (MetaMask) | Süresiz ücretsiz paket, **günde 3 milyon kredi**, saniyede 500 kredi ([Pricing docs](https://docs.infura.io/get-started/pricing/), [Daily limits](https://support.metamask.io/develop/account/limits/daily-limits/)). Sınır aşılınca HTTP 402 hatası döner, ertesi gün sıfırlanır | **80 kredi** ([Credit costs](https://docs.infura.io/get-started/pricing/credit-cost/)) | 80 kredi | Ücretsiz arşiv erişimi duyurulmuş ([Infura blog](https://blog.infura.io/post/introducing-a-simplified-infura-plan-with-free-access-to-ethereum-archive-data-and-all-network-apis)) | Günlük sınır olduğu için büyük indirmeler birkaç güne yayılır |
| **QuickNode** | Yalnızca **1 aylık deneme** (10 milyon kredi), sonra ücretli plan (ayda 49 dolardan başlıyor) ([Pricing](https://www.quicknode.com/pricing)) | — | — | Denemede dahil | Süresiz ücretsiz paket yok; **önerilmez** |
| **dRPC herkese açık uç** | Hesap ve anahtar gerektirmez; hız sınırlı, hizmet garantisi yok | Ücretsiz | Ücretsiz (hız sınırlı) | **Yoklamada çalıştı** (aşağıya bakın) | Ana kaynak için güvenilir değil; **ikinci kaynak / çapraz kontrol** için uygun |
| **PublicNode herkese açık uç** | Anahtarsız yalnızca son bloklar | — | — | Eski bloklar için kişisel anahtar istiyor (yoklamada görüldü) | Önerilmez |
| **Google BigQuery** (`bigquery-public-data.goog_blockchain_ethereum_mainnet_us.blocks`) | Ayda 1 TiB sorgu ücretsiz; faturalandırma açmadan kullanılabilir ([BigQuery public data](https://docs.cloud.google.com/bigquery/public-data), [Örnek sorgular](https://docs.cloud.google.com/blockchain-analytics/docs/example-ethereum)) | — (RPC değil) | Blok tablosunda zaman damgası, base fee ve gas alanları var | Tüm geçmiş | Önizleme (preview) aşamasında; tablo şeması konsoldan doğrulanmalı. Google hesabı gerekir |

## Kredi hesabı

| İş | Alchemy (aylık 30 milyon CU) | Infura (günlük 3 milyon kredi) |
|---|---|---|
| Ana dönem `eth_feeHistory` (~2.600 çağrı) | ~26 bin CU (%0,1) | ~208 bin kredi (bir günün %7'si) |
| London'dan bugüne `eth_feeHistory` (~13.300 çağrı) | ~133 bin CU (%0,4) | ~1,06 milyon kredi (bir günün %35'i) |
| Ana dönem zaman damgaları (2,65 milyon × `eth_getBlockByNumber`) | **~53 milyon CU, aylık sınırın üstünde** | **~212 milyon kredi, yaklaşık 70 günlük sınır** |
| Pilot: 3 gün (~21.600 blok) zaman damgası | ~432 bin CU (%1,4) | ~1,7 milyon kredi (bir günün %58'i) |

**Sonuç:** `eth_feeHistory` her iki ücretsiz pakete de rahatça sığıyor. **Darboğaz, blok zaman damgaları.** Bunun için Aşama 2'de seçenekler değerlendirilecek:
1. Zaman damgalarını BigQuery'den almak (ücretsiz, Google hesabı gerekir).
2. Her N blokta bir zaman damgası çekip aradakileri hesaplamak. Merge sonrası slotlar 12 saniye; kaçırılan slotlar küçük hatalar yaratır.
3. İndirmeyi iki aya yaymak.

Pilot için sorun yok.

## Ön yoklama: anahtarsız herkese açık uçlarla (2026-12-03)
Hesap açmadan önce verinin herhangi bir kaynakta erişilebilir olup olmadığını görmek için her tarihte 4 bloklu `eth_feeHistory` istendi (yüzdelikler 25/50/75). Kişisel veri gönderilmedi.

| Tarih (yaklaşık) | Blok | dRPC | PublicNode |
|---|---|---|---|
| Bugün | 26.546.281 | ✓ base fee ≈ 0,059 gwei, bahşiş yüzdelikleri geldi | ✓ |
| ~1 ay önce | 26.330.281 | ✓ ≈ 0,038 gwei | ✗ "Archive requests require a personal token" |
| ~Aralık 2025 | 23.896.281 | ✓ ≈ 0,043 gwei | ✗ |
| ~2024 ortası | 20.300.000 | ✓ ≈ 1,42 gwei | ✗ |
| Merge öncesi (Haziran 2022) | 14.950.000 | ✓ ≈ 23,6 gwei, bahşiş yüzdelikleri geldi | ✗ |

**Gözlemler:**
- Merge öncesi bloklarda da bahşiş yüzdelikleri döndü. Yani en azından bu kaynak, 2025'teki geçmiş budamasına (EIP-4444) rağmen eski blok içeriklerini sunuyor.
- **Güncel base fee ≈ 0,04–0,06 gwei.** Bu, raporda kaynaklara dayanarak yazılan 0,15–0,5 gwei aralığından da düşük. MAPE gibi göreli ölçütlerin neden kullanılmadığını (KURALLAR §4.4) bir kez daha doğruluyor.
- **Doğrulanmadı:** Alchemy ve Infura'nın eski bloklar için `eth_feeHistory` derinlik sınırı. Bazı düğüm yazılımları bu isteği varsayılan olarak yalnızca yakın bloklar için yanıtlıyor; hesap açıldıktan sonraki ilk denemede kontrol edilecek.
- Bu yoklama tek seferlik, elle yapılmış bir kontroldür; veri hattının parçası değildir.

## Öneri
- **Başlangıç sağlayıcısı: Alchemy, ücretsiz paket.**
  - Süresiz ücretsiz.
  - `eth_feeHistory` ucuz (10 CU); bütün tarihçe aylık kotanın %1'inden az tutuyor.
  - Arşiv erişimi ücretsiz pakette açık.
  - Aylık kota, Infura'nın günlük kotasına göre büyük toplu çekimlere daha uygun.
- **Alternatif: Infura, ücretsiz paket.** Günlük 3 milyon kredi. `eth_feeHistory` için yeterli; zaman damgaları için yetersiz.
- **İkinci kaynak / çapraz kontrol:** dRPC herkese açık uç (anahtarsız). Pilotta seçilen blokları iki kaynaktan karşılaştırmak için kullanılabilir.
- **Ücretli paket başlatılmayacak.** Hesaba ödeme yöntemi eklenmemeli. Ödeme yöntemi yokken kota dolduğunda isteklerin reddedileceği ve ücret çıkmayacağı beklenir, ama bu resmî kaynaktan **doğrulanmadı**. Hesap açılırken fatura ayarlarından kontrol edilmeli.
