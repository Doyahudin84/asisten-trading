import streamlit as st
import streamlit.components.v1 as components
import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime
import pytz
import requests
import time

# Konfigurasi Halaman Web
st.set_page_config(page_title="Asisten Trading MA14 & Non-LIFO", page_icon="📈", layout="wide")
st.title("📈 Asisten Trading Harian: Strategi MA14 & Target +5%")
st.caption("Dashboard pengambilan keputusan Beli (Akumulasi) dan Jual (Non-LIFO) dengan auto-refresh live, alarm suara target jual, & fraksi 7 desimal.")

# --- FUNGSI PEMUTAR SUARA NOTIFIKASI (WEB AUDIO API) ---
def bunyikan_alarm_cuan():
    timestamp_unik = int(time.time() * 1000)
    html_audio = f"""
    <script>
    // Timestamp {timestamp_unik} agar script selalu dieksekusi ulang setiap refresh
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

            // Nada lonceng sukses (E5 -> B5)
            mainkanNada(659.25, 0.0, 0.4);
            mainkanNada(987.77, 0.18, 0.6);
        }} catch (e) {{
            console.log("Audio menunggu interaksi user di halaman:", e);
        }}
    }})();
    </script>
    """
    components.html(html_audio, height=0, width=0)

# --- PANEL PENGATURAN DI SIDEBAR KIRI ---
st.sidebar.header("⚙️ Pengaturan Strategi")
ticker = st.sidebar.text_input("Kode Saham (Yahoo Finance)", value="TSM").upper().strip()
periode = st.sidebar.selectbox("Periode Data Historis", ["6mo", "1y", "2y", "5y"], index=1)

# Pengaturan Auto-Refresh & Alarm Suara
auto_refresh = st.sidebar.checkbox("🔄 Auto-Refresh (Setiap 60 Detik)", value=True)
interval_refresh = "60s" if auto_refresh else None

suara_aktif = st.sidebar.checkbox("🔔 Aktifkan Alarm Suara Target Jual", value=True)
if st.sidebar.button("🔊 Tes Bunyi Alarm"):
    bunyikan_alarm_cuan()
    st.sidebar.caption("✅ Nada alarm diputar (klik area halaman jika browser memblokir autoplay).")

st.sidebar.subheader("Ambang Batas Jarak vs MA14 (%)")
batas_hold = st.sidebar.number_input("Batas Atas HOLD (> %)", value=3.0, step=0.5)
batas_beli_1x = st.sidebar.number_input("Batas Bawah BELI 1x (%)", value=-2.0, step=0.5)
batas_beli_2x = st.sidebar.number_input("Batas Bawah BELI 2x (%)", value=-6.0, step=0.5)
target_jual = st.sidebar.number_input("Target Profit Jual (%)", value=5.0, step=0.5)

# --- FUNGSI AMBIL DATA ---
@st.cache_data(ttl=300)
def ambil_data(kode, period):
    try:
        df = yf.download(kode, period=period, interval="1d", auto_adjust=True, progress=False)
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        return df
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=55)
def ambil_harga_live(kode, fallback_close):
    try:
        df_live = yf.download(kode, period="1d", interval="1m", progress=False)
        if isinstance(df_live.columns, pd.MultiIndex):
            df_live.columns = df_live.columns.get_level_values(0)
        if not df_live.empty:
            harga_now = float(df_live['Close'].iloc[-1])
            wib = pytz.timezone('Asia/Jakarta')
            waktu_idx = df_live.index[-1]
            if waktu_idx.tzinfo is None:
                waktu_idx = pytz.utc.localize(waktu_idx)
            waktu_wib = waktu_idx.astimezone(wib)
            return harga_now, waktu_wib, True
    except Exception:
        pass
    return fallback_close, None, False

@st.cache_data(ttl=86400)
def ambil_profil_perusahaan(kode):
    nama = None
    sektor = "Sektor Tidak Tersedia"
    industri = ""
    mata_uang = "IDR" if kode.endswith(".JK") else "USD"

    try:
        url = f"https://yahoo.com{kode}"
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
        res = requests.get(url, headers=headers, timeout=5).json()
        if 'quotes' in res and len(res['quotes']) > 0:
            for q in res['quotes']:
                if q.get('symbol', '').upper() == kode.upper():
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

# Inisialisasi Session State Portofolio
kolom_porto = ['Ticker', 'Tanggal_Beli', 'Harga_Beli', 'Jumlah_Unit']
if 'portofolio_aktif' not in st.session_state:
    st.session_state.portofolio_aktif = pd.DataFrame(columns=kolom_porto)

