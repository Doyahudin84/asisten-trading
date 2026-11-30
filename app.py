import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime

# Konfigurasi Halaman Web
st.set_page_config(page_title="Asisten Trading MA14 & Non-LIFO", page_icon="📈", layout="wide")

st.title("📈 Asisten Trading Harian: Strategi MA14 & Target +5%")
st.caption("Dashboard pengambilan keputusan Beli (Akumulasi) dan Jual (Non-LIFO) berbasis jarak harga terhadap MA14.")

# --- PANEL PENGATURAN DI SIDEBAR KIRI ---
st.sidebar.header("⚙️ Pengaturan Strategi")
ticker = st.sidebar.text_input("Kode Saham (Yahoo Finance)", value="TSM").upper().strip()
periode = st.sidebar.selectbox("Periode Data Historis", ["6mo", "1y", "2y", "5y"], index=1)

st.sidebar.subheader("Ambang Batas Jarak vs MA14 (%)")
batas_hold = st.sidebar.number_input("Batas Atas HOLD (> %)", value=3.0, step=0.5)
batas_beli_1x = st.sidebar.number_input("Batas Bawah BELI 1x (%)", value=-2.0, step=0.5)
batas_beli_2x = st.sidebar.number_input("Batas Bawah BELI 2x (%)", value=-6.0, step=0.5)
target_jual = st.sidebar.number_input("Target Profit Jual (%)", value=5.0, step=0.5)

# --- AMBIL DATA HISTORIS & PROFIL PERUSAHAAN ---
@st.cache_data(ttl=300) # Cache harga selama 5 menit
def ambil_data(kode, period):
    df = yf.download(kode, period=period, interval="1d", auto_adjust=True)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df

@st.cache_data(ttl=86400) # Cache profil perusahaan selama 24 jam
def ambil_profil_perusahaan(kode):
    try:
        info = yf.Ticker(kode).info
        nama = info.get('longName') or info.get('shortName') or kode
        sektor = info.get('sector') or "Sektor Tidak Tersedia"
        industri = info.get('industry') or ""
        mata_uang = info.get('currency') or ("IDR" if kode.endswith(".JK") else "USD")
        return nama, sektor, industri, mata_uang
    except Exception:
        mata_uang = "IDR" if kode.endswith(".JK") else "USD"
        return kode, "Sektor Tidak Tersedia", "", mata_uang

