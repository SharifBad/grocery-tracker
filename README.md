# Bibi's Grocery Tracker 🛒

A small Streamlit app for tracking a household's grocery spending. Take a photo of a receipt, and Gemini reads the items and sorts them into categories. You check the result, and it's saved to Supabase. It was made for one family, and you can run your own copy.

## What it does

- 📸 **Reads receipts** from a photo or a PDF: date, shop, total, and every item with its category and quantity. A long receipt can be photographed in up to 3 parts. Several receipts can be uploaded at once and either checked one by one or saved straight away.
- ✏️ **Lets you check before saving**, with an editor that works on phones. It warns when the items don't add up to the total or when the receipt looks like one that's already saved.
- 📊 **Dashboard**: spending per month by category, week, shop and family member, plus budgets and a 12-month trend.
- 🏷️ **Prices**: price changes per item and shop, and where something was cheapest lately.
- 🧾 **History**: browse, search, edit or delete past receipts, and download a CSV backup.
- 👨‍👩‍👧 **Family features**: who paid, "just for me" purchases, and categories the app learns from your corrections.

Receipt photos are never stored. Only the extracted data is saved.

It's set up for Germany: German supermarket chains, Pfand (bottle deposits), euros and the Europe/Berlin time zone. These settings are in `grocery/config.py`.

**Built with** [Streamlit](https://streamlit.io), [Google Gemini](https://ai.google.dev) and [Supabase](https://supabase.com) (Postgres).

## Run it yourself

1. Create a Supabase project and run [`supabase/schema.sql`](supabase/schema.sql) in its SQL editor.
2. Get a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).
3. Install, configure and start:

   ```bash
   pip install -r requirements.txt
   cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # then fill it in
   streamlit run app.py
   ```

   `secrets.toml` holds the Gemini key, the Supabase URL and secret key, the family members' names, and a shared family code. It is gitignored.

To put it online, deploy the repo on [Streamlit Community Cloud](https://share.streamlit.io) and paste the same secrets into the app's settings. The 📱 QR page makes a printable code to stick on the fridge.

## Sign-in and security

Family members sign in with their name and one shared family code. There are no accounts or passwords. The Supabase secret key stays on the server, and the database has row-level security on with no public access. This setup suits a household; it isn't meant for strangers sharing one app.

## Tests

```bash
pip install -r requirements.txt -r requirements-dev.txt
pytest                               # app logic and page flows, no network needed
cd tests/sql && npm ci && npm test   # the database schema, in PGlite (Postgres in WASM)
```

GitHub Actions runs both on every push.

## License

[MIT](LICENSE)
