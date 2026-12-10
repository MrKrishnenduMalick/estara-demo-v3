"""Generate the ESTARA fictional demo dataset (same output every run: seeded).

    python dataset/generate.py            # writes dataset/ESTARA_DEMO_DATA/
    python dataset/validate.py            # checks it and writes the report

Every record is FICTIONAL: invented developers, projects, units and prices built from
per-city rules in markets.py. Not real listings, not valuations."""

from __future__ import annotations

import csv
import hashlib
import json
import random
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from markets import MARKETS, TYPE_MIX, YIELDS  # noqa: E402

SEED = 20261128
OUT = Path(__file__).parent / "ESTARA_DEMO_DATA"
DEMO_STATUS = "FICTIONAL DEMO PROPERTY — NOT A REAL LISTING"
SCHEMA_VERSION = "1.0"
TODAY = date(2026, 11, 28)
USD_RATES = {"USD": 1, "INR": 84.0, "AED": 3.6725, "GBP": 0.79, "EUR": 0.93, "CAD": 1.38,
             "SGD": 1.34, "AUD": 1.52}
SQM = 10.7639

TYPE_LABEL = {
    "apartment": "apartment", "flat": "flat", "luxury_apartment": "luxury apartment",
    "penthouse": "penthouse", "villa": "villa", "independent_house": "independent house",
    "duplex": "duplex", "studio": "studio apartment", "townhouse": "townhouse", "plot": "plot",
    "office": "office space", "retail": "retail space", "investment_unit": "serviced investment unit",
    "mixed_use": "mixed-use unit"}
CATEGORY = {"plot": "land", "office": "commercial", "retail": "commercial",
            "investment_unit": "investment", "mixed_use": "mixed_use"}
RESIDENTIAL_BEDS = {"apartment": (1, 4), "flat": (1, 3), "luxury_apartment": (2, 5),
                    "penthouse": (3, 5), "villa": (3, 6), "independent_house": (2, 5),
                    "duplex": (3, 5), "townhouse": (2, 4), "studio": (0, 0),
                    "investment_unit": (0, 1), "mixed_use": (1, 2)}
AREA_SQFT = {"studio": (350, 560), "plot": (1200, 5400), "office": (450, 3600),
             "retail": (280, 2400), "penthouse": (2600, 6200), "villa": (2400, 7200),
             "independent_house": (1400, 4200), "duplex": (1900, 3600),
             "townhouse": (1300, 2800), "investment_unit": (380, 700), "mixed_use": (700, 1500)}
BED_AREA = {1: (520, 800), 2: (820, 1320), 3: (1180, 1950), 4: (1750, 2900), 5: (2600, 4200),
            6: (3800, 6000)}
TYPE_PRICE_FACTOR = {"luxury_apartment": 1.28, "penthouse": 1.45, "villa": 1.15,
                     "independent_house": 1.05, "duplex": 1.1, "studio": 1.08, "plot": 0.55,
                     "office": 0.95, "retail": 1.35, "townhouse": 1.0, "investment_unit": 1.12,
                     "mixed_use": 1.05}

DEV_A = ["Meridian", "Saffron", "Northlight", "Cobalt", "Juniper", "Ashgrove", "Tamarind",
         "Halcyon", "Silverline", "Banyan", "Cedarstone", "Monsoon", "Larkspur", "Indigo Arc",
         "Ivory Lane", "Kestrel", "Orchid Bay", "Redwater", "Sandstone", "Tidewell", "Verandah",
         "Whitecap", "Amberfield", "Bluewren", "Cinnabar", "Driftwood", "Emberly", "Foxglove"]
DEV_B = ["Habitat", "Crest Builders", "Estates", "Developments", "Living", "Realty Works",
         "Homes", "Urban", "Properties", "Spaces"]
PROJ_A = ["Aster", "Lumen", "Solace", "Verdant", "Aurora", "Cascade", "Ember", "Harbour",
          "Iris", "Kingfisher", "Lotus", "Maple", "Nimbus", "Opal", "Pinnacle", "Quartz",
          "Riverbend", "Serene", "Terra", "Umber", "Vista", "Willow", "Zephyr", "Coral",
          "Bellwood", "Crescent", "Elmstead", "Fernhill", "Greystone", "Hollow Oak", "Linden",
          "Marigold", "Northgate", "Palmyra", "Rosewood", "Skylark", "Tamarisk", "Wintergreen"]
