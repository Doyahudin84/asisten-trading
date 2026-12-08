import streamlit as st
import pandas as pd
import numpy as np
import yfinance as yf
from datetime import datetime

# ==========================================
# 1. KONFIGURASI HALAMAN & UNIVERSE PORTOFOLIO
# ==========================================
st.set_page_config(
    page_title="Portfolio & MoS Tracker 2026–2035",
    page_icon="📊",
    layout="wide"
)

# Format tuple: (Ticker, Sektor, Status Hubungan, Target Alokasi %)
PORTFOLIO_UNIVERSE = [
    ("SPSK", "Fixed Income ETF", "Tidak Ada", 30.0),
    ("NEU",  "Materials",        "Biasa Saja", 15.0),
    ("TSM",  "Semiconductors",   "Biasa Saja", 15.0),
    ("EOG",  "Energy",           "Tidak Ada", 12.0),
    ("WMS",  "Industrials",      "Tidak Ada", 8.0),
    ("WM",   "Industrials",      "Tidak Ada", 5.0),
    ("ODFL", "Industrials",      "Tidak Ada", 5.0),
    ("VRTX", "Healthcare",       "Tidak Ada", 5.0),
    ("MPWR", "Semiconductors",   "Biasa Saja", 5.0),
    # Watchlist Cadangan (Alokasi 0%)
    ("ASX",  "Semiconductors",   "Tidak Ada", 0.0),
    ("ADI",  "Semiconductors",   "Biasa Saja", 0.0),
    ("FANG", "Energy",           "Tidak Ada", 0.0),
    ("PWR",  "Industrials",      "Tidak Ada", 0.0),
    ("WSO",  "Industrials",      "Tidak Ada", 0.0),
    ("RSG",  "Industrials",      "Tidak Ada", 0.0),
    ("JBHT", "Industrials",      "Tidak Ada", 0.0),
    ("CMI",  "Industrials",      "Biasa Saja", 0.0),
    ("GWW",  "Industrials",      "Biasa Saja", 0.0),
    ("ITW",  "Industrials",      "Biasa Saja", 0.0),
    ("FAST", "Industrials",      "Biasa Saja", 0.0),
    ("SHW",  "Materials",        "Tidak Ada", 0.0),
]

FAIR_PE_MAP = {
    "Semiconductors": 22.0,
    "Healthcare": 22.0,
    "Industrials": 19.0,
    "Materials": 16.0,
    "Energy": 11.0,
}

REPORTING_CCY_OVERRIDE = {"TSM": "TWD", "ASX": "TWD"}
TAX_RATE = 0.22

# ==========================================
# 2. FUNGSI PENGAMBILAN DATA (ANTI-BLOCK YAHOO)
# ==========================================
@st.cache_data(ttl=3600, show_spinner=False)
def get_fx_rate(src, dst="USD"):
    if src == dst:
        return 1.0
    try:
        hist = yf.Ticker(f"{src}{dst}=X").history(period="5d")["Close"].dropna()
        return float(hist.iloc[-1])
    except Exception:
        return np.nan

