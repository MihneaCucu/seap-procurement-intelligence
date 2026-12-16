"""Resolve Romanian names only within the preselected A4 pilot records."""

from collections.abc import Mapping, Sequence
import re
import unicodedata


def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


# These aliases identify contracting authorities, never amounts or winning records.
GORJ = "directia generala de asistenta sociala si protectia copilului gorj"
TARGOVISTE = "spitalul judetean de urgenta targoviste"
CONSTANTA = "spitalul clinic de pneumoftiziologie constanta"
HOSPITAL = "spital"
HOSPITALS = "spitale"
DGASPC = "dgaspc"
DIRECTORATE = "directia generala de asistenta sociala si protectia copilului"

PILOT_AUTHORITIES = {
    "DA40892403": TARGOVISTE,
    "DA40953191": GORJ,
    "DA40737840": CONSTANTA,
}

# Location-only shorthand is limited to the three reviewed pilot buyers.
PILOT_PLACES = {"targoviste": TARGOVISTE, "constanta": CONSTANTA, "gorj": GORJ}

ALIASES = {
    GORJ: (GORJ, "dgaspc gorj", "dgaspc din gorj"),
    TARGOVISTE: (TARGOVISTE, "spital targoviste", "spital din targoviste", "spital judetean targoviste",
                 "spital judetean din targoviste", "spital judetean de urgenta din targoviste"),
    CONSTANTA: (CONSTANTA, "spital constanta", "spital din constanta",
                "spital clinic de pneumoftiziologie din constanta"),
}


def _simplify(text: str) -> str:
    text = re.sub(r"\bd\.\s*g\.\s*a\.\s*s\.\s*p\.\s*c\b\.?", "dgaspc", text)
    return re.sub(r"\bspital(?:ul|ului)\b", "spital", text)


def exact_buyer_suffix(words: str, records: Sequence[Mapping]) -> tuple[str, str | None]:
    """Mask a complete buyer name before parsing numbers and places in the question."""
    match = re.search(r"\b(?:pentru|la) (.+)$", words)
    if not match:
        return words, None
    target = match[1].rstrip(" ?!.")
    if not target or target in (HOSPITAL, HOSPITALS, DGASPC) or re.search(r"\bda[ -]?\d+", target):
        return words, None
    for record in records:
        if not isinstance(record, Mapping):
            continue
        name = record.get("authority_name")
        if isinstance(name, str) and normalize(name).rstrip(".") == target:
            return words[:match.start()].strip(), authority_name(record)
    return words, None


# Uppercase is reserved for an internal placeholder after normalization. A
# buyer's own numbers, dates and place names must not become query filters.
BUYER = "BUYER"


def mask_buyers(words: str, records: Sequence[Mapping]) -> tuple[str, tuple[str, ...]]:
    """Match complete names in any position, resolving overlaps longest first."""
    candidates = {}
    for record in records:
        if not isinstance(record, Mapping) or not isinstance(record.get("authority_name"), str):
            continue
        name = normalize(record["authority_name"]).rstrip(".")
        if not name or name not in words or name in (HOSPITAL, HOSPITALS, DGASPC):
            continue
        if not re.search("[a-z]", name) or re.search(r"\bda[ -]?\d+", name):
            continue
        candidates[name] = authority_name(record)
    if not candidates:
        return words, ()
    # Only names actually present in this short question enter the pattern.
    pattern = "|".join(re.escape(name) for name in sorted(candidates, key=len, reverse=True))
    names = []

    def mask(match):
        names.append(candidates[match[0]])
        return BUYER

    masked = re.sub(r"(?<!\w)(?:" + pattern + r")(?!\w)", mask, words)
    return masked, tuple(dict.fromkeys(names))


# At these positions a previously unseen subject must not disappear from
# the requested scope. Full names and reviewed aliases are already masked.
SUBJECT = re.compile(
    r"\b(?:are|au|(?:platit|cheltuit) in total|da[ -]?\d+ (?:si|sau)|"
    r"(?:raportat|inregistrat|publicat|cumparat|platit|achizitionat)\w* de(?: catre|(?! catre\b))) "
    r"(?!(?:BUYER|da\d*|spital\w*|dgaspc|instituti\w*|autoritat\w*|achiziti\w*|fis\w*|"
    r"(?:cel|cea|cei|cele)|mai|fiecare|toate|ambele|un|o|impreuna|in|din|cu|la|pe|pentru|"
    r"sub|peste|fost|costat|cumparat|achizitionat|platit|comandat|cheltuit|raportat|inregistrat|"
    r"pret\w*|cantitat\w*|valo\w*|total\w*|sum\w*|numar\w*|topuri\w*)\b)[a-z]+\b"
)