PROJ_B = {"residential": ["Heights", "Residences", "Grove", "Towers", "Park", "Gardens",
                          "Square", "Enclave", "Court", "Terraces", "Point", "Commons"],
          "commercial": ["Business Park", "Corporate Centre", "Trade Hub", "Workspaces",
                         "Galleria", "Exchange"],
          "land": ["Plots", "Meadows", "Greens", "Acres"]}

AMEN_RES = ["swimming pool", "gym", "clubhouse", "children's play area", "landscaped garden",
            "jogging track", "24x7 security", "power backup", "covered parking", "EV charging",
            "indoor games room", "co-working lounge", "rooftop terrace", "concierge",
            "multi-sport court", "yoga deck", "pet park", "community hall",
            "rainwater harvesting", "solar panels", "spa", "cinema room", "barbecue area",
            "senior citizens' corner"]
AMEN_COM = ["high-speed lifts", "central air-conditioning", "food court", "conference rooms",
            "visitor parking", "24x7 security", "power backup", "fibre connectivity",
            "EV charging", "reception lobby", "loading bay", "CCTV surveillance"]
AMEN_LAND = ["gated entry", "internal roads", "street lighting", "water connection",
             "electricity connection", "clubhouse (planned)", "landscaped park"]
TRANSIT = {"India": "Metro station", "United Arab Emirates": "Metro station",
           "United Kingdom": "Underground or rail station", "United States": "Subway or rail station",
           "Canada": "Transit station", "Singapore": "MRT station", "Australia": "Train station",
           "Portugal": "Metro station"}
LANDMARK_TYPES = ["International school", "Multi-speciality hospital", "Shopping mall",
                  "City park", "University campus", "Supermarket", "Business district",
                  "Lakefront promenade", "Sports complex", "Heritage quarter"]
LIFESTYLE = {
    "family": ["quiet residential streets", "schools within a short drive",
               "parks for children", "a community feel"],
    "urban": ["cafés and restaurants nearby", "short commute to offices", "nightlife close by",
              "walkable streets"],
    "premium": ["skyline or water views", "private amenities", "concierge-style living",
                "low-density design"],
    "value": ["good value per square foot", "growing neighbourhood", "new infrastructure coming"],
}
FURN = ["unfurnished", "semi_furnished", "furnished"]


def pick_weighted(rng: random.Random, items: list[tuple[str, int]]) -> str:
    return rng.choices([i for i, _ in items], weights=[w for _, w in items])[0]


def round_price(value: float, currency: str, monthly: bool) -> int:
    if monthly:
        step = 500 if currency == "INR" else 50
    elif currency == "INR":
        step = 100_000 if value > 10_000_000 else 50_000
    else:
        step = 5_000 if value > 500_000 else 1_000
    return int(round(value / step) * step) or step



# Approximate city-centre anchors used ONLY to create synthetic demo map pins.
# They are not geocoded addresses. A small deterministic offset makes properties
# visually distributed around a city; demo GPS is explicitly marked unverified.
CITY_ANCHORS = {
    "Kolkata": (22.5726, 88.3639), "Howrah": (22.5958, 88.2636), "Delhi": (28.6139, 77.2090),
    "Gurgaon": (28.4595, 77.0266), "Noida": (28.5355, 77.3910), "Greater Noida": (28.4744, 77.5040),
    "Mumbai": (19.0760, 72.8777), "Thane": (19.2183, 72.9781), "Navi Mumbai": (19.0330, 73.0297),
    "Pune": (18.5204, 73.8567), "Bengaluru": (12.9716, 77.5946), "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707), "Ahmedabad": (23.0225, 72.5714), "Jaipur": (26.9124, 75.7873),
    "Chandigarh": (30.7333, 76.7794), "Lucknow": (26.8467, 80.9462), "Kochi": (9.9312, 76.2673),
    "Bhubaneswar": (20.2961, 85.8245), "Dubai": (25.2048, 55.2708), "Abu Dhabi": (24.4539, 54.3773),
    "London": (51.5072, -0.1276), "Manchester": (53.4808, -2.2426), "Birmingham": (52.4862, -1.8904),
    "New York": (40.7128, -74.0060), "Houston": (29.7604, -95.3698), "Los Angeles": (34.0522, -118.2437),
    "Chicago": (41.8781, -87.6298), "Toronto": (43.6532, -79.3832), "Vancouver": (49.2827, -123.1207),
    "Singapore": (1.3521, 103.8198), "Sydney": (-33.8688, 151.2093), "Lisbon": (38.7223, -9.1393),
}


