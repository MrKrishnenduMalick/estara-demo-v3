# ruff: noqa: E501  (regex patterns and multilingual phrase tables read better unwrapped)
"""Language support: English, Hindi (Devanagari), Hinglish (romanised Hindi / code-mixed),
Bengali (Bangla script) and romanised Bengali ("Banglish").

Deterministic, no translation service (pattern adapted from the Adamas project):

1. Understanding: `canonical(text)` turns Devanagari and Bengali digits into ASCII, rewrites
   amounts and sizes in place ("80 लाख" -> "80 lakh", "১.২ কোটি" -> "1.2 crore",
   "teen bhk" -> "3 bhk") and appends English glosses for known words ("अस्पताल के पास" ->
   "... ¦ near hospital"). The English rules of the engine then apply. The original words stay.
2. Replying: `detect()` labels each message; `update()` keeps the caller's current language on the
   call and switches only on enough evidence ("ok" or "3" does not switch it). The engine's fixed
   phrases have hand-written translations (`tr`). In voice calls Vapi's model speaks; every
   engine result carries `voice_hint` telling it which language to use, with numbers, prices,
   dates and property names kept exactly as given.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
BENGALI = re.compile(r"[ঀ-৿]")
_DIGITS = str.maketrans("०१२३४५६७८९০১২৩৪৫৬৭৮৯", "01234567890123456789")
LANGS = ("en", "hi", "hinglish", "bn", "banglish")
NAMES = {
    "en": "English",
    "hi": "Hindi",
    "hinglish": "Hinglish",
    "bn": "Bengali",
    "banglish": "Bengali (romanised)",
}

HINGLISH = {
    "hai",
    "hain",
    "hoon",
    "hu",
    "kya",
    "kaise",
    "kitna",
    "kitni",
    "kitne",
    "nahi",
    "nahin",
    "mera",
    "meri",
    "mere",
    "mujhe",
    "hum",
    "humara",
    "hamara",
    "aap",
    "aapka",
    "apna",
    "karna",
    "chahiye",
    "chahta",
    "chahti",
    "bhi",
    "mein",
    "wala",
    "wali",
    "bahut",
    "accha",
    "acha",
    "theek",
    "haan",
    "kab",
    "kahan",
    "kyun",
    "kaun",
    "konsa",
    "kaunsa",
    "abhi",
    "pehle",
    "ghar",
    "lekin",
    "aur",
    "toh",
    "yeh",
    "woh",
    "milega",
    "milegi",
    "hoga",
    "hogi",
    "tha",
    "thi",
    "kuch",
    "batao",
    "bataiye",
    "dijiye",
    "chalega",
    "paisa",
    "paise",
    "zyada",
    "kam",
    "tak",
    "sakta",
    "sakti",
    "dikhao",
    "dekhna",
    "chahte",
    "rehna",
    "rahenge",
    "bachche",
    "maa",
    "papa",
}
_HI_STRONG = {"hai", "kya", "nahi", "mujhe", "kitna", "kitni", "chahiye", "haan", "mera", "meri"}
BANGLISH = {
    "ami",
    "amar",
    "amake",
    "amra",
    "amader",
    "tumi",
    "tomar",
    "apni",
    "apnar",
    "ache",
    "achhe",
    "nei",
    "koto",
    "kothay",
    "kothai",
    "chai",
    "chaichhi",
    "bhalo",
    "ekta",
    "kintu",
    "hobe",
    "korbo",
    "korte",
    "dekhte",
    "dekhbo",
    "jabe",
    "jete",
    "bari",
    "basha",
    "taka",
    "dam",
    "kemon",
    "keno",
    "kobe",
    "lagbe",
    "lagbei",
    "thakbe",
    "thaki",
    "baba",
    "ma",
    "chhele",
    "meye",
    "kachhe",
    "kache",
    "shob",
    "sob",
    "khub",
    "ektu",
    "hoy",
    "hoye",
    "na",
    "haan",
}
_BN_STRONG = {"ami", "amar", "amake", "ache", "achhe", "nei", "koto", "chai", "lagbe", "kothay"}

# Number words that can precede BHK / bedrooms.
_NUM_WORDS = {
    "ek": 1,
    "do": 2,
    "teen": 3,
    "tin": 3,
    "char": 4,
    "chaar": 4,
    "paanch": 5,
    "panch": 5,
    "dui": 2,
    "ekta": 1,
    "duto": 2,
    "tinte": 3,
    "charte": 4,
    "एक": 1,
    "दो": 2,
    "तीन": 3,
    "चार": 4,
    "पांच": 5,
    "पाँच": 5,
    "এক": 1,
    "দুই": 2,
    "তিন": 3,
    "চার": 4,
    "পাঁচ": 5,
}

# In-place rewrites (amounts, sizes, units) so the number-aware English rules keep working.
_INPLACE: list[tuple[str, str]] = [
    (r"(\d+(?:\.\d+)?)\s*(?:लाख|লাখ|lac|lakhs?)\b", r"\1 lakh"),
    (r"(\d+(?:\.\d+)?)\s*(?:लाख|লাখ)", r"\1 lakh"),
    (r"(\d+(?:\.\d+)?)\s*(?:करोड़|करोड|কোটি|karod|karor|crores?|cr)\b", r"\1 crore"),
    (r"(\d+(?:\.\d+)?)\s*(?:करोड़|करोड|কোটি)", r"\1 crore"),
    (r"(\d)\s*(?:बीएचके|বিএইচকে|bhk|बेडरूम|বেডরুম|bedrooms?)", r"\1 bhk"),
    (r"(\d+(?:\.\d+)?)\s*(?:किलोमीटर|किमी|কিলোমিটার|কিমি)", r"\1 km"),
    (r"(\d+(?:\.\d+)?)\s*(?:प्रतिशत|শতাংশ|percent)", r"\1 %"),
    (
        r"(\d+(?:\.\d+)?)\s*lakh\s*(?:tak|तक|পর্যন্ত|porjonto|se zyada nahi|er beshi na)",
        r"up to \1 lakh",
    ),
    (
        r"(\d+(?:\.\d+)?)\s*crore\s*(?:tak|तक|পর্যন্ত|porjonto|se zyada nahi|er beshi na)",
        r"up to \1 crore",
    ),
    (r"बजट|বাজেট", "budget"),
]

# (pattern, gloss) for romanised Hindi / Bengali: word boundaries.
_ROMAN: list[tuple[str, str]] = [
    (r"\b(ghar|makaan|makan|bari|basha)\b", "home"),
    (r"\b(flat|flat ta|flatta)\b", "flat"),
    (
        r"\b(kitna|kitni|kitne|koto) (hai|ache|achhe|padega|lagbe|dam|price|keemat)?\b|\b(dam|keemat|kimat) (koto|kitna|kitni|kya)\b",
        "price how much",
    ),
    (r"\b(hospital|aspatal|haspatal)\b", "hospital"),
    (r"\b(school|vidyalay|iskul)\b", "school"),
    (r"\b(paas|pass|kachhe|kache|najdik|nazdeek)\b", "near"),
    (r"\b(mata ?pita|maa ?baap|maa ?baba|baba ?ma|parents?|budhe|bujurg)\b", "parents"),
    (r"\b(bachche|bachcha|bacche|chhele ?meye|baccha)\b", "children"),
    (r"\b(parivar|family|poribar)\b", "family"),
    (r"\b(nivesh|investment|invest)\b", "investment"),
    (r"\b(kiraya|bhara|rent)\b", "rent"),
    (
        r"\b(zaroor|zaroori|zaruri|jaruri|jaroori|chahiye hi|hona hi chahiye|lagbei|thaktei hobe|must)\b",
        "must",
    ),
    (r"\b(chahiye|chai|chaichhi|lagbe)\b", "need"),
    (r"\b(dekhna|dekhne|dekhte|dekhbo|dekhabe|visit)\b", "visit see the property"),
    (r"\b(mehenga|mehnga|mahanga|beshi dam|onek dam|dami)\b", "too expensive"),
    (r"\b(sasta|kam daam|kom dam|sosta)\b", "cheaper"),
    (
        r"\b(insaan se baat|kisi se baat|manush er sathe kotha|lok er sathe kotha)\b",
        "talk to a person",
    ),
    (r"\b(call ?back|phone kar(o|na|iye|ben))\b", "call me back"),
    (r"\b(taiyar|ready to move|ready flat)\b", "ready to move"),
    (r"\b(possession|kabza|haat bodol|hastantar)\b", "possession"),
    (r"\b(dusra wala|doosra wala|ditiyo ta|ditiyota|second wala)\b", "the second one"),
    (r"\b(pehla wala|pahla wala|prothom ta|first wala)\b", "the first one"),
    (r"\b(teesra wala|tritiyo ta)\b", "the third one"),
    (r"\b(tulna|compare|kon ta bhalo|kaunsa behtar|konsa achha)\b", "compare which is better"),
    (r"\b(loan|emi|rin)\b", "loan"),
    (r"\b(soch(na|ke)|bhebe dekhi|bhabte hobe)\b", "need time to think"),
    (r"\b(dhanyavad|shukriya|dhonnobad)\b", "thanks"),
    (r"\b(namaste|namaskar|nomoskar)\b", "hello"),
    (r"\b(kal|kaal|agami kal)\b", "tomorrow"),
    (r"\b(nahi chahiye|chai na|lagbe na|pasand nahi|bhalo lageni)\b", "not interested"),
]
# Devanagari and Bengali words (no boundary needed for words longer than 3 letters).
_SCRIPT: list[tuple[str, str]] = [
    ("घर", "home"),
    ("मकान", "home"),
    ("फ्लैट", "flat"),
    ("अपार्टमेंट", "apartment"),
    ("कीमत", "price"),
    ("दाम", "price"),
    ("कितना", "how much"),
    ("कितनी", "how much"),
    ("अस्पताल", "hospital"),
    ("हॉस्पिटल", "hospital"),
    ("स्कूल", "school"),
    ("विद्यालय", "school"),
    ("के पास", "near"),
    ("नज़दीक", "near"),
    ("नजदीक", "near"),
    ("मेट्रो", "metro"),
    ("माता-पिता", "parents"),
    ("माता पिता", "parents"),
    ("बुज़ुर्ग", "parents"),
    ("बच्चे", "children"),
    ("परिवार", "family"),
    ("निवेश", "investment"),
    ("किराया", "rent"),
    ("ज़रूरी", "must"),
    ("जरूरी", "must"),
    ("चाहिए", "need"),
    ("देखना", "visit see the property"),
    ("महंगा", "too expensive"),
    ("महँगा", "too expensive"),
    ("सस्ता", "cheaper"),
    ("किसी से बात", "talk to a person"),
    ("कॉल बैक", "call me back"),
    ("कब्ज़ा", "possession"),
    ("पज़ेशन", "possession"),
    ("दूसरा", "the second one"),
    ("पहला", "the first one"),
    ("तुलना", "compare which is better"),
    ("कौन सा बेहतर", "compare which is better"),
    ("लोन", "loan"),
    ("सोचना", "need time to think"),
    ("धन्यवाद", "thanks"),
    ("नमस्ते", "hello"),
    ("कल", "tomorrow"),
    ("नहीं चाहिए", "not interested"),
    ("उपलब्ध", "available"),
    ("बाड़ि", "home"),
    ("বাড়ি", "home"),
    ("ফ্ল্যাট", "flat"),
    ("অ্যাপার্টমেন্ট", "apartment"),
    ("দাম", "price"),
    ("কত", "how much"),
    ("হাসপাতাল", "hospital"),
    ("স্কুল", "school"),
    ("কাছে", "near"),
    ("মেট্রো", "metro"),
    ("বাবা-মা", "parents"),
    ("বাবা মা", "parents"),
    ("বাচ্চা", "children"),
    ("ছেলেমেয়ে", "children"),
    ("পরিবার", "family"),
    ("বিনিয়োগ", "investment"),
    ("ভাড়া", "rent"),
    ("লাগবেই", "must"),
    ("অবশ্যই", "must"),
    ("লাগবে", "need"),
    ("দেখতে", "visit see the property"),
    ("দেখব", "visit see the property"),
    ("দাম বেশি", "too expensive"),
    ("সস্তা", "cheaper"),
    ("কারো সাথে কথা", "talk to a person"),
    ("পজেশন", "possession"),
    ("দখল", "possession"),
    ("দ্বিতীয়", "the second one"),
    ("প্রথম", "the first one"),
    ("তুলনা", "compare which is better"),
    ("লোন", "loan"),
    ("ভেবে দেখি", "need time to think"),
    ("ধন্যবাদ", "thanks"),
    ("নমস্কার", "hello"),
    ("আগামীকাল", "tomorrow"),
    ("চাই না", "not interested"),
    ("পাওয়া যাবে", "available"),
]
# Place names said in Hindi or Bengali script, glossed to the inventory's English names.
_SCRIPT += [
    ("कोलकाता", "Kolkata"),
    ("कलकत्ता", "Kolkata"),
    ("হাওড়া", "Howrah"),
    ("हावड़ा", "Howrah"),
    ("কলকাতা", "Kolkata"),
    ("साल्ट लेक", "Salt Lake"),
    ("সল্টলেক", "Salt Lake"),
    ("সল্ট লেক", "Salt Lake"),
    ("न्यू टाउन", "New Town"),
    ("নিউটাউন", "New Town"),
    ("নিউ টাউন", "New Town"),
    ("राजारहाट", "Rajarhat"),
    ("রাজারহাট", "Rajarhat"),
    ("बालीगंज", "Ballygunge"),
    ("বালিগঞ্জ", "Ballygunge"),
    ("मुंबई", "Mumbai"),
    ("बेंगलुरु", "Bengaluru"),
    ("दिल्ली", "Delhi"),
    ("पुणे", "Pune"),
    ("हैदराबाद", "Hyderabad"),
    ("चेन्नई", "Chennai"),
    ("गुड़गांव", "Gurgaon"),
    ("गुरुग्राम", "Gurugram"),
    ("नोएडा", "Noida"),
    ("दुबई", "Dubai"),
    ("দুবাই", "Dubai"),
]
_ROMAN_RX = [(re.compile(p), g) for p, g in _ROMAN]
_INDIC = "ऀ-ॿঀ-৿"
_SCRIPT_RX = [
    (re.compile(f"(?<![{_INDIC}])" + re.escape(w) + (f"(?![{_INDIC}])" if len(w) <= 3 else "")), g)
    for w, g in _SCRIPT
]
_INPLACE_RX = [(re.compile(p, re.I), r) for p, r in _INPLACE]
_NUMWORD_BHK = re.compile(
    r"(?<![\w"
    + _INDIC
    + r"])("
    + "|".join(map(re.escape, _NUM_WORDS))
    + r")\s*(?:bhk|बीएचके|বিএইচকে|bedroom)",
    re.I,
)


def ascii_digits(text: str) -> str:
    return (text or "").translate(_DIGITS)


def detect(text: str) -> str:
    t = ascii_digits(text or "")
    letters = re.findall(r"[^\W\d_]", t)
    if not letters:
        return "en"
    if len(BENGALI.findall(t)) / len(letters) >= 0.3:
        return "bn"
    if len(DEVANAGARI.findall(t)) / len(letters) >= 0.3:
        return "hi"
    words = re.findall(r"[a-z']+", t.lower())
    hi = [w for w in words if w in HINGLISH]
    bn = [w for w in words if w in BANGLISH and w not in HINGLISH]
    bn_strong = set(bn) & _BN_STRONG
    hi_strong = set(hi) & _HI_STRONG
    if len(bn) >= 2 and (bn_strong or len(bn) > len(hi)):
        return "banglish"
    if len(hi) >= 2 or (hi_strong and len(words) <= 6):
        return "hinglish"
    if bn_strong and len(words) <= 6:
        return "banglish"
    return "en"


def is_evidence(text: str) -> bool:
    """Enough words to switch language ('ok', 'yes' or '3' keep the current one)."""
    t = ascii_digits(text or "")
    return len(re.findall(r"[^\W\d_]+", t)) >= 3 or bool(DEVANAGARI.search(t) or BENGALI.search(t))


@lru_cache(maxsize=4096)
def gloss(text: str) -> tuple[str, ...]:
    t = ascii_digits(text or "").lower()
    out: list[str] = []
    for rx, g in _ROMAN_RX:
        if g not in out and rx.search(t):
            out.append(g)
    for rx, g in _SCRIPT_RX:
        if g not in out and rx.search(t):
            out.append(g)
    return tuple(out)


@lru_cache(maxsize=4096)
def canonical(text: str) -> str:
    """Text the English rules can read. The caller's words are kept; glosses come after '¦'."""
    t = ascii_digits(text or "")
    t = _NUMWORD_BHK.sub(lambda m: f"{_NUM_WORDS[m.group(1).lower()]} bhk", t)
    for rx, rep in _INPLACE_RX:
        t = rx.sub(rep, t)
    g = gloss(text)
    if g and (detect(text) != "en" or DEVANAGARI.search(text) or BENGALI.search(text)):
        t = f"{t} ¦ {' '.join(g)}"
    return t


