import math
import numpy as np, pandas as pd, yfinance as yf
import streamlit as st

st.set_page_config(page_title="Sinyal Tabungan Saham", layout="wide")
st.title("Sinyal Mingguan Tabungan Saham")

# ======================= PENGATURAN PASAR =======================
MARKETS = {
    "Saham Indonesia (BEI)": dict(code="ID", suffix=".JK", cur="Rp", base=1_000_000.0, base_step=100_000.0,
                                  buy_fee=0.15, unit_size=100, default="ADRO, AKRA, AUTO, BRIS, PGAS, POWR, SIDO, TLKM,JPFA"),
    "Saham AS":              dict(code="US", suffix="", cur="USD", base=100.0, base_step=10.0,
                                  buy_fee=0.30, unit_size=1, default="TSM, WM, SPSK, PWR,NVO"),
}

sb = st.sidebar
market = sb.radio("Pasar", list(MARKETS))
M = MARKETS[market]
k = M["code"]

# ======================= SIDEBAR =======================
sb.header("Saham")
tick_in = sb.text_input("Ticker (pisah koma)", M["default"], key=f"tick_{k}")
TICKERS = []
for x in tick_in.split(","):
    x = x.strip().upper()
    if not x:
        continue
    if M["suffix"] and not x.endswith(M["suffix"]):
        x += M["suffix"]            # BEI: KLBF otomatis jadi KLBF.JK
    TICKERS.append(x)

sb.header("Anggaran & biaya")
BASE = sb.number_input(f"Anggaran per 1 unit ({M['cur']})", min_value=1.0, value=M["base"],
                       step=M["base_step"], key=f"base_{k}")
BUYFEE = sb.number_input("Fee beli (%)", 0.0, 2.0, M["buy_fee"], 0.05, key=f"fee_{k}") / 100

UNIT_SIZE = M["unit_size"]          # BEI: 1 lot = 100 lembar; AS: 1 lembar
DEC = 0
if k == "US":
    frac = sb.checkbox("Broker mendukung saham pecahan", True)
    DEC = int(sb.number_input("Digit desimal pecahan", 0, 9, 8)) if frac else 0

sb.header("Aturan beli")
EVERY = int(sb.number_input("Perubahan harga dihitung N hari bursa lalu (5 = mingguan)", 1, 30, 5))
UP    = sb.number_input("Naik di atas (%) = tunggu", 0.0, 20.0, 2.0, 0.5)
D1    = sb.number_input("Batas tier 2 (%): turun lebih dari ini = beli 2x", -30.0, 0.0, -3.0, 0.5)
D2    = sb.number_input("Batas tier 3 (%): turun lebih dari ini = beli 3x", -50.0, 0.0, -8.0, 0.5)
TP    = sb.number_input("Target jual trading unit (%)", 1.0, 30.0, 5.0, 0.5)

sb.header("Rem (moving average)")
MAF   = int(sb.number_input("MA cepat", 2, 50, 14))
MAS   = int(sb.number_input("MA lambat", 10, 200, 50))
PEAKW = int(sb.number_input("Lookback puncak (hari bursa)", 20, 500, 120))
NEAR  = sb.number_input("Dekat puncak (% dari puncak)", 0.5, 20.0, 3.0, 0.5)
OVER  = sb.number_input("Terlalu tinggi (% di atas MA lambat)", 1.0, 50.0, 10.0, 1.0)

if MAF >= MAS:
    st.error("MA cepat harus lebih kecil dari MA lambat."); st.stop()
if D2 >= D1:
    st.error("Batas tier 3 harus lebih rendah dari batas tier 2 (misalnya -8 < -3)."); st.stop()

# ======================= FUNGSI =======================
@st.cache_data(ttl=600, show_spinner=False)
def load(t):
    start = (pd.Timestamp.today() - pd.DateOffset(years=3)).strftime("%Y-%m-%d")
    d = yf.Ticker(t).history(start=start, auto_adjust=False)
    if d.empty:
        return d
    d.index = d.index.tz_localize(None)
    return d[["Close"]].dropna()

def idx_tick(p):                    # fraksi harga BEI
    return 1 if p < 200 else 2 if p < 500 else 5 if p < 2000 else 10 if p < 5000 else 25

