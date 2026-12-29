from datetime import datetime, timedelta, timezone
import urllib.error
import urllib.request

import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, NullFormatter
import numpy as np
import pandas as pd
import streamlit as st

# --- SAYFA AYARLARI ---
st.set_page_config(
    page_title="HUM215 | Aktif Uydu ve Yörünge Analizi",
    page_icon="🛰️",
    layout="wide",
)

# Matplotlib'in '$' tabanlı mathtext ayrıştırıcı hatasını engelle
if "text.parse_math" in plt.rcParams:
    plt.rcParams["text.parse_math"] = False
if "axes.formatter.use_mathtext" in plt.rcParams:
    plt.rcParams["axes.formatter.use_mathtext"] = False

# Dünya'ya ait temel astrofiziksel sabitler
MU_DUNYA = 398600.4418   # Yerçekimi parametresi (km^3/s^2)
R_DUNYA = 6378.137       # Dünya ekvator yarıçapı (km)
CELESTRAK_URL = "https://celestrak.org/NORAD/elements/gp.php?GROUP=active&FORMAT=tle"


def tle_verisi_oku(url: str, yedek_dosya: str = "active_tle.txt") -> list:
    """CelesTrak URL'sinden TLE verisini çeker; ağ hatasında yerel yedek dosyayı okur."""
    try:
        istek = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(istek, timeout=15) as yanit:
            ham_metin = yanit.read().decode("utf-8")

        with open(yedek_dosya, "w", encoding="utf-8") as f:
            f.write(ham_metin)

        satirlar = [s.strip() for s in ham_metin.splitlines() if s.strip()]
        return satirlar

    except Exception as hata:
        try:
            with open(yedek_dosya, "r", encoding="utf-8") as dosya:
                satirlar = [s.strip() for s in dosya.readlines() if s.strip()]
            return satirlar
        except FileNotFoundError:
            raise RuntimeError(
                f"CelesTrak erişilemedi ({hata}) ve '{yedek_dosya}' yedeği bulunamadı."
            )


class Uydu:
    """Tek bir uydunun 3 satırlık TLE kaydını modelleyen ve yörünge parametrelerini hesaplayan sınıf."""

    def __init__(self, isim: str, satir1: str, satir2: str):
        self.isim = isim.strip()
        self.satir1 = satir1.strip()
        self.satir2 = satir2.strip()

        # TLE sabit sütun konumlarından parametre ayrıştırma
        self.firlatma_yili = self._firlatma_yili_coz()
        self.egim_deg = float(self.satir2[8:16].strip())
        self.gunluk_tur = float(self.satir2[52:63].strip())

        if self.gunluk_tur <= 0:
            raise ValueError("Günlük tur sayısı pozitif olmalıdır.")

        # Yörünge mekaniği hesaplamaları
        self.periyot_dk, self.yukseklik_km = self._yorunge_hesapla()
        self.yorunge_sinifi = self._siniflandir()
        self.starlink_mi = "STARLINK" in self.isim.upper()

    def _firlatma_yili_coz(self) -> int:
        """1. satırdaki 2 haneli fırlatma yılını 4 haneli tam yıla çevirir (1957 sonrası uzay çağı)."""
        yil_kodu = int(self.satir1[9:11].strip())
        return 1900 + yil_kodu if yil_kodu >= 57 else 2000 + yil_kodu

    def _yorunge_hesapla(self) -> tuple:
        """Kepler'in 3. Yasası ile yörünge periyodunu (dk) ve ortalama yüksekliği (km) hesaplar."""
        periyot_sn = 86400.0 / self.gunluk_tur
        yari_buyuk_eksen = np.cbrt((MU_DUNYA * (periyot_sn ** 2)) / (4.0 * (np.pi ** 2)))
        yukseklik_km = float(yari_buyuk_eksen - R_DUNYA)
        return periyot_sn / 60.0, yukseklik_km

    def _siniflandir(self) -> str:
        """Ortalama yüksekliğe göre uydunun yörünge kuşağını belirler."""
        if self.yukseklik_km < 2000:
            return "LEO"
        elif self.yukseklik_km < 35000:
            return "MEO"
        elif 35000 <= self.yukseklik_km <= 36500:
            return "GEO"
        return "HEO / Diğer"

    def sozluge_cevir(self) -> dict:
        """Uydu özniteliklerini Pandas DataFrame satırı için sözlük olarak döndürür."""
        return {
            "Uydu_Adi": self.isim,
            "Firlatma_Yili": self.firlatma_yili,
            "Egim_Derece": round(self.egim_deg, 2),
            "Periyot_Dakika": round(self.periyot_dk, 2),
            "Yukseklik_km": round(self.yukseklik_km, 2),
            "Yorunge_Sinifi": self.yorunge_sinifi,
            "Starlink_Mi": self.starlink_mi,
        }


