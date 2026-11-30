import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime
import requests

# Konfigurasi Halaman Web
st.set_page_config(page_title="Asisten Trading MA14 & Non-LIFO", page_icon="📈", layout="wide")

st.title("📈 Asisten Trading Harian: Strategi MA14 & Target +5%")
st.caption("Dashboard pengambilan keputusan Beli (Akumulasi) dan Jual (Non-LIFO) dengan dukungan saham fraksi hingga 7 desimal.")

# --- PANEL PENGATURAN DI SIDEBAR KIRI ---
st.sidebar.header("⚙️ Pengaturan Strategi")
ticker = st.sidebar.text_input("Kode Saham (Yahoo Finance)", value="TSM").upper().strip()
periode = st.sidebar.selectbox("Periode Data Historis", ["6mo", "1y", "2y", "5y"], index=1)

st.sidebar.subheader("Ambang Batas Jarak vs MA14 (%)")
batas_hold = st.sidebar.number_input("Batas Atas HOLD (> %)", value=3.0, step=0.5)
batas_beli_1x = st.sidebar.number_input("Batas Bawah BELI 1x (%)", value=-2.0, step=0.5)
batas_beli_2x = st.sidebar.number_input("Batas Bawah BELI 2x (%)", value=-6.0, step=0.5)
target_jual = st.sidebar.number_input("Target Profit Jual (%)", value=5.0, step=0.5)

# --- FUNGSI AMBIL DATA & PROFIL ---
@st.cache_data(ttl=300)
def ambil_data(kode, period):
    try:
        df = yf.download(kode, period=period, interval="1d", auto_adjust=True)
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        return df
    except Exception:
        return pd.DataFrame()

import requests

@st.cache_data(ttl=86400)
def ambil_profil_perusahaan(kode):
    nama = None
    sektor = "Sektor Tidak Tersedia"
    industri = ""
    mata_uang = "IDR" if kode.endswith(".JK") else "USD"

    # Lapis 1: Coba melalui Yahoo Finance Search API (Paling Andal untuk Saham .JK & Cloud Server)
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

    # Lapis 2: Lengkapi lewat yfinance .info jika masih ada data yang kosong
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


# --- EKSEKUSI DATA UTAMA ---
data = ambil_data(ticker, periode)

if data.empty or len(data) < 15:
    st.error(f"Data untuk kode saham '{ticker}' tidak ditemukan atau kurang dari 15 hari. Pastikan kode benar (contoh: TSM, NVDA, BBCA.JK).")
    st.stop()

nama_perusahaan, sektor_perusahaan, industri_perusahaan, mata_uang = ambil_profil_perusahaan(ticker)
simbol_uang = "Rp " if mata_uang == "IDR" else f"{mata_uang} "

# Hitung MA14 & Persentase
data['MA14'] = data['Close'].rolling(window=14).mean()
data['Persen_vs_MA14'] = ((data['Close'] - data['MA14']) / data['MA14']) * 100

harga_terakhir = float(data['Close'].iloc[-1])
ma14_terakhir = float(data['MA14'].iloc[-1])
persen_terakhir = float(data['Persen_vs_MA14'].iloc[-1])
tgl_terakhir = data.index[-1].strftime('%d %B %Y')

# --- TAMPILAN KEPUTUSAN HARI INI (ACTION CARD) ---
st.subheader(f"🔔 Rekomendasi Aksi Hari Ini ({tgl_terakhir}) — {nama_perusahaan} ({ticker})")

info_sektor_teks = f"🏢 **Sektor:** {sektor_perusahaan}"
if industri_perusahaan:
    info_sektor_teks += f" | **Industri:** {industri_perusahaan}"
st.markdown(info_sektor_teks)

col1, col2, col3 = st.columns(3)
col1.metric("Harga Terakhir (Close)", f"{simbol_uang}{harga_terakhir:,.2f}")
col2.metric("Garis Rata-Rata (MA14)", f"{simbol_uang}{ma14_terakhir:,.2f}")
col3.metric("Jarak Harga vs MA14", f"{persen_terakhir:+.2f}%")

target_harga_baru = harga_terakhir * (1 + target_jual / 100)

if persen_terakhir > batas_hold:
    st.warning(f"⏸️ **KEPUTUSAN BELI: HOLD (Jangan Beli)** — Harga berada di atas +{batas_hold}% dari MA14. Tunggu koreksi atau fokus cek target jual.")
elif batas_beli_1x <= persen_terakhir <= batas_hold:
    st.info(f"🟢 **KEPUTUSAN BELI: BELI 1x (1 Unit Trading)** — Harga berada di zona normal ({batas_beli_1x}% s/d +{batas_hold}%). Pasang target jual di **{simbol_uang}{target_harga_baru:,.2f}** (+{target_jual}%).")
elif batas_beli_2x < persen_terakhir < batas_beli_1x:
    st.success(f"🔥 **KEPUTUSAN BELI: BELI 2x (1 Hold Jangka Panjang + 1 Unit Trading)** — Harga diskon sedang. Target jual unit trading di **{simbol_uang}{target_harga_baru:,.2f}**.")
else:
    st.success(f"💎 **KEPUTUSAN BELI: BELI 3x (2 Hold Jangka Panjang + 1 Unit Trading)** — Harga diskon dalam (<= {batas_beli_2x}%). Target jual unit trading di **{simbol_uang}{target_harga_baru:,.2f}**.")

st.divider()