def compute(t):
    d = load(t)
    if d.empty or len(d) < MAS + EVERY + 5:
        raise ValueError("data kosong atau terlalu pendek")
    d = d.copy()
    d["ma_f"] = d.Close.rolling(MAF).mean()
    d["ma_s"] = d.Close.rolling(MAS).mean()
    d["peak"] = d.Close.rolling(PEAKW, min_periods=MAS).max()

    # status rem (terkunci sampai harga turun di bawah MA cepat dan menjauh dari puncak)
    brake = near = over = False
    for r in d.itertuples(index=False):
        if pd.isna(r.ma_s):
            continue
        near = r.Close >= r.peak * (1 - NEAR / 100) and r.ma_f > r.ma_s
        over = r.Close > r.ma_s * (1 + OVER / 100)
        if not brake and (near or over):
            brake = True
        elif brake and r.Close <= r.ma_f and not near and not over:
            brake = False

    last = d.iloc[-1]
    px = float(last.Close)
    chg = (px / float(d.Close.iloc[-1 - EVERY]) - 1) * 100
    
    # --- posisi tren ---
    slope_n = 10                                            # lihat kemiringan MA lambat 10 hari terakhir
    ma_s_now = float(last.ma_s)
    slope = (ma_s_now / float(d.ma_s.iloc[-1 - slope_n]) - 1) * 100
    if px > ma_s_now and last.ma_f > ma_s_now and slope > 0.3:
        tren = "NAIK"
    elif px < ma_s_now and last.ma_f < ma_s_now and slope < -0.3:
        tren = "TURUN"
    else:
        tren = "SIDEWAYS"
    tren = f"{tren} (MA{MAS} {slope:+.1f}%)"
    
    if chg > UP:
        n_hold, n_trade, sinyal = 0, 0, f"TUNGGU (naik > +{UP:g}%)"
    elif chg >= D1:
        n_hold, n_trade, sinyal = 1, 0, "BELI 1x"
    elif chg >= D2:
        n_hold, n_trade, sinyal = 1, 1, "BELI 2x"
    else:
        n_hold, n_trade, sinyal = 2, 1, "BELI 3x"

    alasan = ""
    if (n_hold + n_trade) and brake:
        alasan = "dekat puncak" if near else ("terlalu jauh di atas MA lambat" if over else "menunggu harga < MA cepat")
        sinyal, n_hold, n_trade = "TAHAN (REM AKTIF)", 0, 0

    units = n_hold + n_trade
    pembagian = "-" if units == 0 else f"{n_hold} hold" + (f" + {n_trade} trading" if n_trade else "")

    f = 10 ** DEC
    qty = math.floor(BASE / (px * UNIT_SIZE * (1 + BUYFEE)) * f) / f
    total_qty = round(qty * units, DEC)
    dana = total_qty * UNIT_SIZE * px * (1 + BUYFEE)

    target = px * (1 + TP / 100)
    if k == "ID":
        target = math.ceil(target / idx_tick(target)) * idx_tick(target)   # bulatkan naik ke fraksi BEI
        fp = lambda v: f"{v:.0f}"
        fq = lambda v: f"{v:.0f}"
        fd = f"{dana:,.0f}"
        nm_qty, nm_tot, nm_dana = "lot_per_unit", "total_lot", "est_dana_Rp"
    else:
        fp = lambda v: f"{v:.2f}"
        fq = lambda v: f"{v:.{DEC}f}"
        fd = f"{dana:,.2f}"
        nm_qty, nm_tot, nm_dana = "lembar_per_unit", "total_lembar", "est_dana_USD"

    return {
        "tgl_data": str(d.index[-1].date()),
        "harga": fp(px),
        f"MA{MAF}": fp(last.ma_f),
        f"MA{MAS}": fp(last.ma_s),
        "tren": tren,
        f"chg_{EVERY}hr_%": f"{chg:.1f}",
        "rem": "AKTIF" if brake else "off",
        "alasan_rem": alasan,
        "SINYAL": sinyal,
        "pembagian": pembagian,
        nm_qty: fq(qty),
        nm_tot: fq(total_qty),
        nm_dana: fd,
        "target_trading": fp(target) if n_trade else "-",
    }

def warna(df):
    s = pd.DataFrame("", index=df.index, columns=df.columns)
    for c in df.columns:
        v = str(df.loc["SINYAL", c])
        if v.startswith("BELI"):   s.loc["SINYAL", c] = "background-color:#1b5e20;color:white;font-weight:bold"
        elif v.startswith("TAHAN"): s.loc["SINYAL", c] = "background-color:#b71c1c;color:white;font-weight:bold"
        else:                       s.loc["SINYAL", c] = "background-color:#8d6e00;color:white;font-weight:bold"
        if str(df.loc["rem", c]) == "AKTIF":
            s.loc["rem", c] = "color:#ff5252;font-weight:bold"
        t = str(df.loc["tren", c])
        if t.startswith("NAIK"):     s.loc["tren", c] = "color:#2e7d32;font-weight:bold"
        elif t.startswith("TURUN"):  s.loc["tren", c] = "color:#c62828;font-weight:bold"
    return s

# ======================= TAMPILAN =======================
c1, c2 = st.columns([1, 5])
if c1.button("Refresh data"):
    st.cache_data.clear()
c2.caption("Jalankan setelah bursa tutup agar yang dipakai harga penutupan. "
           "BEI tutup sekitar 16.00 WIB; bursa AS tutup sekitar 04.00-05.00 WIB.")

if not TICKERS:
    st.info("Masukkan minimal satu ticker di sidebar."); st.stop()

hasil, galat = {}, []
for t in TICKERS:
    with st.spinner(f"Mengambil {t}..."):
        try:
            hasil[t] = compute(t)
        except Exception as e:
            galat.append(f"{t}: {e}")

for g in galat:
    st.warning(g)

if hasil:
    df = pd.DataFrame(hasil)
    df.index.name = "ticker"
    st.dataframe(df.style.apply(warna, axis=None))
    tgl = pd.to_datetime([v["tgl_data"] for v in hasil.values()]).max()
    if (pd.Timestamp.today().normalize() - tgl).days > 4:
        st.warning("Data terakhir sudah lebih dari 4 hari. Cek apakah data Yahoo terlambat sebelum bertindak.")
    st.caption("Alat bantu untuk menjalankan aturan secara disiplin, bukan rekomendasi investasi. "
               "Order sebenarnya dieksekusi di harga pasar sesi berikutnya.")
