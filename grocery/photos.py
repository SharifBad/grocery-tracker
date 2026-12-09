"""Receipt files from the uploader, prepared for Gemini automatically.

There is no manual turning or cropping (it barely changed token use). Each photo is turned
upright from its EXIF data, cropped to the receipt (imaging.detect_receipt_box, which falls back
to almost the whole picture), made grey and shrunk (imaging.prepare_for_gemini) once, when it
is uploaded. PDFs are sent as they are.

The prepared files live in st.session_state["photo"], not in the file uploader, so they survive
switching pages (Streamlit forgets the state of any widget that isn't on screen).

st.session_state["photo"] = {"files": [file, ...], "in_uploader": bool}
file = {"file_id", "name", "data": bytes for Gemini, "mime"}
"""
import streamlit as st

from grocery import imaging
from grocery.config import MAX_RECEIPTS_AT_ONCE

STATE = "photo"


def _state():
    return st.session_state.get(STATE)


def has_photo():
    return bool(_state() and _state()["files"])


def clear_photo():
    st.session_state.pop(STATE, None)


def is_pdf(file):
    return file["mime"] == "application/pdf"


def files():
    """[(bytes, mime, name), ...] ready for Gemini, in upload order."""
    return [(f["data"], f["mime"], f["name"]) for f in (_state() or {"files": []})["files"]]


def _load(uploaded):
    entry = {"file_id": uploaded.file_id, "name": uploaded.name}
    if uploaded.type == "application/pdf" or uploaded.name.lower().endswith(".pdf"):
        return {**entry, "data": uploaded.getvalue(), "mime": "application/pdf"}
    img = imaging.load_photo(uploaded.getvalue(), imaging.WORKING_SHORT_SIDE)  # may raise UnusableImage
    return {**entry, "data": imaging.prepare_for_gemini(img, imaging.detect_receipt_box(img)), "mime": "image/jpeg"}


def sync_upload(uploaded, page_changed=False):
    """Bring state in line with the uploader: prepare new files, drop removed ones.

    `uploaded` is the uploader's list of files. Returns messages to show (unusable files, too many).
    """
    uploaded = list(uploaded or [])
    state = _state()
    if not uploaded:
        if state and page_changed:
            state["in_uploader"] = False  # back from another page: the uploader starts empty, keep the files
        elif state and state.get("in_uploader"):
            clear_photo()  # the uploader held them on the previous run, so they were removed with ✕
        return []

    messages = []
    if len(uploaded) > MAX_RECEIPTS_AT_ONCE:
        messages.append(f"Only the first {MAX_RECEIPTS_AT_ONCE} files are used.")
        uploaded = uploaded[:MAX_RECEIPTS_AT_ONCE]
    known = {f["file_id"]: f for f in (state["files"] if state else [])}
    loaded = []
    for file in uploaded:
        if file.file_id in known:
            loaded.append(known[file.file_id])
            continue
        try:
            loaded.append(_load(file))
        except imaging.UnusableImage as e:
            messages.append(f"{file.name}: {e}")
    if loaded:
        st.session_state[STATE] = {"files": loaded, "in_uploader": True}
    else:
        clear_photo()
    return messages
