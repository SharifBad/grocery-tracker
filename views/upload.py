"""Add receipts: photos -> Gemini -> review -> save. Or enter one by hand.

Two modes on one page: the upload step, and the review step once a draft exists. Photos are
prepared for Gemini automatically (grocery.photos); there is no manual turning or cropping.

By default all uploaded files are ONE receipt: a long receipt in up to MAX_PARTS photos, read in
one Gemini call, or one PDF. With "🧾 Separate receipts" on, every file is its own receipt (say,
a week of shopping trips): each is read on its own, then they are reviewed and saved one at a
time. The one on screen is st.session_state["draft"]; the rest wait in "queue". Everything lives
in session state, so it survives switching pages.

"⚡ Upload all" skips the review: each receipt is saved as soon as it's read, unless it needs a
look (needs_a_look: no items, no date, no total or one the items don't add up to, a likely
duplicate). Those go to the review queue with the reason in draft["check_why"].
"""
import logging

import streamlit as st

from grocery import db, photos
from grocery.auth import current_user, family_members
from grocery.config import MAX_RECEIPTS_AT_ONCE, UPLOAD_TYPES
from grocery.extract import ADDS_UP_TOLERANCE, MAX_PARTS, ExtractionError, extract_receipt
from grocery.ui import euro, flash, receipt_editor, show_receipt_file, store_options
from grocery.utils import item_key, today

log = logging.getLogger(__name__)
DRAFT = "draft"
QUEUE = "queue"  # receipts read together with the draft, waiting to be reviewed
FAILED = "read_failures"  # files of the batch Gemini couldn't read
SEPARATE = "separate_receipts"  # the "Separate receipts" choice, kept while the toggle is off screen

st.title("📸 Add a receipt")
flash()


def new_draft(**fields):
    return {
        "purchased_on": today(), "date_guessed": False, "store": "", "total": None, "paid_by": current_user(),
        "personal": False, "items": [], "files": [], "suggested": {}, "remembered": 0, "batch": None, **fields,
    }


def start_draft(draft):
    st.session_state["draft_no"] = st.session_state.get("draft_no", 0) + 1  # fresh widget keys
    st.session_state[DRAFT] = draft


def apply_remembered_categories(items):
    """Use categories the family corrected before for these item names. Returns how many changed."""
    try:
        memory = db.load_category_memory()
    except Exception:  # e.g. table not created yet: just use Gemini's categories
        log.warning("Couldn't load category memory", exc_info=True)
        return 0
    changed = 0
    for item in items:
        remembered = memory.get(item_key(item["name"]))
        if remembered and remembered != item["category"]:
            item["category"] = remembered
            changed += 1
    return changed


def remember_corrections(suggested, items):
    """Remember categories the user set themselves: changed ones, and items they added by hand."""
    corrections = {item_key(i["name"]): i["category"] for i in items if suggested.get(item_key(i["name"])) != i["category"]}
    try:
        db.remember_categories(corrections, current_user())
    except Exception:  # never block saving over this
        log.warning("Couldn't remember category corrections", exc_info=True)


def read(files, status):
    """Read one receipt (one or more files) with Gemini. Returns (draft fields, tokens). Raises ExtractionError."""
    result = extract_receipt([(data, mime) for data, mime, _ in files], on_progress=status.write)
    tokens = result.pop("tokens")
    result["purchased_on"] = result.pop("date")
    result["remembered"] = apply_remembered_categories(result["items"])
    result["suggested"] = {item_key(i["name"]): i["category"] for i in result["items"]}
    return {**result, "files": files}, tokens


