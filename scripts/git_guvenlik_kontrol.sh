#!/usr/bin/env bash
# Git'e gizli anahtar, .env, ham veri, model dosyası ya da büyük dosya girmesini engeller (KURALLAR §7.1, §8).
# İçerik ve boyut, çalışma kopyasından değil, Git İNDEKSİNDEN (commit'e girecek hâliyle) okunur.
# Yollar NUL ayracıyla ve kaçışsız işlenir (Türkçe karakterli adlar atlanmaz).
# Herhangi bir adım (listeleme, okuma, tarama) hata verirse betik BAŞARISIZ çıkar; eksik tarama "sorun yok" sayılmaz.
# Kullanım: bash scripts/git_guvenlik_kontrol.sh --staged   (commit'e girecek dosyalar; pre-commit kancası bunu çağırır)
#           bash scripts/git_guvenlik_kontrol.sh --all      (indeksteki tüm dosyalar)
set -u
set -o pipefail
MOD="${1:---staged}"
LIMIT=$((5*1024*1024))   # 5 MB

# Bağımsız anahtar kalıpları: her zaman engel (yerel adres istisnası bunları etkilemez).
ANAHTAR_KALIBI='(alchemy\.com/v2/[A-Za-z0-9_-]{16,}|infura\.io/v3/[0-9a-f]{32}|quiknode\.pro/[0-9a-f]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|ETHERSCAN_API_KEY=[A-Za-z0-9]{20,})'
# Proje RPC değişkenleri: her atama (tırnaklı ya da tırnaksız, http/https/ws/wss) ayrı ayıklanır.
RPC_KALIBI='ETH_RPC_URL(_2)?[[:space:]]*=[[:space:]]*["'"'"']?[A-Za-z]+://[^[:space:]]*'
# Yalnızca anahtarsız, yolsuz yerel adres serbest: http(s)/ws(s)://localhost|127.0.0.1|[::1] [:PORT] [/]
# (sonda yalnızca ` " ' ) . , ; olabilir; ardından harf/rakam gelirse — ör. ikinci bir atama — serbest değildir).
YEREL_DEGER='^ETH_RPC_URL(_2)?[[:space:]]*=[[:space:]]*["'"'"']?(https?|wss?)://(localhost|127\.0\.0\.1|\[::1\])(:[0-9]{1,5})?/?[`"'"'"').,;]*$'

case "$MOD" in
  --all)    LISTE_KOMUTU=(git -c core.quotepath=off ls-files -z) ;;
  --staged) LISTE_KOMUTU=(git -c core.quotepath=off diff --cached --name-only -z --diff-filter=ACMR) ;;
  *) echo "Bilinmeyen seçenek: $MOD (--staged ya da --all)"; exit 2 ;;
esac

basarisiz() { echo "ENGEL: $1"; echo "Git güvenlik kontrolü BAŞARISIZ."; exit 1; }

LISTE=$(mktemp) || basarisiz "geçici dosya oluşturulamadı; tarama yapılamadı."
IC=$(mktemp)    || { rm -f "$LISTE"; basarisiz "geçici dosya oluşturulamadı; tarama yapılamadı."; }
trap 'rm -f "$LISTE" "$IC"' EXIT
"${LISTE_KOMUTU[@]}" > "$LISTE" || basarisiz "dosya listesi alınamadı; tarama yapılamadı."
# Beklenen dosya sayısı: döngü bir nedenle eksik çalışırsa sayı tutmaz ve betik başarısız olur.
BEKLENEN=$(tr -cd '\000' < "$LISTE" | wc -c) || basarisiz "dosya listesi okunamadı; tarama yapılamadı."
BEKLENEN=$((BEKLENEN + 0))

# grep: 0 = eşleşme, 1 = eşleşme yok, 2+ = çalışma hatası (dosyayı okuyamamak dahil; "eşleşme yok" sayılmaz)
ara() {  # ara <grep seçenekleri...> <dosya>
  grep -a "$@"; local kod=$?
  [ "$kod" -le 1 ] && return "$kod"
  return 2
}

