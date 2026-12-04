import hashlib
import math
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytz
import requests
import streamlit as st
import streamlit.components.v1 as components
import yfinance as yf


# =====================================================================
# 1. LOGIKA INTI (SATU SUMBER KEBENARAN: dipakai dashboard, radar, & backtest)
# =====================================================================
def fraksi_idx(harga):
    if harga < 200: return 1
    if harga < 500: return 2
    if harga < 2000: return 5
    if harga < 5000: return 10
    return 25


def bulat_naik(x, tick):
    return math.ceil(x / tick - 1e-9) * tick


def bulat_turun(x, tick):
    return math.floor(x / tick + 1e-9) * tick


# Profil karakter saham: batas HOLD, batas BELI 1x, batas BELI 2x (semua % vs MA14), target jual (%)
PROFIL_PRESET = {
    "🚀 Volatil / Growth (Contoh: TSM)": dict(hold=3.0, b1=-2.0, b2=-6.0, tgt=10.0),
    "🛡️ Defensif / Stabil (Contoh: WM)": dict(hold=2.0, b1=-1.5, b2=-3.0, tgt=7.0),
    "⚠️ Downtrend / Bearish (Contoh: NKE)": dict(hold=2.0, b1=-2.0, b2=-6.0, tgt=5.0),
    "⚙️ Kustom (Atur Manual)": dict(hold=3.0, b1=-2.0, b2=-6.0, tgt=5.0),
}
PROFIL_SIDEBAR_LABEL = "🎛️ Ikuti Pengaturan Sidebar"

LABEL_RADAR = {
    'HOLD': "TUNGGU (Di Atas Zona)",
    'DISKON_KURANG': "TUNGGU (Diskon Kurang)",
    'PISAU_JATUH': "TUNGGU (Pisau Jatuh)",
    'REM': "TUNGGU (Rem MA50)",
    'RR': "TUNGGU (R:R di bawah min)",
    'BELI_1X': "BELI 1x",
    'BELI_2X': "BELI 2x",
    'BELI_3X': "BELI 3x",
}


def hitung_sinyal(harga, ma14, ma50, p, cfg, idr, rem_blokir=False):
    """Keputusan beli untuk satu saham pada satu waktu.

    p   : dict(hold, b1, b2, tgt)  -> zona beli & target jual dari profil saham
    cfg : dict(min_rr, buffer_sl, diskon_min, pisau)
    Urutan: HOLD -> filter downtrend (diskon kurang / pisau jatuh) -> rem MA50 -> gerbang R:R -> ukuran beli.
    """
    tp = p['tgt'] / 100
    min_rr = cfg['min_rr']
    persen14 = (harga - ma14) / ma14 * 100
    persen50 = (harga - ma50) / ma50 * 100
    uptrend = harga >= ma50

    # --- Reward:Risk (unit Trading) ---
    sl_mentah = ma50 * (1 - cfg['buffer_sl'] / 100) if uptrend else harga * (1 - tp / min_rr)
    sl = bulat_naik(sl_mentah, fraksi_idx(sl_mentah) if idr else 0.01)
    if uptrend:
        reward = harga * tp
        pmax_mentah = min_rr * sl / max(min_rr - tp, 1e-6)
    else:
        reward = min(harga * tp, ma50 - harga)          # target terhalang MA50
        pmax_mentah = ma50 / (1 + tp)
    pmax = bulat_turun(pmax_mentah, fraksi_idx(pmax_mentah) if idr else 0.01)
    risiko = harga - sl
    rr = max(reward, 0) / risiko if risiko > 0 else 0.0
    rr_lolos = round(rr, 2) >= min_rr
    sl_di_pmax = sl if uptrend else bulat_naik(pmax * (1 - tp / min_rr), fraksi_idx(pmax) if idr else 0.01)

    # --- Keputusan ---
    if persen14 > p['hold']:
        kode = 'HOLD'
    elif (not uptrend) and persen14 > -cfg['diskon_min']:
        kode = 'DISKON_KURANG'
    elif (not uptrend) and persen14 < -cfg['pisau']:
        kode = 'PISAU_JATUH'
    elif rem_blokir:
        kode = 'REM'
    elif not rr_lolos:
        kode = 'RR'
    elif persen14 >= p['b1']:
        kode = 'BELI_1X'
    elif persen14 > p['b2']:
        kode = 'BELI_2X'
    else:
        kode = 'BELI_3X'

    return {
        'kode': kode,
        'pengali': {'BELI_1X': 1, 'BELI_2X': 2, 'BELI_3X': 3}.get(kode, 0),
        'uptrend': uptrend,
        'persen14': persen14,
        'persen50': persen50,
        'sl': sl,
        'pmax': pmax,
        'sl_di_pmax': sl_di_pmax,
        'rr': rr,
        'rr_lolos': rr_lolos,
        'risiko': risiko,
        'tp': tp,
    }


# Konfigurasi Halaman Web
st.set_page_config(page_title="Asisten Trading MA14 & Non-LIFO Pro", page_icon="📈", layout="wide")
st.title("📈 Asisten Trading Harian")
st.markdown("**by Doyahudin**")
st.caption("Dashboard pengambilan keputusan Beli (Akumulasi) & Jual (Non-LIFO) berbasis karakter saham, radar watchlist, kunci Reward:Risk, auto-refresh live, alarm suara, & fraksi 7 desimal.")


# --- FUNGSI PEMUTAR SUARA NOTIFIKASI (WEB AUDIO API) ---
def bunyikan_alarm_cuan():
    timestamp_unik = int(time.time() * 1000)
    html_audio = f"""
    <script>
    (function() {{
        try {{
            const AudioContext = window.AudioContext || window.webkitAudioContext;
            const ctx = new AudioContext();

            function mainkanNada(frekuensi, waktuMulai, durasi) {{
                const osc = ctx.createOscillator();
                const gain = ctx.createGain();
                osc.type = 'sine';
                osc.frequency.setValueAtTime(frekuensi, ctx.currentTime + waktuMulai);

                gain.gain.setValueAtTime(0.01, ctx.currentTime + waktuMulai);
                gain.gain.exponentialRampToValueAtTime(0.4, ctx.currentTime + waktuMulai + 0.05);
                gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + waktuMulai + durasi);

                osc.connect(gain);
                gain.connect(ctx.destination);

                osc.start(ctx.currentTime + waktuMulai);
                osc.stop(ctx.currentTime + waktuMulai + durasi);
            }}

            // Timestamp {timestamp_unik} - Nada lonceng sukses (E5 -> B5)
            mainkanNada(659.25, 0.0, 0.4);
            mainkanNada(987.77, 0.18, 0.6);
        }} catch (e) {{
            console.log("Audio menunggu interaksi user di halaman:", e);
        }}
    }})();
    </script>
    """
    components.html(html_audio, height=0, width=0)


