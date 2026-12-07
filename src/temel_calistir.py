"""Temel tahminleri çalıştırır ve dönem için izin verilen raporu yazar."""

import csv
import sys
from dataclasses import replace

import numpy as np
import pyarrow.parquet as pq

from .degerlendirme.olcutler import mae, rmse, skill
from .hedef import HEDEF_BLOK_ALANLARI, bilinen_indeksler, blok_dizileri, blok_gecmisini_oku
from .modeller.capalar import capa_M_ve_tasma, haftalik_beta_dizileri, haftalik_betalar
from .modeller.temel import (
    PERSISTENCE_CESITLERI, TAHMIN_BASE_FEE, TAHMIN_TIP, WEI_GWEI, TahminGirdisi,
    mekanistik_yaklasik, persistence, slot_sayisi, son_dolu_indeksleri,
)
from .veri.isle import DAKIKA_SN, ayarlari_oku, cli_ayristir
from .veri.pilot_cek import atomik_yaz
from .veri.tam_cek import TamCekimHatasi
from .walk_forward import PROTOKOL_YOLU, bolum_etiketi, egitim_anlari, pazartesi_tabani, test_kilidi, wf_ayarlari_oku


def tahmin_girdisi(t, bloklar, gecikme_sn, pencere_k):
    """Modeli yalnızca t anında kullanılabilen blok değerleriyle besler."""
    i = int(bilinen_indeksler(bloklar["ts"], t, gecikme_sn))
    dolu = np.flatnonzero(bloklar["gas_used_ratio"][:i + 1] > 0)
    tip_indeksi = int(son_dolu_indeksleri(dolu, i))
    return _indekslerden_girdi(t, bloklar, pencere_k, i, tip_indeksi)


def _indekslerden_girdi(t, bloklar, pencere_k, i, tip_indeksi):
    if i < 0:
        return None, TahminGirdisi(t, None, None, None, None, ())
    oranlar = bloklar["gas_used_ratio"][max(0, i + 1 - pencere_k):i + 1]
    tip = int(bloklar["tip_blok_p50"][tip_indeksi]) if tip_indeksi >= 0 else None
    return int(bloklar["blok"][i]), TahminGirdisi(
        int(t), int(bloklar["ts"][i]), int(bloklar["base_fee"][i]), int(bloklar["next_base_fee"][i]),
        tip, tuple(oranlar.tolist()),
    )


def ufuk_tahminleri(hedefler, bloklar, h, ayarlar, donem, bilinen, son_dolu, beta):
    """Hedefler ve tahminler aynı t anahtarını paylaşır, hedef değerleri modele girmez."""
    cesitler = PERSISTENCE_CESITLERI
    pencereler = ayarlar.mekanistik_k
    dakika = hedefler[f"hedef_dakika_bas_{h}"]
    secilen = np.flatnonzero(dakika.is_valid().to_numpy())
    dakika = dakika.take(secilen).to_numpy()
    anlar = hedefler["t"].to_numpy()[secilen]
    bas, bit = ayarlar.donem_saniyeleri(donem)
    if (np.any((dakika < bas) | (dakika >= bit) | (dakika != anlar + (h - 1) * DAKIKA_SN))
            or np.any(anlar % DAKIKA_SN) or np.any(np.diff(anlar) <= 0)):
        raise ValueError("Hedef zamanları döneme, ufka veya dakika sırasına uymuyor")
    tahminler = {
        TAHMIN_BASE_FEE: {ad: np.full(len(anlar), None, dtype=object) for ad in (*cesitler, *pencereler, "capa_M")},
        TAHMIN_TIP: {ad: np.full(len(anlar), None, dtype=object) for ad in cesitler},
    }
    yedek = {ad: np.zeros(len(anlar), dtype=bool) for ad in (*pencereler, "capa_M")}
    en_buyuk_pencere = max(pencereler)
    blok_indeksleri = bilinen[secilen]
    gecerli = blok_indeksleri >= 0
    for sira in np.flatnonzero(gecerli):
        _, girdi = _indekslerden_girdi(
            anlar[sira], bloklar, en_buyuk_pencere, blok_indeksleri[sira], son_dolu[secilen[sira]],
        )
        referans = {cesit: persistence(girdi, h, cesit) for cesit in cesitler}
        for cesit, sonuc in referans.items():
            for alan, deger in sonuc.items():
                tahminler[alan][cesit][sira] = deger
        yedek_deger = referans["son_base_fee"][TAHMIN_BASE_FEE]
        for k in pencereler:
            try:
                base_fee = mekanistik_yaklasik(girdi, h, k)[TAHMIN_BASE_FEE]
            except OverflowError:
                base_fee = None
            # Protokol §8: tahmin yoksa ya da ≤ 0 ise (ör. 0 wei'ye yuvarlanma) persistence yedeği.
            if (base_fee is None or base_fee <= 0) and yedek_deger is not None:
                base_fee = yedek_deger
                yedek[k][sira] = True
            tahminler[TAHMIN_BASE_FEE][k][sira] = base_fee
    i = blok_indeksleri[gecerli]
    N = slot_sayisi(anlar[gecerli], h, bloklar["ts"][i])
    M, tasma = capa_M_ve_tasma(bloklar["next_base_fee"][i], bloklar["gas_used_ratio"][i], beta[secilen[gecerli]], N)
    yedek_gerekli = tasma | (M <= 0)
    tahminler[TAHMIN_BASE_FEE]["capa_M"][gecerli] = np.where(yedek_gerekli, bloklar["base_fee"][i], M)
    yedek["capa_M"][gecerli] = yedek_gerekli
    return secilen, dakika, tahminler, yedek


