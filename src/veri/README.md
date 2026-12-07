# Pilot Ethereum verisi

Proje kökünde, `.venv` ortamının Python'u ile çalıştırın. Çekim, `.env` dosyasındaki `ETH_RPC_URL_2` üzerinden dRPC'den ücret geçmişini, `ETH_RPC_URL` üzerinden Alchemy'den başlıkları alır. Bütünlük kontrolü yerel dosyaları okur.

```powershell
.venv/Scripts/python.exe -m src.veri.pilot_cek --config config/veri_pilot.yaml
.venv/Scripts/python.exe -m src.veri.kontrol --config config/veri_pilot.yaml
.venv/Scripts/python.exe -m src.veri.pilot_cek --config config/veri_pilot.yaml --gun 2025-10-10
```

`--gun` verilmezse YAML listesindeki günler kullanılır. Göreli çıktı yolları çalışma dizinine göre çözülür. Gece yarısı dâhil, ertesi günün gece yarısı hariçtir. Kilitle kesişen bir gün seçilirse çekim istek göndermeden durur. İkili arama, yoklama başlıklarından yalnızca zaman damgalarını kullanır. Eşlemeler blok numarasına, aritmetik tamsayı wei'ye dayanır.

Her günün `data/raw/pilot/YYYY-MM-DD/` klasöründe şu dosyalar oluşur.

- `gun_bilgisi.json` ilk ve son blok numaralarını, sınır zamanlarını (UTC Unix saniyesi) ve parça ayarlarını saklar. Yeniden çalıştırmada ikili arama tekrarlanmaz.
- `fee_history_0001.json` ve devamı, istek üst bilgisiyle birlikte `result` nesnesini özgün hex değerleriyle saklar. Her parçanın son `baseFeePerGas` öğesi parçadan sonraki bloğa aittir.
- `basliklar_0001.jsonl` ve devamı, aynı blok aralıklarını her satırda bir başlıkla saklar. Boyutu azaltmak için başlıktaki `transactions` hash listesi çıkarılır ve yerine `transactions_sayisi` yazılır. `basliklar_sonraki.jsonl`, günün son bloğundan sonraki bloğu saklar. Bu başlık ve fazladan ücret öğeleri bütünlük kontrolüne ayrılmıştır. Günün verisine veya model girdilerine katılmaz.
- `istek_kaydi.jsonl` her HTTP denemesini ekleme kipinde kaydeder. `cekim_ozeti.json` son çalıştırmanın istek, yeniden deneme ve süre bilgisiyle birlikte günün toplam parça ve blok sayısını gösterir.

Çekim tamamlanmış ham dosyaları atlar ve yarım `.tmp` dosyalarını dikkate almaz. Sonuç dosyaları tamamlandıktan sonra tek adımda görünür olur. Bir çekim yarıda kalırsa aynı komutu ve parça ayarlarını kullanarak devam edin.

Kontrol sonucu `data/processed/pilot/kontrol_YYYY-MM-DD.json` dosyasına yazılır. `sayi` sorun sayısıdır. Sonraki ücret denetiminde formül hataları hesapta kullanılan kaynak blokla, parça sonundaki fazladan öğe hataları ise sonraki blokla gösterilir. Çekim ve kontrol özetlerinde ücret tutarı yer almaz. Bir gün kontrolden kalırsa kontrol komutu `1` döndürür.

## Bir yıllık tam çekim

Gerçek çekim proje kökünde çalıştırılır. `--is` ve `--donem` için varsayılan değer `hepsi`dir.

```powershell
.venv/Scripts/python.exe -m src.veri.tam_cek --config config/veri_tam.yaml
.venv/Scripts/python.exe -m src.veri.kontrol_tam --config config/veri_tam.yaml
.venv/Scripts/python.exe -m src.veri.tam_cek --config config/veri_tam.yaml --is fee
.venv/Scripts/python.exe -m src.veri.kontrol_tam --config config/veri_tam.yaml --donem gelistirme
```

Geliştirme dönemi 1 Aralık 2025 00.00 UTC'de, kilitli test dönemi 6 Ekim 2026 00.00 UTC'de başlar. Veri dönemi 1 Aralık 2026 00.00 UTC'de sona erer. Başlangıçlar dâhil, bitişler hariçtir. Çekim, Alchemy başlıklarıyla üç sınır bloğunu bulur ve komşu zaman damgalarını `data/raw/tam/sinirlar.json` dosyasına UTC Unix saniyesi olarak yazar. Geçerli bir sınır dosyası varsa tekrar kullanılır. Sınır dosyası henüz yoksa `--is fee` de sınırları bulmak için Alchemy'ye ihtiyaç duyar.

- `gelistirme/fee/fee_00001.json` ve `test/fee/fee_00001.json` ile başlayan diziler, dRPC yanıtlarını özgün RPC biçiminde ve istek üst bilgileriyle saklar. Her dönem en fazla 1024 blokluk kendi parçalarına ayrılır. Ücret hesabının birimi tamsayı wei'dir.
- Her dönemin `zaman/zaman_00001.jsonl` ile başlayan dizisi, uçlardan ve gerektiğinde arayı ikiye bölerek alınan başlıkları blok sırasıyla saklar. İşlem hash listesi yerine `transactions_sayisi` kaydedilir. `zaman_damgalari`, örneklerden tüm zaman damgalarını kurar. `gas_limit_yaklasik`, kesin gözlemleri işaretler ve arada son örneklenen limiti taşır. Bu çıkarımlar geçmiş veriyi hazırlamak içindir. Bir model girdisinin tahmin anında kullanılabilirliği ayrıca doğrulanmalıdır.
- Her dönemin `zaman/sonraki.jsonl` dosyası bitiş sınırındaki başlığı içerir. Parça sonundaki fazladan ücret öğesi ve bu başlık bütünlük kontrolüne ayrılmıştır.
- Ücret ve zaman işlerinin ayrı RPC istemcileri vardır. `kayit/` altında ayrı istek kayıtları ve kökte ayrı `ilerleme_fee.json` ile `ilerleme_zaman.json` dosyaları bulunur. Kalan süre ilk yeni dosya tamamlandığında hesaplanır. dRPC 429 veya 503 döndürürse istek aralığı artar. Arka arkaya 25 başarılı yanıttan sonra azalır. HTTP yeniden deneme beklemesi de uygulanır.

Kesintiden sonra aynı yapılandırmayla yeniden çalıştırın. Tamamlanmış ham dosyalar atlanır ve yeni dosyalar atomik yazılır. İki iş seçildiğinde biri durursa diğeri bitene kadar sürer. Herhangi bir iş durursa komut `1` döndürür.

Kontrol, seçilen dönemler için `data/processed/tam/kontrol_gelistirme.json` ve `kontrol_test.json` raporlarını üretir. Tek dönem seçilse bile geçiş denetimi için geliştirme döneminin son ücret parçası, sonraki başlığı ve testin ilk ücret parçası okunur. Son test bloğundan sonraki başlık zaman ve sonraki base fee eşleşmesi için kullanılır. Bu başlığın bloğu veri döneminin dışında kalır. Her rapor yalnızca bütünlük sonuçlarını, sorun sayılarını ve ilgili blok numaralarını gösterir. Bir kontrol başarısızsa komut `1` döndürür.