def needs_a_look(draft):
    """Why "Upload all" shouldn't save this receipt unchecked: a list of reasons, [] if it looks fine."""
    if not draft["items"]:
        return ["Gemini found no items"]
    reasons = []
    if draft["date_guessed"]:
        reasons.append("no date found")
    elif draft["purchased_on"] > today():
        reasons.append("the date is in the future")
    if not draft["store"]:
        reasons.append("no shop name found")
    if draft["total"] is None:
        reasons.append("no total to check the items against")
    else:
        items_sum = round(sum(i["price"] for i in draft["items"]), 2)
        if abs(items_sum - draft["total"]) > ADDS_UP_TOLERANCE:
            reasons.append(f"the items add up to {euro(items_sum)}, not {euro(draft['total'])}")
    if not reasons:
        try:
            if db.find_duplicates(draft["purchased_on"], draft["store"], draft["total"]):
                reasons.append("it looks like a receipt that's already saved")
        except Exception:
            log.exception("Duplicate check failed")
            reasons.append("couldn't check whether it's already saved")
    return reasons


def save_as_read(draft):
    """Save a receipt exactly as Gemini read it: paid by the uploader, for the family."""
    db.save_receipt(
        {k: draft[k] for k in ("purchased_on", "store", "total", "paid_by", "personal")},
        [i for i in draft["items"] if i["name"]],
        user=current_user(),
    )


def describe(draft):
    day = draft["purchased_on"]
    total = euro(draft["total"]) if draft["total"] is not None else "no total"
    n = len(draft["items"])
    return f"{draft['store'] or 'Unknown shop'} · {day.day} {day:%b} · {total} · {n} item{'s' if n != 1 else ''}"


def show_failures(failures):
    st.warning("Gemini couldn't read " + ("this file" if len(failures) == 1 else "these files")
               + ", so they were left out. Add them again, or enter them by hand.\n\n"
               + "\n".join(f"- {f}" for f in failures))


def reset():
    """Forget the draft, the queue and the files; a new uploader key empties the file uploader."""
    for key in (DRAFT, QUEUE, FAILED):
        st.session_state.pop(key, None)
    photos.clear_photo()
    st.session_state["upload_no"] = st.session_state.get("upload_no", 0) + 1


def next_receipt():
    """Show the next receipt of the batch, or go back to the upload step when there is none."""
    queue = st.session_state.get(QUEUE) or []
    if queue:
        start_draft(queue.pop(0))
        st.session_state[QUEUE] = queue
    else:
        reset()


draft = st.session_state.get(DRAFT)

