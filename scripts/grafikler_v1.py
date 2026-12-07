"""V1 grafiklerini ve LinkedIn panosunu yayımlanmış sonuç tablolarından üretir.

Girdi: `results/v1/*.csv` (kilitli test tabloları) ve `results/grafik_verisi/saatlik_base_fee.csv`
(`scripts/grafik_verisi_uret.py` çıktısı). Çıktı: `reports/figures/` altında PNG grafikler,
`reports/figures/linkedin_pano.png` (2160×2700) ve `.svg`.
Hiçbir model çalıştırılmaz; yalnız kayıtlı sonuçlar çizilir.

Kullanım: python scripts/grafikler_v1.py
"""
import csv
import sys
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Patch  # noqa: E402

KOK = Path(__file__).resolve().parents[1]
SONUC = KOK / "results" / "v1"
VERI = KOK / "results" / "grafik_verisi" / "saatlik_base_fee.csv"
CIKTI = KOK / "reports" / "figures"

# Renkler (doğrulanmış varsayılan palet; açık zemin)
YUZEY = "#ffffff"
METIN = "#191919"
METIN_2 = "#666666"
IZGARA = "#e6e6e6"
EKSEN = "#c8c8c8"
MAVI = "#257de0"      # LightGBM (ML-saf) ve LightGBM ailesi
TURUNCU = "#f47230"   # hibrit H0
SU = "#00b894"        # Ridge / EWMA
GRI = "#b0b0b0"       # diğer yöntemler (geri planda)
GRI_KOYU = "#737373"  # persistence referansı
KIRMIZI = "#ec4647"   # ıraksak karşı kutup
SICRAMA_ZEMIN = "#fde6da"
TEST_ZEMIN = "#f2f2f2"

UFUKLAR = (5, 15, 50)
AYLAR = ("Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara")
ASIRI_HAFTA = "2026-10-26T00:00:00Z"
MODELLER = (  # (tablodaki ad, gösterilen ad, renk)
    ("H0", "Hibrit H0 (EIP-1559 + LightGBM)", TURUNCU),
    ("ML-saf", "LightGBM (ML-saf)", MAVI),
    ("H1", "Hibrit H1 (M_h + LightGBM)", GRI),
    ("Ridge", "Ridge", SU),
    ("LGB-log", "LightGBM, log düzey (LGB-log)", GRI),
    ("ARIMA-ETS", "ARIMA/ETS", GRI),
    ("A", "EIP-1559 kuralı (A)", GRI),
)


def _yazi_tipi():
    adlar = {f.name for f in font_manager.fontManager.ttflist}
    aile = "Segoe UI" if "Segoe UI" in adlar else "DejaVu Sans"
    plt.rcParams.update({
        "font.family": aile, "font.size": 10, "text.color": METIN, "axes.labelcolor": METIN_2,
        "xtick.color": METIN_2, "ytick.color": METIN_2, "axes.edgecolor": EKSEN,
        "axes.facecolor": YUZEY, "figure.facecolor": YUZEY, "savefig.facecolor": YUZEY,
        "axes.spines.top": False, "axes.spines.right": False, "axes.grid": False,
        "svg.fonttype": "none", "axes.unicode_minus": True,
    })


def tr(x, basamak=3, isaret=False):
    """Türkçe ondalık biçimi: 0,145 ve gerçek eksi işareti."""
    metin = f"{x:+.{basamak}f}" if isaret else f"{x:.{basamak}f}"
    return metin.replace("-", "−").replace(".", ",")


def _oku(ad):
    with (SONUC / ad).open(encoding="utf-8", newline="") as dosya:
        return list(csv.DictReader(dosya))


def _izgara(eksen, yon="x"):
    eksen.grid(axis=yon, color=IZGARA, linewidth=1)
    eksen.set_axisbelow(True)
    eksen.tick_params(length=0)


def _baslik(sekil, baslik, alt, y=0.97):
    sekil.text(0.012, y, baslik, fontsize=15, fontweight="semibold", color=METIN, va="top")
    sekil.text(0.012, y - 0.065, alt, fontsize=10, color=METIN_2, va="top")


def skill_tablosu():
    tablo = {}
    for s in _oku("uclu_karsilastirma.csv"):
        if s["bolum"] == "test" and s["alt_kume"] == "tumu":
            tablo[(s["model"], int(s["ufuk_dk"]))] = float(s["skill"])
    return tablo


