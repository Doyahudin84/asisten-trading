import streamlit as st
import pandas as pd
import numpy as np
import yfinance as yf
from datetime import datetime

# ==========================================
# 1. KONFIGURASI HALAMAN & DATA FUNDAMENTAL
# ==========================================
st.set_page_config(
    page_title="Portfolio & MoS Tracker 2026–2035",
    page_icon="📊",
    layout="wide"
)

# Format: (Ticker, Perusahaan, Sektor, Hubungan, Alokasi %, Fair_Value_Annual_$, Fair_Value_TTM_$, Forward_PE, Debt_Equity, Skor_Kualitas)
# Angka Fair Value & metrik fundamental dikalibrasi dari laporan keuangan resmi & screener Colab (Update tiap kuartal)
PORTFOLIO_DATA = [
    ("SPSK", "SP Funds Dow Jones Global Sukuk ETF", "Fixed Income ETF", "Tidak Ada",  30.0, np.nan, np.nan, np.nan, np.nan, "ETF"),
    ("NEU",  "NewMarket Corporation",               "Materials",        "Biasa Saja", 15.0, 646.04, 788.78, 26.9,   0.55,   "80.0 (#1)"),
    ("TSM",  "Taiwan Semiconductor Mfg. Co.",       "Semiconductors",   "Biasa Saja", 15.0, 180.67, 339.46, 14.6,   0.20,   "85.0 (#1)"),
    ("EOG",  "EOG Resources, Inc.",                 "Energy",           "Tidak Ada",  12.0, 105.65, 170.39,  8.8,   0.28,   "80.0 (#1)"),
    ("WMS",  "Advanced Drainage Systems, Inc.",     "Industrials",      "Tidak Ada",   8.0, 107.16, 107.16, 16.6,   0.93,   "58.2 (#5)"),
    ("WM",   "Waste Management, Inc.",              "Industrials",      "Tidak Ada",   5.0, 129.40, 144.80, 27.3,   2.29,   "49.1 (#8)"),
    ("ODFL", "Old Dominion Freight Line, Inc.",     "Industrials",      "Tidak Ada",   5.0,  94.40, 105.83, 26.1,   0.01,   "74.5 (#1)"),
    ("VRTX", "Vertex Pharmaceuticals Inc.",         "Healthcare",       "Tidak Ada",   5.0, 308.40, 341.88, 27.4,   0.11,   "50.0 (#1)"),
    ("MPWR", "Monolithic Power Systems, Inc.",      "Semiconductors",   "Biasa Saja",  5.0, 258.06, 401.28, 28.0,   0.01,   "75.0 (#2)"),
    # Watchlist Cadangan (Alokasi 0%)
    ("ITW",  "Illinois Tool Works Inc.",            "Industrials",      "Biasa Saja",  0.0, 199.62, 213.00, 22.9,   2.86,   "63.6 (#3)"),
    ("WSO",  "Watsco, Inc.",                        "Industrials",      "Tidak Ada",   0.0, 218.31, 218.31, 24.2,   0.17,   "50.9 (#7)"),
    ("CMI",  "Cummins Inc.",                        "Industrials",      "Biasa Saja",  0.0, 299.82, 455.43, 12.7,   0.66,   "47.3 (#9)"),
    ("JBHT", "J.B. Hunt Transport Services",        "Industrials",      "Tidak Ada",   0.0, 121.94, 134.71, 23.5,   0.41,   "29.1 (#11)"),
    ("RSG",  "Republic Services, Inc.",             "Industrials",      "Tidak Ada",   0.0, 128.09, 137.18, 31.3,   1.15,   "52.7 (#6)"),
    ("GWW",  "W.W. Grainger, Inc.",                 "Industrials",      "Biasa Saja",  0.0, 692.40, 864.69, 28.2,   0.77,   "60.0 (#4)"),
    ("SHW",  "The Sherwin-Williams Company",        "Materials",        "Tidak Ada",   0.0, 169.31, 173.91, 27.4,   2.81,   "70.0 (#2)"),
    ("FAST", "Fastenal Company",                    "Industrials",      "Biasa Saja",  0.0,  20.84,  23.37, 37.4,   0.11,   "74.5 (#1)"),
    ("FANG", "Diamondback Energy, Inc.",            "Energy",           "Tidak Ada",   0.0,  65.57,  81.73,  8.5,   0.40,   "70.0 (#2)"),
    ("ASX",  "ASE Technology Holding Co.",          "Semiconductors",   "Tidak Ada",   0.0,   9.50,  22.88, 13.3,   0.77,   "35.0 (#4)"),
    ("ADI",  "Analog Devices, Inc.",                "Semiconductors",   "Biasa Saja",  0.0, 100.01, 224.62, 17.1,   0.26,   "55.0 (#3)"),
    ("PWR",  "Quanta Services, Inc.",               "Industrials",      "Tidak Ada",   0.0, 123.06, 209.95, 28.7,   0.72,   "40.0 (#10)"),
]

