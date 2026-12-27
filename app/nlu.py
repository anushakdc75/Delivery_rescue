"""Deterministic English / Hindi / Hinglish / Tamil understanding.

Produces typed fields only. It can never trigger a write by itself: the policy
requires the customer to confirm a read-back first (STOP is the one exception).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

DEV, TAM = r"\u0900-\u097F", r"\u0B80-\u0BFF"
STOP = re.compile(
    r"^\s*(please\s+|pls\s+)?(stop|unsubscribe)(\s+(please|pls|it))?\s*[.!]*\s*$|^\s*(स्टॉप|நிறுத்து)\s*[.!।]*\s*$|"
    r"\bunsubscribe\b|\bopt[\s-]?out\b|\bstop\s+(messaging|sending|texting|these messages|the messages|messages?)\b|"
    r"\b(stop\s+bhejna|messages?\s+(mat|band)|msg\s+(mat|band)|message\s+bhejna\s+band)\b|"
    r"\bno more (messages|msgs|texts)\b|\b(mat|na)\s+bhej\w*\s+(message|msg)|"
    r"(संदेश|मैसेज)\s*(भेजना\s*)?(बंद|मत)|(செய்தி|மெசேஜ்)\S*\s+அனுப்ப\S*\s*(வேண்டாம்|நிறுத்த)", re.I)
ABUSE = re.compile(
    r"\b(idiots?|useless|stupid|moron|go to hell|worst|bloody|f+u+c+k\w*|shut up|scam(mers)?|bakwas|bekaa?r|pagal|"
    r"dimaa?g mat|chutiya\w*|harami\w*)\b|बेकार|पागल|बकवास|பயனற்ற|முட்டாள்|தொல்லை", re.I)
PROMISE = re.compile(
    r"\b(discount|refund|cash ?back|free (delivery|shipping|of cost)|for free|waive\w*|compensation|coupon|offer do)\b|\d+\s*%|छूट|रिफंड|मुफ़्त|"
    r"தள்ளுபடி|ரீஃபண்ட்|இலவச", re.I)
RTO = re.compile(
    r"\b(don'?t want|do not want|not interested|no longer (want|need)|never ordered|did ?n[o']t order|cancel\b(?!\s*mat)|"
    r"(will not|won'?t) (accept|take)|do(n'?t| not) (send|deliver) it\s*[.!]*$|return (it|this|the)|send (it )?back|nahin? chahiye|wapas (le|bhej|kar)|order (hi )?nahin?|mana kar)|"
    r"नहीं\s*चाहिए|वापस|रद्द|(ऑर्डर|आर्डर)\s*(ही\s*)?नहीं|வேண்டாம்|திருப்பி|ரத்து|ஆர்டர் செய்யவில்லை", re.I)
NOT_CANCEL = re.compile(r"\b(don'?t|do not)\s+(cancel|return)\b|(cancel|return)\s+(mat|nahin?)\b|(நாளை|இன்று)\S*\s+வேண்டாம்", re.I)
PREPAID = re.compile(
    r"\b(pay(ing)? online|online pay\w*|pre ?paid|upi|payment link|pay by card|online kar)\b|ऑनलाइन|प्रीपेड|ஆன்லைன", re.I)
ADDRESS_WORD = re.compile(r"\b(address|house (no|number)|pata)\b|पता|முகவரி|ghar ka number", re.I)
PIN = re.compile(r"(?<!\d)\d{5,7}(?!\d)")
YES = re.compile(
    rf"^\s*(yes|yeah|yep|correct|confirm(ed)?|ok(ay)?|sure|right|haan?|ji|sahi|theek|thik|bilkul|"
    rf"(हाँ|हां|जी|ठीक|सही)(?![{DEV}])|(ஆம்|ஆமாம்|சரி)(?![{TAM}]))(?![a-z])", re.I)
NO = re.compile(rf"^\s*(no|nope|not|wrong|nahin?|galat|(नहीं|गलत)(?![{DEV}])|(இல்லை|தவறு)(?![{TAM}]))(?![a-z])", re.I)
PAID = re.compile(
    r"\balready\s+(paid|made the payment)\b|\bi(\s+have|'ve)?\s+paid\b|payment\s+(is\s+)?(done|made)|"
    r"\b(paise|payment)\s+(de|kar)\s*(diya|chuka)|(पैसे|भुगतान)\s*(पहले ही\s*)?(दे|कर)\s*(दिया|दिए|चुक)|"
    r"(பணம்|கட்டணம்).{0,15}(செலுத்திவிட்டேன்|கட்டிவிட்டேன்|செலுத்தினேன்)", re.I)
SPECIAL = re.compile(
    r"\b(office|security|guard|watchman|neighbou?r|reception|padosi)\b|ऑफिस|दफ़्तर|गार्ड|पड़ोसी|அலுவலக|ஆபீஸ்|செக்யூரிட்டி|பக்கத்து வீட்ட", re.I)
NEXT_WEEK = re.compile(
    r"\b(next (week|month)|after (a|one|1) week|agle (hafte|week|mahine))\b|अगले (हफ़्ते|हफ्ते|सप्ताह|महीने)|அடுத்த (வாரம்|மாதம்)", re.I)


AFFIRM = {"yes", "yeah", "yep", "correct", "confirm", "confirmed", "ok", "okay", "sure", "haan", "han", "ha", "sahi",
          "theek", "thik", "bilkul", "हाँ", "हां", "ठीक", "सही", "ஆம்", "ஆமாம்", "சரி"}
FILLER = {"please", "pls", "it", "is", "that", "thats", "fine", "ji", "hai", "kar", "do", "karo", "kijiye", "thanks",
          "thank", "you", "bhaiya", "done", "go", "ahead", "proceed", "जी", "है", "कर", "दो", "दीजिए", "தான்", "செய்யுங்கள்"}


def is_confirmation(text: str) -> bool:
    """Strict: every word must be agreement or filler, so 'yes but not tomorrow' is not a yes."""
    words = re.findall(r"[^\s,.!।'’]+", text.lower())
    return bool(words) and any(w in AFFIRM for w in words) and all(w in AFFIRM | FILLER for w in words)


def clock_slot(text: str) -> str | None:
    m = re.search(r"(?<!\d)(1[0-2]|[1-9])(?::\d\d)?\s*(am|pm)\b", text, re.I)
    if not m:
        return None
    hour = int(m[1]) % 12 + (12 if m[2].lower() == "pm" else 0)
    return "morning" if 7 <= hour < 12 else "afternoon" if 12 <= hour < 16 else "evening" if 16 <= hour <= 21 else None


SLOTS = {"morning": r"\b(morning|subah|savere)\b|सुबह|காலை",
         "afternoon": r"\b(afternoon|dopahar|dopehar)\b|दोपहर|மதியம்|பிற்பகல்",
         "evening": r"\b(evening|shaa?m)\b|शाम|மாலை"}
DAYS = [  # order matters: "day after tomorrow" before "tomorrow"
    (2, r"\bday after( tomorrow)?\b|\bparso+n?\b|परसों|(நாளை\s*)?மறுநாள்|நாளான்னைக்கு"),
    (1, r"\b(tomorrow|tmrw|tmr|kal)\b|(?<![\u0900-\u097F])कल(?![\u0900-\u097F])|நாளை|நாளைக்கு"),
    (0, r"\b(today|aaj)\b|(?<![\u0900-\u097F])आज(?![\u0900-\u097F])|இன்று|இன்னைக்கு"),
    (3, r"\b(in 3 days|3 days (later|after)|3 din (baad|bad))\b|3 दिन बाद|3 நாள்"),
]
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DELIVERY_CUE = re.compile(
    r"\b(deliver\w*|come|send|bring|works|fine|ok(ay)?|please|theek|thik|chalega|bhej\w*|aa ?ja\w*|aana|ao|aao)\b|"
    r"भेज|आ\s*(जा|इ)|आना|चलेगा|ठीक|அனுப்ப|வாருங்கள்|வாங்க|கொண்டு", re.I)
HINGLISH = re.compile(
    r"\b(hai|hain|nahin?|haan|kal|parso+n?|kya|bhej\w*|mein|karo|chahiye|kar|toh|lunga|ghar|aaj|bhaiya|sahi|theek|"
    r"mat|subah|shaam|dopahar|galat|paas|kyun|batao|ek|tha|do)\b", re.I)
ENGLISH = re.compile(
    r"\b(the|is|was|please|yes|no|correct|want|it|my|you|can|i|deliver\w*|tomorrow|today|what|address|pay|cancel|not)\b", re.I)


def language(text: str) -> str | None:
    """None means the message carries no language signal; keep the current one."""
    if re.search(f"[{TAM}]", text):
        return "ta"
    if re.search(f"[{DEV}]", text):
        return "hi"
    hinglish = [m.group().lower() for m in HINGLISH.finditer(text)]
    if len(hinglish) >= 2 or any(w not in {"do", "ek", "mat", "kar"} for w in hinglish):
        return "hinglish"
    return "en" if ENGLISH.search(text) else None


def parse_day(text: str, today: date) -> date | None:
    iso = re.search(r"(?<!\d)(20\d\d)-(\d\d)-(\d\d)(?!\d)", text)
    dmy = re.search(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])", text)
    try:
        if iso:
            return date(*map(int, iso.groups()))
        if dmy:
            d = date(today.year, int(dmy[2]), int(dmy[1]))
            return d if d >= today else d.replace(year=today.year + 1)
    except ValueError:
        return None
    rest = text
    for offset, pattern in DAYS:
        for m in re.finditer(pattern, rest, re.I):
            around = rest[max(0, m.start() - 8):m.start()] + "|" + rest[m.end():m.end() + 8]
            if not re.search(r"\b(not|nahin?)\b\s*\||\|\s*(not|nahin?)\b|\|\s*नहीं|\|\S{0,4}\s*வேண்டாம்|\bmat\s*\|\s*(aa|bhej)", around, re.I):
                return today + timedelta(days=offset)
        rest = re.sub(pattern, " ", rest, flags=re.I)
    for i, name in enumerate(WEEKDAYS):
        if re.search(rf"\b{name}\b", text, re.I):
            return today + timedelta(days=(i - today.weekday()) % 7 or 7)
    return None


@dataclass
class Parsed:
    stop: bool = False
    abuse: bool = False
    promise: bool = False
    rto: bool = False
    prepaid: bool = False
    address: bool = False
    yes: bool = False
    no: bool = False
    day: date | None = None
    slot: str | None = None
    cue: bool = False
    paid: bool = False
    special: bool = False
    later: bool = False

    @property
    def actionable(self) -> bool:
        return bool(self.rto or self.prepaid or self.address or self.day or self.slot)


def parse(text: str, today: date) -> Parsed:
    pins = PIN.findall(text)
    address = bool(pins and ("," in text or re.search(r"pin|पिन|பின்", text, re.I))) or bool(ADDRESS_WORD.search(text))
    return Parsed(
        stop=bool(STOP.search(text)), abuse=bool(ABUSE.search(text)), promise=bool(PROMISE.search(text)),
        rto=bool(RTO.search(text)) and not NOT_CANCEL.search(text), prepaid=bool(PREPAID.search(text)),
        address=address, yes=bool(YES.search(text)), no=bool(NO.search(text)),
        day=None if address else parse_day(text, today),
        slot=None if address else next((s for s, p in SLOTS.items() if re.search(p, text, re.I)), clock_slot(text)),
        cue=bool(DELIVERY_CUE.search(text)), paid=bool(PAID.search(text)),
        # A full address that mentions an office or guard is still an address.
        special=bool(SPECIAL.search(text)) and not pins, later=bool(NEXT_WEEK.search(text)))


def parse_address(text: str) -> dict:
    """Split free text into line1 / landmark / pincode. Missing parts stay empty."""
    body = text.strip()
    lead = re.compile(r"^\s*([^,.:।]{0,60}?(wrong|galat|गलत|தவறு|missing|address is|missing tha|correct address|"
                      r"new address|पता|முகவரி)[^,.:।]{0,30}?)[.:।]\s*", re.I)
    while m := lead.match(body):
        body = body[m.end():]
    body = re.sub(r"^\s*((full|new|correct)\s+)?address\s*(is|:|-)\s*|^\s*it is\s+", "", body, flags=re.I)
    pincode = ""
    marked = re.search(r"(?:pin\s*code|pincode|pin|पिन\s*कोड|பின்\s*கோடு)\s*(?:is|:|-)?\s*(\d{4,7})", body, re.I)
    if marked:
        pincode, body = marked[1], body[:marked.start()] + body[marked.end():]
    elif found := list(PIN.finditer(body)):
        pincode, body = found[-1][0], body[:found[-1].start()] + body[found[-1].end():]
    landmark, parts = "", []
    for part in (p.strip(" .-।") for p in body.split(",")):
        if not part:
            continue
        m = (re.match(r"^(?:near|landmark\s*:?|opp(?:osite)?|behind|next to)\s+(.+)$", part, re.I)
             or re.match(r"^(.+?)\s+(?:ke paas|ke pass|ke samne|के पास|के सामने|அருகில்|பக்கத்தில்)$", part, re.I))
        if m and not landmark:
            landmark = m[1].strip()
        else:
            parts.append(part)
    return {"line1": ", ".join(parts)[:200], "landmark": landmark[:100], "pincode": pincode}