def _skill_paneli(eksen, skill, h, modeller, sol_sinir=-0.12, etiketler=True):
    adlar = [m for m in modeller if (m[0], h) in skill]
    y = list(range(len(adlar)))[::-1]
    for yi, (kod, _, renk) in zip(y, adlar):
        deger = skill[(kod, h)]
        ciz = max(deger, sol_sinir)
        eksen.barh(yi, ciz, height=0.62, color=renk, zorder=2)
        kirpik = deger < sol_sinir
        if kirpik:  # eksenin dışında: değer sıfır çizgisinin sağına yazılır
            eksen.text(0.006, yi, "« " + tr(deger), va="center", ha="left", fontsize=9, color=METIN)
            continue
        x_yazi = ciz + (0.006 if deger >= 0 else -0.006)
        eksen.text(x_yazi, yi, tr(deger), va="center",
                   ha="left" if deger >= 0 else "right", fontsize=9, color=METIN)
    eksen.axvline(0, color=METIN_2, linewidth=1, zorder=3)
    eksen.set_yticks(y)
    eksen.set_yticklabels([m[1] for m in adlar] if etiketler else [""] * len(adlar), fontsize=9.5,
                          color=METIN)
    eksen.set_xlim(sol_sinir - 0.06, 0.36)
    eksen.set_title(f"{h} dakika", fontsize=11, fontweight="semibold", color=METIN, loc="left")
    eksen.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: tr(v, 1)))
    _izgara(eksen)
    eksen.spines["left"].set_visible(False)


def grafik_skill(skill):
    sekil, eksenler = plt.subplots(1, 3, figsize=(13, 4.6), sharey=False)
    sekil.subplots_adjust(left=0.2, right=0.985, top=0.75, bottom=0.12, wspace=0.12)
    for i, (eksen, h) in enumerate(zip(eksenler, UFUKLAR)):
        _skill_paneli(eksen, skill, h, MODELLER, etiketler=i == 0)
    _baslik(sekil, "Kilitli testte yöntemlerin başarısı (Skill)",
            "Skill = 1 − MAE_model / MAE_persistence · 0 = \"son değer aynen kalır\" kadar iyi, pozitif = daha iyi · "
            "56 gün, 80.640 dakika/ufuk · « eksenin dışında kalan değer")
    return sekil


def _hafta_etiketi(iso):
    t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return f"{t.day} {AYLAR[t.month - 1]}"


def grafik_haftalik():
    satirlar = [s for s in _oku("haftalik_farklar.csv") if s["model"] == "H0" and s["referans"] == "ML-saf"]
    sekil, eksenler = plt.subplots(3, 1, figsize=(11, 7.6), sharex=True)
    sekil.subplots_adjust(left=0.08, right=0.985, top=0.8, bottom=0.08, hspace=0.38)
    for eksen, h in zip(eksenler, UFUKLAR):
        veri = [s for s in satirlar if int(s["ufuk_dk"]) == h]
        x = list(range(len(veri)))
        for xi, s in zip(x, veri):
            d = float(s["delta_s"])
            kismi = int(s["dakika_sayisi"]) < 10080
            if s["hafta_bas_utc"] == ASIRI_HAFTA:
                eksen.axvspan(xi - 0.45, xi + 0.45, color=SICRAMA_ZEMIN, zorder=0)
            eksen.bar(xi, d, width=0.55, color=MAVI if d > 0 else KIRMIZI, alpha=0.45 if kismi else 1,
                      zorder=2)
        eksen.axhline(0, color=METIN_2, linewidth=1, zorder=3)
        onde = sum(float(s["delta_s"]) > 0 for s in veri)
        eksen.set_title(f"{h} dakika · hibrit {len(veri)} haftanın {onde}'{'ünde' if onde in (3, 4, 5) else 'inde'} önde",
                        fontsize=10.5, fontweight="semibold", loc="left", color=METIN)
        eksen.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: tr(v, 3)))
        _izgara(eksen, "y")
        eksen.spines["bottom"].set_visible(False)
    eksenler[-1].set_xticks(x)
    eksenler[-1].set_xticklabels([_hafta_etiketi(s["hafta_bas_utc"]) for s in veri], color=METIN)
    sekil.legend(handles=[Patch(color=MAVI, label="Hibrit H0 daha iyi"),
                                Patch(color=KIRMIZI, label="LightGBM (ML-saf) daha iyi"),
                                Patch(color=SICRAMA_ZEMIN, label="Aşırı sıçrama haftası (26 Eki)")],
                       loc="upper left", bbox_to_anchor=(0.006, 0.9), ncol=3, frameon=False, fontsize=9.5)
    _baslik(sekil, "Haftalık tutarlılık: hibrit ile saf LightGBM arasındaki Skill farkı",
            "ΔS = Skill(H0) − Skill(ML-saf), hafta başı pazartesi (UTC) · soluk çubuk: kısmi hafta · "
            "H0 persistence'ı ve EIP-1559 kuralını 9 haftanın 9'unda, üç ufukta geçti", y=0.985)
    return sekil