def update(state: dict[str, Any], text: str) -> str:
    """Track the caller's language on the call state; returns the language to reply in."""
    lang = detect(text)
    cur = state.get("language") or "en"
    if lang != cur and (is_evidence(text) or lang != "en"):
        state["language"] = lang
        state.setdefault("language_switches", []).append(lang)
    return state.get("language") or "en"


def voice_hint(lang: str) -> dict[str, str]:
    keep = (
        " Keep every number, price, date, distance and property name exactly as given; don't "
        "translate property names."
    )
    instr = {
        "hi": "The caller is speaking Hindi. Reply in natural spoken Hindi." + keep,
        "hinglish": "The caller is mixing Hindi and English. Reply in the same natural Hinglish."
        + keep,
        "bn": "The caller is speaking Bengali. Reply in natural spoken Bengali (Bangla)." + keep,
        "banglish": "The caller is speaking Bengali in English letters. Reply in natural spoken Bengali."
        + keep,
    }.get(lang, "Reply in English unless the caller switches language.")
    return {"language": lang, "reply_language": instr}


# Fixed phrases the engine says itself, in every supported language.
PHRASES: dict[str, dict[str, str]] = {
    "fallback": {
        "en": "I don't have a confirmed answer on that yet. I'll have the team check rather than give you something incorrect.",
        "hi": "इस बारे में अभी मेरे पास पक्की जानकारी नहीं है। गलत जानकारी देने के बजाय मैं टीम से पता करवा देती हूँ।",
        "hinglish": "Iske baare mein abhi mere paas confirmed jaankari nahi hai. Galat batane ke bajaye main team se check karwa deti hoon.",
        "bn": "এ বিষয়ে এখনও আমার কাছে নিশ্চিত তথ্য নেই। ভুল কিছু বলার বদলে আমি টিমকে দিয়ে যাচাই করিয়ে নিচ্ছি।",
        "banglish": "Eta niye ekhono amar kache confirmed tottho nei. Bhul kichu bolar bodole ami team ke diye check koriye nichhi.",
    },
    "ask_location": {
        "en": "Which area or city would you like to live in?",
        "hi": "आप किस इलाके या शहर में घर लेना चाहेंगे?",
        "hinglish": "Aap kis area ya city mein ghar lena chahenge?",
        "bn": "আপনি কোন এলাকা বা শহরে বাড়ি নিতে চান?",
        "banglish": "Apni kon elaka ba shohore bari nite chan?",
    },
    "ask_budget": {
        "en": "What budget do you have in mind, and is that a firm limit or a little flexible?",
        "hi": "आपका बजट कितना है, और क्या यह पक्की सीमा है या थोड़ा ऊपर-नीचे हो सकता है?",
        "hinglish": "Aapka budget kitna hai, aur kya yeh fixed limit hai ya thoda flexible?",
        "bn": "আপনার বাজেট কত, আর সেটা কি একদম নির্দিষ্ট নাকি একটু এদিক-ওদিক হতে পারে?",
        "banglish": "Apnar budget koto, ar seta ki ekdom fixed na ektu flexible?",
    },
    "ask_ceiling": {
        "en": "You said the budget can stretch a little. What is the most you would be comfortable with?",
        "hi": "आपने कहा बजट थोड़ा बढ़ सकता है। ज़्यादा से ज़्यादा कितना आपके लिए ठीक रहेगा?",
        "hinglish": "Aapne kaha budget thoda badh sakta hai. Maximum kitna aapke liye theek rahega?",
        "bn": "আপনি বললেন বাজেট একটু বাড়তে পারে। সর্বোচ্চ কত হলে আপনার সুবিধা হবে?",
        "banglish": "Apni bollen budget ektu barte pare. Maximum koto hole apnar subidha hobe?",
    },
    "ask_bedrooms": {
        "en": "How many bedrooms do you need?",
        "hi": "आपको कितने बेडरूम चाहिए?",
        "hinglish": "Aapko kitne bedroom chahiye?",
        "bn": "আপনার কটা বেডরুম লাগবে?",
        "banglish": "Apnar kota bedroom lagbe?",
    },
    "ask_purpose": {
        "en": "Is this mainly a home for your family, or an investment?",
        "hi": "यह मुख्य रूप से परिवार के रहने के लिए है या निवेश के लिए?",
        "hinglish": "Yeh mainly family ke rehne ke liye hai ya investment ke liye?",
        "bn": "এটা মূলত পরিবারের থাকার জন্য, নাকি বিনিয়োগের জন্য?",
        "banglish": "Eta mainly poribarer thakar jonno, na investment er jonno?",
    },
    "confirm_inferred": {
        "en": "Since {reason}, should being close to a {place} be a must-have?",
        "hi": "क्योंकि {reason}, क्या {place} का पास होना ज़रूरी शर्त होनी चाहिए?",
        "hinglish": "Kyunki {reason}, kya paas mein {place} hona zaroori hai?",
        "bn": "যেহেতু {reason}, কাছে {place} থাকাটা কি অবশ্যই দরকার?",
        "banglish": "Jehetu {reason}, kache {place} thakata ki obosshoi dorkar?",
    },
    "clarify_which": {
        "en": "Which one do you mean: {options}?",
        "hi": "आप किसकी बात कर रहे हैं: {options}?",
        "hinglish": "Aap kiski baat kar rahe hain: {options}?",
        "bn": "আপনি কোনটার কথা বলছেন: {options}?",
        "banglish": "Apni konta r kotha bolchhen: {options}?",
    },
    "no_match": {
        "en": "Nothing available right now meets all of your must-haves. Would you be open to changing {relax}?",
        "hi": "अभी उपलब्ध कोई भी प्रॉपर्टी आपकी सभी ज़रूरी शर्तें पूरी नहीं करती। क्या आप {relax} में बदलाव पर विचार करेंगे?",
        "hinglish": "Abhi available koi bhi property aapki saari zaroori shartein poori nahi karti. Kya aap {relax} change karne ke liye open hain?",
        "bn": "এই মুহূর্তে কোনো প্রপার্টি আপনার সব জরুরি শর্ত পূরণ করছে না। আপনি কি {relax} বদলানোর কথা ভাববেন?",
        "banglish": "Ei muhurte kono property apnar sob joruri shorto puron korche na. Apni ki {relax} bodlanor kotha bhabben?",
    },
    "offer_visit": {
        "en": "Would you like to see it in person? I can check visit times.",
        "hi": "क्या आप इसे खुद देखना चाहेंगे? मैं विज़िट का समय देख सकती हूँ।",
        "hinglish": "Kya aap ise khud dekhna chahenge? Main visit ke time check kar sakti hoon.",
        "bn": "আপনি কি নিজে গিয়ে দেখতে চান? আমি ভিজিটের সময় দেখে নিতে পারি।",
        "banglish": "Apni ki nije giye dekhte chan? Ami visit er somoy dekhe nite pari.",
    },
    "handoff": {
        "en": "I'll pass this to our sales team with everything we've discussed, so you don't have to repeat yourself.",
        "hi": "मैं यह सब हमारी सेल्स टीम तक पहुँचा देती हूँ, ताकि आपको दोबारा बताना न पड़े।",
        "hinglish": "Main yeh sab hamari sales team tak pahuncha deti hoon, taaki aapko dobara batana na pade.",
        "bn": "আমি আমাদের সেলস টিমকে সব জানিয়ে দিচ্ছি, যাতে আপনাকে আবার বলতে না হয়।",
        "banglish": "Ami amader sales team ke sob janiye dichhi, jate apnake abar bolte na hoy.",
    },
}


def tr(key: str, lang: str, **kw: Any) -> str:
    table = PHRASES[key]
    text = table.get(lang) or table["en"]
    return text.format(**kw) if kw else text