def katalog_olustur(satirlar: list) -> tuple:
    """Ham TLE satırlarını doğrular, Uydu nesnelerine dönüştürür ve temiz DataFrame döndürür."""
    gecerli_kayitlar = []
    hatali_sayisi = 0

    for i in range(0, len(satirlar) - 2, 3):
        isim, s1, s2 = satirlar[i], satirlar[i + 1], satirlar[i + 2]

        if not (s1.startswith("1 ") and s2.startswith("2 ")):
            hatali_sayisi += 1
            continue

        try:
            uydu = Uydu(isim, s1, s2)
            # 100 km altı (atmosfer içi) değerleri ele
            if uydu.yukseklik_km > 100:
                gecerli_kayitlar.append(uydu.sozluge_cevir())
            else:
                hatali_sayisi += 1
        except (ValueError, IndexError):
            hatali_sayisi += 1

    df = pd.DataFrame(gecerli_kayitlar)
    return df, hatali_sayisi


def bulgulari_yazdir(df: pd.DataFrame) -> None:
    """3 ana bulguyu sayısal olarak hesaplar ve arayüzde raporlar."""
    toplam = len(df)
    sinif_dagilimi = df["Yorunge_Sinifi"].value_counts()
    sinif_yuzde = (sinif_dagilimi / toplam) * 100

    starlink_toplam = int(df["Starlink_Mi"].sum())
    starlink_genel_oran = (starlink_toplam / toplam) * 100

    leo_df = df[df["Yorunge_Sinifi"] == "LEO"]
    yillik_toplam = df["Firlatma_Yili"].value_counts().sort_index()
    en_yogun_yil = int(yillik_toplam.idxmax())
    en_yogun_sayi = int(yillik_toplam.max())

    satirlar = [
        "=" * 60,
        "BULGU 1 — YÖRÜNGE SINIFLARINA GÖRE DAĞILIM",
    ]
    for sinif in sinif_dagilimi.index:
        satirlar.append(
            f"  • {sinif:<12}: {sinif_dagilimi[sinif]:>6} uydu (%{sinif_yuzde[sinif]:.2f})"
        )

    satirlar.extend([
        "",
        "BULGU 2 — STARLINK TAKIMYILDIZININ KATALOGDAKİ PAYI",
        f"  • Toplam Aktif Uydu Sayısı   : {toplam}",
        f"  • Starlink Uydu Sayısı       : {starlink_toplam}",
        f"  • Tüm Katalog İçindeki Payı  : %{starlink_genel_oran:.2f}",
    ])
    if len(leo_df) > 0:
        leo_starlink_oran = (leo_df["Starlink_Mi"].sum() / len(leo_df)) * 100
        satirlar.append(f"  • LEO Kuşağı İçindeki Payı   : %{leo_starlink_oran:.2f}")
    else:
        satirlar.append("  • LEO Kuşağı İçindeki Payı   : (Mevcut filtrede LEO yok)")

    satirlar.extend([
        "",
        "BULGU 3 — YILLARA GÖRE FIRLATMA YOĞUNLUĞU",
        f"  • En yüksek aktif uydu sayısına sahip fırlatma yılı: {en_yogun_yil} ({en_yogun_sayi} uydu)",
        "  • Filtredeki son 5 yılın aktif uydu sayıları:",
    ])
    for yil, adet in yillik_toplam.tail(5).items():
        satirlar.append(f"      - {int(yil)}: {int(adet)} uydu")
    satirlar.append("=" * 60)

    st.code("\n".join(satirlar), language="text")


def _log_etiket_bicimle(x, pos) -> str:
    """Logaritmik eksen etiketlerini '$' kullanmadan düz Unicode üst simgeyle üretir."""
    if not np.isfinite(x) or x <= 0:
        return ""
    us = np.log10(x)
    if np.isclose(us, round(us)):
        ust_simge = str(int(round(us))).translate(
            str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")
        )
        return f"10{ust_simge}"
    return f"{x:g}"