def saatlik_veri():
    with VERI.open(encoding="utf-8", newline="") as dosya:
        return [(datetime.fromtimestamp(int(s["saat_utc_unix"]), timezone.utc), s["donem"],
                 float(s["en_yuksek_gwei"])) for s in csv.DictReader(dosya)]


def _sicrama_paneli(eksen, veri, yalniz_test=False):
    if yalniz_test:
        veri = [v for v in veri if v[1] == "test"]
    else:
        test_bas = next(v[0] for v in veri if v[1] == "test")
        eksen.axvspan(test_bas, veri[-1][0], color=TEST_ZEMIN, zorder=0)
        eksen.text(test_bas, 600, "  kilitli test", fontsize=9, color=METIN_2, va="top")
    asiri_bas = datetime(2026, 10, 26, tzinfo=timezone.utc)
    asiri_bit = datetime(2026, 11, 2, tzinfo=timezone.utc)
    eksen.axvspan(asiri_bas, asiri_bit, color=SICRAMA_ZEMIN, zorder=1)
    eksen.plot([v[0] for v in veri], [v[2] for v in veri], color=MAVI, linewidth=0.9, zorder=2)
    eksen.set_yscale("log")
    eksen.set_ylim(0.01, 700)
    eksen.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
        lambda v, _: tr(v, 2) if v < 0.1 else tr(v, 1) if v < 1 else f"{v:.0f}"))
    eksen.axhline(23.96, color=GRI_KOYU, linewidth=1, zorder=3)
    tepe = max(veri, key=lambda v: v[2])
    eksen.annotate(f"en yüksek {tr(tepe[2], 1)} gwei", xy=(tepe[0], tepe[2]),
                   xytext=(10, -4), textcoords="offset points", fontsize=9, color=METIN, va="center")
    yazi_x = veri[0][0] if yalniz_test else datetime(2026, 6, 5, tzinfo=timezone.utc)
    eksen.text(yazi_x, 23.96 * 1.25, "26 Ekim'den önceki 84 günün en yüksek değeri: 24,0 gwei",
               fontsize=8.5, color=METIN_2)
    eksen.set_ylabel("saatlik en yüksek base fee (gwei, log ölçek)", fontsize=9)
    eksen.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
        lambda v, _: (lambda t: f"{t.day} {AYLAR[t.month - 1]}" if yalniz_test else
                      f"{AYLAR[t.month - 1]} {t.year % 100:02d}")(matplotlib.dates.num2date(v))))
    _izgara(eksen, "y")
    eksen.spines["left"].set_visible(False)


def grafik_sicrama(veri):
    sekil, eksen = plt.subplots(figsize=(12, 4.8))
    sekil.subplots_adjust(left=0.07, right=0.985, top=0.8, bottom=0.1)
    _sicrama_paneli(eksen, veri)
    _baslik(sekil, "Bir yıllık base fee ve test dönemindeki aşırı sıçrama",
            "Her UTC saatindeki en yüksek dakika sonu base fee · turuncu bant: 26 Ekim – 1 Kasım 2026 · "
            "modeller o hafta eğitimde görmedikleri bir düzeyle karşılaştı")
    return sekil