# --- BAGIAN UTAMA DENGAN AUTO-REFRESH ---
@st.fragment(run_every=interval_refresh)
def tampilkan_dashboard_live():
    data = ambil_data(ticker, periode).copy()

    if data.empty or len(data) < 15:
        st.error(f"Data untuk kode saham '{ticker}' tidak ditemukan atau kurang dari 15 hari.")
        return

    nama_perusahaan, sektor_perusahaan, industri_perusahaan, mata_uang = ambil_profil_perusahaan(ticker)
    simbol_uang = "Rp " if mata_uang == "IDR" else f"{mata_uang} "

    close_historis = float(data['Close'].iloc[-1])
    harga_terakhir, waktu_live_wib, is_live = ambil_harga_live(ticker, close_historis)

    # Sinkronisasi baris hari ini agar MA14 menghitung 13 hari sebelumnya + harga update hari ini
    if is_live and waktu_live_wib is not None:
        tgl_live_str = waktu_live_wib.strftime('%Y-%m-%d')
        tgl_terakhir_df = data.index[-1].strftime('%Y-%m-%d')
        if tgl_live_str == tgl_terakhir_df:
            data.iloc[-1, data.columns.get_loc('Close')] = harga_terakhir
        else:
            baris_hari_ini = pd.DataFrame({'Close': [harga_terakhir]}, index=[pd.to_datetime(tgl_live_str)])
            data = pd.concat([data, baris_hari_ini])

    # Hitung ulang MA14 & Persentase
    data['MA14'] = data['Close'].rolling(window=14).mean()
    data['Persen_vs_MA14'] = ((data['Close'] - data['MA14']) / data['MA14']) * 100

    ma14_terakhir = float(data['MA14'].iloc[-1])
    persen_terakhir = float(data['Persen_vs_MA14'].iloc[-1])

    if is_live and waktu_live_wib is not None:
        tgl_tampil = waktu_live_wib.strftime('%d %B %Y %H:%M WIB')
        label_harga = "Harga Update (Live)"
    else:
        tgl_tampil = data.index[-1].strftime('%d %B %Y')
        label_harga = "Harga Terakhir (Close)"

    # --- TAMPILAN KEPUTUSAN HARI INI ---
    st.subheader(f"🔔 Rekomendasi Aksi ({tgl_tampil}) — {nama_perusahaan} ({ticker})")
    info_sektor_teks = f"🏢 **Sektor:** {sektor_perusahaan}"
    if industri_perusahaan:
        info_sektor_teks += f" | **Industri:** {industri_perusahaan}"
    st.markdown(info_sektor_teks)

    col1, col2, col3 = st.columns(3)
    col1.metric(label_harga, f"{simbol_uang}{harga_terakhir:,.2f}")
    col2.metric("Garis Rata-Rata (MA14)", f"{simbol_uang}{ma14_terakhir:,.2f}")
    col3.metric("Jarak Harga vs MA14", f"{persen_terakhir:+.2f}%")

    target_harga_baru = harga_terakhir * (1 + target_jual / 100)

    if persen_terakhir > batas_hold:
        st.warning(f"⏸️ **KEPUTUSAN BELI: HOLD (Jangan Beli)** — Harga di atas +{batas_hold}% dari MA14. Tunggu koreksi.")
    elif batas_beli_1x <= persen_terakhir <= batas_hold:
        st.info(f"🟢 **KEPUTUSAN BELI: BELI 1x (1 Unit Trading)** — Zona normal ({batas_beli_1x}% s/d +{batas_hold}%). Target jual: **{simbol_uang}{target_harga_baru:,.2f}** (+{target_jual}%).")
    elif batas_beli_2x < persen_terakhir < batas_beli_1x:
        st.success(f"🔥 **KEPUTUSAN BELI: BELI 2x (1 Hold + 1 Unit Trading)** — Diskon sedang. Target jual unit trading: **{simbol_uang}{target_harga_baru:,.2f}**.")
    else:
        st.success(f"💎 **KEPUTUSAN BELI: BELI 3x (2 Hold + 1 Unit Trading)** — Diskon dalam (<= {batas_beli_2x}%). Target jual unit trading: **{simbol_uang}{target_harga_baru:,.2f}**.")

    st.divider()

    # --- MONITOR PROFIT PORTOFOLIO REAL-TIME ---
    st.subheader(f"💼 Monitor Unit Trading {nama_perusahaan} ({ticker})")

    df_porto_emiten_ini = st.session_state.portofolio_aktif[
        st.session_state.portofolio_aktif['Ticker'] == ticker
    ].copy()

    if not df_porto_emiten_ini.empty:
        df_porto_emiten_ini['Target_Jual'] = df_porto_emiten_ini['Harga_Beli'] * (1 + target_jual / 100)
        df_porto_emiten_ini['Total_Modal'] = df_porto_emiten_ini['Harga_Beli'] * df_porto_emiten_ini['Jumlah_Unit']
        df_porto_emiten_ini['Profit_Nominal'] = (harga_terakhir - df_porto_emiten_ini['Harga_Beli']) * df_porto_emiten_ini['Jumlah_Unit']
        df_porto_emiten_ini['Profit_Saat_Ini (%)'] = ((harga_terakhir - df_porto_emiten_ini['Harga_Beli']) / df_porto_emiten_ini['Harga_Beli']) * 100
