"""Upload step via AppTest: photos are prepared automatically; one receipt in parts, or separate receipts."""
import datetime
import io

import pytest
from helpers import button, make_app, no_exc
from PIL import Image
from receipts import render_receipt, simulate_photo

from grocery import extract
from grocery.extract import ExtractionError


@pytest.fixture
def gemini(monkeypatch):
    """Fake extract_receipt. Returns the list of calls, each the list of (data, mime) it was sent.

    A call whose first file is b"%PDF-bad" fails like an unreadable receipt. Other markers:
    b"%PDF-nodate" (no date found), b"%PDF-off" (items don't add up), b"%PDF-same" (always the same receipt).
    """
    calls = []

    def fake(data, mime=None, on_progress=None):
        parts = list(data) if isinstance(data, list) else [(data, mime)]
        calls.append(parts)
        first = parts[0][0]
        if first == b"%PDF-bad":
            raise ExtractionError("Gemini couldn't find a receipt in that file.")
        n = len(calls)
        if first == b"%PDF-same":
            return {"date": datetime.date(2026, 11, 20), "date_guessed": False, "store": "Lidl", "total": 9.99,
                    "items": [{"name": "Käse", "category": "Dairy", "price": 9.99, "quantity": 1}], "tokens": 1000}
        return {"date": datetime.date(2026, 11, n), "date_guessed": first == b"%PDF-nodate", "store": f"Shop {n}",
                "total": float(n) + (1 if first == b"%PDF-off" else 0),
                "items": [{"name": f"Item read #{n}", "category": "Dairy", "price": float(n), "quantity": 1}],
                "tokens": 1000}

    monkeypatch.setattr(extract, "extract_receipt", fake)
    return calls


@pytest.fixture(scope="module")
def photo():
    receipt, _ = render_receipt()
    return simulate_photo(receipt)


def separate(at, on=True):
    return next(t for t in at.toggle if "Separate receipts" in t.label).set_value(on).run()


def test_photo_is_prepared_automatically_and_read(store, gemini, photo):
    at = no_exc(make_app(user="Bibi").run())
    assert button(at, "Read receipt").disabled
    at.file_uploader[0].set_value([("receipt.jpg", photo, "image/jpeg")]).run()
    no_exc(at)
    assert not at.slider and not [b for b in at.button if "Left" in b.label or "Right" in b.label], "no manual adjusting"
    assert any("What Gemini will see (1 file)" in e.label for e in at.expander)

    button(at, "Read receipt").click().run()
    no_exc(at)
    (sent,) = gemini[-1]
    image = Image.open(io.BytesIO(sent[0]))
    assert sent[1] == "image/jpeg" and min(image.size) == 700 and image.mode == "L", "cropped, grey, shrunk"
    original = Image.open(io.BytesIO(photo))
    assert image.height / image.width > original.height / original.width, "cropped to the receipt (narrower than the photo)"
    draft = at.session_state["draft"]
    assert draft["items"][0]["name"] == "Item read #1" and draft["batch"] is None and "tokens" not in draft

    button(at, "Read again").click().run()  # straight from the review step, same files
    no_exc(at)
    assert gemini[-1] == gemini[-2] and at.session_state["draft"]["items"][0]["name"] == "Item read #2"

    button(at, "Save receipt").click().run()
    no_exc(at)
    assert len(store) == 1 and "draft" not in at.session_state and "photo" not in at.session_state
    assert not at.file_uploader[0].value


def test_files_survive_a_visit_to_another_page(store, gemini, photo):
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value([("receipt.jpg", photo, "image/jpeg")]).run()
    at.switch_page("views/dashboard.py").run()
    at.switch_page("views/upload.py").run()
    no_exc(at)
    assert any("files you added earlier" in c.value for c in at.caption)
    button(at, "Read receipt").click().run()
    assert len(gemini) == 1


def test_removing_the_file_forgets_the_photo(store, gemini, photo):
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value([("receipt.jpg", photo, "image/jpeg")]).run()
    assert "photo" in at.session_state
    at.file_uploader[0].set_value([]).run()
    no_exc(at)
    assert "photo" not in at.session_state and button(at, "Read receipt").disabled


def test_pdf_is_sent_as_is(store, gemini):
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value([("e-receipt.pdf", b"%PDF-1.4 fake", "application/pdf")]).run()
    no_exc(at)
    button(at, "Read receipt").click().run()
    assert gemini[-1] == [(b"%PDF-1.4 fake", "application/pdf")]


def test_broken_image_is_explained(store, gemini):
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value([("broken.jpg", b"not an image", "image/jpeg")]).run()
    no_exc(at)
    assert any("broken.jpg: Couldn't open that image" in w.value for w in at.warning)
    assert button(at, "Read receipt").disabled


