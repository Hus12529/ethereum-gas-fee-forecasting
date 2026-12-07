"""Aşama 1: dRPC eth_feeHistory yoklaması + Alchemy ile çapraz kontrol.

- Blok numaraları ve başlıklar Alchemy'den (ETH_RPC_URL) gelir; o tarafta sınır sorunu yok.
- dRPC (ETH_RPC_URL_2) herkese açık uç hız sınırlı: yalnızca eth_feeHistory gönderilir,
  istekler arasında bekleme ve 429'da artan bekleme ile yeniden deneme yapılır.
- Eski tarihler: dRPC feeHistory'deki base fee'ler, Alchemy blok başlıklarıyla ve
  EIP-1559 formülüyle karşılaştırılır.
- Yakın tarih (test kilidi, KURALLAR §3): iki sağlayıcının feeHistory yanıtları
  birbirleriyle karşılaştırılır; DEĞER gösterilmez ve kaydedilmez, yalnız eşleşme sonucu.

Kullanım: .venv/Scripts/python.exe scripts/rpc_capraz_kontrol.py
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rpc_ornek_yoklama import (BLOK_SAYISI, GWEI, KILIT_SINIRI, KOK, YUZDELIKLER,  # noqa: E402
                               Rpc, sonraki_base_fee, utc)

# Başlangıç blokları: pilot-yoklama-01'de Alchemy ile zaman damgasından ikili aramayla bulundu.
ORNEKLER = [
    ("London sonrası ilk gün", 12_968_067),
    ("Merge öncesi", 14_881_677),
    ("Merge sonrası", 15_542_504),
    ("2023 ortası", 17_382_266),
    ("Dencun sonrası", 19_429_556),
    ("Hareketli gün (10 Eki 2025)", 23_548_975),
    ("2026 ortası", 25_218_798),
]
BEKLEME_SN = 4.0
KONTROL_NOKTASI = 8  # her örnekte başlıkla karşılaştırılan blok sayısı


def nazik_istek(rpc: Rpc, method: str, params: list, deneme: int = 6):
    bekle = BEKLEME_SN
    for i in range(deneme):
        try:
            sonuc = rpc(method, params)
            time.sleep(BEKLEME_SN)
            return sonuc
        except RuntimeError as e:
            if ("429" in str(e) or "503" in str(e)) and i < deneme - 1:
                print(f"   … {str(e)[:8]} — {bekle:.0f} sn bekleyip yeniden deneniyor")
                time.sleep(bekle)
                bekle *= 2
                continue
            raise


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    env = dotenv_values(KOK / ".env")
    alc = Rpc((env.get("ETH_RPC_URL") or "").strip())
    drpc = Rpc((env.get("ETH_RPC_URL_2") or "").strip())
    if not alc.url or not drpc.url:
        print("ETH_RPC_URL ya da ETH_RPC_URL_2 boş.")
        return 1

    print("dRPC hız sınırının sıfırlanması için 60 sn bekleniyor…")
    time.sleep(60)

    kayit, sorun = [], 0
    for etiket, bas in ORNEKLER:
        en_yeni = bas + BLOK_SAYISI - 1
        print(f"\n-- {etiket}: {bas}–{en_yeni}")
        try:
            t0 = time.perf_counter()
            fh = nazik_istek(drpc, "eth_feeHistory", [hex(BLOK_SAYISI), hex(en_yeni), YUZDELIKLER])
            sure = time.perf_counter() - t0 - BEKLEME_SN
        except RuntimeError as e:
            sorun += 1
            print(f"   dRPC BAŞARISIZ → {e}")
            kayit.append({"etiket": etiket, "baslangic": bas, "hata": str(e)})
            continue
        eski = int(fh["oldestBlock"], 16)
        uz = (len(fh["baseFeePerGas"]), len(fh["gasUsedRatio"]), len(fh.get("reward") or []))
        tamam = eski == bas and uz == (BLOK_SAYISI + 1, BLOK_SAYISI, BLOK_SAYISI)
        sifir_bf = sum(1 for x in fh["baseFeePerGas"] if int(x, 16) == 0)

        adim = (BLOK_SAYISI - 1) // (KONTROL_NOKTASI - 1)
        idx = [i * adim for i in range(KONTROL_NOKTASI - 1)] + [BLOK_SAYISI - 1]
        eslesme = 0
        for i in idx:
            b = alc.blok(bas + i)
            eslesme += int(b["baseFeePerGas"], 16) == int(fh["baseFeePerGas"][i], 16)
        son = alc.blok(en_yeni)
        sonraki = alc.blok(en_yeni + 1)
        formul_ok = sonraki_base_fee(int(son["baseFeePerGas"], 16), int(son["gasUsed"], 16),
                                     int(son["gasLimit"], 16)) == int(fh["baseFeePerGas"][-1], 16)
        gercek_ok = int(sonraki["baseFeePerGas"], 16) == int(fh["baseFeePerGas"][-1], 16)
        ok = tamam and eslesme == len(idx) and formul_ok and gercek_ok and sifir_bf == 0
        sorun += not ok
        bf = sorted(int(x, 16) / GWEI for x in fh["baseFeePerGas"][:-1])
        p50 = sorted(int(r[1], 16) / GWEI for r in fh["reward"])
        print(f"   {sure*1000:.0f} ms | {'eksiksiz ✓' if tamam else f'EKSİK/FARKLI ✗ {eski} {uz}'}"
              f" | Alchemy başlığıyla {eslesme}/{len(idx)} | sonraki base fee = formül {'✓' if formul_ok else '✗'}"
              f", = gerçek {'✓' if gercek_ok else '✗'} | sıfır base fee: {sifir_bf}")
        print(f"   base fee medyan {bf[len(bf)//2]:.3f} gwei | tip_blok_p50 medyan {p50[len(p50)//2]:.3f} gwei"
              f" | doluluk ort. {sum(fh['gasUsedRatio'])/BLOK_SAYISI:.2f}")
        kayit.append({"etiket": etiket, "baslangic": bas, "eksiksiz": tamam, "baslik_eslesme": eslesme,
                      "kontrol_sayisi": len(idx), "formul_ok": formul_ok, "gercek_ok": gercek_ok,
                      "ham_yanit": fh})

    # Yakın tarih: iki sağlayıcı birbiriyle (değerler gizli)
    print("\n-- Yakın tarih (son 1024 blok) — iki sağlayıcı karşılaştırması, değerler gizli")
    try:
        hedef = int(alc("eth_blockNumber", []), 16) - 20  # her iki tarafta da kesinleşmiş olsun
        a = alc("eth_feeHistory", [hex(BLOK_SAYISI), hex(hedef), YUZDELIKLER])
        d = nazik_istek(drpc, "eth_feeHistory", [hex(BLOK_SAYISI), hex(hedef), YUZDELIKLER])
        bas_ts = int(alc.blok(int(a["oldestBlock"], 16))["timestamp"], 16)
        assert datetime.fromtimestamp(bas_ts, timezone.utc) >= KILIT_SINIRI
        alanlar = {k: a[k] == d[k] for k in ("oldestBlock", "baseFeePerGas", "gasUsedRatio", "reward")}
        farkli_bf = sum(x != y for x, y in zip(a["baseFeePerGas"], d["baseFeePerGas"]))
        farkli_rw = sum(x != y for x, y in zip(a["reward"], d["reward"]))
        print(f"   {utc(bas_ts)} UTC'den itibaren | alan alan aynı mı: "
              + ", ".join(f"{k} {'✓' if v else '✗'}" for k, v in alanlar.items())
              + f" | farklı base fee: {farkli_bf}/{len(a['baseFeePerGas'])}, farklı reward satırı: {farkli_rw}/{len(a['reward'])}")
        yakin_ok = alanlar["oldestBlock"] and alanlar["baseFeePerGas"] and alanlar["gasUsedRatio"]
        sorun += not yakin_ok
        kayit.append({"etiket": "yakin_tarih_karsilastirma", "kilitli": True, "alanlar": alanlar,
                      "farkli_base_fee": farkli_bf, "farkli_reward": farkli_rw})
    except (RuntimeError, AssertionError) as e:
        sorun += 1
        print(f"   BAŞARISIZ → {e}")

    cikti = KOK / "data" / "raw" / "yoklama" / f"drpc_capraz_{datetime.now(timezone.utc):%Y%m%dT%H%MZ}.json"
    cikti.parent.mkdir(parents=True, exist_ok=True)
    cikti.write_text(json.dumps({"kaynak": "eth.drpc.org (feeHistory) + Alchemy (başlıklar)",
                                 "kilit_siniri": KILIT_SINIRI.isoformat(), "ornekler": kayit},
                                ensure_ascii=False), encoding="utf-8")
    print(f"\nÇıktı: {cikti.relative_to(KOK)} | dRPC istek: {drpc.istek_sayisi}, Alchemy istek: {alc.istek_sayisi}"
          f" | sorunlu örnek: {sorun}")
    return 0 if sorun == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