def _unknown_buyer(text: str) -> bool:
    """Reject unresolved subjects and qualifiers rather than broadening the answer."""
    if SUBJECT.search(text) or re.search(r"\bBUYER,\s*(?:sucursala|filiala|punct(?:ul)? de lucru)\b", text):
        return True
    # Do not accept the first half of a longer name, even if it is itself a
    # buyer. A complete name may be followed by a predicate or another filter.
    for match in re.finditer(r"\bBUYER\b", text):
        rest = text[match.end():].lstrip()
        if re.match(r"[\w-]", rest) and not re.match(
            r"(?:a|au|are|este|e|mai (?:mare|mic|scump|ieftin)\w*|in|pe|pentru|cu|si|sau|din|la|"
            r"fata|da\d*|ce|cat\w*|care|unde|"
            r"pret\w*|total\w*|valo\w*|sum\w*|cantitat\w*|sub|peste|fara|[tq]\d|20\d\d)\b", rest
        ):
            return True
    # A fronted subject can lack an institution keyword or a preposition.
    # Known names are already masked. Leave ordinary question openings alone.
    if re.match(r"^[a-z][\w .-]*?(?:[:,]|\s+(?:a|au|are)\s+)", text) and not re.match(
        r"(?:ce|cat\w*|care|cine|cum|unde|cand|de|in|din|inainte|dupa|pana|pentru|pe|la|cu|fara|intre|dintre|"
        r"da\d*|[tq]\d|trim\w*|daca|desi|ignor\w*|exclu\w*|arat\w*|da-mi|compar\w*|"
        r"pret\w*|total\w*|sum\w*|valor\w*|valoar\w*|cantitat\w*|numar\w*|raport\w*|"
        r"detalii\w*|achiziti\w*|spital\w*|dgaspc|loc_pilot|un|o|toate|ambele|calcul\w*)\b", text
    ):
        return True
    # Buyer after the verb, e.g. 'cât a plătit [buyer] în total?'.
    return bool(re.search(
        r"\b(?:a|au) (?:platit|cumparat|comandat|achizitionat|cheltuit|inregistrat|raportat) "
        r"(?!(?:BUYER|loc_pilot|spital\w*|dgaspc|in|pe|pentru|la|din|cu|mai|cel|cat\w*|fiecare|"
        r"un|o|ace\w*|ambele|cele|toate|instituti\w*|da\d*|sub|peste|top\w*|hartie|"
        r"pret\w*|sum\w*|valoar\w*|total\w*|efectiv)\b)[a-z]+\b", text
    ))


def _pilot_buyers(text: str) -> tuple[str, list[str]] | None:
    remaining = _simplify(text).replace(BUYER, "loc_pilot")
    remaining = re.sub(r"\bdgaspc (?:din|in) (?:judetul )?gorj\b", "dgaspc gorj", remaining)
    remaining = re.sub(r"\bspital in (?:municipiul )?(targoviste|constanta)\b", r"spital \1", remaining)
    # "în total" qualifies a measurement, but "în Cluj" qualifies the buyer.
    if re.search(r"\b(?:dgaspc|spital|spitale(?:le|lor)?) in "
                 r"(?!(?:total|da[ -]?\d+|anul|achizitia|fisa|export|catalog|pilot|[12]\d{3})\b)", remaining):
        return None
    if re.search(r"\b(?:fara|exclude|excluzand|ignora|cu exceptia|nu)\s+(?:spital|spitale(?:le|lor)?|dgaspc|directia)\b", remaining):
        return None
    names = []
    for name, aliases in ALIASES.items():
        for alias in aliases:
            remaining, count = re.subn(r"\b" + _simplify(alias) + r"\b", "loc_pilot", remaining)
            if count:
                names.append(name)
    if re.search(r"\b(?:primari[ae]\w*|consiliul|ministerul|universitatea|scoala|directia|agentia|"
                 r"liceul|colegiul|gradinita|comuna|centrul|institutul|biblioteca|muzeul|politia)\b",
                 remaining):
        return None
    # A bare name can be resolved against the available cards. Never discard an
    # unknown qualifier such as a different county and silently use the pilot one.
    for match in re.finditer(r"\b(spital|spitale(?:le|lor)?|dgaspc)\b", remaining):
        suffix = remaining[match.end():].lstrip()
        if suffix and re.match(r"\w", suffix) and not re.match(
            r"(?:a|au|are|in|pe|pentru|cu|si|sau|din da\d+|la|fata|da\d+)\b", suffix
        ):
            return None
        if match[1].startswith("spitale"):
            names.append(HOSPITALS)
        else:
            names.append(HOSPITAL if match[1] == "spital" else DGASPC)
    return remaining, names


