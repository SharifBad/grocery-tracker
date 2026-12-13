"""Printable QR code that opens the app."""
import io
from urllib.parse import urlsplit

import qrcode
import streamlit as st

from grocery.ui import crisp_image


def app_address():
    """APP_URL from the secrets if set, else the address this page was opened at (scheme and host only)."""
    if url := st.secrets.get("APP_URL"):
        return url
    parts = urlsplit(st.context.url or "")
    return f"{parts.scheme}://{parts.netloc}/" if parts.netloc else ""


st.title("📱 Fridge QR code")
app_url = st.text_input("App URL", app_address())
if app_url:
    buf = io.BytesIO()
    qrcode.make(app_url, box_size=20).save(buf, format="PNG")  # ~800 px: sharp at 3x, crisp when printed
    crisp_image(buf.getvalue(), 250, caption="Print & stick on your fridge!", alt="QR code")
