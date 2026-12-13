# Bibi's Grocery Tracker 🛒

A Streamlit app for tracking a household's grocery spending. Take a photo of a receipt, and Gemini reads the items and their categories. You check them, and they're saved to Supabase.

- 📸 Photos or PDFs: a long receipt in up to 3 photos, or many receipts at once
- 📊 Monthly spending by category, week, shop and family member, with budgets
- 🏷️ Price changes per item and shop
- 🧾 Searchable history and a CSV backup
- 🔒 Receipt photos are never stored, only the data read from them

It's set up for Germany (German supermarket chains, Pfand, euros); see `grocery/config.py`.

## Run it

1. Create a [Supabase](https://supabase.com) project and run `supabase/schema.sql` in its SQL editor.
2. Get a [Gemini API key](https://aistudio.google.com/apikey).
3. Install and start:

   ```bash
   pip install -r requirements.txt
   cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # fill in keys, names and a family code
   streamlit run app.py
   ```

To put it online, deploy it on [Streamlit Community Cloud](https://share.streamlit.io) with the same secrets. Family members sign in with their name and a shared family code.

Tests: `pytest`, plus `cd tests/sql && npm ci && npm test` for the database schema.

## License

[MIT](LICENSE)
