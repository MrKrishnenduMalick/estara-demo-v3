"""Market rules for the fictional demo dataset: cities, localities and their typical price per
unit of area (low, high) in local currency, plus how many records each city gets.

Price levels are approximate market levels used only to make fictional listings plausible.
They are not valuations and not real listings."""

# (file group, country, city, currency, area unit, records, [(locality, low, high), ...])
MARKETS = [
    # ---------------- India (INR per sq ft)
    ("india/kolkata", "India", "Kolkata", "INR", "sqft", 90, [
        ("New Town", 6500, 8500), ("Salt Lake", 9000, 13000), ("Rajarhat", 5500, 7000),
        ("Ballygunge", 15000, 22000), ("EM Bypass", 7500, 11000), ("Behala", 5000, 6500)]),
    ("india/kolkata", "India", "Howrah", "INR", "sqft", 25, [
        ("Shibpur", 4500, 6000), ("Bally", 4200, 5500), ("Santragachi", 4800, 6500)]),
    ("india/delhi_ncr", "India", "Delhi", "INR", "sqft", 35, [
        ("Vasant Vihar", 28000, 45000), ("Dwarka", 11000, 15000), ("Rohini", 10000, 14000),
        ("Saket", 22000, 32000)]),
    ("india/delhi_ncr", "India", "Gurgaon", "INR", "sqft", 40, [
        ("Golf Course Road", 22000, 35000), ("Sohna Road", 9000, 13000),
        ("Dwarka Expressway", 11000, 15000), ("Sector 65", 14000, 19000)]),
    ("india/delhi_ncr", "India", "Noida", "INR", "sqft", 30, [
        ("Sector 150", 9000, 12000), ("Sector 62", 8000, 11000), ("Sector 128", 12000, 16000)]),
    ("india/delhi_ncr", "India", "Greater Noida", "INR", "sqft", 20, [
        ("Greater Noida West", 6000, 8000), ("Pari Chowk", 5500, 7500)]),
    ("india/mumbai", "India", "Mumbai", "INR", "sqft", 45, [
        ("Bandra West", 45000, 70000), ("Worli", 45000, 75000), ("Andheri West", 22000, 32000),
        ("Powai", 22000, 30000), ("Borivali", 18000, 25000)]),
    ("india/mumbai", "India", "Thane", "INR", "sqft", 25, [
        ("Ghodbunder Road", 12000, 17000), ("Majiwada", 14000, 18000)]),
    ("india/mumbai", "India", "Navi Mumbai", "INR", "sqft", 25, [
        ("Kharghar", 10000, 14000), ("Vashi", 15000, 20000), ("Ulwe", 8000, 10500)]),
    ("india/pune", "India", "Pune", "INR", "sqft", 60, [
        ("Baner", 10000, 13000), ("Hinjewadi", 7500, 9500), ("Kharadi", 9000, 12000),
        ("Koregaon Park", 15000, 22000), ("Wakad", 8000, 10500)]),
    ("india/bengaluru", "India", "Bengaluru", "INR", "sqft", 70, [
        ("Whitefield", 8500, 12000), ("Sarjapur Road", 8000, 11000),
        ("Indiranagar", 18000, 25000), ("Hebbal", 10000, 14000),
        ("Electronic City", 6000, 8000), ("Yelahanka", 7000, 9500)]),
    ("india/hyderabad", "India", "Hyderabad", "INR", "sqft", 60, [
        ("Gachibowli", 9000, 12000), ("Kondapur", 8000, 11000), ("Kokapet", 10000, 14000),
        ("Jubilee Hills", 15000, 22000), ("Miyapur", 6500, 8500)]),
    ("india/chennai", "India", "Chennai", "INR", "sqft", 55, [
        ("OMR", 6500, 9000), ("Anna Nagar", 14000, 19000), ("Velachery", 9000, 12000),
        ("Adyar", 16000, 22000), ("Porur", 7000, 9000)]),
    ("india/other_india", "India", "Ahmedabad", "INR", "sqft", 25, [
        ("SG Highway", 6000, 8000), ("Bopal", 4500, 6000), ("Prahlad Nagar", 7000, 9000)]),
    ("india/other_india", "India", "Jaipur", "INR", "sqft", 20, [
        ("Vaishali Nagar", 5000, 7000), ("Malviya Nagar", 5500, 7500)]),
    ("india/other_india", "India", "Chandigarh", "INR", "sqft", 20, [
        ("New Chandigarh", 5500, 7000), ("Zirakpur", 5000, 6500), ("Sector 66 Mohali", 6500, 8500)]),
    ("india/other_india", "India", "Lucknow", "INR", "sqft", 20, [
        ("Gomti Nagar", 6000, 8000), ("Sushant Golf City", 5500, 7500)]),
    ("india/other_india", "India", "Kochi", "INR", "sqft", 20, [
        ("Kakkanad", 5500, 7500), ("Marine Drive", 9000, 13000), ("Edappally", 6500, 8500)]),
    ("india/other_india", "India", "Bhubaneswar", "INR", "sqft", 15, [
        ("Patia", 5000, 6500), ("Khandagiri", 4500, 5800)]),
    # ---------------- UAE (AED per sq ft)
    ("international/dubai", "United Arab Emirates", "Dubai", "AED", "sqft", 95, [
        ("Downtown Dubai", 2800, 4200), ("Dubai Marina", 2000, 3000),
        ("Jumeirah Village Circle", 1100, 1500), ("Business Bay", 2000, 2800),
        ("Dubai Hills Estate", 2000, 2800), ("Palm Jumeirah", 3500, 6000)]),
    ("international/dubai", "United Arab Emirates", "Abu Dhabi", "AED", "sqft", 35, [
        ("Saadiyat Island", 2000, 3000), ("Al Reem Island", 1300, 1800),
        ("Yas Island", 1300, 1900)]),
    # ---------------- UK (GBP per sq ft)
    ("international/uk", "United Kingdom", "London", "GBP", "sqft", 60, [
        ("Canary Wharf", 850, 1100), ("Battersea", 1000, 1400), ("Stratford", 650, 850),
        ("Kensington", 1500, 2200), ("Croydon", 450, 600)]),
    ("international/uk", "United Kingdom", "Manchester", "GBP", "sqft", 32, [
        ("City Centre", 380, 480), ("Salford Quays", 330, 420), ("Didsbury", 350, 450)]),
    ("international/uk", "United Kingdom", "Birmingham", "GBP", "sqft", 28, [
        ("Jewellery Quarter", 330, 420), ("Edgbaston", 300, 400), ("Digbeth", 280, 360)]),
    # ---------------- USA (USD per sq ft)
    ("international/usa", "United States", "New York", "USD", "sqft", 36, [
        ("Midtown Manhattan", 1500, 2200), ("Williamsburg", 1100, 1500),
        ("Long Island City", 1000, 1300)]),
    ("international/usa", "United States", "Houston", "USD", "sqft", 28, [
        ("Midtown", 220, 300), ("Galleria", 250, 350), ("The Heights", 280, 380)]),
    ("international/usa", "United States", "Los Angeles", "USD", "sqft", 28, [
        ("Santa Monica", 1100, 1500), ("Downtown LA", 700, 950), ("Silver Lake", 900, 1200)]),
    ("international/usa", "United States", "Chicago", "USD", "sqft", 28, [
        ("River North", 450, 600), ("Lincoln Park", 400, 550), ("West Loop", 450, 600)]),
    # ---------------- Canada (CAD per sq ft)
    ("international/canada", "Canada", "Toronto", "CAD", "sqft", 34, [
        ("Downtown Toronto", 1100, 1400), ("North York", 900, 1150), ("Etobicoke", 850, 1050)]),
    ("international/canada", "Canada", "Vancouver", "CAD", "sqft", 26, [
        ("Yaletown", 1300, 1700), ("Burnaby Metrotown", 1000, 1250), ("Kitsilano", 1250, 1600)]),
    # ---------------- Other international
    ("international/other_international", "Singapore", "Singapore", "SGD", "sqft", 24, [
        ("Orchard", 2800, 3600), ("Punggol", 1300, 1600), ("Tampines", 1200, 1500)]),
    ("international/other_international", "Australia", "Sydney", "AUD", "sqm", 16, [
        ("Sydney CBD", 18000, 25000), ("Parramatta", 10000, 13000)]),
    ("international/other_international", "Portugal", "Lisbon", "EUR", "sqm", 12, [
        ("Chiado", 7000, 9500), ("Parque das Nacoes", 5500, 7000)]),
]