def grafik_bahsis():
    satirlar = {(s["model"], int(s["ufuk_dk"])): s for s in _oku("tip.csv")
                if s["bolum"] == "test" and s["alt_kume"] == "tumu"}
    sekil, eksen = plt.subplots(figsize=(9, 4.8))
    sekil.subplots_adjust(left=0.08, right=0.985, top=0.74, bottom=0.12)
    seriler = (("tip-EWMA", "EWMA (seçilen)", SU), ("tip-LGB", "LightGBM", MAVI))
    for j, (kod, ad, renk) in enumerate(seriler):
        for i, h in enumerate(UFUKLAR):
            d = float(satirlar[(kod, h)]["skill"])
            x = i + (j - 0.5) * 0.3
            eksen.bar(x, d, width=0.27, color=renk, zorder=2, label=ad if i == 0 else None)
            eksen.text(x, d + 0.008, tr(d), ha="center", fontsize=9, color=METIN)
    eksen.set_xticks(range(3))
    eksen.set_xticklabels([f"{h} dakika\npersistence MAE {tr(float(satirlar[('tip-pers', h)]['mae_gwei']), 3)} gwei"
                           for h in UFUKLAR], color=METIN, fontsize=9.5)
    eksen.set_ylim(0, 0.45)
    eksen.yaxis.set_major_locator(matplotlib.ticker.MultipleLocator(0.1))
    eksen.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: tr(v, 1)))
    _izgara(eksen, "y")
    eksen.spines["left"].set_visible(False)
    eksen.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2, frameon=False, fontsize=9.5)
    _baslik(sekil, "Bahşiş (etkin tip) tahmini: persistence'a göre Skill",
            "Kilitli test · maliyet hesabında ön kayıtlı kurala göre EWMA kullanıldı (ayar döneminde hatası düşük olan)")
    return sekil


def grafik_aralik():
    satirlar = {(s["model"], int(s["ufuk_dk"]), s["alt_kume"]): float(s["kapsama_orani"])
                for s in _oku("aralik.csv") if s["bolum"] == "test"}
    sekil, eksenler = plt.subplots(1, 3, figsize=(12, 4.4), sharey=True)
    sekil.subplots_adjust(left=0.08, right=0.985, top=0.7, bottom=0.14, wspace=0.08)
    seriler = (("pers", "Persistence aralığı", GRI_KOYU), ("ML-saf", "LightGBM (ML-saf)", MAVI),
               ("H0", "Hibrit H0", TURUNCU))
    kumeler = (("tumu", "Tümü"), ("sakin", "Sakin"), ("sicrama", "Sıçrama"))
    for eksen, h in zip(eksenler, UFUKLAR):
        eksen.axvline(0.8, color=METIN_2, linewidth=1, zorder=1)
        for k, (kume, _) in enumerate(kumeler):
            for j, (kod, ad, renk) in enumerate(seriler):
                eksen.scatter(satirlar[(kod, h, kume)], 2 - k + (1 - j) * 0.18, s=70, color=renk,
                              edgecolor=YUZEY, linewidth=2, zorder=3, label=ad if k == 0 else None)
        eksen.set_yticks([2, 1, 0])
        eksen.set_yticklabels([k[1] for k in kumeler], color=METIN)
        eksen.set_xlim(0.25, 0.9)
        eksen.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"%{v * 100:.0f}"))
        eksen.set_title(f"{h} dakika", fontsize=11, fontweight="semibold", loc="left", color=METIN)
        _izgara(eksen)
        eksen.spines["left"].set_visible(False)
        eksen.text(0.805, 2.45, "hedef %80", fontsize=8.5, color=METIN_2)
    eksenler[0].legend(loc="lower left", bbox_to_anchor=(0, 1.12), ncol=3, frameon=False, fontsize=9.5)
    _baslik(sekil, "Belirsizlik: %80 tahmin aralıklarının gerçek değeri kapsama oranı",
            "Kilitli test · ideal değer %80 · sıçrama dakikalarında bütün aralıklar hedefin altında kalıyor")
    return sekil


def _kutu(sekil, x, y, g, yuk, deger, etiket, alt):
    sekil.patches.append(FancyBboxPatch((x, y), g, yuk, boxstyle="round,pad=0,rounding_size=0.012",
                                        transform=sekil.transFigure, facecolor="#f6f7f9", edgecolor="none"))
    sekil.text(x + 0.018, y + yuk - 0.02, etiket, fontsize=10, color=METIN_2, va="top")
    sekil.text(x + 0.018, y + yuk * 0.42, deger, fontsize=24, fontweight="semibold", color=METIN, va="center")
    sekil.text(x + 0.018, y + 0.016, alt, fontsize=8.6, color=METIN_2, va="bottom")