# =====================================================================
# 2. PANEL PENGATURAN DI SIDEBAR KIRI
# =====================================================================
st.sidebar.header("⚙️ Pengaturan Strategi")
ticker = st.sidebar.text_input("Kode Saham (Yahoo Finance)", value="TSM").upper().strip()
periode = st.sidebar.selectbox("Periode Data Historis", ["6mo", "1y", "2y", "5y"], index=1)

# Pilihan Preset Tipe Saham
st.sidebar.subheader("🎯 Profil Karakter Saham")
profil_saham = st.sidebar.selectbox(
    "Pilih Tipe Saham (Otomatis Set Target & Batas):",
    list(PROFIL_PRESET.keys()),
    index=0
)
_def = PROFIL_PRESET[profil_saham]
def_hold, def_b1, def_b2, def_tgt = _def['hold'], _def['b1'], _def['b2'], _def['tgt']

# key per profil: angka otomatis ter-reset ke default saat profil diganti
with st.sidebar.expander("🔧 Rincian Angka Batas & Target", expanded=("Kustom" in profil_saham)):
    batas_hold = st.number_input("Batas Atas HOLD (> % vs MA14)", value=def_hold, step=0.5, key=f"hold_{profil_saham}")
    batas_beli_1x = st.number_input("Batas Bawah BELI 1x (% vs MA14)", value=def_b1, step=0.5, key=f"b1_{profil_saham}")
    batas_beli_2x = st.number_input("Batas Bawah BELI 2x (% vs MA14)", value=def_b2, step=0.5, key=f"b2_{profil_saham}")
    target_jual = st.number_input("Target Profit Jual (%)", value=def_tgt, step=0.5, key=f"tgt_{profil_saham}")

rem_ma50_aktif = st.sidebar.checkbox("🛑 Aktifkan Rem Darurat MA50 (Jeda 5 Hari jika < MA50)", value=True)

st.sidebar.subheader("⚖️ Filter Risiko")
min_rr = st.sidebar.number_input("Min Reward:Risk (x)", min_value=1.0, value=2.0, step=0.5)
buffer_sl = st.sidebar.number_input("Buffer SL di bawah MA50 (%) — uptrend", min_value=0.0, value=1.0, step=0.5)
diskon_min_downtrend = st.sidebar.number_input(
    "Downtrend: diskon minimum vs MA14 (%)", min_value=0.0, value=2.0, step=0.5,
    help="Saham di bawah MA50 hanya boleh dibeli jika harganya sudah sekian persen di bawah MA14."
)
batas_pisau_jatuh = st.sidebar.number_input(
    "Downtrend: batas pisau jatuh (% di bawah MA14)", min_value=1.0, value=8.0, step=0.5,
    help="Saham downtrend yang jatuh lebih dalam dari ini dianggap pisau jatuh dan tidak dibeli."
)

st.sidebar.divider()
auto_refresh = st.sidebar.checkbox("🔄 Auto-Refresh Live (60 Detik)", value=True)
interval_refresh = "60s" if auto_refresh else None

suara_aktif = st.sidebar.checkbox("🔔 Alarm Suara Target Jual", value=True)
if st.sidebar.button("🔊 Tes Bunyi Alarm"):
    bunyikan_alarm_cuan()
    st.sidebar.caption("✅ Nada alarm diputar (klik area halaman jika browser memblokir autoplay).")

if not ticker:
    st.warning("Isi kode saham di sidebar terlebih dahulu.")
    st.stop()

if not (batas_hold > batas_beli_1x > batas_beli_2x):
    st.error("Urutan ambang batas harus: HOLD > BELI 1x > BELI 2x.")
    st.stop()

if batas_pisau_jatuh <= diskon_min_downtrend:
    st.error("Batas pisau jatuh harus lebih besar dari diskon minimum downtrend.")
    st.stop()

# Parameter aktif (dipakai semua bagian aplikasi)
param_aktif = dict(hold=batas_hold, b1=batas_beli_1x, b2=batas_beli_2x, tgt=target_jual)
cfg = dict(min_rr=min_rr, buffer_sl=buffer_sl, diskon_min=diskon_min_downtrend, pisau=batas_pisau_jatuh)


# =====================================================================
# 3. FUNGSI AMBIL DATA
# =====================================================================
@st.cache_data(ttl=300)
def ambil_data(kode, period):
    try:
        # auto_adjust=False agar skala harga sama dengan harga live
        df = yf.download(kode, period=period, interval="1d", auto_adjust=False, progress=False)
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        return df.dropna(subset=['Close'])
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=86400)
def ambil_zona_bursa(kode):
    try:
        zona = yf.Ticker(kode).fast_info['timezone']
        if zona:
            return zona
    except Exception:
        pass
    return "Asia/Jakarta" if kode.endswith(".JK") else "America/New_York"


@st.cache_data(ttl=55)
def ambil_harga_live(kode, fallback_close):
    """Hasil: (harga, waktu_wib, tanggal_bursa, is_live)."""
    try:
        df_live = yf.download(kode, period="1d", interval="1m", auto_adjust=True, progress=False)
        if isinstance(df_live.columns, pd.MultiIndex):
            df_live.columns = df_live.columns.get_level_values(0)
        df_live = df_live.dropna(subset=['Close'])
        if not df_live.empty:
            harga_now = float(df_live['Close'].iloc[-1])
            waktu_idx = df_live.index[-1]
            if waktu_idx.tzinfo is None:
                waktu_idx = pytz.utc.localize(waktu_idx)
            waktu_wib = waktu_idx.astimezone(pytz.timezone('Asia/Jakarta'))
            # Tanggal sesi mengikuti zona waktu bursa, bukan WIB
            tanggal_bursa = waktu_idx.astimezone(pytz.timezone(ambil_zona_bursa(kode))).date()
            return harga_now, waktu_wib, tanggal_bursa, True
    except Exception:
        pass
    return fallback_close, None, None, False


@st.cache_data(ttl=86400)
def ambil_profil_perusahaan(kode):
    nama = None
    sektor = "Sektor Tidak Tersedia"
    industri = ""
    mata_uang = "IDR" if kode.endswith(".JK") else "USD"

    try:
        url = "https://query2.finance.yahoo.com/v1/finance/search"
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
        res = requests.get(url, params={'q': kode}, headers=headers, timeout=5).json()
        for q in res.get('quotes', []):
            if q.get('symbol', '').upper() == kode:
                nama = q.get('longname') or q.get('shortname')
                sektor = q.get('sector') or q.get('sectorDisp') or sektor
                industri = q.get('industry') or q.get('industryDisp') or industri
                break
    except Exception:
        pass

    try:
        info = yf.Ticker(kode).info
        if not nama:
            nama = info.get('longName') or info.get('shortName')
        if sektor == "Sektor Tidak Tersedia":
            sektor = info.get('sector') or sektor
        if not industri:
            industri = info.get('industry') or industri
        mata_uang = info.get('currency') or mata_uang
    except Exception:
        pass

    return (nama or kode), sektor, industri, mata_uang


