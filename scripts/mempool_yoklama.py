"""Aşama 1: mempool (bekleyen işlemler) verisine erişim yoklaması.

Hangi sağlayıcıda hangi yöntemin çalıştığını ölçer. Yalnızca erişilebilirlik ve
SAYIM bilgisi gösterir; ücret değeri (maxFee, tip vb.) gösterilmez ve kaydedilmez
(güncel veri ileride test/ileri test dönemine girer, KURALLAR §3).
Adres/anahtar yazdırılmaz.

Kullanım: .venv/Scripts/python.exe scripts/mempool_yoklama.py [--ws-sn 30]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rpc_ornek_yoklama import KOK, Rpc  # noqa: E402


def dene(rpc: Rpc, method: str, params: list):
    t0 = time.perf_counter()
    try:
        return rpc(method, params), (time.perf_counter() - t0) * 1000, None
    except RuntimeError as e:
        return None, (time.perf_counter() - t0) * 1000, str(e)[:110]


def http_yokla(ad: str, rpc: Rpc) -> None:
    print(f"\n== {ad} ({urlsplit(rpc.url).hostname}) — HTTP")
    r, ms, h = dene(rpc, "txpool_status", [])
    print(f"  txpool_status                 : " + (f"✓ pending={int(r['pending'],16)}, queued={int(r['queued'],16)} ({ms:.0f} ms)" if r else f"✗ {h}"))

    r, ms, h = dene(rpc, "eth_getBlockByNumber", ["pending", False])
    if r:
        print(f"  getBlockByNumber('pending')   : ✓ işlem sayısı {len(r.get('transactions') or [])}, "
              f"numara {'var' if r.get('number') else 'yok'} ({ms:.0f} ms)")
    else:
        print(f"  getBlockByNumber('pending')   : ✗ {h}")

    r, ms, h = dene(rpc, "eth_newPendingTransactionFilter", [])
    if r:
        fid = r
        time.sleep(10)
        r2, ms2, h2 = dene(rpc, "eth_getFilterChanges", [fid])
        print(f"  pendingTx filtresi (10 sn)    : " + (f"✓ {len(r2)} yeni bekleyen işlem hash'i ({ms2:.0f} ms)" if r2 is not None else f"filtre açıldı, okuma ✗ {h2}"))
        dene(rpc, "eth_uninstallFilter", [fid])
    else:
        print(f"  pendingTx filtresi            : ✗ {h}")


def ws_yokla(ad: str, url: str, sure_sn: int) -> None:
    import websocket  # websocket-client (requirements.lock.txt'de var)

    p = urlsplit(url)
    ws_url = urlunsplit(("wss", p.netloc, p.path, p.query, ""))
    print(f"\n== {ad} ({p.hostname}) — WebSocket, {sure_sn} sn")
    try:
        ws = websocket.create_connection(ws_url, timeout=10)
    except Exception as e:  # noqa: BLE001 — mesaj adres içerebilir
        print(f"  bağlantı ✗ ({type(e).__name__})")
        return
    try:
        ws.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_subscribe",
                            "params": ["newPendingTransactions"]}))
        yanit = json.loads(ws.recv())
        if "error" in yanit:
            print(f"  eth_subscribe newPendingTransactions ✗ {str(yanit['error'])[:100]}")
            return
        bildirim, bayt, t0 = 0, 0, time.time()
        ws.settimeout(2)
        while time.time() - t0 < sure_sn:
            try:
                m = ws.recv()
            except websocket.WebSocketTimeoutException:
                continue
            bildirim += 1
            bayt += len(m)
        print(f"  eth_subscribe newPendingTransactions ✓ {bildirim} bildirim ({bildirim/sure_sn:.1f}/sn), "
              f"{bayt/1024:.0f} KB")
    finally:
        ws.close()


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--ws-sn", type=int, default=30)
    a = ap.parse_args()
    env = dotenv_values(KOK / ".env")
    for ad in ("ETH_RPC_URL", "ETH_RPC_URL_2"):
        url = (env.get(ad) or "").strip()
        if not url:
            continue
        http_yokla(ad, Rpc(url))
        time.sleep(3)
        if a.ws_sn > 0:
            ws_yokla(ad, url, a.ws_sn)
    return 0


if __name__ == "__main__":
    sys.exit(main())