def grafikleri_ciz(df: pd.DataFrame) -> tuple:
    """3 tam etiketli mühendislik grafiğini oluşturur ve (fig1, fig2) olarak döndürür."""
    # --- ŞEKİL 1: Grafik 1 (Çubuk) ve Grafik 2 (Çizgi) ---
    fig1, eksenler = plt.subplots(1, 2, figsize=(16, 6))

    sinif_sirasi = ["LEO", "MEO", "GEO", "HEO / Diğer"]
    sinif_sayilari = df["Yorunge_Sinifi"].value_counts().reindex(sinif_sirasi, fill_value=0)
    renkler = ["#1f77b4", "#ff7f0e", "#2ca02c", "#7f7f7f"]

    barlar = eksenler[0].bar(
        sinif_sayilari.index, sinif_sayilari.values,
        color=renkler, edgecolor="black", alpha=0.85
    )
    eksenler[0].set_title("Grafik 1: Yörünge Sınıflarına Göre Aktif Uydu Dağılımı", fontsize=12, fontweight="bold")
    eksenler[0].set_xlabel("Yörünge Sınıfı", fontsize=11)
    eksenler[0].set_ylabel("Aktif Uydu Sayısı", fontsize=11)
    eksenler[0].grid(axis="y", linestyle="--", alpha=0.5)

    for bar in barlar:
        yukseklik = bar.get_height()
        yuzde = (yukseklik / len(df)) * 100
        eksenler[0].annotate(
            f"{int(yukseklik)}\n(%{yuzde:.2f})",
            xy=(bar.get_x() + bar.get_width() / 2, yukseklik),
            xytext=(0, 4),
            textcoords="offset points",
            ha="center",
            fontsize=9,
            fontweight="bold",
        )
    en_yuksek = sinif_sayilari.max()
    eksenler[0].set_ylim(0, en_yuksek * 1.18 if en_yuksek > 0 else 1)

    yillik_grup = df.groupby(["Firlatma_Yili", "Starlink_Mi"]).size().unstack(fill_value=0)
    if not yillik_grup.empty:
        tum_yillar = range(int(yillik_grup.index.min()), int(yillik_grup.index.max()) + 1)
        yillik_grup = yillik_grup.reindex(tum_yillar, fill_value=0)

    diger_seri = yillik_grup.get(False, pd.Series(0, index=yillik_grup.index))
    starlink_seri = yillik_grup.get(True, pd.Series(0, index=yillik_grup.index))

    eksenler[1].plot(
        yillik_grup.index, diger_seri,
        marker="o", linewidth=2, markersize=4, label="Diğer Uydular", color="#2c3e50"
    )
    eksenler[1].plot(
        yillik_grup.index, starlink_seri,
        marker="s", linewidth=2, markersize=4, label="Starlink Uyduları", color="#e74c3c"
    )
    eksenler[1].set_title("Grafik 2: Yıllara Göre Aktif Uydu Fırlatma Yoğunluğu", fontsize=12, fontweight="bold")
    eksenler[1].set_xlabel("Fırlatma Yılı", fontsize=11)
    eksenler[1].set_ylabel("Katalogdaki Aktif Uydu Sayısı", fontsize=11)
    eksenler[1].legend(title="Uydu Grubu", fontsize=10)
    eksenler[1].grid(True, linestyle="--", alpha=0.5)
    fig1.tight_layout()

    # --- ŞEKİL 2: Grafik 3 (Saçılım Grafiği: Ortalama Yükseklik - Yörünge Eğimi) ---
    starlink_df = df[df["Starlink_Mi"]]
    diger_df = df[~df["Starlink_Mi"]]

    fig2, (ax1, ax2) = plt.subplots(1, 2, figsize=(16, 6))
    for ax in (ax1, ax2):
        ax.scatter(
            diger_df["Yukseklik_km"], diger_df["Egim_Derece"],
            alpha=0.4, s=12, color="#34495e", label="Diğer Aktif Uydular"
        )
        ax.scatter(
            starlink_df["Yukseklik_km"], starlink_df["Egim_Derece"],
            alpha=0.35, s=10, color="#e74c3c", label="Starlink Takımyıldızı"
        )
        ax.set_xlabel("Ortalama Yörünge Yüksekliği (km)", fontsize=11)
        ax.set_ylabel("Yörünge Eğimi (Derece)", fontsize=11)
        ax.grid(True, linestyle="--", alpha=0.5)

    ax1.set_xscale("log")
    ax1.xaxis.set_major_formatter(FuncFormatter(_log_etiket_bicimle))
    ax1.xaxis.set_minor_formatter(NullFormatter())
    ax1.axvline(2000, color="#1f77b4", linestyle="--", linewidth=1.2, label="LEO Üst Sınırı (2.000 km)")
    ax1.axvline(35786, color="#2ca02c", linestyle=":", linewidth=1.5, label="GEO (~35.786 km)")
    ax1.set_title("Grafik 3a: Tüm Katalog (Logaritmik Ölçek)", fontsize=12, fontweight="bold")
    ax1.legend(loc="lower left", fontsize=9)

    ax2.set_xlim(100, 2100)
    ax2.set_title("Grafik 3b: LEO Kuşağı Yakınlaştırması (100–2.100 km)", fontsize=12, fontweight="bold")
    ax2.legend(loc="lower right", fontsize=9)
    fig2.tight_layout()

    return fig1, fig2