def siapkan_data(kode, period):
    """Data harian + harga live + MA14/MA50. Dipakai dashboard DAN radar supaya angkanya identik."""
    data = ambil_data(kode, period).copy()
    if data.empty or len(data) < 50:
        return None

    close_historis = float(data['Close'].iloc[-1])
    harga_terakhir, waktu_live_wib, tanggal_bursa, is_live = ambil_harga_live(kode, close_historis)

    # Sinkronisasi baris sesi berjalan agar MA14 & MA50 memakai harga terkini
    if is_live:
        tgl_live = pd.Timestamp(tanggal_bursa)
        tgl_terakhir = pd.Timestamp(data.index[-1].date())
        if tgl_live == tgl_terakhir:
            data.iloc[-1, data.columns.get_loc('Close')] = harga_terakhir
        elif tgl_live > tgl_terakhir:
            baris_hari_ini = pd.DataFrame({'Close': [harga_terakhir]}, index=[tgl_live])
            data = pd.concat([data, baris_hari_ini])

    data['MA14'] = data['Close'].rolling(window=14).mean()
    data['MA50'] = data['Close'].rolling(window=50).mean()
    data['Persen_vs_MA14'] = ((data['Close'] - data['MA14']) / data['MA14']) * 100
    data['Persen_vs_MA50'] = ((data['Close'] - data['MA50']) / data['MA50']) * 100

    return {
        'data': data,
        'harga': harga_terakhir,
        'waktu_live_wib': waktu_live_wib,
        'tanggal_bursa': tanggal_bursa,
        'is_live': is_live,
    }


# Inisialisasi Session State Portofolio
kolom_porto = ['Ticker', 'Tanggal_Beli', 'Harga_Beli', 'Jumlah_Unit']
if 'portofolio_aktif' not in st.session_state:
    st.session_state.portofolio_aktif = pd.DataFrame(columns=kolom_porto)


def cek_rem(kode, di_bawah_ma50, tanggal_bursa):
    """Rem Darurat MA50: jeda 5 hari bursa (~7 hari kalender) sejak pembelian terakhir.
    Hasil: (sedang_jeda, tanggal_beli_terakhir, sisa_hari)."""
    if not (rem_ma50_aktif and di_bawah_ma50):
        return False, None, 0
    df_k = st.session_state.portofolio_aktif
    df_k = df_k[df_k['Ticker'] == kode]
    if df_k.empty:
        return False, None, 0
    tgl_beli_terakhir = pd.to_datetime(df_k['Tanggal_Beli']).max().date()
    hari_ini = tanggal_bursa or datetime.now(pytz.timezone('Asia/Jakarta')).date()
    selisih_hari = (hari_ini - tgl_beli_terakhir).days
    if selisih_hari < 7:
        return True, tgl_beli_terakhir, 7 - selisih_hari
    return False, tgl_beli_terakhir, 0


# =====================================================================
# 4. RADAR SINYAL BELI (WATCHLIST)
# =====================================================================
DAFTAR_PROFIL_RADAR = [k for k in PROFIL_PRESET.keys() if "Kustom" not in k] + [PROFIL_SIDEBAR_LABEL]
V, D = "🚀 Volatil / Growth (Contoh: TSM)", "🛡️ Defensif / Stabil (Contoh: WM)"
WATCHLIST_DEFAULT = pd.DataFrame({
    'Kode (Yahoo)': ['TLKM.JK', 'ADRO.JK', 'BRIS.JK', 'SIDO.JK', 'TSM', 'NVO', 'WM', 'SPSK'],
    'Profil': [D, V, V, D, V, D, D, D],
})

st.divider()
with st.expander("📡 Radar Sinyal Beli (Watchlist)", expanded=True):
    st.caption(
        "Aturan dan angkanya sama persis dengan dashboard di bawah. Pakai kode Yahoo Finance "
        "(saham BEI diakhiri .JK). Tabel bisa diedit: ubah kode atau profil, tambah baris dengan tombol + di bawah tabel."
    )
    wl_edit = st.data_editor(
        WATCHLIST_DEFAULT,
        num_rows="dynamic",
        use_container_width=True,
        hide_index=True,
        key="radar_editor",
        column_config={
            'Kode (Yahoo)': st.column_config.TextColumn("Kode (Yahoo)", help="Contoh: TLKM.JK, TSM"),
            'Profil': st.column_config.SelectboxColumn("Profil", options=DAFTAR_PROFIL_RADAR, required=True),
        },
    )
    st.session_state['radar_wl_aktif'] = wl_edit


@st.fragment(run_every=interval_refresh)
def tampilkan_radar():
    wl = st.session_state.get('radar_wl_aktif')
    if wl is None or wl.empty:
        st.info("Watchlist kosong. Tambahkan kode saham pada tabel di atas.")
        return

    baris, gagal = [], []
    for _, row in wl.iterrows():
        kode = str(row.get('Kode (Yahoo)') or '').upper().strip()
        if not kode or kode == 'NONE':
            continue
        nama_profil = row.get('Profil')
        p = PROFIL_PRESET.get(nama_profil, param_aktif) if nama_profil != PROFIL_SIDEBAR_LABEL else param_aktif

        s = siapkan_data(kode, "6mo")
        if s is None:
            gagal.append(kode)
            continue
        d = s['data']
        harga = s['harga']
        ma14, ma50 = float(d['MA14'].iloc[-1]), float(d['MA50'].iloc[-1])
        if np.isnan(ma14) or np.isnan(ma50):
            gagal.append(kode)
            continue

        idr_k = kode.endswith(".JK")
        jeda, _, _ = cek_rem(kode, harga < ma50, s['tanggal_bursa'])
        sg = hitung_sinyal(harga, ma14, ma50, p, cfg, idr_k, rem_blokir=jeda)
        sym = "Rp " if idr_k else "$"
        dec = 0 if idr_k else 2
        baris.append({
            'Kode': kode,
            'Profil': (nama_profil or '').split(' (')[0] if nama_profil != PROFIL_SIDEBAR_LABEL else "Sidebar",
            'Harga': f"{sym}{harga:,.{dec}f}",
            'MA14': f"{sym}{ma14:,.{dec}f}",
            'MA50': f"{sym}{ma50:,.{dec}f}",
            'vs MA14': f"{sg['persen14']:+.2f}%",
            'Tren': "UPTREND" if sg['uptrend'] else "DOWNTREND",
            'Sinyal': LABEL_RADAR[sg['kode']],
            'SL': f"{sym}{sg['sl']:,.{dec}f}",
            'Harga Beli Maks': f"{sym}{sg['pmax']:,.{dec}f}",
            'R:R': f"{sg['rr']:.2f}x",
        })

    if baris:
        df_radar = pd.DataFrame(baris)

        def warnai(r):
            warna = '#C6EFCE' if r['Sinyal'].startswith('BELI') else '#FFC7CE'
            return [f'background-color: {warna}; color: #1a1a1a; font-weight: 600' if c == 'Sinyal' else '' for c in r.index]

        st.dataframe(df_radar.style.apply(warnai, axis=1), use_container_width=True, hide_index=True)
        jam = datetime.now(pytz.timezone('Asia/Jakarta')).strftime('%H:%M:%S')
        st.caption(f"Diperbarui {jam} WIB. Harga live mengikuti Yahoo Finance dan bisa tertunda.")
    if gagal:
        st.warning(f"Data tidak tersedia atau kurang dari 50 hari bursa untuk: {', '.join(gagal)}")