def test_unreadable_single_receipt_keeps_the_file_to_try_again(store, gemini):
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value([("bad.pdf", b"%PDF-bad", "application/pdf")]).run()
    button(at, "Read receipt").click().run()
    no_exc(at)
    assert any("couldn't find a receipt" in e.value for e in at.error)
    assert "draft" not in at.session_state and "photo" in at.session_state


# --- One long receipt in parts (the default) ---

def test_long_receipt_in_two_photos_is_read_in_one_call(store, gemini, photo):
    receipt, _ = render_receipt(seed=3)
    second = simulate_photo(receipt, seed=3)
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value([("top.jpg", photo, "image/jpeg"), ("bottom.jpg", second, "image/jpeg")]).run()
    no_exc(at)
    assert next(t for t in at.toggle if "Separate receipts" in t.label).value is False, "one receipt by default"
    button(at, "Read receipt").click().run()
    no_exc(at)
    assert len(gemini) == 1 and len(gemini[0]) == 2 and all(m == "image/jpeg" for _, m in gemini[0])
    assert len(at.session_state["draft"]["files"]) == 2 and not at.session_state["queue"]


def test_too_many_photos_for_one_receipt_points_to_separate_receipts(store, gemini, photo):
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value([(f"p{i}.jpg", photo, "image/jpeg") for i in range(4)]).run()
    no_exc(at)
    assert any("up to 3 photos" in e.value and "Separate receipts" in e.value for e in at.error)
    assert button(at, "Read receipt").disabled
    separate(at)
    assert not at.error and not button(at, "Read 4 receipts").disabled


def test_pdf_with_other_files_needs_separate_receipts(store, gemini, photo):
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value([("a.pdf", b"%PDF-1.4 a", "application/pdf"), ("b.jpg", photo, "image/jpeg")]).run()
    assert any("A PDF is read on its own" in e.value for e in at.error) and button(at, "Read receipt").disabled
    separate(at)
    assert not at.error


# --- Separate receipts: each file read on its own, then checked one after another ---

def test_separate_receipts_are_read_one_by_one_and_saved_in_turn(store, gemini, photo):
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value([("mon.jpg", photo, "image/jpeg"), ("tue.pdf", b"%PDF-1.4 t", "application/pdf"),
                                   ("wed.jpg", photo, "image/jpeg")]).run()
    separate(at)
    button(at, "Read 3 receipts").click().run()
    no_exc(at)
    assert [len(call) for call in gemini] == [1, 1, 1], "one Gemini read per receipt"
    assert at.subheader[0].value.startswith("Receipt 1 of 3")
    assert at.session_state["draft"]["store"] == "Shop 1" and len(at.session_state["queue"]) == 2

    button(at, "Save receipt").click().run()
    no_exc(at)
    assert any("Next: receipt 2 of 3" in s.value for s in at.success)
    assert at.subheader[0].value.startswith("Receipt 2 of 3") and at.session_state["draft"]["store"] == "Shop 2"

    button(at, "Skip").click().run()  # don't save Tuesday's
    no_exc(at)
    assert at.subheader[0].value.startswith("Receipt 3 of 3")
    assert not [b for b in at.button if "Skip" in b.label], "last one: Discard, not Skip"
    button(at, "Save receipt").click().run()
    no_exc(at)
    assert sorted(r["store"] for r in store.values()) == ["Shop 1", "Shop 3"]
    assert "draft" not in at.session_state and not at.session_state.get("queue")
    assert not at.file_uploader[0].value and button(at, "Read receipt").disabled, "back to an empty upload step"


def test_each_separate_receipt_keeps_its_own_choices_and_read_again(store, gemini, photo):
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value([("a.pdf", b"%PDF-1.4 a", "application/pdf"), ("b.pdf", b"%PDF-1.4 b", "application/pdf")]).run()
    separate(at)
    button(at, "Read 2 receipts").click().run()
    next(t for t in at.toggle if "I paid for this" in t.label).set_value(False).run()
    button(at, "Read again").click().run()
    no_exc(at)
    assert gemini[-1] == [(b"%PDF-1.4 a", "application/pdf")], "read again uses this receipt's own file"
    assert at.session_state["draft"]["paid_by"] == "Dad" and at.subheader[0].value.startswith("Receipt 1 of 2")
    button(at, "Save receipt").click().run()
    assert next(t for t in at.toggle if "I paid for this" in t.label).value is True, "the next receipt starts fresh"
    assert len(store) == 1 and next(iter(store.values()))["paid_by"] == "Dad"


def test_unreadable_files_are_listed_and_the_rest_continue(store, gemini, photo):
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value([("good.jpg", photo, "image/jpeg"), ("bad.pdf", b"%PDF-bad", "application/pdf")]).run()
    separate(at)
    button(at, "Read 2 receipts").click().run()
    no_exc(at)
    assert any("bad.pdf: Gemini couldn't find a receipt" in w.value for w in at.warning)
    assert at.session_state["draft"]["files"][0][2] == "good.jpg" and at.session_state["draft"]["batch"] is None