# Gross rental yield ranges (percent a year) used for rent levels and investment estimates.
YIELDS = {"India": (2.5, 3.8), "United Arab Emirates": (5.0, 7.5), "United Kingdom": (4.0, 5.8),
          "United States": (4.0, 6.0), "Canada": (3.5, 4.8), "Singapore": (3.0, 3.8),
          "Australia": (3.2, 4.5), "Portugal": (4.0, 5.5)}

# Property type mix per region (type, weight).
TYPE_MIX = {
    "India": [("apartment", 34), ("flat", 12), ("luxury_apartment", 8), ("penthouse", 4),
              ("villa", 7), ("independent_house", 6), ("duplex", 5), ("studio", 5), ("plot", 7),
              ("office", 6), ("retail", 4), ("mixed_use", 2)],
    "United Arab Emirates": [("apartment", 38), ("luxury_apartment", 10), ("villa", 14),
                             ("townhouse", 10), ("penthouse", 6), ("studio", 10),
                             ("office", 7), ("retail", 5)],
    "United Kingdom": [("flat", 40), ("townhouse", 15), ("independent_house", 12),
                       ("penthouse", 5), ("studio", 12), ("office", 8), ("retail", 5),
                       ("investment_unit", 3)],
    "United States": [("apartment", 34), ("townhouse", 14), ("independent_house", 18),
                      ("penthouse", 6), ("studio", 10), ("office", 8), ("retail", 6),
                      ("mixed_use", 4)],
    "default": [("apartment", 44), ("luxury_apartment", 8), ("penthouse", 6), ("townhouse", 10),
                ("studio", 14), ("office", 10), ("retail", 8)],
}