df_porto_emiten_ini['Status_Aksi'] = np.where(
df_porto_emiten_ini['Profit_Saat_Ini (%)'] >= target_jual,
"🚨 SIAP JUAL SEKARANG!",
"⏳ Tahan (Belum Capai Target)"
)
unit_siap_jual = df_porto_emiten_ini[df_porto_emiten_ini['Profit_Saat_Ini (%)'] >= target_jual]
if not unit_siap_jual.empty:
total_unit_jual = unit_siap_jual['Jumlah_Unit'].sum()
total_cuan_jual = unit_siap_jual['Profit_Nominal'].sum()
st.success(
f"🎯 ADA {len(unit_siap_jual)} TRANSAKSI YANG BOLEH DIJUAL SEKARANG! "
f"Total {total_unit_jual:.7f} unit dengan estimasi profit {simbol_uang}{total_cuan_jual:,.2f}."
)
# Picu alarm suara jika diaktifkan
if suara_aktif:
bunyikan_alarm_cuan()
else:
st.info(f"Belum ada unit {ticker} yang mencapai target profit +{target_jual}% saat ini.")
st.dataframe(df_porto_emiten_ini.style.format({
'Harga_Beli': f'{simbol_uang}{{:,.2f}}',
'Jumlah_Unit': '{:,.7f}',
'Target_Jual': f'{simbol_uang}{{:,.2f}}',
'Total_Modal': f'{simbol_uang}{{:,.2f}}',
'Profit_Nominal': f'{simbol_uang}{{:,.2f}}',
'Profit_Saat_Ini (%)': '{:+.2f}%'
}), use_container_width=True)
else:
st.info(f"Belum ada catatan transaksi aktif untuk saham {ticker}.")
st.divider()
st.subheader(f"📊 Grafik Pergerakan Harga {nama_perusahaan} ({ticker}) vs MA14")
st.line_chart(data[['Close', 'MA14']].dropna())

Jalankan bagian yang auto-refresh

tampilkan_dashboard_live()

--- INPUT & MANAJEMEN PORTOFOLIO ---

st.divider()
st.subheader(f"📝 Kelola Catatan Portofolio ({ticker})")
with st.expander(f"➕ Catat Pembelian Unit Baru ({ticker}) — Hingga 7 Desimal"):
with st.form("form_tambah_beli"):
c_tgl, c_hrg, c_jml = st.columns(3)
in_tgl = c_tgl.date_input("Tanggal Beli", datetime.today())
in_hrg = c_hrg.number_input("Harga Beli per Unit", min_value=0.0001, value=100.00, format="%.2f")
in_jml = c_jml.number_input("Jumlah Unit / Fraksi (7 Desimal)", min_value=0.0000001, value=1.0000000, step=0.0001000, format="%.7f")
if st.form_submit_button(f"Simpan ke Daftar {ticker}"):
baris_baru = pd.DataFrame([{
'Ticker': ticker,
'Tanggal_Beli': str(in_tgl),
'Harga_Beli': float(in_hrg),
'Jumlah_Unit': float(in_jml)
}])
st.session_state.portofolio_aktif = pd.concat([st.session_state.portofolio_aktif, baris_baru], ignore_index=True)
st.success(f"Unit {ticker} sebanyak {in_jml:.7f} berhasil ditambahkan!")
st.rerun()
uploaded_csv = st.file_uploader("Muat File CSV Portofolio Anda Sebelumnya:", type=['csv'])
if uploaded_csv is not None:
df_upload = pd.read_csv(uploaded_csv)
if 'Ticker' not in df_upload.columns:
df_upload.insert(0, 'Ticker', ticker)
st.session_state.portofolio_aktif = df_upload
df_hapus_list = st.session_state.portofolio_aktif[st.session_state.portofolio_aktif['Ticker'] == ticker]
if not df_hapus_list.empty:
with st.expander("🗑️ Hapus / Tandai Unit Sudah Terjual"):
opsi_hapus = [
f"Baris {idx} | Beli {row['Tanggal_Beli']} | {row['Jumlah_Unit']:.7f} unit @{row['Harga_Beli']}"
for idx, row in df_hapus_list.iterrows()
]
pilihan_hapus = st.selectbox("Pilih transaksi yang sudah Anda jual:", opsi_hapus)
if st.button("Hapus Transaksi Terpilih"):
idx_hapus = int(pilihan_hapus.split(" | ").replace("Baris ", ""))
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