def _bolum_maskeleri(dakika, wf, donem):
    tumu = np.ones(len(dakika), dtype=bool)
    if donem == "test":
        return {"test": tumu}
    etiketler = bolum_etiketi(dakika, wf)
    ayar = etiketler == "ayar"
    return {"gelistirme_tumu": tumu, "dogrulama": ayar | (etiketler == "dogrulama_kalan"), "ayar": ayar}


def _rapor_satirlari(h, hedef, modeller, gercek, yedek, beta_yetersiz, bilgi, bolumler, donem):
    gecmis_yok, bilgi_eski, bos_dakika, bos_blok = bilgi
    ortak = (gercek != None) & (gecmis_yok == 0)
    for tahmin in modeller.values():
        ortak &= tahmin != None
    for bolum, maske in bolumler.items():
        olculen = ortak & maske
        hatalar = {}
        if bolum in ("dogrulama", "ayar") and np.any(olculen):
            y = gercek[olculen]
            for ad, tahmin in modeller.items():
                yhat = tahmin[olculen]
                hatalar[ad] = mae(y, yhat), rmse(y, yhat)
        for ad, tahmin in modeller.items():
            mekanistik = isinstance(ad, int)
            capa_M = ad == "capa_M"
            model = "mekanistik_yaklasik" if mekanistik else "capa_M" if capa_M else "persistence"
            satir = dict(
                ufuk_dk=h, hedef=hedef, model=model, cesit=ad if model == "persistence" else None,
                pencere_k=ad if mekanistik else None, bolum=bolum,
                satir_sayisi=np.count_nonzero(maske), olculen_satir_sayisi=np.count_nonzero(olculen),
                gecmis_yok_sayisi=np.count_nonzero(gecmis_yok[maske]),
                hedef_eksik_sayisi=np.count_nonzero(gercek[maske] == None),
                hedef_eksik_bos_dakika_sayisi=np.count_nonzero(bos_dakika[maske]),
                hedef_eksik_tip_bos_blok_sayisi=np.count_nonzero(bos_blok[maske]) if hedef == "tip_blok_p50" else 0,
                bilgi_eski_sayisi=np.count_nonzero(bilgi_eski[olculen]),
                tahmin_eksik_sayisi=np.count_nonzero(tahmin[maske] == None),
                yedek_sayisi=np.count_nonzero(yedek[ad] & maske) if ad in yedek else 0,
                beta_yetersiz_sayisi=np.count_nonzero(beta_yetersiz & maske) if capa_M else 0,
            )
            satir["not"] = "capa_A" if hedef == "base_fee" and ad == "next_base_fee" else None
            if donem == "gelistirme":
                mutlak, kok_kare = hatalar.get(ad, (None, None))
                satir.update(
                    mae_gwei=mutlak / WEI_GWEI if hatalar else None,
                    rmse_gwei=kok_kare / WEI_GWEI if hatalar else None,
                    skill_son_base_fee=skill(mutlak, hatalar["son_base_fee"][0]) if hatalar else None,
                    skill_next_base_fee=skill(mutlak, hatalar["next_base_fee"][0]) if hatalar else None,
                )
            yield satir