# --- CEK PORTOFOLIO NYATA ANDA (DUKUNGAN 7 DIGIT FRAKSI) ---
st.subheader(f"💼 Cek Unit Trading {nama_perusahaan} ({ticker}) — Mana yang Boleh Dijual?")

kolom_porto = ['Ticker', 'Tanggal_Beli', 'Harga_Beli', 'Jumlah_Unit']
if 'portofolio_aktif' not in st.session_state:
    st.session_state.portofolio_aktif = pd.DataFrame(columns=kolom_porto)

# Form tambah pembelian manual hingga 7 desimal
with st.expander(f"➕ Catat Pembelian Unit Baru ({ticker}) — Hingga 7 Desimal"):
    with st.form("form_tambah_beli"):
        c_tgl, c_hrg, c_jml = st.columns(3)
        in_tgl = c_tgl.date_input("Tanggal Beli", datetime.today())
        in_hrg = c_hrg.number_input(f"Harga Beli per Unit ({mata_uang})", min_value=0.0001, value=round(harga_terakhir, 2), format="%.2f")
        in_jml = c_jml.number_input(
            "Jumlah Unit / Fraksi (7 Desimal)", 
            min_value=0.0000001, 
            value=1.0000000, 
            step=0.0001000, 
            format="%.7f"
        )
        submit_beli = st.form_submit_button(f"Simpan ke Daftar {ticker}")
        
        if submit_beli:
            baris_baru = pd.DataFrame([{
                'Ticker': ticker,
                'Tanggal_Beli': str(in_tgl),
                'Harga_Beli': float(in_hrg),
                'Jumlah_Unit': float(in_jml)
            }])
            st.session_state.portofolio_aktif = pd.concat([st.session_state.portofolio_aktif, baris_baru], ignore_index=True)
            st.success(f"Unit {ticker} sebanyak {in_jml:.7f} berhasil ditambahkan!")

# Upload file CSV portofolio lama
uploaded_csv = st.file_uploader("Atau Muat File CSV Portofolio Anda Sebelumnya:", type=['csv'])
if uploaded_csv is not None:
    df_upload = pd.read_csv(uploaded_csv)
    if 'Ticker' not in df_upload.columns:
        df_upload.insert(0, 'Ticker', ticker)
    st.session_state.portofolio_aktif = df_upload

# Filter portofolio HANYA untuk kode saham (ticker) yang sedang dibuka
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

    # Sorotan khusus unit yang sudah boleh dijual hari ini
    unit_siap_jual = df_porto_emiten_ini[df_porto_emiten_ini['Profit_Saat_Ini (%)'] >= target_jual]
    if not unit_siap_jual.empty:
        total_unit_jual = unit_siap_jual['Jumlah_Unit'].sum()
        total_cuan_jual = unit_siap_jual['Profit_Nominal'].sum()
        st.success(
            f"🎯 **ADA {len(unit_siap_jual)} TRANSAKSI YANG BOLEH DIJUAL HARI INI!** "
            f"Total **{total_unit_jual:.7f} unit** dengan estimasi profit bersih **{simbol_uang}{total_cuan_jual:,.2f}**."
        )
    else:
        st.info(f"Belum ada unit **{ticker}** yang mencapai target profit +{target_jual}% hari ini.")

    # Tampilkan tabel lengkap dengan format 7 desimal untuk Jumlah_Unit
    st.dataframe(df_porto_emiten_ini.style.format({
        'Harga_Beli': f'{simbol_uang}{{:,.2f}}',
        'Jumlah_Unit': '{:,.7f}',
        'Target_Jual': f'{simbol_uang}{{:,.2f}}',
        'Total_Modal': f'{simbol_uang}{{:,.2f}}',
        'Profit_Nominal': f'{simbol_uang}{{:,.2f}}',
        'Profit_Saat_Ini (%)': '{:+.2f}%'
    }), use_container_width=True)

    # Fitur hapus baris jika unit sudah Anda jual di aplikasi sekuritas
    with st.expander("🗑️ Hapus / Tandai Unit Sudah Terjual"):
        opsi_hapus = [
            f"Baris {idx} | Beli {row['Tanggal_Beli']} | {row['Jumlah_Unit']:.7f} unit @{row['Harga_Beli']}"
            for idx, row in df_porto_emiten_ini.iterrows()
        ]
        pilihan_hapus = st.selectbox("Pilih transaksi yang sudah Anda jual di broker:", opsi_hapus)
        if st.button("Hapus Transaksi Terpilih"):
            idx_hapus = int(pilihan_hapus.split(" | ").replace("Baris ", ""))
            st.session_state.portofolio_aktif = st.session_state.portofolio_aktif.drop(index=idx_hapus).reset_index(drop=True)
            st.rerun()
else:
    st.info(f"Belum ada catatan transaksi aktif untuk saham **{ticker}**.")

# Tombol simpan CSV gabungan
if not st.session_state.portofolio_aktif.empty:
    csv_download = st.session_state.portofolio_aktif.to_csv(index=False).encode('utf-8')
    st.download_button(
        label="💾 Simpan / Unduh Semua Data Portofolio (CSV)",
        data=csv_download,
        file_name="portofolio_trading_semua_saham.csv",
        mime="text/csv"
    )

st.divider()

# --- GRAFIK HARGA VS MA14 ---
st.subheader(f"📊 Grafik Pergerakan Harga {nama_perusahaan} ({ticker}) vs MA14")
st.line_chart(data[['Close', 'MA14']].dropna())