@st.cache_data(ttl=21600, show_spinner="CelesTrak'tan güncel uydu verileri yükleniyor...")
def veriyi_yukle() -> tuple:
    """Veriyi 6 saatliğine önbelleğe alarak gereksiz ağ isteklerini önler."""
    ham_satirlar = tle_verisi_oku(CELESTRAK_URL)
    df, hatali_kayit = katalog_olustur(ham_satirlar)
    cekilme_zamani = datetime.now(timezone(timedelta(hours=3))).strftime("%d.%m.%Y %H:%M")
    return df, hatali_kayit, cekilme_zamani


def sayi_tr(deger: int) -> str:
    return f"{deger:,}".replace(",", ".")


# --- ANA ARAYÜZ ---
st.title("🛰️ Aktif Uydu Kataloğu ve Yörünge Yoğunluğu Analizi")

try:
    uydu_df, hatali_kayit, cekilme_zamani = veriyi_yukle()
except RuntimeError as hata:
    st.error(str(hata))
    st.stop()

if uydu_df.empty:
    st.error("Geçerli uydu kaydı okunamadı.")
    st.stop()

st.caption(
    f"HUM215 Proje Arayüzü · Kaynak: CelesTrak Active TLE · "
    f"Son güncelleme: {cekilme_zamani} TSİ · Ayıklanan hatalı kayıt: {hatali_kayit}"
)

# --- SOL MENÜ (FİLTRELER) ---
with st.sidebar:
    st.header("Filtreler")
    sinif_secenekleri = ["LEO", "MEO", "GEO", "HEO / Diğer"]
    secilen_siniflar = st.multiselect(
        "Yörünge Sınıfı",
        options=sinif_secenekleri,
        default=sinif_secenekleri,
    )

    starlink_secimi = st.radio(
        "Uydu Grubu",
        options=["Tümü", "Sadece Starlink", "Starlink Hariç"],
        index=0,
    )

    min_yil = int(uydu_df["Firlatma_Yili"].min())
    max_yil = int(uydu_df["Firlatma_Yili"].max())
    if min_yil < max_yil:
        yil_araligi = st.slider(
            "Fırlatma Yılı Aralığı",
            min_value=min_yil,
            max_value=max_yil,
            value=(min_yil, max_yil),
        )
    else:
        yil_araligi = (min_yil, max_yil)

    arama_metni = st.text_input(
        "Uydu Ara",
        placeholder="Örn: CALSPHERE 1, ISS, TURKSAT",
    )

    st.divider()
    if st.button("🔄 Veriyi Yenile"):
        st.cache_data.clear()
        st.rerun()

# Filtreleri uygula
filtreli_df = uydu_df[
    uydu_df["Yorunge_Sinifi"].isin(secilen_siniflar)
    & uydu_df["Firlatma_Yili"].between(yil_araligi[0], yil_araligi[1])
]
if starlink_secimi == "Sadece Starlink":
    filtreli_df = filtreli_df[filtreli_df["Starlink_Mi"]]
elif starlink_secimi == "Starlink Hariç":
    filtreli_df = filtreli_df[~filtreli_df["Starlink_Mi"]]

if arama_metni.strip():
    filtreli_df = filtreli_df[
        filtreli_df["Uydu_Adi"].str.contains(arama_metni.strip(), case=False, na=False, regex=False)
    ]

if filtreli_df.empty:
    st.warning("Seçilen filtrelere uygun uydu bulunamadı. Soldaki filtreleri genişletip tekrar deneyebilirsiniz.")
    st.stop()