HATA=0; SAYI=0
while IFS= read -r -d '' f; do
  SAYI=$((SAYI+1))
  taban=$(basename -- "$f")
  # 1) .env dosyaları (.env.example hariç)
  if [[ "$taban" == .env* && "$taban" != ".env.example" ]]; then
    echo "ENGEL: .env dosyası: $f"; HATA=1; continue
  fi
  # 2) Veri klasörü (yalnızca .gitkeep serbest)
  if [[ "$f" == data/* && "$taban" != ".gitkeep" ]]; then
    echo "ENGEL: veri klasöründen dosya: $f"; HATA=1; continue
  fi
  # 3) Model ve büyük veri biçimleri
  case "$taban" in
    *.pkl|*.pickle|*.joblib|*.pt|*.pth|*.ckpt|*.onnx|*.h5|*.hdf5|*.lgb|*.cbm|*.safetensors|*.parquet|*.feather|*.npz|*.npy|*.arrow)
      echo "ENGEL: model/büyük veri biçimi: $f"; HATA=1; continue;;
  esac
  # 4) Boyut (indeksteki nesne)
  if ! boyut=$(git cat-file -s ":$f" 2>/dev/null); then
    echo "ENGEL: indeksten okunamadı (kontrol edilemedi): $f"; HATA=1; continue
  fi
  if [ "$boyut" -gt "$LIMIT" ]; then
    echo "ENGEL: 5 MB'tan büyük ($boyut bayt): $f"; HATA=1; continue
  fi
  # 5) İçerik: indeksteki hâli geçici dosyaya yazılır (okuma ya da yazma hatası engel)
  if ! git show ":$f" > "$IC" 2>/dev/null; then
    echo "ENGEL: indeks içeriği okunamadı: $f"; HATA=1; continue
  fi
  # 5a) Bağımsız anahtar kalıpları
  ara -qE -- "$ANAHTAR_KALIBI" "$IC"; kod=$?
  if [ "$kod" -eq 2 ]; then echo "ENGEL: tarama hatası (anahtar kalıbı): $f"; HATA=1; continue; fi
  if [ "$kod" -eq 0 ]; then echo "ENGEL: anahtar benzeri metin: $f"; HATA=1; continue; fi
  # 5b) RPC atamaları: her eşleşme ayrı satır; yalnızca katı yerel biçim serbest (kontrol bash içinde, dış komut yok)
  rpc=$(ara -oE -- "$RPC_KALIBI" "$IC"); kod=$?
  if [ "$kod" -eq 2 ]; then echo "ENGEL: tarama hatası (RPC kalıbı): $f"; HATA=1; continue; fi
  if [ "$kod" -eq 0 ]; then
    dis=0; kalan="$rpc"   # satırlara saf bash ile bölünür (yönlendirme yok, sessiz başarısızlık yok)
    while [ -n "$kalan" ]; do
      deger="${kalan%%$'\n'*}"
      if [ "$deger" = "$kalan" ]; then kalan=""; else kalan="${kalan#*$'\n'}"; fi
      [[ "$deger" =~ $YEREL_DEGER ]] || dis=1
    done
    if [ "$dis" -eq 1 ]; then echo "ENGEL: yerel olmayan ya da yol/parametre içeren RPC adresi: $f"; HATA=1; continue; fi
  fi
done < "$LISTE"

if [ "$SAYI" -ne "$BEKLENEN" ]; then
  basarisiz "tarama eksik kaldı ($BEKLENEN dosyadan $SAYI tanesi işlendi)."
fi
if [ "$HATA" -ne 0 ]; then
  echo "Git güvenlik kontrolü BAŞARISIZ. Dosyayı sahneden çıkarın: git restore --staged <dosya>"
  exit 1
fi
echo "Git güvenlik kontrolü: sorun yok ($MOD, $SAYI dosya)."
