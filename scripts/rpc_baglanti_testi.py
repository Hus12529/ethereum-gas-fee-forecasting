"""RPC bağlantı denemesi (Aşama 1).

.env içeriğini YAZDIRMADAN okur; anahtar içeren adres hiçbir çıktıya,
hata mesajına ya da kayda girmez. Yalnızca sunucu adı (host) gösterilir.

Kullanım:  .venv/Scripts/python.exe scripts/rpc_baglanti_testi.py [DEGISKEN_ADI ...]
Varsayılan: ETH_RPC_URL ETH_RPC_URL_2
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests
from dotenv import dotenv_values

KOK = Path(__file__).resolve().parents[1]
GWEI = 10**9


def rpc(url: str, method: str, params: list) -> tuple[object, float]:
    t0 = time.perf_counter()
    try:
        r = requests.post(
            url,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
            timeout=20,
        )
    except requests.RequestException as e:
        # str(e) adresi içerebilir; yalnızca hata türünü göster.
        raise RuntimeError(f"ağ hatası ({type(e).__name__})") from None
    sure = time.perf_counter() - t0
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}")
    try:
        veri = r.json()
    except ValueError:
        raise RuntimeError("yanıt JSON değil") from None
    if "error" in veri:
        hata = veri["error"]
        kod = hata.get("code") if isinstance(hata, dict) else None
        mesaj = str(hata.get("message", ""))[:120] if isinstance(hata, dict) else ""
        mesaj = mesaj.replace(url, "<URL>")
        raise RuntimeError(f"RPC hatası {kod}: {mesaj}")
    return veri["result"], sure


def dene(ad: str, url: str) -> bool:
    host = urlsplit(url).hostname or "?"
    print(f"\n== {ad} (sunucu: {host}) ==")
    if urlsplit(url).scheme != "https":
        print("  UYARI: adres https değil; deneme yapılmadı.")
        return False
    try:
        chain, s1 = rpc(url, "eth_chainId", [])
        print(f"  eth_chainId      : {int(chain, 16)} ({s1*1000:.0f} ms)"
              + ("  ✓ Ethereum Mainnet" if int(chain, 16) == 1 else "  ✗ Mainnet DEĞİL"))
        bn, s2 = rpc(url, "eth_blockNumber", [])
        bn = int(bn, 16)
        print(f"  eth_blockNumber  : {bn} ({s2*1000:.0f} ms)")
        blok, s3 = rpc(url, "eth_getBlockByNumber", [hex(bn), False])
        ts = int(blok["timestamp"], 16)
        bf = int(blok["baseFeePerGas"], 16)
        print(f"  son blok zamanı  : {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(ts))} UTC"
              f" (şimdiden {time.time()-ts:.0f} sn önce)")
        # Test kilidi (KURALLAR §3): güncel ücret değeri gösterilmez, yalnızca varlığı.
        print(f"  baseFeePerGas    : {'var ✓' if bf > 0 else 'YOK ✗'} (değer test kilidi nedeniyle gizli)")
        fh, s4 = rpc(url, "eth_feeHistory", [hex(5), hex(bn), [50]])
        print(f"  eth_feeHistory   : {len(fh['baseFeePerGas'])} base fee, "
              f"{len(fh['reward'])} tip p50 değeri ({s4*1000:.0f} ms)  ✓")
        return int(chain, 16) == 1
    except (RuntimeError, KeyError, TypeError, ValueError) as e:
        print(f"  BAŞARISIZ: {e}")
        return False


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    env = dotenv_values(KOK / ".env")
    adlar = sys.argv[1:] or ["ETH_RPC_URL", "ETH_RPC_URL_2"]
    sonuc = True
    for ad in adlar:
        url = (env.get(ad) or "").strip()
        if not url:
            print(f"\n== {ad}: boş ya da tanımsız, atlandı ==")
            if ad == "ETH_RPC_URL":
                sonuc = False
            continue
        sonuc = dene(ad, url) and sonuc
    print("\nGENEL SONUÇ:", "BAŞARILI" if sonuc else "SORUN VAR")
    return 0 if sonuc else 1


if __name__ == "__main__":
    sys.exit(main())