tampilkan_radar()


# =====================================================================
# 5. DASHBOARD SAHAM TERPILIH (AUTO-REFRESH)
# =====================================================================
@st.fragment(run_every=interval_refresh)
def tampilkan_dashboard_live():
    s_data = siapkan_data(ticker, periode)

    if s_data is None:
        st.error(f"Data untuk kode saham '{ticker}' tidak ditemukan atau kurang dari 50 hari bursa (diperlukan untuk MA50).")
        return

    data = s_data['data']
    harga_terakhir = s_data['harga']
    waktu_live_wib = s_data['waktu_live_wib']
    tanggal_bursa = s_data['tanggal_bursa']
    is_live = s_data['is_live']

    nama_perusahaan, sektor_perusahaan, industri_perusahaan, mata_uang = ambil_profil_perusahaan(ticker)
    simbol_uang = "Rp " if mata_uang == "IDR" else f"{mata_uang} "
    idr = (mata_uang == "IDR")

    ma14_terakhir = float(data['MA14'].iloc[-1])
    ma50_terakhir = float(data['MA50'].iloc[-1])
    persen_terakhir = float(data['Persen_vs_MA14'].iloc[-1])
    persen_ma50 = float(data['Persen_vs_MA50'].iloc[-1])

    if is_live:
        waktu_bursa = waktu_live_wib.astimezone(pytz.timezone(ambil_zona_bursa(ticker)))
        tgl_tampil = (
            f"{waktu_bursa.strftime('%d %B %Y %H:%M %Z')} waktu bursa = "
            f"{waktu_live_wib.strftime('%d %B %H:%M')} WIB"
        )
        # Data lebih tua dari 20 menit: bursa tutup, libur, istirahat, atau data tertunda
        umur_menit = (datetime.now(timezone.utc) - waktu_live_wib).total_seconds() / 60
        label_harga = "Harga Update (Live)" if umur_menit <= 20 else "Harga Terakhir (Bursa Tidak Update)"
    else:
        tgl_tampil = data.index[-1].strftime('%d %B %Y')
        label_harga = "Harga Terakhir (Close)"

    # Portofolio emiten ini (dipakai Rem MA50 dan monitor di bawah)
    df_porto = st.session_state.portofolio_aktif[
        st.session_state.portofolio_aktif['Ticker'] == ticker
    ].copy()

    di_bawah_ma50 = harga_terakhir < ma50_terakhir
    sedang_jeda_rem, tgl_beli_terakhir, sisa_hari = cek_rem(ticker, di_bawah_ma50, tanggal_bursa)
    info_jeda_teks = ""
    if sedang_jeda_rem:
        info_jeda_teks = (
            f"🛑 **REM DARURAT MA50 AKTIF:** Harga di bawah MA50 ({persen_ma50:+.2f}%) dan pembelian terakhir "
            f"baru pada {tgl_beli_terakhir}. Tunggu {sisa_hari} hari lagi sebelum membeli kembali."
        )

    # --- SATU FUNGSI SINYAL UNTUK SEMUA KEPUTUSAN ---
    sg = hitung_sinyal(harga_terakhir, ma14_terakhir, ma50_terakhir, param_aktif, cfg, idr, rem_blokir=sedang_jeda_rem)
    kode_sinyal = sg['kode']

    # --- TAMPILAN KEPUTUSAN HARI INI ---
    st.subheader(f"🔔 Rekomendasi Aksi ({tgl_tampil}) — {nama_perusahaan} ({ticker})")
    info_sektor_teks = f"🏢 **Sektor:** {sektor_perusahaan}"
    if industri_perusahaan:
        info_sektor_teks += f" | **Industri:** {industri_perusahaan}"
    info_sektor_teks += f" | **Profil Aktif:** {profil_saham} (Target +{target_jual}%)"
    info_sektor_teks += f" | **Tren:** {'UPTREND (≥ MA50)' if sg['uptrend'] else 'DOWNTREND (< MA50)'}"
    st.markdown(info_sektor_teks)

    target_harga_baru = harga_terakhir * (1 + target_jual / 100)

    col1, col2, col3, col4 = st.columns(4)
    col1.metric(label_harga, f"{simbol_uang}{harga_terakhir:,.2f}")
    col2.metric("Garis MA14", f"{simbol_uang}{ma14_terakhir:,.2f}", f"{persen_terakhir:+.2f}% vs MA14")
    col3.metric("Garis MA50 (Tren)", f"{simbol_uang}{ma50_terakhir:,.2f}", f"{persen_ma50:+.2f}% vs MA50")
    col4.metric("Target Jual Unit Baru", f"{simbol_uang}{target_harga_baru:,.2f}", f"+{target_jual:.1f}%")

    r1, r2, r3, r4 = st.columns(4)
    r1.metric("SL jika beli sekarang", f"{simbol_uang}{sg['sl']:,.2f}", f"-{sg['risiko'] / harga_terakhir * 100:.2f}% dari harga", delta_color="off")
    r2.metric("Harga Beli Maks (R:R)", f"{simbol_uang}{sg['pmax']:,.2f}")
    r3.metric("SL jika beli di harga maks", f"{simbol_uang}{sg['sl_di_pmax']:,.2f}", f"-{(sg['pmax'] - sg['sl_di_pmax']) / sg['pmax'] * 100:.2f}% dari harga" if sg['pmax'] else None, delta_color="off")
    r4.metric("R:R Aktual (harga sekarang)", f"{sg['rr']:.2f}x", "Lolos" if sg['rr_lolos'] else f"Di bawah {min_rr:.1f}x",
              delta_color="normal" if sg['rr_lolos'] else "inverse")

    if kode_sinyal == 'HOLD':
        st.warning(f"⏸️ **KEPUTUSAN BELI: HOLD (Jangan Beli)** — Harga di atas {batas_hold:+}% dari MA14. Tunggu koreksi atau fokus cek target jual.")
    elif kode_sinyal == 'DISKON_KURANG':
        st.warning(f"📉 **KEPUTUSAN BELI: TUNGGU (Diskon Kurang)** — Saham downtrend (di bawah MA50). Beli hanya jika harga sudah minimal −{diskon_min_downtrend:g}% dari MA14, sekarang {persen_terakhir:+.2f}%.")
    elif kode_sinyal == 'PISAU_JATUH':
        st.error(f"🔪 **KEPUTUSAN BELI: TUNGGU (Pisau Jatuh)** — Harga {persen_terakhir:+.2f}% dari MA14, lebih dalam dari batas −{batas_pisau_jatuh:g}% pada saham downtrend. Tunggu harga stabil dulu.")
    elif kode_sinyal == 'REM':
        st.error(info_jeda_teks)
    elif kode_sinyal == 'RR':
        st.warning(f"⚖️ **KEPUTUSAN BELI: TUNGGU (R:R {sg['rr']:.2f}x < {min_rr:.1f}x)** — Beli sekarang SL-nya {simbol_uang}{sg['sl']:,.2f}, belum memenuhi R:R. Tunggu harga turun ke **{simbol_uang}{sg['pmax']:,.2f}** atau lebih rendah (SL di sana {simbol_uang}{sg['sl_di_pmax']:,.2f}).")
    else:
        catatan_ma50 = " (Catatan: Harga < MA50, maksimal 1x per minggu)" if (rem_ma50_aktif and di_bawah_ma50) else ""
        if kode_sinyal == 'BELI_1X':
            st.info(f"🟢 **KEPUTUSAN BELI: BELI 1x (1 Unit Trading)** — Zona normal ({batas_beli_1x:+}% s/d {batas_hold:+}%). Target jual: **{simbol_uang}{target_harga_baru:,.2f}** (+{target_jual}%).{catatan_ma50}")
        elif kode_sinyal == 'BELI_2X':
            st.success(f"🔥 **KEPUTUSAN BELI: BELI 2x (1 Hold + 1 Unit Trading)** — Diskon sedang. Target jual unit trading: **{simbol_uang}{target_harga_baru:,.2f}**.{catatan_ma50}")
        else:
            st.success(f"💎 **KEPUTUSAN BELI: BELI 3x (2 Hold + 1 Unit Trading)** — Diskon dalam (<= {batas_beli_2x}%). Target jual unit trading: **{simbol_uang}{target_harga_baru:,.2f}**.{catatan_ma50}")

    st.divider()

    # --- MONITOR PROFIT PORTOFOLIO REAL-TIME ---
    st.subheader(f"💼 Monitor Unit Trading {nama_perusahaan} ({ticker}) — Non-LIFO")

    if not df_porto.empty:
        df_porto['Target_Jual'] = df_porto['Harga_Beli'] * (1 + target_jual / 100)
        df_porto['Total_Modal'] = df_porto['Harga_Beli'] * df_porto['Jumlah_Unit']
        df_porto['Profit_Nominal'] = (harga_terakhir - df_porto['Harga_Beli']) * df_porto['Jumlah_Unit']
        df_porto['Profit_Saat_Ini (%)'] = ((harga_terakhir - df_porto['Harga_Beli']) / df_porto['Harga_Beli']) * 100

        # Toleransi kecil agar harga yang pas di target tidak lolos karena pembulatan
        siap = df_porto['Profit_Saat_Ini (%)'] >= target_jual - 1e-9
        df_porto['Stop_Loss'] = df_porto['Harga_Beli'] * (1 - (target_jual / min_rr) / 100)
        tembus_sl = (harga_terakhir <= df_porto['Stop_Loss']) & ~siap
        df_porto['Status_Aksi'] = np.select(
            [siap, tembus_sl],
            ["🚨 SIAP JUAL SEKARANG!", "⚠️ TEMBUS STOP LOSS (Evaluasi)"],
            default="⏳ Tahan (Belum Capai Target)"
        )
        if tembus_sl.any():
            st.error(f"⚠️ {int(tembus_sl.sum())} unit sudah menembus stop loss (−{target_jual / min_rr:.1f}% dari harga beli). Evaluasi sesuai rencana Anda.")
        unit_siap_jual = df_porto[siap]

        if not unit_siap_jual.empty:
            total_unit_jual = unit_siap_jual['Jumlah_Unit'].sum()
            total_cuan_jual = unit_siap_jual['Profit_Nominal'].sum()
            st.success(
                f"🎯 ADA {len(unit_siap_jual)} TRANSAKSI YANG BOLEH DIJUAL SEKARANG! "
                f"Total {total_unit_jual:.7f} unit dengan estimasi profit {simbol_uang}{total_cuan_jual:,.2f}."
            )
            if suara_aktif:
                # Alarm hanya berbunyi saat ada unit yang baru mencapai target
                kunci_alarm = (ticker, tuple(unit_siap_jual.index), target_jual)
                if st.session_state.get('alarm_terakhir') != kunci_alarm:
                    bunyikan_alarm_cuan()
                    st.session_state['alarm_terakhir'] = kunci_alarm
        else:
            st.session_state.pop('alarm_terakhir', None)
            st.info(f"Belum ada unit {ticker} yang mencapai target profit +{target_jual}% saat ini.")

        st.dataframe(df_porto.style.format({
            'Harga_Beli': f'{simbol_uang}{{:,.2f}}',
            'Jumlah_Unit': '{:,.7f}',
            'Target_Jual': f'{simbol_uang}{{:,.2f}}',
            'Stop_Loss': f'{simbol_uang}{{:,.2f}}',
            'Total_Modal': f'{simbol_uang}{{:,.2f}}',
            'Profit_Nominal': f'{simbol_uang}{{:,.2f}}',
            'Profit_Saat_Ini (%)': '{:+.2f}%'
        }), use_container_width=True)
    else:
        st.info(f"Belum ada catatan transaksi aktif untuk saham {ticker}.")

    st.divider()

    # --- TAB GRAFIK & STATISTIK HISTORIS ---
    tab_grafik, tab_statistik = st.tabs(["📊 Grafik Harga vs MA14 & MA50", "📋 Statistik Zona Hari Bursa"])

    with tab_grafik:
        st.line_chart(data[['Close', 'MA14', 'MA50']].dropna())

    with tab_statistik:
        df_valid = data.dropna(subset=['MA14']).copy()
        total_hari = len(df_valid)
        kondisi = [
            df_valid['Persen_vs_MA14'] > batas_hold,
            (df_valid['Persen_vs_MA14'] >= batas_beli_1x) & (df_valid['Persen_vs_MA14'] <= batas_hold),
            (df_valid['Persen_vs_MA14'] > batas_beli_2x) & (df_valid['Persen_vs_MA14'] < batas_beli_1x),
            df_valid['Persen_vs_MA14'] <= batas_beli_2x
        ]
        label_zona = [
            f"⏸️ HOLD (> {batas_hold:+.1f}%)",
            f"🟢 BELI 1x ({batas_beli_1x:+.1f}% s/d {batas_hold:+.1f}%)",
            f"🔥 BELI 2x ({batas_beli_2x:+.1f}% s/d {batas_beli_1x:+.1f}%)",
            f"💎 BELI 3x (<= {batas_beli_2x:+.1f}%)"
        ]
        df_valid['Zona'] = np.select(kondisi, label_zona, default="N/A")
        rekap = []
        for lbl in label_zona:
            jml = int((df_valid['Zona'] == lbl).sum())
            rekap.append({
                "Zona Strategi": lbl,
                "Jumlah Hari Bursa": jml,
                "Persentase (%)": f"{(jml / total_hari) * 100:.2f}%" if total_hari else "0.00%"
            })
        st.dataframe(pd.DataFrame(rekap), use_container_width=True, hide_index=True)


