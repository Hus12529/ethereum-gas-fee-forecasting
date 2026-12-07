"""Geliştirme dönemi keşif analizi (EDA).

Yalnız geliştirme verisini okur (KURALLAR §3.2): test dönemi için bir seçenek yoktur
ve okunan her zaman damgasının test başlangıcından önce olduğu doğrulanır.

Çıktılar:
- reports/eda/*.png                  grafikler (git'e girer, küçük)
- data/processed/tam/eda/sicramalar.csv  sıçrama olayları listesi (git'e girmez)
- data/processed/tam/eda/rejimler.csv    rejim etiketleri (git'e girmez)
- data/processed/tam/eda/ozet.json       rapordaki sayılar

Sıçrama tanımı burada GEÇİCİ ve betimleyicidir: dakika sonu base fee, önceki 6 saatin
dakika sonu base fee ortancasının en az 2 katıysa o dakika "sıçrama dakikası" sayılır
(ortanca yalnız geçmiş dakikalardan hesaplanır). Aralarında en fazla 10 dakika olan sıçrama
dakikaları tek olay sayılır. Değerlendirmede kullanılacak kesin tanım docs/protokol.md'de
(Aşama 3) dondurulur.

Kullanım: .venv/Scripts/python.exe -m src.eda --config config/isleme.yaml
"""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402
import yaml  # noqa: E402

DONEM = "gelistirme"
WEI_GWEI = 1e9
# Fusaka ağ yükseltmesi: epoch 411392 = 2025-12-03 21:49:11 UTC (beacon zinciri).
FUSAKA_UTC = pd.Timestamp("2025-12-03 21:49:11", tz="UTC")
SICRAMA_KAT = 2.0
SICRAMA_PENCERE_DK = 360
SICRAMA_BIRLESTIR_DK = 10
GUNLER = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"]


def ayarlar_oku(yol):
    with open(yol, encoding="utf-8") as f:
        veri = yaml.safe_load(f)
    test_bas = pd.Timestamp(veri["test_baslangic_utc"])
    return Path(veri["islenmis_klasoru"]) / DONEM, test_bas


def test_oncesi_mi(zamanlar, test_bas, ad):
    son = pd.to_datetime(int(zamanlar.max()), unit="s", utc=True)
    if son >= test_bas:
        raise ValueError(f"{ad}: test dönemine ait zaman damgası var ({son}); EDA durduruldu")


def dakikalari_oku(klasor, test_bas):
    d = pq.read_table(klasor / "dakikalar.parquet").to_pandas()
    test_oncesi_mi(d["dakika"], test_bas, "dakikalar")
    d["zaman"] = pd.to_datetime(d["dakika"], unit="s", utc=True)
    d = d.set_index("zaman").sort_index()
    d["bf"] = d["base_fee_son"] / WEI_GWEI
    d["tip"] = d["tip_blok_p50_ortanca"] / WEI_GWEI
    return d


def bloklari_oku(klasor, test_bas):
    b = pq.read_table(klasor / "bloklar.parquet",
                      columns=["ts", "gas_used_ratio", "gas_limit", "tip_blok_p50"]).to_pandas()
    test_oncesi_mi(b["ts"], test_bas, "bloklar")
    return b


