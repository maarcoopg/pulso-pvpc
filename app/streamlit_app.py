"""Redirección de la antigua web de Streamlit Community Cloud a la web actual (Netlify).

El post de LinkedIn de la v1 enlazaba aquí; la web se rehízo como app React estática.
"""

import streamlit as st

URL = "https://pulso-pvpc.netlify.app"

st.set_page_config(page_title="Pulso PVPC", page_icon="⚡")
st.title("Pulso PVPC se ha mudado")
st.markdown(f"La web del pronóstico del precio de la luz está ahora en **[{URL}]({URL})**.")
st.link_button("Ir a la web nueva", URL, type="primary")