@st.cache_data(ttl=3600, show_spinner=False)
def fetch_all_data(mos_target_pct):
    rows = []
    # Unduh harga seluruh ticker sekaligus (1 request batch, jauh lebih cepat & aman dari blokir)
    all_tickers = [t[0] for t in PORTFOLIO_UNIVERSE]
    try:
        hist_batch = yf.download(all_tickers, period="5d", progress=False)["Close"]
    except Exception:
        hist_batch = pd.DataFrame()

    for ticker, sector, relation, alloc in PORTFOLIO_UNIVERSE:
        # Ambil harga penutupan terbaru dari batch
        price = np.nan
        try:
            if isinstance(hist_batch, pd.DataFrame) and ticker in hist_batch.columns:
                s_price = hist_batch[ticker].dropna()
                if not s_price.empty:
                    price = float(s_price.iloc[-1])
            elif isinstance(hist_batch, pd.Series) and not hist_batch.empty:
                price = float(hist_batch.dropna().iloc[-1])
        except Exception:
            pass

        tk = yf.Ticker(ticker)
        try:
            info = tk.get_info()
        except Exception:
            info = {}

        if pd.isna(price):
            price = info.get("currentPrice") or info.get("regularMarketPrice") or np.nan

        if sector == "Fixed Income ETF":
            rows.append({
                "Ticker": ticker,
                "Perusahaan": info.get("longName", "SP Funds Dow Jones Global Sukuk ETF"),
                "Sektor": sector,
                "Hubungan": relation,
                "Alokasi (%)": alloc,
                "Harga ($)": price,
                "Fair Value ($)": np.nan,
                "Buy Price ($)": np.nan,
                "MOS Annual (%)": np.nan,
                "MOS TTM (%)": np.nan,
                "Status Valuasi": "INSTRUMEN ETF",
                "Forward P/E": np.nan,
                "Debt/Equity": np.nan,
            })
            continue

        try:
            inc = tk.income_stmt
            bal = tk.balance_sheet
        except Exception:
            inc, bal = pd.DataFrame(), pd.DataFrame()

        def get_row(df, names):
            if df is None or df.empty:
                return pd.Series(dtype=float)
            idx = {str(i).lower(): i for i in df.index}
            for n in names:
                if n.lower() in idx:
                    return pd.to_numeric(df.loc[idx[n.lower()]], errors="coerce").dropna().sort_index()
            return pd.Series(dtype=float)

        rep_ccy = info.get("financialCurrency") or REPORTING_CCY_OVERRIDE.get(ticker, "USD")
        fx = get_fx_rate(rep_ccy, "USD")
        if pd.isna(fx):
            fx = 0.0303 if rep_ccy == "TWD" else 1.0

        rev = get_row(inc, ["Total Revenue", "Operating Revenue"]) * fx
        opinc = get_row(inc, ["Operating Income"]) * fx
        ni = get_row(inc, ["Net Income", "Net Income Common Stockholders"]) * fx
        interest = get_row(inc, ["Interest Expense", "Interest Expense Non Operating"]) * fx
        debt = get_row(bal, ["Total Debt", "Long Term Debt And Capital Lease Obligation"]) * fx
        equity = get_row(bal, ["Stockholders Equity", "Total Equity Gross Minority Interest"]) * fx
        shares_stmt = get_row(inc, ["Diluted Average Shares", "Basic Average Shares"])

        # Fallback mandiri jika info['marketCap'] terblokir Yahoo
        mcap = info.get("marketCap", np.nan)
        shares = info.get("sharesOutstanding", np.nan)
        if pd.isna(shares) or shares <= 0:
            shares = float(shares_stmt.iloc[-1]) if len(shares_stmt) else np.nan
        if (pd.isna(mcap) or mcap <= 0) and pd.notna(price) and pd.notna(shares) and shares > 0:
            mcap = price * shares

        trailing_pe = info.get("trailingPE", np.nan)
        if (pd.isna(trailing_pe) or trailing_pe <= 0) and pd.notna(mcap) and len(ni) and float(ni.iloc[-1]) > 0:
            trailing_pe = mcap / float(ni.iloc[-1])

        forward_pe = info.get("forwardPE", np.nan)
        fair_pe = FAIR_PE_MAP.get(sector, 15.0)

        # Hitung Laba Normalisasi (5Y Median OPM) & Laba TTM
        fv_annual = fv_ttm = mos_annual = mos_ttm = np.nan
        if len(rev) > 0 and len(opinc) > 0 and pd.notna(mcap) and mcap > 0 and pd.notna(price):
            opm_series = (opinc / rev).replace([np.inf, -np.inf], np.nan).dropna()
            norm_opm = float(opm_series.tail(5).median()) if len(opm_series) else np.nan
            latest_rev = float(rev.iloc[-1])
            latest_int = float(interest.iloc[-1]) if len(interest) else 0.0
            latest_ni = float(ni.iloc[-1]) if len(ni) else np.nan

            norm_earn = (latest_rev * norm_opm - latest_int) * (1 - TAX_RATE)
            if pd.notna(latest_ni):
                norm_earn = min(norm_earn, latest_ni)

            if norm_earn > 0:
                fv_annual = price * fair_pe * norm_earn / mcap
                mos_annual = (1 - price / fv_annual) * 100

        if pd.notna(trailing_pe) and trailing_pe > 0 and pd.notna(mcap) and mcap > 0 and pd.notna(price):
            ttm_earn = mcap / trailing_pe
            fv_ttm = price * fair_pe * ttm_earn / mcap
            mos_ttm = (1 - price / fv_ttm) * 100

        # Konservatif: Fair Value mengambil nilai terendah antara Annual & TTM
        valid_fvs = [v for v in (fv_annual, fv_ttm) if pd.notna(v) and v > 0]
        fair_value = min(valid_fvs) if len(valid_fvs) == 2 else (valid_fvs[0] if valid_fvs else np.nan)
        buy_price = fair_value * (1 - mos_target_pct / 100.0) if pd.notna(fair_value) else np.nan
        mos_used = (1 - price / fair_value) * 100 if pd.notna(fair_value) and pd.notna(price) else np.nan

        if pd.isna(mos_used):
            status = "TIDAK TERHITUNG"
        elif mos_used >= mos_target_pct:
            status = "🟢 LOLOS DISKON"
        elif mos_used >= 0:
            status = "🟡 MARGIN TIPIS"
        elif pd.notna(mos_ttm) and mos_ttm >= 0:
            status = "🔵 WAJAR (TTM)"
        else:
            status = "🔴 DI ATAS WAJAR"

        de_ratio = (float(debt.iloc[-1]) / float(equity.iloc[-1])) if (len(debt) and len(equity) and float(equity.iloc[-1]) != 0) else np.nan

        rows.append({
            "Ticker": ticker,
            "Perusahaan": info.get("longName", ticker),
            "Sektor": sector,
            "Hubungan": relation,
            "Alokasi (%)": alloc,
            "Harga ($)": price,
            "Fair Value ($)": fair_value,
            "Buy Price ($)": buy_price,
            "MOS Annual (%)": mos_annual,
            "MOS TTM (%)": mos_ttm,
            "Status Valuasi": status,
            "Forward P/E": forward_pe,
            "Debt/Equity": de_ratio,
        })

    return pd.DataFrame(rows)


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