def pano(skill, veri):
    sekil = plt.figure(figsize=(10.8, 13.5))
    sekil.text(0.045, 0.972, "Ethereum işlem ücreti tahmini", fontsize=25, fontweight="semibold",
               color=METIN, va="top")
    sekil.text(0.045, 0.937, "5, 15 ve 50 dakika sonrası için 9 yöntemin karşılaştırılması · V1 sonuçları",
               fontsize=13, color=METIN_2, va="top")
    sekil.text(0.045, 0.912, "1 yıllık Ethereum blok verisi · haftalık yeniden eğitim · "
               "56 günlük kilitli test, tüm seçimler dondurulduktan sonra bir kez açıldı",
               fontsize=10, color=METIN_2, va="top")
    kutular = (
        ("0,145", "En iyi 5 ve 15 dk", "LightGBM (ML-saf), Skill"),
        ("0,303", "En iyi 50 dk", "Ridge, Skill"),
        ("Sağlanmadı", "Ön kayıtlı hibrit hipotezi", "LightGBM'e göre ek üstünlük gösterilemedi"),
        ("%36", "Bahşiş hatasında azalma", "EWMA, persistence'a göre"),
    )
    for i, k in enumerate(kutular):
        _kutu(sekil, 0.045 + (i % 2) * 0.46, 0.785 - (i // 2) * 0.1, 0.45, 0.09, *k)
    # Skill paneli (15 dk ve 50 dk)
    secili = tuple(m for m in MODELLER if m[0] in ("H0", "ML-saf", "Ridge", "ARIMA-ETS", "A"))
    sekil.text(0.045, 0.635, "Persistence'a göre başarı (Skill, kilitli test)", fontsize=13,
               fontweight="semibold", va="top")
    for i, h in enumerate((5, 15, 50)):
        eksen = sekil.add_axes((0.32 + i * 0.225, 0.47, 0.19, 0.13))
        _skill_paneli(eksen, skill, h, secili, sol_sinir=0, etiketler=i == 0)
        eksen.set_xlim(-0.01, 0.4)
        eksen.set_xticks([0, 0.2])
        if i == 0:
            eksen.set_yticklabels([m[1].replace(" (EIP-1559 + LightGBM)", "").replace(" (ML-saf)", "")
                                   for m in secili], fontsize=9.5, color=METIN)
    # Sıçrama paneli
    sekil.text(0.045, 0.415, "Test döneminde aşırı sıçrama: base fee 252,8 gwei'ye çıktı", fontsize=13,
               fontweight="semibold", va="top")
    eksen = sekil.add_axes((0.11, 0.2, 0.86, 0.18))
    _sicrama_paneli(eksen, veri, yalniz_test=True)
    eksen.set_ylabel("saatlik en yüksek (gwei, log)", fontsize=8.5)
    # Sonuç notları
    notlar = (
        "• LightGBM, hibrit ve Ridge; persistence'ı ve EIP-1559 kuralını üç ufukta da açıkça geçti.",
        "• Hibritin saf LightGBM'e göre ek değeri gösterilemedi (bu, \"eşdeğer\" demek değildir).",
        "• Tek başına EIP-1559 kuralı ve ARIMA/ETS, persistence'a çok yakın kaldı.",
        "• Sonuçların bir kısmı tek bir aşırı sıçrama haftasına duyarlı; olumsuz bulgular da raporlandı.",
    )
    for i, n in enumerate(notlar):
        sekil.text(0.045, 0.145 - i * 0.026, n, fontsize=10.5, color=METIN, va="top")
    sekil.text(0.045, 0.022, "Skill = 1 − MAE_model / MAE_persistence · pozitif = \"son değer aynen kalır\" "
               "tahmininden iyi · Öğrenci araştırma projesi, Aralık 2026", fontsize=8.5, color=METIN_2)
    return sekil


def main():
    _yazi_tipi()
    CIKTI.mkdir(parents=True, exist_ok=True)
    skill, veri = skill_tablosu(), saatlik_veri()
    grafikler = {
        "1_skill_modeller": grafik_skill(skill),
        "2_haftalik_tutarlilik": grafik_haftalik(),
        "3_asiri_sicrama": grafik_sicrama(veri),
        "4_bahsis_tahmini": grafik_bahsis(),
        "5_aralik_kapsama": grafik_aralik(),
    }
    for ad, sekil in grafikler.items():
        sekil.savefig(CIKTI / f"{ad}.png", dpi=160)
        plt.close(sekil)
    sekil = pano(skill, veri)
    sekil.savefig(CIKTI / "linkedin_pano.png", dpi=200)
    sekil.savefig(CIKTI / "linkedin_pano.svg")
    plt.close(sekil)
    print(f"{len(grafikler) + 2} dosya: {CIKTI}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