def degerlendir(ayarlar, donem, *, protokol_yolu=PROTOKOL_YOLU):
    """Test dönemi yalnız ayar dosyasında test_acik: true ise işlenir (veri açılmadan önce denetlenir)."""
    if donem == "test" and ayarlar.test_acik is not True:
        raise ValueError("Test kilitli. Çalıştırmak için test_acik: true gerekir.")
    wf = replace(wf_ayarlari_oku(protokol_yolu), bilgi_gecikmesi_sn=ayarlar.bilgi_gecikmesi_sn)
    gecmis = blok_gecmisini_oku(ayarlar, donem)
    bloklar = blok_dizileri(gecmis, HEDEF_BLOK_ALANLARI)
    hedef_alanlari = (("base_fee", TAHMIN_BASE_FEE), ("tip_blok_p50", TAHMIN_TIP))
    okunan_sutunlar = ["t", "bilinen_blok", "gecmis_yok", "bilgi_eski"]
    for h in ayarlar.ufuklar:
        okunan_sutunlar.extend([
            f"hedef_dakika_bas_{h}", f"hedef_eksik_bos_dakika_{h}", f"hedef_eksik_tip_bos_blok_{h}",
            *(f"hedef_{hedef_adi}_{h}" for hedef_adi, _ in hedef_alanlari),
        ])
    hedefler = pq.read_table(ayarlar.islenmis / donem / "hedefler.parquet", columns=okunan_sutunlar)
    anlar = hedefler["t"].to_numpy()
    bilinen = bilinen_indeksler(bloklar["ts"], anlar, ayarlar.bilgi_gecikmesi_sn)
    gecmis_yok = hedefler["gecmis_yok"].to_numpy()
    bilgi_eski = hedefler["bilgi_eski"].to_numpy()
    beklenen_blok = np.full(len(anlar), None, dtype=object)
    gecerli = bilinen >= 0
    beklenen_blok[gecerli] = bloklar["blok"][bilinen[gecerli]]
    if (np.any(gecmis_yok != ~gecerli)
            or np.any(beklenen_blok != np.asarray(hedefler["bilinen_blok"].to_pylist(), dtype=object))):
        raise ValueError("Hedef tablosunun bilgi kümesi blok geçmişiyle uyuşmuyor")
    son_dolu = son_dolu_indeksleri(np.flatnonzero(bloklar["gas_used_ratio"] > 0), bilinen)
    T_listesi = (egitim_anlari(int(pazartesi_tabani(min(wf.veri_bas, anlar.min()))), int(anlar.max()) + 1)
                 if len(anlar) else [])
    test_kilidi(T_listesi, wf, test_acik=ayarlar.test_acik)
    betalar = haftalik_betalar(bloklar["ts"], bloklar["gas_used_ratio"], T_listesi, wf)
    beta, beta_yetersiz = haftalik_beta_dizileri(anlar, betalar, wf.beta_sayisi)
    satirlar = []
    for h in ayarlar.ufuklar:
        secilen, dakika, tahminler, yedek = ufuk_tahminleri(
            hedefler, bloklar, h, ayarlar, donem, bilinen, son_dolu, beta,
        )
        bolumler = _bolum_maskeleri(dakika, wf, donem)
        bilgi = (gecmis_yok[secilen], bilgi_eski[secilen],
                 hedefler[f"hedef_eksik_bos_dakika_{h}"].take(secilen).to_numpy() == 1,
                 hedefler[f"hedef_eksik_tip_bos_blok_{h}"].take(secilen).to_numpy() == 1)
        for hedef_adi, alan in hedef_alanlari:
            gercek = np.asarray(hedefler[f"hedef_{hedef_adi}_{h}"].take(secilen).to_pylist(), dtype=object)
            satirlar.extend(_rapor_satirlari(
                h, hedef_adi, tahminler[alan], gercek, yedek, beta_yetersiz[secilen], bilgi, bolumler, donem,
            ))
    return satirlar


def main(argv=None, *, protokol_yolu=PROTOKOL_YOLU):
    args = cli_ayristir(__doc__, argv)
    try:
        # Kilit, tam çekim ayarını ve hiçbir veri dosyasını açmadan önce denetlenir.
        ayarlar = ayarlari_oku(args.config, donem=args.donem, kilidi_kontrol_et=True)
        satirlar = degerlendir(ayarlar, args.donem, protokol_yolu=protokol_yolu)
        hedef = ayarlar.sonuc / f"temel_{args.donem}.csv"
        hedef.parent.mkdir(parents=True, exist_ok=True)

        def yaz(dosya):
            yazar = csv.DictWriter(dosya, fieldnames=list(satirlar[0]))
            yazar.writeheader()
            yazar.writerows(satirlar)

        atomik_yaz(hedef, yaz, degistir=True)
    except (OSError, ValueError, OverflowError, TamCekimHatasi) as hata:
        print(f"Temel modeller durdu | {hata}", file=sys.stderr)
        return 1
    print(f"rapor_satiri={len(satirlar)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