if st.sidebar.button("🔄 Refresh Harga Live Sekarang"):
    st.cache_data.clear()

# ==========================================
# 4. TAMPILAN UTAMA DASHBOARD
# ==========================================
st.title("📊 Live Portfolio & Margin of Safety Tracker")
st.caption(f"Pembaruan terakhir: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | Harga pasar otomatis mengikuti sesi bursa AS (Yahoo Finance).")

with st.spinner("Mengambil harga terbaru dan laporan keuangan dari Yahoo Finance..."):
    df = fetch_all_data(mos_target)

# Filter data sesuai sidebar
df_view = df[df["Hubungan"].isin(filter_relation)].copy()
if only_allocated:
    df_view = df_view[df_view["Alokasi (%)"] > 0]

# Hitung Simulasi Modal & Lembar Saham
df_view["Target Dana ($)"] = total_capital * (df_view["Alokasi (%)"] / 100.0)
df_view["Estimasi Lembar"] = np.where(
    (df_view["Target Dana ($)"] > 0) & (df_view["Harga ($)"] > 0),
    df_view["Target Dana ($)"] / df_view["Harga ($)"],
    0.0
)

# Ringkasan Metrik Atas
col1, col2, col3, col4 = st.columns(4)
col1.metric("Total Modal Simulasi", f"${total_capital:,.2f}")
col2.metric("Aset Layak Beli (TTM/Diskon)", f"{df_view['Status Valuasi'].str.contains('LOLOS|WAJAR \\(TTM\\)|MARGIN TIPIS').sum()} Emiten")
col3.metric("Porsi Kas/Sukuk (SPSK)", f"${total_capital * 0.30:,.2f} (30%)")
col4.metric("Target MoS Beli", f"{mos_target}%")

st.subheader("1. Tabel Pemantauan Harga, Fair Value & Simulasi Alokasi")
st.dataframe(
    df_view.style.format({
        "Alokasi (%)": "{:.1f}%",
        "Harga ($)": "${:,.2f}",
        "Fair Value ($)": "${:,.2f}",
        "Buy Price ($)": "${:,.2f}",
        "MOS Annual (%)": "{:+.1f}%",
        "MOS TTM (%)": "{:+.1f}%",
        "Forward P/E": "{:.1f}x",
        "Debt/Equity": "{:.2f}x",
        "Target Dana ($)": "${:,.2f}",
        "Estimasi Lembar": "{:.2f}",
    }, na_rep="-"),
    use_container_width=True,
height=650
)
st.info(
"💡 Cara Membaca Status:\n"
"- 🟢 LOLOS DISKON: Harga saat ini sudah di bawah Buy Price (memberikan diskon ≥ target MoS).\n"
"- 🔵 WAJAR (TTM): Harga sedikit di atas valuasi historis 5 tahun, tetapi sudah wajar/murah berdasarkan laba 12 bulan terakhir (seperti NEU, EOG, TSM).\n"
"- 🔴 DI ATAS WAJAR: Tunggu koreksi harga sebelum menambah posisi baru."
)