try:
    data = ambil_data(ticker, periode)
    
    if data.empty or len(data) < 15:
        st.error(f"Data untuk kode saham '{ticker}' tidak ditemukan atau kurang dari 15 hari. Pastikan kode benar (contoh: TSM, NVDA, BBCA.JK).")
        st.stop()

    # Ambil nama perusahaan, sektor, industri, dan mata uang
    nama_perusahaan, sektor_perusahaan, industri_perusahaan, mata_uang = ambil_profil_perusahaan(ticker)
    simbol_uang = "Rp " if mata_uang == "IDR" else f"{mata_uang} "

    # Hitung MA14 & Persentase
    data['MA14'] = data['Close'].rolling(window=14).mean()
    data['Persen_vs_MA14'] = ((data['Close'] - data['MA14']) / data['MA14']) * 100

    # Ambil data hari terakhir (terkini)
    harga_terakhir = float(data['Close'].iloc[-1])
    ma14_terakhir = float(data['MA14'].iloc[-1])
    persen_terakhir = float(data['Persen_vs_MA14'].iloc[-1])
    tgl_terakhir = data.index[-1].strftime('%d %B %Y')

    # --- TAMPILAN KEPUTUSAN HARI INI (ACTION CARD) ---
    st.subheader(f"🔔 Rekomendasi Aksi Hari Ini ({tgl_terakhir}) — {nama_perusahaan} ({ticker})")
    
    # Tampilkan badge informasi Sektor & Industri
    info_sektor_teks = f"🏢 **Sektor:** {sektor_perusahaan}"
    if industri_perusahaan:
        info_sektor_teks += f" | **Industri:** {industri_perusahaan}"
    st.markdown(info_sektor_teks)
    
    col1, col2, col3 = st.columns(3)
    col1.metric("Harga Terakhir (Close)", f"{simbol_uang}{harga_terakhir:,.2f}")
    col2.metric("Garis Rata-Rata (MA14)", f"{simbol_uang}{ma14_terakhir:,.2f}")
    col3.metric("Jarak Harga vs MA14", f"{persen_terakhir:+.2f}%")

    # Penentuan Sinyal Beli Hari Ini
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

    # --- CEK PORTOFOLIO NYATA ANDA (FITUR JUAL NON-LIFO) ---
    st.subheader(f"💼 Cek Unit Trading {nama_perusahaan} Anda (Kapan Harus Jual?)")
    st.write("Unggah file CSV portofolio Anda atau tambahkan catatan harga beli unit trading yang sedang Anda pegang untuk mengecek mana yang sudah siap dijual hari ini:")

    if 'portofolio_aktif' not in st.session_state:
        st.session_state.portofolio_aktif = pd.DataFrame(columns=['Tanggal_Beli', 'Harga_Beli', 'Jumlah_Unit'])

    # Form tambah pembelian manual
    with st.expander("➕ Catat Pembelian Unit Trading Baru"):
        with st.form("form_tambah_beli"):
            c_tgl, c_hrg, c_jml = st.columns(3)
            in_tgl = c_tgl.date_input("Tanggal Beli", datetime.today())
            in_hrg = c_hrg.number_input(f"Harga Beli ({mata_uang})", min_value=0.01, value=round(harga_terakhir, 2))
            in_jml = c_jml.number_input("Jumlah Unit / Lot", min_value=1, value=1)
            submit_beli = st.form_submit_button("Simpan ke Daftar Pantau")
            
            if submit_beli:
                baris_baru = pd.DataFrame([{'Tanggal_Beli': str(in_tgl), 'Harga_Beli': in_hrg, 'Jumlah_Unit': in_jml}])
                st.session_state.portofolio_aktif = pd.concat([st.session_state.portofolio_aktif, baris_baru], ignore_index=True)
                st.success("Unit berhasil ditambahkan!")

    # Upload file CSV portofolio lama jika ada
    uploaded_csv = st.file_uploader("Atau Muat File CSV Portofolio Anda Sebelumnya:", type=['csv'])
    if uploaded_csv is not None:
        st.session_state.portofolio_aktif = pd.read_csv(uploaded_csv)

    # Evaluasi setiap unit yang dimiliki terhadap harga hari ini
    if not st.session_state.portofolio_aktif.empty:
        df_cek = st.session_state.portofolio_aktif.copy()
        df_cek['Target_Jual'] = df_cek['Harga_Beli'] * (1 + target_jual / 100)
        df_cek['Profit_Saat_Ini (%)'] = ((harga_terakhir - df_cek['Harga_Beli']) / df_cek['Harga_Beli']) * 100
        df_cek['Status_Aksi'] = np.where(
            df_cek['Profit_Saat_Ini (%)'] >= target_jual,
            "🚨 SIAP JUAL SEKARANG (Target Tercapai!)",
            "⏳ Tahan (Belum Capai Target)"
        )
        
        st.dataframe(df_cek.style.format({
            'Harga_Beli': f'{simbol_uang}{{:,.2f}}',
            'Target_Jual': f'{simbol_uang}{{:,.2f}}',
            'Profit_Saat_Ini (%)': '{:+.2f}%'
        }), use_container_width=True)

        csv_download = st.session_state.portofolio_aktif.to_csv(index=False).encode('utf-8')
        st.download_button(
            label="💾 Simpan / Unduh Data Portofolio (CSV)",
            data=csv_download,
            file_name=f"portofolio_aktif_{ticker}.csv",
            mime="text/csv"
        )
    else:
        st.caption("Belum ada catatan unit trading aktif yang dimasukkan.")

    st.divider()

    # --- GRAFIK HARGA VS MA14 ---
    st.subheader(f"📊 Grafik Pergerakan Harga {nama_perusahaan} ({ticker}) vs MA14")
    st.line_chart(data[['Close', 'MA14']].dropna())

except Exception as e:
    st.error(f"Terjadi kesalahan teknis: {e}")