# Jalankan bagian yang auto-refresh
tampilkan_dashboard_live()

# =====================================================================
# 6. SIMULASI MODAL (SINKRON DENGAN SAHAM TERPILIH)
# =====================================================================
st.divider()
st.subheader(f"🧮 Simulasi Modal — {ticker}")


@st.cache_data(ttl=3600)
def ambil_kurs_ke_idr(mata_uang):
    if mata_uang == "IDR":
        return 1.0
    try:
        df_k = yf.download(f"{mata_uang}IDR=X", period="5d", interval="1d", auto_adjust=True, progress=False)
        if isinstance(df_k.columns, pd.MultiIndex):
            df_k.columns = df_k.columns.get_level_values(0)
        return float(df_k['Close'].dropna().iloc[-1])
    except Exception:
        return None


def backtest_strategi(df, p, cfg_bt, idr, pakai_rem):
    """Backtest memakai fungsi hitung_sinyal yang sama dengan dashboard & radar.
    Satuan: 1 unit = 1.0 mata uang saham. Trading keluar di stop loss (dicek lebih dulu)
    atau target profit (cek harga High); Hold disimpan sampai akhir.
    Hari tanpa MA50 (50 hari pertama) dilewati."""
    d = df[['Open', 'High', 'Low', 'Close']].copy()
    d['MA14'] = d['Close'].rolling(14).mean()
    d['MA50'] = d['Close'].rolling(50).mean()
    d = d.dropna(subset=['MA14', 'MA50'])
    if d.empty:
        return None

    tp = p['tgt'] / 100
    inv = []                       # unit trading aktif: (qty, target, modal, stop_loss)
    modal_hold, qty_hold = 0.0, 0.0
    profit_real, n_tp, n_sl, hari_tp = 0.0, 0, 0, 0
    hari_sejak_beli = 99
    seri_modal = []

    for _, r in d.iterrows():
        open_, high, low = float(r['Open']), float(r['High']), float(r['Low'])
        close, ma14, ma50 = float(r['Close']), float(r['MA14']), float(r['MA50'])
        hari_sejak_beli += 1

        # A. Exit unit trading: stop loss dicek lebih dulu, lalu take profit
        sisa, tp_hari = [], False
        for qty, tgt, modal, sl in inv:
            if low <= sl:
                profit_real += min(sl, open_) * qty - modal   # gap turun: keluar di harga open
                n_sl += 1
            elif high >= tgt:
                profit_real += tgt * qty - modal
                n_tp += 1
                tp_hari = True
            else:
                sisa.append((qty, tgt, modal, sl))
        inv = sisa
        hari_tp += int(tp_hari)

        # B. Sinyal beli (fungsi yang sama dengan dashboard); rem MA50 = jeda 5 hari bursa
        rem_blokir = bool(pakai_rem and close < ma50 and hari_sejak_beli < 5)
        sg = hitung_sinyal(close, ma14, ma50, p, cfg_bt, idr, rem_blokir=rem_blokir)
        pengali = sg['pengali']

        # C. Beli: 1 unit trading + (pengali - 1) unit hold
        if pengali > 0:
            inv.append((1.0 / close, close * (1 + tp), 1.0, sg['sl']))
            hari_sejak_beli = 0
            if pengali > 1:
                modal_hold += pengali - 1
                qty_hold += (pengali - 1) / close

        seri_modal.append(sum(m for _, _, m, _ in inv) + modal_hold)

    close_akhir = float(d['Close'].iloc[-1])
    floating = sum(q * close_akhir - m for q, _, m, _ in inv) + (qty_hold * close_akhir - modal_hold)
    return {
        'tahun': len(d) / 252,
        'n_tp': n_tp,
        'n_sl': n_sl,
        'hari_tp': hari_tp,
        'profit_real': profit_real,
        'floating': floating,
        'modal_puncak': max(seri_modal),
        'modal_rata2': float(np.mean(seri_modal)),
        'modal_hold': modal_hold,
        'trading_aktif': len(inv),
    }