# --- Upload step: files in, Gemini reads them ---
if draft is None:
    if failures := st.session_state.pop(FAILED, None):  # from an "Upload all" with nothing left to check
        show_failures(failures)
    uploaded = st.file_uploader(
        "Receipt photos or PDFs", type=UPLOAD_TYPES, accept_multiple_files=True,
        key=f"upload_{st.session_state.get('upload_no', 0)}",
        help=f"A long receipt: up to {MAX_PARTS} photos, top to bottom. "
             f"Several receipts at once: turn on 🧾 Separate receipts (up to {MAX_RECEIPTS_AT_ONCE}).",
    )
    for message in photos.sync_upload(uploaded, page_changed=st.session_state.get("page_changed", False)):
        st.warning(message)
    if photos.has_photo() and not uploaded:
        st.caption("Using the files you added earlier. Upload others to replace them.")
    separate = st.toggle(
        "🧾 Separate receipts (different shops or days)", value=st.session_state.get(SEPARATE, False),
        key="separate_toggle",
        help="On: every photo or PDF is its own receipt. Check them one after another, or ⚡ upload them all at once. "
             f"Off: the photos are parts of one long receipt (up to {MAX_PARTS}).",
    )
    st.session_state[SEPARATE] = separate

    files = photos.files()
    problem = None
    if len(files) > 1 and not separate:
        if any(mime == "application/pdf" for _, mime, _ in files):
            problem = "A PDF is read on its own. Upload it alone, or turn on 🧾 Separate receipts."
        elif len(files) > MAX_PARTS:
            problem = (f"One receipt can have up to {MAX_PARTS} photos. If these are different shopping trips, "
                       "turn on 🧾 Separate receipts.")
    if problem:
        st.error(problem)
    if files:
        with st.expander(f"👀 What Gemini will see ({len(files)} file{'s' if len(files) != 1 else ''})"):
            for data, mime, name in files:
                show_receipt_file(data, mime, name)

    groups = [[f] for f in files] if separate else ([files] if files else [])
    many = len(groups) > 1
    c1, c2 = st.columns([2, 1])
    if many:
        check_each = c1.button(f"✨ Read {len(groups)} receipts and check each", type="primary",
                               disabled=bool(problem), width="stretch")
        upload_all = c2.button(f"⚡ Upload all {len(groups)}", disabled=bool(problem), width="stretch")
        st.caption("⚡ **Upload all** saves each receipt as soon as Gemini has read it, paid by you and for the family. "
                   "Any that need a look (no date, items that don't add up, already saved…) are kept for you to check.")
    else:
        check_each = c1.button("✨ Read receipt with Gemini", type="primary", disabled=not files or bool(problem),
                               width="stretch")
        upload_all = False
    if check_each or upload_all:
        to_check, saved, failures, tokens = [], [], [], 0
        doing = "Reading and saving" if upload_all else "Reading"
        with st.status(f"{doing} {len(groups)} receipts with Gemini…" if many else "Reading your receipt with Gemini…",
                       expanded=True) as status:
            for n, group in enumerate(groups, 1):
                name = group[0][2]
                if many:
                    status.write(f"**Receipt {n} of {len(groups)}** · {name}")
                try:
                    fields, used = read(group, status)
                except ExtractionError as e:
                    failures.append(f"{name}: {e}" if many else str(e))
                    continue
                tokens += used
                one = new_draft(**fields)
                if upload_all:
                    reasons = needs_a_look(one)
                    if not reasons:
                        try:
                            save_as_read(one)
                        except Exception:
                            log.exception("Saving a receipt failed")
                            reasons = ["couldn't save it (the connection may have dropped)"]
                        else:
                            saved.append(one)
                            status.write(f"💾 Saved: {describe(one)}")
                            continue
                    one["check_why"] = reasons
                    status.write("👀 Kept for you to check: " + "; ".join(reasons))
                to_check.append(one)
            if not to_check and not saved:
                status.update(label="❌ Couldn't read the receipt" + ("s" if many else ""), state="error")
                for failure in failures:
                    st.error(failure)
                st.stop()
            status.update(label=f"✅ Done ({tokens:,} Gemini tokens)", state="complete", expanded=False)
        if len(to_check) > 1:
            for n, d in enumerate(to_check, 1):
                d["batch"] = (n, len(to_check))
        if saved:
            left = len(to_check)
            flash(f"⚡ Saved {len(saved)} receipt{'s' if len(saved) != 1 else ''}, paid by you and for the family 🎉\n\n"
                  + "\n".join(f"- {describe(d)}" for d in saved)
                  + (f"\n\n{left} need{'s' if left == 1 else ''} a quick look before saving." if left
                     else "\n\nYou can change any of them in 🧾 History."))
        if to_check:
            photos.clear_photo()  # each draft keeps its own files for "Read again"
            st.session_state[QUEUE] = to_check[1:]
            st.session_state[FAILED] = failures
            start_draft(to_check[0])
        else:
            reset()
            st.session_state[FAILED] = failures
        st.rerun()
    manual = (st.button("✍️ Enter manually instead", type="tertiary") if many
              else c2.button("✍️ Enter manually", width="stretch"))
    if manual:
        start_draft(new_draft())
        st.rerun()
    st.stop()

# --- Review step: check, fix, save ---
batch = draft.get("batch")
queue = st.session_state.get(QUEUE) or []
st.subheader(f"Receipt {batch[0]} of {batch[1]}: check and fix, then save" if batch else "Check and fix, then save")
if failures := st.session_state.get(FAILED):
    show_failures(failures)
