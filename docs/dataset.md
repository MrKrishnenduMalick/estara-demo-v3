# Dataset

The dataset is in `dataset/ESTARA_DEMO_DATA/`. It has 1,182 **fictional** properties, each marked
"FICTIONAL DEMO PROPERTY — NOT A REAL LISTING".

| | |
| --- | --- |
| Countries | India 700, UAE 130, UK 120, USA 120, Canada 60, Singapore 24, Australia 16, Portugal 12 |
| Cities | 33, including Kolkata 90, Dubai 95, Bengaluru 70, London 60 |
| Types | apartment 378, flat 125, office 111, studio 87, independent house 75, luxury apartment 73, mixed use 68, villa 58, retail 50, penthouse 50, townhouse 47, plot 23, duplex 36, investment unit 1 |
| For sale / rent | 1,123 / 59 |
| Stage | under construction 551, ready 463, new launch 168 |
| Currencies | INR, AED, GBP, USD, CAD, SGD, AUD, EUR. Each original price is kept; a USD figure is approximate, at fixed rates dated 2026-11-01 |

**Files**

- `properties_india/*.json` and `properties_international/*.json`: 13 files, split by market.
- `csv/*.csv`: the same records as CSV. Lists are joined with ` | `, and investment fields become
  `investment_*` columns.
- `dataset_metadata.json`: the seed, the rates and the counts.
- `validation_report.json` and `dataset_report.md`: the validator's output. Result: **PASS**,
  with 0 invalid records, 0 duplicate IDs, records or descriptions, and 4 repeated names.

**Fields.** Each record has:

- identity: property_id (for example `EST-IN-KOL-0001`), name, project, developer
- location: country, city, locality, address
- type: type and category, sale or rent
- price: amount, currency, period
- size: bedrooms, bathrooms, area, carpet and built-up area
- the unit: furnishing, floor and total floors, parking
- stage: construction status, possession date, availability
- surroundings: amenities, connectivity, nearby landmarks, lifestyle
- investment: an estimated gross rental yield and monthly rent, with a note that these are
  estimates
- selling material: buyer profiles, description, features, unique selling points, advantages,
  disadvantages, sales talking points, tags
- `image_references`: these point to the generated elevation drawings, not photos

**Rebuild or check the data**

```powershell
py dataset\generate.py    # the same seed (20261128) always gives the same data
py dataset\validate.py    # writes validation_report.json and dataset_report.md
```

The API loads the dataset through the same importer that staff use. See [import.md](import.md).