data_sim = ambil_data(ticker, periode)
_, _, _, mata_uang_sim = ambil_profil_perusahaan(ticker)
is_idr = (mata_uang_sim == "IDR")

if data_sim.empty or len(data_sim) < 50:
    st.info("Data belum cukup (minimal 50 hari bursa) untuk simulasi saham ini.")
else:
    harga_ref = float(data_sim['Close'].iloc[-1])
    kurs_auto = ambil_kurs_ke_idr(mata_uang_sim)
    tipe_saham = "Saham Indonesia (per lot)" if is_idr else f"Saham luar negeri ({mata_uang_sim}, fraksi)"
    st.caption(f"{tipe_saham} | Harga acuan: {mata_uang_sim} {harga_ref:,.2f} | Data historis: {periode}")

    # --- Input umum ---
    i1, i2, i3, i4 = st.columns(4)
    target_tahunan = i1.number_input("Target profit setahun (Rp)", min_value=1.0, value=72_000_000.0, step=1_000_000.0, format="%.0f")
    unit_rp = i2.number_input("Nominal 1 unit beli (Rp)", min_value=1_000.0, value=100_000.0, step=5_000.0, format="%.0f")
    kas_persen = i3.slider("Kas cadangan (%)", 0, 50, 20, 5)
    if is_idr:
        lot_lembar = i4.number_input("Lembar per 1 lot", min_value=1, value=100, step=1, help="Umumnya 100 lembar. Cek aturan terbaru di brokermu.")
        kurs = 1.0
    else:
        lot_lembar = None
        kurs = i4.number_input(
            f"Kurs {mata_uang_sim}/IDR", min_value=1.0, value=float(kurs_auto or 16000.0), step=50.0, format="%.2f",
            help="Diambil otomatis dari Yahoo Finance. Jika gagal, isi manual."
        )
        if kurs_auto is None:
            st.warning("Kurs otomatis gagal diambil, kolom kurs berisi angka sementara. Isi dengan kurs yang benar.")
    bunga_deposito = st.number_input("Pembanding: bunga deposito (% per tahun)", min_value=0.0, value=4.0, step=0.25)

    tab_bt, tab_manual = st.tabs(["📈 Berdasarkan backtest saham ini", "✍️ Skenario manual (siklus)"])

    # ================= TAB 1: BACKTEST =================
    with tab_bt:
        hasil = backtest_strategi(data_sim, param_aktif, cfg, is_idr, rem_ma50_aktif)
        if hasil is None or hasil['tahun'] <= 0:
            st.info("Data belum cukup untuk backtest.")
        else:
            thn = hasil['tahun']
            p_thn = hasil['profit_real'] / thn            # profit per tahun per 1.0 unit
            net_pl = hasil['profit_real'] + hasil['floating']
            ret_net = net_pl / hasil['modal_rata2'] / thn * 100 if hasil['modal_rata2'] else 0.0

            st.markdown(f"**Hasil backtest {ticker}** (target jual +{target_jual}%, Rem MA50: {'aktif' if rem_ma50_aktif else 'nonaktif'}, R:R min {min_rr:.1f}x, pisau jatuh −{batas_pisau_jatuh:g}%, data {thn:.2f} tahun setelah 50 hari pemanasan MA50)")
            b1, b2, b3, b4, b5 = st.columns(5)
            b1.metric("Take profit / tahun", f"{hasil['n_tp'] / thn:.1f}x")
            b2.metric("Profit terealisasi / tahun", f"{p_thn:+.2f} unit")
            b3.metric("Modal puncak", f"{hasil['modal_puncak']:.1f} unit")
            b4.metric("Floating P/L akhir", f"{hasil['floating']:+.2f} unit")
            b5.metric("Net return / modal rata-rata", f"{ret_net:+.1f}% / thn")

            n_exit = hasil['n_tp'] + hasil['n_sl']
            if n_exit:
                st.caption(
                    f"Take profit {hasil['n_tp']}x, kena stop loss {hasil['n_sl']}x. "
                    f"Win rate {hasil['n_tp'] / n_exit * 100:.0f}% (impas di R:R {min_rr:.1f}:1 ≈ {100 / (1 + min_rr):.0f}%)."
                )

            if ret_net < bunga_deposito:
                st.warning(f"Net return backtest ({ret_net:+.1f}% per tahun) lebih kecil dari deposito ({bunga_deposito:.2f}%) pada saham dan periode ini.")
            if thn < 0.7:
                st.info("Data kurang dari sekitar 8 bulan. Pilih periode 1y atau lebih di sidebar supaya hasilnya lebih bisa dipercaya.")

            st.markdown("**A. Nominal 1 unit yang dibutuhkan untuk mencapai target**")
            if p_thn <= 0:
                st.error("Profit terealisasi ≤ 0 pada periode ini, target tidak bisa disimulasikan dari backtest.")
            else:
                unit_perlu = target_tahunan / p_thn
                puncak_perlu = hasil['modal_puncak'] * unit_perlu
                total_perlu = puncak_perlu / (1 - kas_persen / 100)
                a1, a2, a3, a4 = st.columns(4)
                a1.metric("Nominal 1 unit", f"Rp {unit_perlu:,.0f}")
                a2.metric("Modal puncak", f"Rp {puncak_perlu:,.0f}")
                a3.metric("Total modal + kas", f"Rp {total_perlu:,.0f}")
                a4.metric("Return dibutuhkan", f"{target_tahunan / total_perlu * 100:.1f}%")

            st.markdown("**B. Hasil jika memakai nominal 1 unit pilihanmu**")
            profit_rp = p_thn * unit_rp
            puncak_rp = hasil['modal_puncak'] * unit_rp
            total_rp = puncak_rp / (1 - kas_persen / 100)
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Modal puncak", f"Rp {puncak_rp:,.0f}")
            c2.metric("Total modal + kas", f"Rp {total_rp:,.0f}")
            c3.metric("Profit terealisasi / tahun", f"Rp {profit_rp:,.0f}", f"≈ Rp {profit_rp / 12:,.0f} / bulan")
            c4.metric("Pencapaian target", f"{profit_rp / target_tahunan * 100:.1f}%")

            # --- Tabel pembelian sesuai jenis bursa ---
            st.markdown(f"**C. Rencana beli per keputusan (1 unit = Rp {unit_rp:,.0f})**")
            harga_idr_per_saham = harga_ref * kurs
            baris = []
            for nama, n_unit in [("BELI 1x (1 Trading)", 1), ("BELI 2x (1 Hold + 1 Trading)", 2), ("BELI 3x (2 Hold + 1 Trading)", 3)]:
                if is_idr:
                    harga_lot = harga_ref * lot_lembar
                    lot_per_unit = int(unit_rp // harga_lot)
                    baris.append({
                        "Keputusan": nama,
                        "Dana Rencana": f"Rp {unit_rp * n_unit:,.0f}",
                        "Saham per Unit": f"{lot_per_unit} lot ({lot_per_unit * lot_lembar:,} lembar)",
                        "Dana Terpakai": f"Rp {lot_per_unit * harga_lot * n_unit:,.0f}",
                    })
                else:
                    saham_per_unit = unit_rp / harga_idr_per_saham
                    baris.append({
                        "Keputusan": nama,
                        "Dana Rencana": f"Rp {unit_rp * n_unit:,.0f}",
                        "Saham per Unit": f"{saham_per_unit:,.7f}",
                        "Dana Terpakai": f"Rp {unit_rp * n_unit:,.0f}",
                    })
            st.dataframe(pd.DataFrame(baris), use_container_width=True, hide_index=True)

            if is_idr:
                harga_1_lot = harga_ref * lot_lembar
                if unit_rp < harga_1_lot:
                    st.error(f"Rp {unit_rp:,.0f} belum cukup untuk 1 lot ({lot_lembar} lembar × Rp {harga_ref:,.0f} = Rp {harga_1_lot:,.0f}). Naikkan nominal 1 unit minimal ke angka itu.")
                else:
                    st.caption(f"Harga 1 lot sekitar Rp {harga_1_lot:,.0f}. Dana yang tidak cukup untuk lot berikutnya tidak terpakai.")
            else:
                st.caption(f"Harga acuan Rp {harga_idr_per_saham:,.0f} per saham (kurs {kurs:,.2f}). Cek minimal order di broker untuk transaksi fraksi.")

            st.caption(
                "Hitungan dalam Rupiah memakai kurs saat ini dan mengabaikan pergerakan kurs ke depan, sehingga return aslinya "
                "ikut naik atau turun mengikuti kurs untuk saham luar negeri. Take profit memakai harga High, jadi cenderung optimis. "
                "Hasil dari satu saham dan satu periode, bukan jaminan, bukan nasihat keuangan."
            )

    # ================= TAB 2: MANUAL =================
    with tab_manual:
        m1, m2, m3 = st.columns(3)
        target_sim = m1.number_input("Target jual per unit trading (%)", min_value=0.1, value=float(target_jual), step=0.5, key="man_target")
        siklus = m2.number_input("Siklus per tahun", min_value=0.1, value=2.0, step=0.5, key="man_siklus",
                                 help="Berapa kali rata-rata modal trading terjual di target dalam setahun.")
        rasio_hold = m3.slider("Rasio Hold : Trading", 0.0, 2.0, 1.0, 0.5, key="man_hold",
                               help="BELI 1x = 0, BELI 2x = 1, BELI 3x = 2 unit Hold per 1 unit Trading.")

        def hitung_modal(target_pct, siklus_thn):
            trading = target_tahunan / ((target_pct / 100) * siklus_thn)
            hold = trading * rasio_hold
            total = (trading + hold) / (1 - kas_persen / 100)
            return trading, hold, total - trading - hold, total

        mt, mh, mk, mtot = hitung_modal(target_sim, siklus)
        k1, k2, k3, k4, k5 = st.columns(5)
        k1.metric("Modal Trading", f"Rp {mt:,.0f}")
        k2.metric("Modal Hold", f"Rp {mh:,.0f}")
        k3.metric("Kas Cadangan", f"Rp {mk:,.0f}")
        k4.metric("Total Modal", f"Rp {mtot:,.0f}")
        k5.metric("Return Dibutuhkan", f"{target_tahunan / mtot * 100:.1f}%")

        daftar_target = sorted({5.0, 7.0, 10.0, float(target_sim)})
        df_sim = pd.DataFrame(
            {f"{s} siklus/tahun": [hitung_modal(t, s)[3] for t in daftar_target] for s in (1, 2, 3)},
            index=[f"Target jual {t:.1f}%" for t in daftar_target]
        )
        st.dataframe(df_sim.style.format("Rp {:,.0f}"), use_container_width=True)
        st.caption("Skenario hitungan sederhana tanpa fee, pajak, dan kurs. Bukan jaminan hasil, bukan nasihat keuangan.")

# =====================================================================
# 7. INPUT & MANAJEMEN PORTOFOLIO
# =====================================================================
st.divider()
st.subheader(f"📝 Kelola Catatan Portofolio ({ticker})")

with st.expander(f"➕ Catat Pembelian Unit Baru ({ticker}) — Hingga 7 Desimal"):
    with st.form("form_tambah_beli"):
        c_tgl, c_hrg, c_jml = st.columns(3)
        in_tgl = c_tgl.date_input("Tanggal Beli", datetime.now(pytz.timezone('Asia/Jakarta')).date())
        in_hrg = c_hrg.number_input("Harga Beli per Unit", min_value=0.0001, value=100.00, format="%.4f")
        in_jml = c_jml.number_input("Jumlah Unit / Fraksi (7 Desimal)", min_value=0.0000001, value=1.0000000, step=0.0001, format="%.7f")

        if st.form_submit_button(f"Simpan ke Daftar {ticker}"):
            baris_baru = pd.DataFrame([{
                'Ticker': ticker,
                'Tanggal_Beli': str(in_tgl),
                'Harga_Beli': float(in_hrg),
                'Jumlah_Unit': float(in_jml)
            }])
            lama = st.session_state.portofolio_aktif
            st.session_state.portofolio_aktif = (
                baris_baru if lama.empty else pd.concat([lama, baris_baru], ignore_index=True)
            )
            st.session_state.pesan = f"Unit {ticker} sebanyak {in_jml:.7f} berhasil ditambahkan!"
            st.rerun()

if 'pesan' in st.session_state:
    st.success(st.session_state.pop('pesan'))

uploaded_csv = st.file_uploader("Muat File CSV Portofolio Anda Sebelumnya:", type=['csv'])
if uploaded_csv is None:
    st.session_state.pop('csv_dimuat', None)
else:
    # Muat hanya sekali per file, agar tambah/hapus tidak tertimpa saat rerun
    sidik = hashlib.md5(uploaded_csv.getvalue()).hexdigest()
    if st.session_state.get('csv_dimuat') != sidik:
        try:
            uploaded_csv.seek(0)
            df_upload = pd.read_csv(uploaded_csv)
            if 'Ticker' not in df_upload.columns:
                df_upload.insert(0, 'Ticker', ticker)
            df_upload = df_upload[kolom_porto].copy()
            df_upload['Ticker'] = df_upload['Ticker'].astype(str).str.upper().str.strip()
            df_upload['Harga_Beli'] = pd.to_numeric(df_upload['Harga_Beli'])
            df_upload['Jumlah_Unit'] = pd.to_numeric(df_upload['Jumlah_Unit'])
            st.session_state.portofolio_aktif = df_upload.reset_index(drop=True)
            st.session_state.csv_dimuat = sidik
            st.rerun()
        except (KeyError, ValueError) as e:
            st.error(f"CSV tidak bisa dibaca. Kolom wajib: Tanggal_Beli, Harga_Beli, Jumlah_Unit. Detail: {e}")

df_hapus_list = st.session_state.portofolio_aktif[st.session_state.portofolio_aktif['Ticker'] == ticker]
if not df_hapus_list.empty:
    with st.expander("🗑️ Hapus / Tandai Unit Sudah Terjual"):
        idx_hapus = st.selectbox(
            "Pilih transaksi yang sudah Anda jual:",
            df_hapus_list.index.tolist(),
            format_func=lambda i: (
                f"Baris {i} | Beli {df_hapus_list.at[i, 'Tanggal_Beli']} | "
                f"{df_hapus_list.at[i, 'Jumlah_Unit']:.7f} unit @{df_hapus_list.at[i, 'Harga_Beli']}"
            )
        )
        if st.button("Hapus Transaksi Terpilih"):
            st.session_state.portofolio_aktif = st.session_state.portofolio_aktif.drop(index=idx_hapus).reset_index(drop=True)
            st.rerun()

if not st.session_state.portofolio_aktif.empty:
    csv_download = st.session_state.portofolio_aktif.to_csv(index=False).encode('utf-8')
    st.download_button(
        label="💾 Simpan / Unduh Semua Data Portofolio (CSV)",
        data=csv_download,
        file_name="portofolio_trading_semua_saham.csv",
        mime="text/csv"
    )
