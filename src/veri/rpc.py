"""Adresleri kayda almadan, hız sınırlı JSON-RPC istekleri gönderir."""

import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone


# Geçici sayılıp artan beklemeyle yeniden denenen HTTP durumları. 500, dRPC herkese açık
# ucunda tam çekim sırasında tek seferlik görüldüğü için eklendi (2026-12-03).
# 408 (istek zaman aşımı) aynı uçta tam çekim sırasında tek seferlik görüldü (2026-12-03).
GECICI_HTTP_DURUMLARI = frozenset({408, 429, 500, 502, 503, 504})


class RpcHatasi(RuntimeError):
    """Sağlayıcı adı ve güvenli hata bilgisi."""


@dataclass(frozen=True)
class RpcAyarlari:
    istek_araligi_sn: float
    en_cok_deneme: int
    ilk_bekleme_sn: float
    bekleme_carpani: float
    en_cok_bekleme_sn: float
    zaman_asimi_sn: float


@dataclass(frozen=True)
class UyarlanirHiz:
    alt_sinir_sn: float
    ust_sinir_sn: float
    artis_carpani: float
    azalis_carpani: float
    basari_esigi: int


def utc_simdi():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def hex_tamsayi(deger):
    """RPC miktarını tamsayıya çevirir, geçersiz değer için None döndürür."""
    if isinstance(deger, str) and re.fullmatch(r"0x[0-9a-fA-F]+", deger):
        return int(deger, 16)
    return None


def params_ozeti(method, params):
    if method == "eth_feeHistory" and len(params) == 3:
        adet, son = map(hex_tamsayi, params[:2])
        if adet is not None and son is not None:
            return {"ilk_blok": son - adet + 1, "son_blok": son, "blok_sayisi": adet}
    if method == "eth_getBlockByNumber" and params:
        return {"blok": hex_tamsayi(params[0])}
    return {"parametre_sayisi": len(params)}


class RpcIstemcisi:
    def __init__(self, saglayici, ayarlar, env_yolu, *, gonder=None,
                 bekle=time.sleep, saat=time.monotonic, env_oku=None, uyarlanir_hiz=None):
        if gonder is None:
            from requests import post

            gonder = post
        if env_oku is None:
            from dotenv import dotenv_values

            env_oku = dotenv_values
        if not re.fullmatch(r"[A-Z_][A-Z_0-9]*", saglayici):
            raise RpcHatasi("Geçersiz sağlayıcı değişken adı")
        self.saglayici = saglayici
        self.ayarlar = ayarlar
        try:
            self._adres = (env_oku(env_yolu, interpolate=False).get(saglayici) or "").strip()
        except (OSError, ValueError):
            raise RpcHatasi(f"{saglayici}: .env okunamadı") from None
        if not self._adres:
            raise RpcHatasi(f"{saglayici}: .env değişkeni boş veya tanımsız")
        self._gonder = gonder
        self._bekle = bekle
        self._saat = saat
        self._son_baslangic = None
        self._uyarlanir_hiz = uyarlanir_hiz
        self._ardisik_basari = 0
        self.istek_araligi_sn = ayarlar.istek_araligi_sn
        self.istek_sayisi = 0
        self.yeniden_deneme_sayisi = 0

    def _hizi_guncelle(self, durum, hata):
        ayar = self._uyarlanir_hiz
        if ayar is None:
            return
        if hata is not None:
            self._ardisik_basari = 0
            if durum in {429, 503}:
                self.istek_araligi_sn = min(ayar.ust_sinir_sn, self.istek_araligi_sn * ayar.artis_carpani)
            return
        self._ardisik_basari += 1
        if self._ardisik_basari == ayar.basari_esigi:
            self.istek_araligi_sn = max(ayar.alt_sinir_sn, self.istek_araligi_sn * ayar.azalis_carpani)
            self._ardisik_basari = 0

    def _gonder_ve_coz(self, govde):
        from requests import ConnectionError as RequestsConnectionError
        from requests import RequestException, Timeout

        try:
            yanit = self._gonder(self._adres, json=govde, timeout=self.ayarlar.zaman_asimi_sn,
                                 allow_redirects=False)
        except (Timeout, RequestsConnectionError, TimeoutError, ConnectionError) as hata:
            return None, None, type(hata).__name__, True
        except RequestException as hata:
            return None, None, type(hata).__name__, False

        durum = yanit.status_code
        if durum != 200:
            # Sunucu gövdesi adres, anahtar veya ücret değeri içerebilir.
            return None, durum, f"HTTP {durum}", durum in GECICI_HTTP_DURUMLARI
        try:
            icerik = yanit.json()
        except ValueError:
            return None, durum, "JSON çözülemedi", False
        if isinstance(icerik, dict):
            if "error" in icerik:
                rpc_hatasi = icerik["error"]
                kod = rpc_hatasi.get("code") if isinstance(rpc_hatasi, dict) else None
                hata = f"RPC hatası ({kod})" if type(kod) is int else "RPC hatası"
                return None, durum, hata, False
            if "result" in icerik:
                return icerik["result"], durum, None, False
        return None, durum, "Geçersiz JSON-RPC yanıtı", False

    def istek(self, method, params, *, kayit):
        """Her gönderim denemesinden sonra açık JSONL dosyasına bir satır ekler."""
        govde = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        ozet = params_ozeti(method, params)
        ayar = self.ayarlar
        bekleme = min(ayar.ilk_bekleme_sn, ayar.en_cok_bekleme_sn)
        tekrar_zamani = float("-inf")
        for deneme in range(1, ayar.en_cok_deneme + 1):
            simdi = self._saat()
            en_erken = tekrar_zamani
            if self._son_baslangic is not None:
                en_erken = max(en_erken, self._son_baslangic + self.istek_araligi_sn)
            if en_erken > simdi:
                self._bekle(en_erken - simdi)

            zaman = utc_simdi()
            self._son_baslangic = self._saat()
            self.istek_sayisi += 1
            self.yeniden_deneme_sayisi += deneme > 1
            result, durum, hata, gecici = self._gonder_ve_coz(govde)
            bitti = self._saat()
            self._hizi_guncelle(durum, hata)
            tekrar = gecici and deneme < ayar.en_cok_deneme
            sonuc = "ok" if hata is None else "yeniden_dene" if tekrar else "hata"
            satir = {
                "zaman_utc": zaman, "saglayici": self.saglayici, "method": method,
                "params_ozet": ozet, "deneme_no": deneme, "http_durum": durum,
                "sure_ms": round((bitti - self._son_baslangic) * 1000, 3),
                "sonuc": sonuc, "hata": hata,
            }
            kayit.write(json.dumps(satir, ensure_ascii=False) + "\n")
            kayit.flush()
            if hata is None:
                return result
            if not tekrar:
                raise RpcHatasi(f"{self.saglayici} {method}: {hata}")
            tekrar_zamani = bitti + bekleme
            bekleme = min(bekleme * ayar.bekleme_carpani, ayar.en_cok_bekleme_sn)
