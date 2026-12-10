# Importing property data

Staff with the **imports** permission can upload property data. Managers and administrators have
it. Go to **Dashboard**, then **Import data**.

1. **Choose files.** JSON (a list, or `{"properties": [...]}`) or CSV, up to 10 MB each. You can
   upload several files at once.
2. **Say what the data is.** *Your company's listings* is client data, and a demo reset never
   touches it. *Demo data* is removed and reloaded by a demo reset.
3. **Check the column matching.**
   - Columns are matched to ESTARA's fields by name. Common alternatives work too, for example
     `price`, `price_amount` or `asking_price`.
   - Required fields: property_id, property_name, country, city, property_type, listing_type,
     price, currency, area and construction_status.
   - Change any match in the list. Fields marked * are required.
4. **Preview.** Nothing is saved yet. You see:
   - new properties
   - updates, with the changed fields named
   - unchanged rows
   - invalid rows, with the reason
   - duplicates within the file

   **Download errors (CSV)** gives you the invalid rows to fix.
5. **Import.**
   - Choose **Import N properties**. It runs in the background in chunks of 100 and shows its
     progress.
   - Each row is saved on its own, so one bad row can't spoil the rest.
   - Priya can recommend the new data straight away.

Every import is listed under *Past imports* and recorded in the audit log. Prices are understood
in their own currency, and amounts like "85 lakh", "1.2 crore", "2.5M" and "£650k" are all read
correctly.
