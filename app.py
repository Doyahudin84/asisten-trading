import streamlit as st

# Konfigurasi halaman utama
st.set_page_config(
    page_title="Asisten Trading & Portfolio Hub",
    page_icon="📈",
    layout="wide"
)

# Definisi halaman-halaman dari file yang sudah ada di repo Anda
page_portfolio = st.Page(
    "mos.py",
    title="Portfolio & MoS Tracker",
    icon="📊",
    default=True
)

page_app1 = st.Page(
    "app1.py",
    title="Asisten Trading 1",
    icon="💹"
)

page_sinyal = st.Page(
    "appsinyal.py",
    title="Sinyal Trading",
    icon="📡"
)

# Menjalankan sistem navigasi multi-halaman
pg = st.navigation({
    "Menu Utama": [page_portfolio, page_app1, page_sinyal]
})

pg.run()