def test_discard_the_rest_of_the_batch(store, gemini, photo):
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value([(f"r{i}.pdf", f"%PDF-1.4 {i}".encode(), "application/pdf") for i in range(3)]).run()
    separate(at)
    button(at, "Read 3 receipts").click().run()
    button(at, "Save receipt").click().run()
    button(at, "Discard the 1 receipt still to check").click().run()
    no_exc(at)
    assert len(store) == 1 and "draft" not in at.session_state and not at.session_state.get("queue")


def test_batch_survives_a_visit_to_another_page(store, gemini, photo):
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value([("a.pdf", b"%PDF-1.4 a", "application/pdf"), ("b.pdf", b"%PDF-1.4 b", "application/pdf")]).run()
    separate(at)
    button(at, "Read 2 receipts").click().run()
    at.switch_page("views/dashboard.py").run()
    at.switch_page("views/upload.py").run()
    no_exc(at)
    assert at.subheader[0].value.startswith("Receipt 1 of 2") and len(at.session_state["queue"]) == 1


# --- Upload all: save without checking, keep the ones that need a look ---

def pdfs(*names):
    return [(f"{name}.pdf", f"%PDF-{name}".encode(), "application/pdf") for name in names]


def test_upload_all_saves_every_receipt_without_checking(store, gemini):
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value(pdfs("1.4 a", "1.4 b", "1.4 c")).run()
    assert not [b for b in at.button if "Upload all" in b.label], "only for separate receipts"
    separate(at)
    button(at, "Upload all 3").click().run()
    no_exc(at)
    assert [len(call) for call in gemini] == [1, 1, 1]
    assert sorted(r["store"] for r in store.values()) == ["Shop 1", "Shop 2", "Shop 3"]
    assert all(r["paid_by"] == "Bibi" and not r["personal"] for r in store.values())
    assert "draft" not in at.session_state and not at.file_uploader[0].value, "nothing to check: back to an empty upload"
    (message,) = [s.value for s in at.success]
    assert "Saved 3 receipts" in message and "Shop 2 · 2 Nov · €2.00 · 1 item" in message and "History" in message


def test_upload_all_keeps_the_ones_that_need_a_look(store, gemini):
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value(pdfs("1.4 a", "nodate", "off", "bad", "1.4 e")).run()
    separate(at)
    button(at, "Upload all 5").click().run()
    no_exc(at)
    assert sorted(r["store"] for r in store.values()) == ["Shop 1", "Shop 5"]
    assert any("Saved 2 receipts" in s.value and "2 need a quick look" in s.value for s in at.success)
    assert any("bad.pdf: Gemini couldn't find a receipt" in w.value for w in at.warning), "unreadable file listed"
    assert at.subheader[0].value.startswith("Receipt 1 of 2")
    assert any("Not saved yet: no date found" in i.value for i in at.info)

    button(at, "Save receipt").click().run()  # checked and saved
    no_exc(at)
    assert at.subheader[0].value.startswith("Receipt 2 of 2")
    assert any("items add up to €3.00, not €4.00" in i.value for i in at.info)
    button(at, "Discard").click().run()
    no_exc(at)
    assert len(store) == 3 and "draft" not in at.session_state


def test_upload_all_keeps_likely_duplicates(store, gemini):
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value(pdfs("same", "1.4 b", "same")).run()  # the same receipt uploaded twice
    separate(at)
    button(at, "Upload all 3").click().run()
    no_exc(at)
    assert sorted(r["store"] for r in store.values()) == ["Lidl", "Shop 2"], "the second copy isn't saved"
    assert any("already saved" in i.value for i in at.info)
    assert at.session_state["draft"]["batch"] is None and not at.session_state["queue"]


def test_upload_all_keeps_a_receipt_it_could_not_save(store, gemini, monkeypatch):
    from grocery import db
    real_save = db.save_receipt

    def flaky(receipt, items, user, receipt_id=None):
        if receipt["store"] == "Shop 1":
            raise ConnectionError("dropped")
        return real_save(receipt, items, user, receipt_id)

    monkeypatch.setattr(db, "save_receipt", flaky)
    at = no_exc(make_app(user="Bibi").run())
    at.file_uploader[0].set_value(pdfs("1.4 a", "1.4 b")).run()
    separate(at)
    button(at, "Upload all 2").click().run()
    no_exc(at)
    assert [r["store"] for r in store.values()] == ["Shop 2"]
    assert any("couldn't save it" in i.value for i in at.info)
    assert at.session_state["draft"]["store"] == "Shop 1", "kept with its items, ready to save again"