if why := draft.get("check_why"):
    st.info("👀 Not saved yet: " + "; ".join(why) + ".")
if draft["files"]:
    with st.expander("🧾 What Gemini read"):
        for data, mime, name in draft["files"]:
            show_receipt_file(data, mime, name)
    if st.button("🔄 Read again (replaces your items)"):
        with st.status("Reading your receipt again…", expanded=True) as status:
            try:
                fields, used = read(draft["files"], status)
            except ExtractionError as e:
                status.update(label="❌ Couldn't read the receipt", state="error")
                st.error(str(e))
                st.stop()
            status.update(label=f"✅ Done ({used:,} Gemini tokens)", state="complete", expanded=False)
        keep = {k: draft[k] for k in ("paid_by", "personal", "batch") if k in draft}  # reading again keeps these
        start_draft(new_draft(**fields, **keep))
        st.rerun()
if draft["remembered"]:
    st.caption(f"🧠 {draft['remembered']} categor{'y' if draft['remembered'] == 1 else 'ies'} set from your earlier corrections.")
if draft["date_guessed"]:
    st.warning("No date found on the receipt, so today's date is filled in. Please check it.")
if draft["purchased_on"] > today():
    st.warning("This date is in the future. Please check it.")

try:
    used_stores = db.load_item_lines()["store"].unique()
except Exception:  # the dropdown still has the chain list
    used_stores = []
receipt = receipt_editor(f"draft{st.session_state['draft_no']}", draft, stores=store_options(used_stores),
                         user=current_user(), family=family_members())

if receipt["store"] or receipt["total"] is not None:
    try:
        duplicates = db.find_duplicates(receipt["purchased_on"], receipt["store"], receipt["total"])
    except Exception:  # a warning-only check must never block saving
        log.exception("Duplicate check failed")
        duplicates = []
        st.caption("Couldn't check for duplicates right now.")
    for dup in duplicates:
        amount = f" for {euro(float(dup['total']))}" if dup.get("total") is not None else ""
        st.warning(
            f"⚠️ {dup['uploaded_by']} already added a {dup['store']} receipt from "
            f"{receipt['purchased_on']:%d %b}{amount}. If it's the same one, saving again will count it twice."
        )

b1, b2 = st.columns([2, 1])
if b1.button("💾 Save receipt", type="primary", disabled=not receipt["items"], width="stretch"):
    try:
        db.save_receipt(
            {k: receipt[k] for k in ("purchased_on", "store", "total", "paid_by", "personal")},
            receipt["items"],
            user=current_user(),
        )
    except Exception:
        log.exception("Saving a receipt failed")
        st.error("Couldn't save the receipt (the connection may have dropped). Your entries are kept, so try again.")
        st.stop()
    remember_corrections(draft["suggested"], receipt["items"])
    notes, someone_else = [], receipt["paid_by"] != current_user()
    if someone_else:
        notes.append(f"paid by {receipt['paid_by']}")
    if receipt["personal"]:
        notes.append(f"👤 just for {receipt['paid_by'] if someone_else else 'you'}")
    for_whom = f" ({', '.join(notes)})" if notes else ""
    up_next = f" Next: receipt {queue[0]['batch'][0]} of {queue[0]['batch'][1]}." if queue else ""
    flash(f"Saved {len(receipt['items'])} items from {receipt['store'] or 'the receipt'}{for_whom} 🎉{up_next}")
    next_receipt()
    st.rerun()
if b2.button("⏭️ Skip" if queue else "Discard", width="stretch",
             help="Don't save this one and go to the next receipt." if queue else None):
    next_receipt()
    st.rerun()
if queue and st.button(f"🗑️ Discard the {len(queue)} receipt{'s' if len(queue) != 1 else ''} still to check",
                       type="tertiary"):
    reset()
    st.rerun()