def mentioned_authorities(text: str) -> tuple[str, ...] | None:
    """Return canonical names, or None when an institution cannot be resolved safely."""
    resolved = _pilot_buyers(text)
    if resolved is None:
        return None
    remaining, names = resolved
    # Resolve place names only after checking full and qualified institution names.
    # An unrecognized qualifier must never turn into a comparison of the default pair.
    for place, buyer in PILOT_PLACES.items():
        pattern = rf"\b(?:(?:municipiul|judetul) )?{place}\b"
        if re.search(pattern, remaining):
            names.append(buyer)
            remaining = re.sub(pattern, "loc_pilot", remaining)
    if re.search(r"\b(?:municipiul|judetul)\b", remaining):
        return None
    # "La care achiziție" introduces a question, not a buyer. Preserve the
    # rest so that an unresolved place still blocks the comparison.
    remaining = re.sub(
        r"\bla care (?=(?:achizitie|fisa|dintre (?:cele|achizitiile|fisele|loc_pilot|da\d+))\b)",
        "care ", remaining,
    )
    # Apply the same location checks to both sides of "față de X, la Y".
    remaining = re.sub(r"\bfata de (?!(?:pret\w*|valoare\w*|total\w*|cantitat\w*)\b)", "la ", remaining)
    # Resolve both ends of a location list, regardless of which one was named first.
    if re.search(r"\b(?:pentru|la(?! (?:ce|cat) (?:pret|sum|valoar|cantitat|total)\w*\b)) "
                 r"(?!loc_pilot\b|si\b|sau\b|da\b|da\d|spital\w*\b|dgaspc\b|achiziti\w*\b|"
                 r"fis\w*\b|toate\b|ambele\b|cele\b|cei (?=\d)|intreaga achizitie\b|anul\b|trim\w*\b|(?:[tq]\s*)?\d|"
                 r"harti(?:e|a)\b|a4\b|un\b|o\b|fiecare\b|total\w*\b|pret\w*\b|cantitat\w*\b)"
                 r"[a-z]+\b", remaining):
        return None
    if re.search(r"\bloc_pilot,\s*(?!loc_pilot\b|da\d|spital\w*\b|dgaspc\b)[a-z]+[?.!]*$", remaining):
        return None
    if _unknown_buyer(remaining.replace("loc_pilot", BUYER)):
        return None
    if "loc_pilot" in remaining:
        # A repeated preposition may join two resolved names, never an unknown one.
        remaining = re.sub(r"\b(si|sau) (?:la|pentru|din|in) loc_pilot\b", r"\1 loc_pilot", remaining)
        for first, second in re.findall(r"\b([a-z_]+) (?:si|sau) ([a-z_]+)\b", remaining):
            pair = {first, second}
            if "loc_pilot" in pair and pair - {"loc_pilot", "dgaspc", "spital", "spitale"}:
                return None
    if re.search(r"\b(?:din|in|loc_pilot (?:si|sau)) (?!loc_pilot\b|da[ -]?\d+|[tq]\s*\d|trim\w*\b|"
                 r"anul\b|datele\b|export\w*\b|catalog\w*\b|achiziti\w*\b|fis\w*\b|pilot\w*\b|extras\w*\b|"
                 r"(?:acest (?:grup|lot|set|extras)|aceasta (?:lista|selectie))(?: de (?:achizitii|fise))?(?=[,.:;!?]|$)|"
                 r"fiecare (?:achizitie|fisa)\b|cele\b|toate\b|ambele\b|total\w*\b|spital\w*\b|dgaspc\b|vanzare\b|care\b|"
                 r"lei\b|ron\b|bani\b|afara\b|valoare\w*\b|suma\b)[a-z]+\b", remaining):
        return None
    return tuple(dict.fromkeys(names))


def authority_name(record) -> str:
    value = record.get("authority_name")
    if not isinstance(value, str):
        return ""
    normalized = _simplify(normalize(value))
    for name, aliases in ALIASES.items():
        if normalized in map(_simplify, aliases):
            return name
    return normalized