# ==========================================
# 2. FUNGSI AMBIL HARGA LIVE (CEPAT & RINGAN)
# ==========================================
@st.cache_data(ttl=900, show_spinner=False)
def get_live_prices(tickers):
    prices = {}
    try:
        df_px = yf.download(tickers, period="5d", progress=False)["Close"]
        for t in tickers:
            if isinstance(df_px, pd.DataFrame) and t in df_px.columns:
                s = df_px[t].dropna()
                prices[t] = float(s.iloc[-1]) if not s.empty else np.nan
            elif isinstance(df_px, pd.Series) and not df_px.empty:
                prices[t] = float(df_px.dropna().iloc[-1])
            else:
                prices[t] = np.nan
    except Exception:
        for t in tickers:
            prices[t] = np.nan
    return prices

# ==========================================
# 3. SIDEBAR & KONTROL INTERAKTIF
# ==========================================
st.sidebar.header("⚙️ Pengaturan Screener & Modal")
total_capital = st.sidebar.number_input("Total Modal Investasi (USD)", min_value=100, value=10000, step=500)
mos_target = st.sidebar.slider("Target Margin of Safety (%)", min_value=5, max_value=40, value=25, step=5)

filter_relation = st.sidebar.multiselect(
    "Filter Keterkaitan Operasional",
    options=["Tidak Ada", "Biasa Saja"],
    default=["Tidak Ada", "Biasa Saja"]
)
only_allocated = st.sidebar.checkbox("Hanya tampilkan aset dengan Alokasi > 0%", value=False)

st.sidebar.markdown("---")
st.sidebar.subheader("💼 Posisi Anda Saat Ini (Opsional)")
owned_wm = st.sidebar.number_input("Jumlah Lembar WM Dimiliki", min_value=0.0, value=0.0, step=1.0)
owned_spsk = st.sidebar.number_input("Jumlah Lembar SPSK Dimiliki", min_value=0.0, value=0.0, step=1.0)

if st.sidebar.button("🔄 Refresh Harga Live Sekarang"):
    st.cache_data.clear()

# ==========================================
# 4. KALKULASI LIVE MOS & REBALANCING
# ==========================================
st.title("📊 Live Portfolio & Margin of Safety Tracker")
st.caption(f"Pembaruan harga: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | Harga pasar live dari Yahoo Finance; Fair Value dikalibrasi dari laporan keuangan Q3/Q4 2026.")

tickers_list = [row[0] for row in PORTFOLIO_DATA]
live_prices = get_live_prices(tickers_list)