# --- ÜST ÖZET KARTLARI ---
toplam_sayi = len(filtreli_df)
leo_oran = (filtreli_df["Yorunge_Sinifi"] == "LEO").mean() * 100
starlink_sayi = int(filtreli_df["Starlink_Mi"].sum())
starlink_oran = (starlink_sayi / toplam_sayi) * 100
son_5_yil_sinir = max_yil - 4
son_5_yil_oran = (filtreli_df["Firlatma_Yili"] >= son_5_yil_sinir).mean() * 100

col1, col2, col3, col4 = st.columns(4)
col1.metric("Toplam Aktif Uydu", sayi_tr(toplam_sayi))
col2.metric("LEO Oranı", f"%{leo_oran:.2f}")
col3.metric("Starlink Payı", f"%{starlink_oran:.2f}", f"{sayi_tr(starlink_sayi)} uydu")
col4.metric(f"Son 5 Yıl ({son_5_yil_sinir}–{max_yil})", f"%{son_5_yil_oran:.2f}")

# --- ANA SEKMELER ---
sekme_grafik, sekme_tablo, sekme_yontem = st.tabs(["📊 Grafikler", "🛰️ Uydu Tablosu", "📐 Yöntem"])

with sekme_grafik:
    fig1, fig2 = grafikleri_ciz(filtreli_df)
    st.pyplot(fig1)
    st.pyplot(fig2)
    plt.close(fig1)
    plt.close(fig2)

    with st.expander("Sayısal Özet Raporunu Göster (`bulgulari_yazdir`)"):
        bulgulari_yazdir(filtreli_df)

with sekme_tablo:
    if len(filtreli_df) == 1:
        tek = filtreli_df.iloc[0]
        st.success(f"**{tek['Uydu_Adi']}** bulundu:")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Ortalama Yükseklik", f"{tek['Yukseklik_km']} km")
        c2.metric("Periyot", f"{tek['Periyot_Dakika']} dk")
        c3.metric("Yörünge Eğimi", f"{tek['Egim_Derece']}°")
        c4.metric("Yörünge Sınıfı", tek["Yorunge_Sinifi"])

    st.dataframe(filtreli_df.reset_index(drop=True), hide_index=True, width="stretch")

    csv_veri = filtreli_df.to_csv(index=False).encode("utf-8-sig")
    st.download_button(
        label="Filtrelenmiş Tabloyu CSV Olarak İndir",
        data=csv_veri,
        file_name="hum215_aktif_uydular.csv",
        mime="text/csv",
    )

with sekme_yontem:
    st.markdown("**Sabitler ve Veri Kaynağı**")
    st.markdown(
        "- **Kaynak:** CelesTrak Active Satellites (3 satırlı TLE formatı)\n"
        f"- **Yerçekimi parametresi:** $\\mu = {MU_DUNYA}\\ \\text{{km}}^3/\\text{{s}}^2$\n"
        f"- **Dünya ekvator yarıçapı:** $R_{{\\oplus}} = {R_DUNYA}\\ \\text{{km}}$\n"
        "- **Fiziksel filtre:** 100 km altındaki (atmosfer içi) kayıtlar katalog dışı bırakılır."
    )

    st.markdown("**TLE Sütun Dilimleme**")
    st.markdown(
        "- `satir1[9:11]` → Fırlatma yılı (2 haneli; 57 ve üstü 1900'ler, altı 2000'ler)\n"
        "- `satir2[8:16]` → Yörünge eğimi (derece)\n"
        "- `satir2[52:63]` → Günlük tur sayısı (mean motion)"
    )

    st.markdown("**Yörünge Hesabı (Kepler'in 3. Yasası)**")
    st.latex(r"T = \frac{86400}{n}, \qquad a = \sqrt[3]{\frac{\mu \cdot T^2}{4\pi^2}}, \qquad h = a - R_{\oplus}")

    st.markdown("**Yörünge Sınıflandırma Eşikleri**")
    st.markdown(
        "- **LEO:** $h < 2.000$ km\n"
        "- **MEO:** $2.000 \\le h < 35.000$ km\n"
        "- **GEO:** $35.000 \\le h \\le 36.500$ km\n"
        "- **HEO / Diğer:** Diğer yükseklik değerleri"
    )
    st.caption(
        "Not: Hesaplamalar iki-cisim Kepler yaklaşımına dayanır ve Starlink ayrımı uydu adı üzerinden yapılır. "
        "Fırlatma yılı grafiği tüm tarihsel fırlatmaları değil, hâlen aktif olan uyduların anlık görüntüsünü gösterir."
    )