def sicramalari_bul(d):
    gecmis_ortanca = d["bf"].shift(1).rolling(SICRAMA_PENCERE_DK, min_periods=SICRAMA_PENCERE_DK // 2).median()
    oran = d["bf"] / gecmis_ortanca
    isaret = (oran >= SICRAMA_KAT).fillna(False)
    dakikalar = d.index[isaret]
    olaylar = []
    for an in dakikalar:
        if olaylar and (an - olaylar[-1]["bitis"]) <= pd.Timedelta(minutes=SICRAMA_BIRLESTIR_DK):
            olaylar[-1]["bitis"] = an
            olaylar[-1]["dakika_sayisi"] += 1
        else:
            olaylar.append({"baslangic": an, "bitis": an, "dakika_sayisi": 1})
    for o in olaylar:
        dilim = d.loc[o["baslangic"]:o["bitis"]]
        tepe = dilim["bf"].idxmax()
        o.update(
            sure_dk=int((o["bitis"] - o["baslangic"]).total_seconds() // 60) + 1,
            tepe_zamani=tepe,
            tepe_bf_gwei=float(dilim["bf"].max()),
            onceki_ortanca_gwei=float(gecmis_ortanca.loc[o["baslangic"]]),
            tepe_kat=float(oran.loc[o["baslangic"]:o["bitis"]].max()),
        )
    return pd.DataFrame(olaylar), isaret, oran


def seviye_kaymalari(d, sutun, ad, kat=2.5, pencere_gun=14):
    """Günlük ortancanın sonraki 14 günlük ortancası öncekinin >=kat katı (ya da 1/kat'ı) olan ilk günler.

    Etiketleme için geleceğe bakar: bu etiketler yalnız betimleme ve raporlama içindir,
    model girdisi olarak KULLANILMAZ (KURALLAR §2).
    """
    gunluk = d[sutun].resample("D").median()
    once = gunluk.rolling(pencere_gun, min_periods=pencere_gun).median()
    sonra = gunluk[::-1].rolling(pencere_gun, min_periods=pencere_gun).median()[::-1]
    oran = sonra.shift(-1) / once
    satirlar = []
    for yon, isaret in (("artış", oran >= kat), ("düşüş", oran <= 1 / kat)):
        basla = isaret & ~isaret.shift(1, fill_value=False)
        for g in gunluk.index[basla.fillna(False)]:
            satirlar.append({"zaman": g + pd.Timedelta(days=1), "olay": f"{ad} seviyesinde kalıcı {yon} (14 gün sonrası/öncesi ortanca oranı {oran.loc[g]:.1f})",
                             "kaynak": "veriden (betimleyici; geleceğe bakar, model girdisi değil)"})
    return satirlar


def rejimleri_bul(b, d):
    gun = pd.to_datetime(b["ts"], unit="s", utc=True).dt.floor("D")
    gunluk = b.groupby(gun)["gas_limit"].median() / 1e6
    seviye = gunluk.round(0)
    satirlar = [{"zaman": FUSAKA_UTC, "olay": "Fusaka ağ yükseltmesi", "kaynak": "beacon zinciri (epoch 411392)"}]
    onceki = None
    for g, s in seviye.items():
        if onceki is not None and abs(s - onceki) / onceki > 0.02:
            satirlar.append({"zaman": g, "olay": f"gas limit günlük ortancası {onceki:.0f}M → {s:.0f}M",
                             "kaynak": "veriden (günlük ortanca, >%2 değişim)"})
        onceki = s
    satirlar += seviye_kaymalari(d, "bf", "base fee") + seviye_kaymalari(d, "tip", "tip p50")
    return pd.DataFrame(satirlar).sort_values("zaman"), gunluk


def sicrama_duyarlilik(d):
    """Farklı pencere ve katlarla sıçrama dakikası payı ve olay sayısı (protokol kararına girdi)."""
    sonuc = []
    for pencere in (360, 1440):
        ortanca = d["bf"].shift(1).rolling(pencere, min_periods=pencere // 2).median()
        oran = d["bf"] / ortanca
        for kat in (2, 3, 5, 10):
            isaret = (oran >= kat).fillna(False)
            anlar = d.index[isaret]
            saniye = anlar.values.astype("datetime64[s]").astype(np.int64)
            ayrik = int((np.diff(saniye) > SICRAMA_BIRLESTIR_DK * 60).sum() + 1) if len(anlar) else 0
            sonuc.append({"pencere_saat": pencere // 60, "kat": kat, "dakika_payi": float(isaret.mean()), "olay": ayrik})
    return sonuc


def acf(x, gecikmeler):
    x = np.asarray(x, dtype=float)
    x = x - x.mean()
    payda = np.dot(x, x)
    return np.array([np.dot(x[:-k], x[k:]) / payda for k in gecikmeler])


def ciz(d, b, sicrama, isaret, gunluk_limit, rejim, cikti):
    cikti.mkdir(parents=True, exist_ok=True)
    gun = d.resample("D")

    # 1) Zaman serisi
    fig, ax = plt.subplots(3, 1, figsize=(12, 9), sharex=True)
    for i, (sutun, ad) in enumerate([("bf", "Base fee (gwei)"), ("tip", "Tip p50 (gwei)")]):
        q = gun[sutun].quantile([0.05, 0.5, 0.95]).unstack()
        ax[i].fill_between(q.index, q[0.05].clip(lower=1e-6), q[0.95], alpha=0.25, label="günlük %5–%95")
        ax[i].plot(q.index, q[0.5].clip(lower=1e-6), lw=1.2, label="günlük ortanca")
        ax[i].set_yscale("log")
        ax[i].set_ylabel(ad)
        ax[i].legend(loc="upper right", fontsize=8)
    ax[2].step(gunluk_limit.index, gunluk_limit.values, where="post")
    ax[2].set_ylabel("Gas limit (milyon, günlük ortanca)")
    ax[2].set_ylim(0, max(gunluk_limit.max() * 1.2, 1))
    for a in ax:
        for z in rejim["zaman"]:
            a.axvline(z, color="tab:red", lw=0.8, ls="--")
    ax[0].set_title("Geliştirme dönemi (2025-12-01 → 2026-10-06). Kırmızı kesikli çizgi: rejim olayı")
    fig.tight_layout()
    fig.savefig(cikti / "1_zaman_serisi.png", dpi=110)
    plt.close(fig)

    # 2) Gün içi ve hafta içi döngü
    fig, ax = plt.subplots(1, 2, figsize=(13, 4.2))
    for a, (sutun, ad) in zip(ax, [("bf", "Base fee ortancası (gwei)"), ("tip", "Tip p50 ortancası (gwei)")]):
        tablo = d.groupby([d.index.day_of_week, d.index.hour])[sutun].median().unstack()
        im = a.imshow(np.log10(tablo.clip(lower=1e-6)), aspect="auto", cmap="viridis")
        a.set_yticks(range(7), GUNLER)
        a.set_xticks(range(0, 24, 3), [f"{s:02d}" for s in range(0, 24, 3)])
        a.set_xlabel("Saat (UTC)")
        a.set_title(ad + " · renk: log10")
        fig.colorbar(im, ax=a)
    fig.tight_layout()
    fig.savefig(cikti / "2_gun_hafta_dongusu.png", dpi=110)
    plt.close(fig)

    # 3) Ufka göre değişim dağılımı
    fig, ax = plt.subplots(figsize=(8, 4.2))
    for h in (5, 15, 50):
        r = np.log(d["bf"].shift(-h) / d["bf"]).dropna()
        ax.hist(r, bins=200, range=(-2, 2), histtype="step", lw=1.2, label=f"{h} dk", density=True)
    ax.set_yscale("log")
    ax.set_xlabel("log(base fee t+h / base fee t)")
    ax.set_ylabel("yoğunluk (log)")
    ax.set_title("Base fee değişiminin ufka göre dağılımı")
    ax.legend()
    fig.tight_layout()
    fig.savefig(cikti / "3_degisim_dagilimi.png", dpi=110)
    plt.close(fig)

    # 4) Blok doluluğu
    g = b["gas_used_ratio"].to_numpy()
    gecikmeler = np.arange(1, 51)
    fig, ax = plt.subplots(1, 2, figsize=(12, 4))
    ax[0].hist(g, bins=100)
    ax[0].axvline(0.5, color="tab:red", ls="--", lw=1)
    ax[0].set_xlabel("gas_used_ratio (hedef = 0,5)")
    ax[0].set_title("Blok doluluğu dağılımı")
    ax[1].bar(gecikmeler, acf(g, gecikmeler))
    ax[1].axhline(0, color="black", lw=0.6)
    ax[1].set_xlabel("gecikme (blok)")
    ax[1].set_title("Doluluğun kendi geçmişiyle ilişkisi (öz ilişki)")
    fig.tight_layout()
    fig.savefig(cikti / "4_doluluk.png", dpi=110)
    plt.close(fig)

    # 5) Sıçramalar
    fig, ax = plt.subplots(2, 1, figsize=(12, 6), sharex=True)
    ax[0].plot(d.index, d["bf"], lw=0.3)
    ax[0].scatter(d.index[isaret], d["bf"][isaret], s=3, color="tab:red", label="sıçrama dakikası")
    ax[0].set_yscale("log")
    ax[0].set_ylabel("Base fee (gwei)")
    ax[0].legend(loc="upper right", fontsize=8)
    if len(sicrama):
        haftalik = sicrama.set_index("baslangic").resample("W")["dakika_sayisi"].count()
        ax[1].bar(haftalik.index, haftalik.values, width=5)
    ax[1].set_ylabel("Haftalık olay sayısı")
    ax[0].set_title(f"Geçici sıçrama tanımı: önceki 6 saatin ortancasının ≥{SICRAMA_KAT:g} katı")
    fig.tight_layout()
    fig.savefig(cikti / "5_sicramalar.png", dpi=110)
    plt.close(fig)


def ozet_hesapla(d, b, sicrama, isaret, oran):
    g = b["gas_used_ratio"]
    fus = d.index >= FUSAKA_UTC
    ay = d.resample("MS")["bf"].median()
    saat_bf = d.groupby(d.index.hour)["bf"].median()
    gun_bf = d.groupby(d.index.day_of_week)["bf"].median()
    tip_ust = b.nlargest(5, "tip_blok_p50")
    ozet = {
        "dakika": int(len(d)),
        "blok": int(len(b)),
        "bf_gwei_yuzdelik": {str(q): float(d["bf"].quantile(q)) for q in (0.01, 0.25, 0.5, 0.75, 0.99, 0.999)},
        "bf_en_yuksek_gwei": float(d["bf"].max()),
        "bf_en_yuksek_zaman": str(d["bf"].idxmax()),
        "tip_gwei_yuzdelik": {str(q): float(d["tip"].quantile(q)) for q in (0.01, 0.25, 0.5, 0.75, 0.99, 0.999)},
        "tip_sifir_dakika_payi": float((d["tip"] == 0).mean()),
        "bf_ortanca_fusaka_oncesi": float(d.loc[~fus, "bf"].median()),
        "bf_ortanca_fusaka_sonrasi": float(d.loc[fus, "bf"].median()),
        "bf_aylik_ortanca": {str(k.date()): float(v) for k, v in ay.items()},
        "bf_saat_ortanca_min": [int(saat_bf.idxmin()), float(saat_bf.min())],
        "bf_saat_ortanca_max": [int(saat_bf.idxmax()), float(saat_bf.max())],
        "bf_gun_ortanca": {GUNLER[k]: float(v) for k, v in gun_bf.items()},
        "doluluk_ortalama": float(g.mean()),
        "doluluk_ortanca": float(g.median()),
        "doluluk_bos_blok_payi": float((g == 0).mean()),
        "doluluk_tam_blok_payi": float((g >= 0.99).mean()),
        "doluluk_acf": {str(k): float(v) for k, v in zip((1, 2, 5, 10, 25, 50), acf(g, (1, 2, 5, 10, 25, 50)))},
        "degisim_abs_log_ortanca": {
            str(h): float(np.log(d["bf"].shift(-h) / d["bf"]).abs().median()) for h in (5, 15, 50)
        },
        "degisim_2kat_payi": {
            str(h): float((np.log(d["bf"].shift(-h) / d["bf"]).abs() >= np.log(2)).mean()) for h in (5, 15, 50)
        },
        "sicrama_olay_sayisi": int(len(sicrama)),
        "sicrama_dakika_sayisi": int(isaret.sum()),
        "sicrama_dakika_payi": float(isaret.mean()),
        "sicrama_sure_dk_ortanca": float(sicrama["sure_dk"].median()) if len(sicrama) else None,
        "sicrama_sure_dk_en_uzun": int(sicrama["sure_dk"].max()) if len(sicrama) else None,
        "sicrama_tepe_kat_en_buyuk": float(sicrama["tepe_kat"].max()) if len(sicrama) else None,
        "tip_en_yuksek_bloklar": [
            {"zaman": str(pd.to_datetime(int(r.ts), unit="s", utc=True)), "tip_p50_gwei": float(r.tip_blok_p50) / WEI_GWEI,
             "gas_used_ratio": float(r.gas_used_ratio)}
            for r in tip_ust.itertuples()
        ],
    }
    return ozet


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--config", required=True, type=Path)
    args = p.parse_args(argv)
    klasor, test_bas = ayarlar_oku(args.config)
    d = dakikalari_oku(klasor, test_bas)
    b = bloklari_oku(klasor, test_bas)
    sicrama, isaret, oran = sicramalari_bul(d)
    rejim, gunluk_limit = rejimleri_bul(b, d)
    ciz(d, b, sicrama, isaret, gunluk_limit, rejim, Path("reports/eda"))
    veri_cikti = klasor.parent / "eda"
    veri_cikti.mkdir(parents=True, exist_ok=True)
    sicrama.to_csv(veri_cikti / "sicramalar.csv", index=False)
    rejim.to_csv(veri_cikti / "rejimler.csv", index=False)
    ozet = ozet_hesapla(d, b, sicrama, isaret, oran)
    ozet["sicrama_duyarlilik"] = sicrama_duyarlilik(d)
    ozet["rejimler"] = [{"zaman": str(r.zaman), "olay": r.olay} for r in rejim.itertuples()]
    with open(veri_cikti / "ozet.json", "w", encoding="utf-8") as f:
        json.dump(ozet, f, ensure_ascii=False, indent=2)
    print(json.dumps(ozet, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