def synthetic_gps(city: str, property_id: str) -> tuple[float | None, float | None]:
    anchor = CITY_ANCHORS.get(city)
    if anchor is None:
        return None, None
    lat, lon = anchor
    digest = hashlib.sha256(property_id.encode("utf-8")).digest()
    # offsets approximately within a 2-5 km radius, deliberately not street-accurate
    lat_offset = (int.from_bytes(digest[:4], "big") / 0xFFFFFFFF - 0.5) * 0.045
    lon_offset = (int.from_bytes(digest[4:8], "big") / 0xFFFFFFFF - 0.5) * 0.055
    return round(lat + lat_offset, 7), round(lon + lon_offset, 7)


def build() -> list[dict]:
    rng = random.Random(SEED)
    developers: dict[str, list[str]] = {}
    used_dev, used_proj = set(), set()

    def developer_for(region: str) -> str:
        pool = developers.setdefault(region, [])
        if len(pool) < 4 or rng.random() < 0.15:
            while True:
                name = f"{rng.choice(DEV_A)} {rng.choice(DEV_B)}"
                if name not in used_dev:
                    used_dev.add(name)
                    pool.append(name)
                    return name
        return rng.choice(pool)

    records: list[dict] = []
    counters: dict[str, int] = {}
    for group, country, city, currency, unit, count, localities in MARKETS:
        region = country if country in TYPE_MIX else "default"
        y_lo, y_hi = YIELDS[country]
        code_cc = {"India": "IN", "United Arab Emirates": "AE", "United Kingdom": "GB",
                   "United States": "US", "Canada": "CA", "Singapore": "SG",
                   "Australia": "AU", "Portugal": "PT"}[country]
        city_code = "".join(w[0] for w in city.split()).upper() if " " in city else city[:3].upper()
        projects: list[dict] = []
        for _ in range(max(2, count // 9)):
            loc, lo, hi = rng.choice(localities)
            tier = (rng.uniform(lo, hi) - lo) / max(1, hi - lo)
            kind = rng.choices(["residential", "commercial", "land"], weights=[80, 14, 6])[0]
            if region != "India" and kind == "land":
                kind = "residential"
            while True:
                pname = f"{rng.choice(PROJ_A)} {rng.choice(PROJ_B[kind])}"
                if (pname, city) not in used_proj:
                    used_proj.add((pname, city))
                    break
            status = rng.choices(["ready", "under_construction", "new_launch"],
                                 weights=[45, 40, 15])[0]
            towers = rng.randint(1, 6)
            projects.append({"name": pname, "developer": developer_for(region), "locality": loc,
                             "lo": lo, "hi": hi, "tier": tier, "kind": kind, "status": status,
                             "towers": towers, "floors": rng.randint(4, 44 if country in (
                                 "India", "United Arab Emirates") else 30)})
        for _ in range(count):
            p = rng.choice(projects)
            if p["kind"] == "commercial":
                ptype = rng.choice(["office", "office", "retail", "mixed_use"])
            elif p["kind"] == "land":
                ptype = "plot"
            else:
                ptype = pick_weighted(rng, [t for t in TYPE_MIX[region]
                                            if t[0] not in ("office", "retail", "plot")])
            counters[f"{code_cc}-{city_code}"] = counters.get(f"{code_cc}-{city_code}", 0) + 1
            pid = f"EST-{code_cc}-{city_code}-{counters[f'{code_cc}-{city_code}']:04d}"
            records.append(make_property(rng, pid, group, country, city, currency, unit, p,
                                         ptype, (y_lo, y_hi)))
    return records


def make_property(rng: random.Random, pid: str, group: str, country: str, city: str,
                  currency: str, unit: str, p: dict, ptype: str, yields: tuple) -> dict:
    category = CATEGORY.get(ptype, "residential")
    beds = None
    if category in ("residential", "investment", "mixed_use") and ptype in RESIDENTIAL_BEDS:
        lo, hi = RESIDENTIAL_BEDS[ptype]
        beds = rng.randint(lo, hi)
    if beds and ptype not in ("penthouse", "villa", "independent_house", "duplex", "townhouse"):
        a_lo, a_hi = BED_AREA[beds]
    else:
        a_lo, a_hi = AREA_SQFT.get(ptype, BED_AREA.get(beds or 2, (800, 1300)))
    area_sqft = rng.uniform(a_lo, a_hi)
    if country in ("United Kingdom", "United States", "Canada", "Singapore", "Australia",
                   "Portugal") and category == "residential":
        area_sqft *= 0.78  # interiors are measured net abroad; Indian listings quote super area
    per_area = p["lo"] + (p["hi"] - p["lo"]) * min(1, max(0, p["tier"] + rng.uniform(-.25, .25)))
    floor = None
    total_floors = None
    if ptype in ("apartment", "flat", "luxury_apartment", "penthouse", "studio", "office",
                 "retail", "investment_unit", "mixed_use"):
        total_floors = p["floors"]
        floor = total_floors if ptype == "penthouse" else (
            0 if ptype == "retail" else rng.randint(1, max(1, total_floors - 1)))
    elif ptype in ("villa", "independent_house", "duplex", "townhouse"):
        total_floors = {"villa": rng.randint(2, 3), "duplex": 2, "townhouse": rng.randint(2, 3),
                        "independent_house": rng.randint(1, 3)}[ptype]
    floor_premium = 1 + (0.004 * floor if floor else 0)
    furnishing = None if category == "land" else rng.choices(FURN, weights=[45, 35, 20])[0]
    furn_premium = {"furnished": 1.06, "semi_furnished": 1.02}.get(furnishing or "", 1.0)
    area = area_sqft / SQM if unit == "sqm" else area_sqft
    sale_price = area * per_area * TYPE_PRICE_FACTOR.get(ptype, 1.0) * floor_premium * furn_premium
    listing = "rent" if (category != "land" and rng.random() < 0.15) else "sale"
    if listing == "rent" and p["status"] != "ready":
        listing = "sale"
    yield_pct = round(rng.uniform(*yields), 1)
    monthly_rent = sale_price * yield_pct / 100 / 12
    if listing == "rent":
        price, period = round_price(monthly_rent, currency, True), "month"
    else:
        price, period = round_price(sale_price, currency, False), "total"
    usd = round(price / USD_RATES[currency])

    status = p["status"]
    possession = None
    if status == "under_construction":
        possession = date(2027 + rng.randint(0, 2), rng.choice([3, 6, 9, 12]), 1)
    elif status == "new_launch":
        possession = date(2029 + rng.randint(0, 1), rng.choice([3, 6, 9, 12]), 1)
    availability = rng.choices(["available", "limited", "sold_out", "on_hold"],
                               weights=[70, 15, 8, 7])[0]
    if listing == "rent":
        availability = rng.choices(["available", "limited"], weights=[85, 15])[0]

    pool = AMEN_LAND if category == "land" else (AMEN_COM if category == "commercial" else AMEN_RES)
    premium = p["tier"] > 0.6 or ptype in ("luxury_apartment", "penthouse", "villa")
    amenities = rng.sample(pool, k=min(len(pool), rng.randint(5, 12 if premium else 8)))
    transit_km = round(rng.uniform(0.3, 4.5), 1)
    airport_km = rng.randint(8, 42)
    connectivity = [f"{TRANSIT[country]}: {transit_km} km", f"International airport: {airport_km} km",
                    f"Main arterial road: {round(rng.uniform(0.2, 2.5), 1)} km"]
    if rng.random() < 0.5:
        connectivity.append(f"Business district: {round(rng.uniform(2, 15), 1)} km")
    landmarks = [f"{name}: {round(rng.uniform(0.3, 5), 1)} km"
                 for name in rng.sample(LANDMARK_TYPES, k=rng.randint(3, 5))]
    life_keys = ["premium"] if premium else []
    life_keys += ["family"] if (beds or 0) >= 3 or ptype in ("villa", "independent_house") else []
    life_keys += ["urban"] if transit_km < 1.5 or ptype in ("studio", "office", "retail") else []
    life_keys += ["value"] if p["tier"] < 0.35 else []
    lifestyle = sorted({item for k in (life_keys or ["urban"])
                        for item in rng.sample(LIFESTYLE[k], k=2)})
    buyer = []
    if (beds or 0) >= 3 or ptype in ("villa", "independent_house", "duplex", "townhouse"):
        buyer.append("families")
    if ptype in ("studio", "investment_unit") or (beds == 1):
        buyer += ["young professionals", "investors seeking rental income"]
    if premium:
        buyer.append("high-net-worth buyers")
    if category == "commercial":
        buyer += ["small and mid-size businesses", "investors seeking commercial yield"]
    if category == "land":
        buyer += ["buyers who want to build their own home", "long-term investors"]
    if not buyer:
        buyer = ["first-time buyers", "couples"]

    tower = chr(65 + rng.randrange(p["towers"]))
    unit_no = f"{tower}-{(floor or 0):02d}{rng.randint(1, 8):02d}" if floor is not None else \
        f"Unit {rng.randint(1, 160)}"
    bed_word = "Studio" if beds == 0 else (f"{beds} BHK" if country == "India" and beds else
                                           (f"{beds}-bedroom" if beds else ""))
    name = " ".join(x for x in [p["name"], unit_no + ",", bed_word, TYPE_LABEL[ptype]] if x)
    if ptype == "studio":
        name = f"{p['name']} {unit_no}, studio apartment"
    locality = p["locality"]
    street_no = rng.randint(2, 480)
    address = f"{street_no} {p['name'].split()[0]} Road, {locality}, {city}"
    area_r = round(area)
    carpet = round(area * (rng.uniform(0.70, 0.78) if country == "India" else rng.uniform(.9, .96)))
    built = round(area * (rng.uniform(0.84, 0.9) if country == "India" else 1.0))
    parking = 0 if category == "land" else (rng.randint(0, 1) if ptype in ("studio", "retail")
                                            else rng.randint(1, 3 if premium else 2))
    bathrooms = None if category == "land" else (
        max(1, (beds or 0) + rng.choice([0, 0, 1])) if beds else rng.randint(1, 2))
    mid = (p["lo"] + p["hi"]) / 2
    rel = per_area / mid - 1

    usps, adv, dis, talk, features = [], [], [], [], []
    features.append(f"{area_r:,} sq {'ft' if unit == 'sqft' else 'm'}"
                    + (f" ({carpet:,} carpet)" if country == "India" and category != "land" else ""))
    if beds:
        features.append(f"{beds} bedrooms, {bathrooms} bathrooms")
    if floor is not None and total_floors:
        features.append(f"Floor {floor} of {total_floors}")
    if furnishing:
        features.append(furnishing.replace("_", "-").capitalize())
    if parking:
        features.append(f"{parking} parking space{'s' if parking > 1 else ''}")
    if transit_km <= 1.0:
        usps.append(f"{TRANSIT[country]} {transit_km} km away")
        adv.append("Walkable to public transport")
        talk.append(f"The {TRANSIT[country].split(' or ')[0].lower()} is only {transit_km} km away.")
    elif transit_km > 3.0:
        dis.append(f"Public transport is {transit_km} km away; a car is useful")
    if rel < -0.08:
        usps.append("Priced below the locality's typical range per area")
        adv.append(f"About {abs(round(rel * 100))}% below the typical price per area in {locality}")
        talk.append(f"Per square {'foot' if unit == 'sqft' else 'metre'}, it is priced below "
                    f"similar homes in {locality}.")
    elif rel > 0.12:
        dis.append(f"Priced about {round(rel * 100)}% above the locality's typical range")
    if status == "ready":
        adv.append("Ready to move in: no construction wait")
        talk.append("It is ready, so there is no construction wait.")
    else:
        dis.append(f"Possession planned for {possession:%B %Y}: a wait before moving in")
        if status == "new_launch":
            adv.append("New launch: early-stage pricing and choice of units")
    if furnishing == "furnished":
        adv.append("Fully furnished")
    elif furnishing == "unfurnished" and category == "residential":
        dis.append("Unfurnished: budget for interiors")
    if len(amenities) >= 9:
        usps.append(f"{len(amenities)} amenities including {amenities[0]} and {amenities[1]}")
        talk.append(f"The project has {len(amenities)} amenities, including "
                    f"{amenities[0]} and {amenities[1]}.")
    elif len(amenities) <= 6 and category == "residential":
        dis.append("Fewer amenities than newer projects nearby")
    if floor and total_floors and floor >= total_floors * 0.7:
        usps.append("High floor with open views")
    if ptype in ("villa", "independent_house") :
        usps.append("Private outdoor space")
    if category == "commercial":
        adv.append("Commercial frontage with visitor parking" if ptype == "retail"
                   else "Flexible floor plate for teams of different sizes")
    if availability in ("limited",):
        talk.append("Only a few units of this type are listed as available.")
    if availability in ("sold_out", "on_hold"):
        dis.append("Not currently available: ask the team about similar units")
    if airport_km > 30:
        dis.append(f"Airport is {airport_km} km away")
    if not usps:
        usps.append(f"Good-value {TYPE_LABEL[ptype]} in {locality}")
    if not dis:
        dis.append("Popular project: units of this type may sell quickly")
    talk.append(f"It suits {buyer[0]}.")

    tags = sorted({ptype, category, listing, status, city.lower().replace(" ", "-"),
                   *(["premium"] if premium else []), *(["value"] if rel < -0.08 else []),
                   *(["family"] if "families" in buyer else []),
                   *(["investment"] if any("invest" in b for b in buyer) else []),
                   *(["near-transit"] if transit_km <= 1 else [])})
    openers = [f"{p['name']} by {p['developer']} offers this {TYPE_LABEL[ptype]} in {locality}, {city}.",
               f"A {TYPE_LABEL[ptype]} in {locality}, part of {p['developer']}'s {p['name']}.",
               f"In {locality}, {city}, {p['name']} is a {('ready' if status == 'ready' else 'developing')} "
               f"project by {p['developer']}; this listing is a {TYPE_LABEL[ptype]}.",
               f"This {TYPE_LABEL[ptype]} sits in {p['name']}, {locality}, developed by {p['developer']}."]
    middle = [f"It measures about {area_r:,} sq {'ft' if unit == 'sqft' else 'm'}"
              + (f" across {beds} bedrooms" if beds else "") + ".",
              f"Residents get {', '.join(amenities[:3])} and more." if category == "residential"
              else f"The building offers {', '.join(amenities[:3])}.",
              f"Connectivity: {connectivity[0].lower()}, {connectivity[1].lower()}.",
              ("On the ground floor of a "
               f"{total_floors}-storey building." if floor == 0 else
               f"On floor {floor} of {total_floors}." if floor is not None else
               f"A {total_floors}-storey home." if total_floors else "A clear, level plot.")]
    rng.shuffle(middle)
    closers = [f"Best suited to {buyer[0]}.", f"A fit for {', '.join(buyer[:2])}.",
               f"Expect {lifestyle[0]} and {lifestyle[-1]}."]
    description = " ".join([rng.choice(openers), *middle[:rng.randint(2, 4)], rng.choice(closers)])

    latitude, longitude = synthetic_gps(city, pid)
    record = {
        "property_id": pid,
        "property_name": name,
        "project_name": p["name"],
        "developer": p["developer"],
        "country": country,
        "city": city,
        "locality": locality,
        "address": address,
        "latitude": latitude,
        "longitude": longitude,
        "location_source": "synthetic_city_anchor_offset",
        "location_verified": False,
        "property_type": ptype,
        "property_category": category,
        "listing_type": listing,
        "price": price,
        "currency": currency,
        "price_period": period,
        "price_usd_approx": usd,
        "bedrooms": beds,
        "bathrooms": bathrooms,
        "area": area_r,
        "area_unit": unit,
        "carpet_area": None if category == "land" else carpet,
        "built_up_area": None if category == "land" else built,
        "furnishing": furnishing,
        "floor": floor,
        "total_floors": total_floors,
        "parking": parking,
        "construction_status": status,
        "possession_date": possession.isoformat() if possession else None,
        "availability_status": availability,
        "amenities": amenities,
        "connectivity": connectivity,
        "nearby_landmarks": landmarks,
        "lifestyle": lifestyle,
        "investment": {
            "estimated_gross_rental_yield_pct": yield_pct,
            "estimated_monthly_rent": round_price(monthly_rent, currency, True)
            if listing == "sale" and category != "land" else None,
            "note": "Estimate from demo market rules; not a forecast or guarantee.",
        },
        "buyer_profile": buyer,
        "description": description,
        "main_features": features,
        "unique_selling_points": usps,
        "advantages": adv,
        "disadvantages": dis,
        "sales_talking_points": talk,
        "tags": tags,
        "image_references": [f"illustration:elevation/{ptype}/{pid}"],
        "data_source_type": "fictional_demo",
        "demo_status": DEMO_STATUS,
        "_group": group,
    }
    return record


CSV_LIST_SEP = " | "
CSV_COLUMNS = [
    "property_id", "property_name", "project_name", "developer", "country", "city", "locality",
    "address", "latitude", "longitude", "location_source", "location_verified", "property_type", "property_category", "listing_type", "price", "currency",
    "price_period", "price_usd_approx", "bedrooms", "bathrooms", "area", "area_unit",
    "carpet_area", "built_up_area", "furnishing", "floor", "total_floors", "parking",
    "construction_status", "possession_date", "availability_status", "amenities",
    "connectivity", "nearby_landmarks", "lifestyle", "investment_estimated_gross_rental_yield_pct",
    "investment_estimated_monthly_rent", "buyer_profile", "description", "main_features",
    "unique_selling_points", "advantages", "disadvantages", "sales_talking_points", "tags",
    "image_references", "data_source_type", "demo_status"]


def to_csv_row(r: dict) -> dict:
    row = {}
    for col in CSV_COLUMNS:
        if col.startswith("investment_"):
            v = r["investment"].get(col.removeprefix("investment_"))
        else:
            v = r.get(col)
        if isinstance(v, list):
            v = CSV_LIST_SEP.join(v)
        row[col] = "" if v is None else v
    return row


def main() -> None:
    records = build()
    if OUT.exists():
        for f in sorted(OUT.rglob("*"), reverse=True):
            f.unlink() if f.is_file() else f.rmdir()
    groups: dict[str, list[dict]] = {}
    for r in records:
        groups.setdefault(r.pop("_group"), []).append(r)
    for group, items in groups.items():
        folder, name = group.split("/")
        path = OUT / f"properties_{folder}" / f"properties_{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"schema_version": SCHEMA_VERSION, "market": name,
                                    "demo_status": DEMO_STATUS, "count": len(items),
                                    "properties": items}, ensure_ascii=False, indent=1) + "\n",
                        encoding="utf-8")
        csv_path = OUT / "csv" / f"properties_{name}.csv"
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        with csv_path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
            w.writeheader()
            for item in items:
                w.writerow(to_csv_row(item))
    meta = {"schema_version": SCHEMA_VERSION, "generated_on": TODAY.isoformat(), "seed": SEED,
            "total_records": len(records), "demo_status": DEMO_STATUS,
            "files": sorted(str(p.relative_to(OUT)) for p in OUT.rglob("*.json")),
            "usd_rates": {"as_of": "2026-11-01", "units_per_usd": USD_RATES,
                          "note": "Approximate; the original price and currency are authoritative."},
            "csv_list_separator": CSV_LIST_SEP}
    (OUT / "dataset_metadata.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {len(records)} fictional properties into {OUT}")


if __name__ == "__main__":
    main()