records = []
for row in PORTFOLIO_DATA:
    ticker, company, sector, relation, alloc, fv_ann, fv_ttm, fpe, de, q_score = row
    price = live_prices.get(ticker, np.nan)

    if sector == "Fixed Income ETF":
        fv_used = buy_price = mos_ann = mos_ttm = np.nan
        status = "INSTRUMEN ETF"
    else:
        fv_used = min(fv_ann, fv_ttm)
        buy_price = fv_used * (1 - mos_target / 100.0)
        mos_ann = (1 - price / fv_ann) * 100 if pd.notna(price) and fv_ann > 0 else np.nan
        mos_ttm = (1 - price / fv_ttm) * 100 if pd.notna(price) and fv_ttm > 0 else np.nan

        if pd.isna(mos_ann):
            status = "HARGA GAGAL DIMUAT"
        elif mos_ann >= mos_target:
            status = "🟢 LOLOS DISKON"
        elif mos_ann >= 0:
            status = "🟡 MARGIN TIPIS"
        elif pd.notna(mos_ttm) and mos_ttm >= 0:
            status = "🔵 WAJAR (TTM)"
        else:
            status = "🔴 DI ATAS WAJAR"

    target_usd = total_capital * (alloc / 100.0)
    est_shares = (target_usd / price) if (target_usd > 0 and pd.notna(price) and price > 0) else 0.0

    # Hitung selisih untuk posisi WM & SPSK yang sudah dimiliki
    owned_shares = owned_wm if ticker == "WM" else (owned_spsk if ticker == "SPSK" else 0.0)
    owned_usd = owned_shares * price if pd.notna(price) else 0.0
    delta_usd = target_usd - owned_usd

    records.append({
        "Ticker": ticker,
        "Perusahaan": company,
        "Sektor": sector,
        "Hubungan": relation,
        "Skor Kualitas": q_score,
        "Alokasi (%)": alloc,
        "Harga Live ($)": price,
        "Fair Value ($)": fv_used,
        "Buy Price ($)": buy_price,
        "MOS Annual (%)": mos_ann,
        "MOS TTM (%)": mos_ttm,
        "Status Valuasi": status,
        "Target Dana ($)": target_usd,
        "Nilai Dimiliki ($)": owned_usd,
        "Selisih Beli/Jual ($)": delta_usd,
        "Est. Total Lembar": est_shares,
    })

df = pd.DataFrame(records)
df_view = df[df["Hubungan"].isin(filter_relation)].copy()
if only_allocated:
    df_view = df_view[df_view["Alokasi (%)"] > 0]

# Ringkasan Metrik Atas
col1, col2, col3, col4 = st.columns(4)
col1.metric("Total Modal Target", f"${total_capital:,.2f}")
col2.metric("Aset Zona Wajar / Diskon", f"{df_view['Status Valuasi'].str.contains('LOLOS|WAJAR \\(TTM\\)|MARGIN TIPIS').sum()} Emiten")
col3.metric("Nilai Aset Dimiliki (WM+SPSK)", f"${df['Nilai Dimiliki ($)'].sum():,.2f}")
col4.metric("Target MoS Beli", f"{mos_target}%")

st.subheader("1. Tabel Pemantauan Harga Live, Fair Value & Simulasi Alokasi")
st.dataframe(
    df_view.style.format({
        "Alokasi (%)": "{:.1f}%",
        "Harga Live ($)": "${:,.2f}",
        "Fair Value ($)": "${:,.2f}",
        "Buy Price ($)": "${:,.2f}",
        "MOS Annual (%)": "{:+.1f}%",
        "MOS TTM (%)": "{:+.1f}%",
        "Target Dana ($)": "${:,.2f}",
        "Nilai Dimiliki ($)": "${:,.2f}",
        "Selisih Beli/Jual ($)": "{:+,.2f}",
        "Est. Total Lembar": "{:.2f}",
    }, na_rep="-"),
    use_container_width=True,
    height=680
)

st.info(
    "💡 **Panduan Penggunaan:**\n"
    "- **🟢 LOLOS DISKON:** Harga pasar sudah turun di bawah `Buy Price` (diskon ≥ target MoS).\n"
    "- **🔵 WAJAR (TTM):** Harga berada di bawah atau tepat pada nilai wajar laba 12 bulan terakhir (`NEU`, `EOG`, `TSM`, `CMI`).\n"
    "- **🔴 DI ATAS WAJAR:** Harga masih premium; tahan pembelian baru.\n"
    "- **Update Kuartalan:** Cukup perbarui angka `Fair_Value_Annual_$` dan `Fair_Value_TTM_$` pada `PORTFOLIO_DATA` setiap 3 bulan sekali saat laporan keuangan baru rilis."
)
