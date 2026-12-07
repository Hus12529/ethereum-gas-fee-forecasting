"""Aşama 6 sırasında: mempool (bekleyen işlemler) erişim yoklaması, 2. tur.

Aşama 1 yoklamasının (scripts/mempool_yoklama.py, kayit mempool-yoklama-01)
devamı. Ek olarak tam işlem nesnesi veren abonelikleri dener ve sürekli kaydın
hacmini kabaca ölçer. Yalnızca erişilebilirlik, SAYIM ve BAYT bilgisi gösterir;
ücret değeri (maxFee, tip vb.) gösterilmez ve kaydedilmez. Ücret alanlarının
yalnızca VAR/YOK oranı sayılır. Adres/anahtar yazdırılmaz (yalnız sunucu adı).

Kullanım: .venv/Scripts/python.exe scripts/mempool_yoklama_2.py [--ws-sn 20]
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

UCRET_ALANLARI = ("maxFeePerGas", "maxPriorityFeePerGas", "gasPrice", "gas")


def http_yokla(ad: str, rpc: Rpc) -> None:
    print(f"\n== {ad} ({urlsplit(rpc.url).hostname}) — HTTP")
    for method, params in (("txpool_status", []), ("txpool_inspect", [])):
        t0 = time.perf_counter()
        try:
            r = rpc(method, params)
            ms = (time.perf_counter() - t0) * 1000
            if method == "txpool_status":
                print(f"  {method:<28}: ✓ pending={int(r['pending'],16)}, queued={int(r['queued'],16)} ({ms:.0f} ms)")
            else:
                n = sum(len(v) for v in (r.get("pending") or {}).values())
                print(f"  {method:<28}: ✓ {n} gönderen adresi (pending) ({ms:.0f} ms)")
        except RuntimeError as e:
            print(f"  {method:<28}: ✗ {str(e)[:100]}")
    t0 = time.perf_counter()
    try:
        r = rpc("eth_getBlockByNumber", ["pending", True])
        ms = (time.perf_counter() - t0) * 1000
        txs = r.get("transactions") or []
        print(f"  getBlockByNumber('pending',full): ✓ {len(txs)} işlem, ~{len(json.dumps(r))/1024:.0f} KB ({ms:.0f} ms)")
    except RuntimeError as e:
        print(f"  getBlockByNumber('pending',full): ✗ {str(e)[:100]}")


def ws_abonelik(ws_url: str, params: list, etiket: str, sure_sn: int) -> None:
    import websocket

    try:
        ws = websocket.create_connection(ws_url, timeout=10)
    except Exception as e:  # noqa: BLE001 — mesaj adres içerebilir
        print(f"  {etiket:<44}: bağlantı ✗ ({type(e).__name__})")
        return
    try:
        ws.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_subscribe", "params": params}))
        yanit = json.loads(ws.recv())
        if "error" in yanit:
            print(f"  {etiket:<44}: ✗ {str(yanit['error'])[:90]}")
            return
        bildirim = bayt = nesne = ucretli = 0
        t0 = time.time()
        ws.settimeout(2)
        while time.time() - t0 < sure_sn:
            try:
                m = ws.recv()
            except websocket.WebSocketTimeoutException:
                continue
            bildirim += 1
            bayt += len(m)
            try:
                sonuc = json.loads(m)["params"]["result"]
            except (KeyError, ValueError, TypeError):
                continue
            if isinstance(sonuc, dict):
                nesne += 1
                if any(k in sonuc for k in UCRET_ALANLARI):
                    ucretli += 1
        hiz = bildirim / sure_sn
        gunluk_mb = bayt / sure_sn * 86400 / 1024**2
        tur = f"tam nesne {nesne}/{bildirim}, ücret alanı var {ucretli}/{max(nesne,1)}" if nesne else "yalnız hash"
        print(f"  {etiket:<44}: ✓ {hiz:.1f} bildirim/sn, {bayt/max(bildirim,1):.0f} B/bildirim, "
              f"~{gunluk_mb:,.0f} MB/gün ({tur})")
    finally:
        ws.close()


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--ws-sn", type=int, default=20)
    a = ap.parse_args()
    env = dotenv_values(KOK / ".env")
    for ad in ("ETH_RPC_URL", "ETH_RPC_URL_2"):
        url = (env.get(ad) or "").strip()
        if not url:
            continue
        http_yokla(ad, Rpc(url))
        if a.ws_sn <= 0:
            continue
        p = urlsplit(url)
        ws_url = urlunsplit(("wss", p.netloc, p.path, p.query, ""))
        print(f"== {ad} ({p.hostname}) — WebSocket, her abonelik {a.ws_sn} sn")
        aday = [
            (["newPendingTransactions"], "newPendingTransactions (hash)"),
            (["newPendingTransactions", True], "newPendingTransactions (tam nesne)"),
            (["alchemy_pendingTransactions", {"hashesOnly": False}], "alchemy_pendingTransactions (tam nesne)"),
        ]
        for params, etiket in aday:
            time.sleep(2)
            ws_abonelik(ws_url, params, etiket, a.ws_sn)
    return 0


if __name__ == "__main__":
    sys.exit(main())
