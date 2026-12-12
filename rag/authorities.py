"""Resolve Romanian names only within the preselected A4 pilot records."""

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


def mentioned_authorities(text: str) -> tuple[str, ...] | None:
    """Return canonical names, or None when an institution cannot be resolved safely."""
    remaining = _simplify(text)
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
            remaining, count = re.subn(r"\b" + _simplify(alias) + r"\b", " ", remaining)
            if count:
                names.append(name)
    if re.search(r"\b(?:primari[ae]\w*|consiliul|ministerul|universitatea|scoala|directia|agentia)\b",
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
            names.append(HOSPITAL if match[1] == "spital" else GORJ)
    # Resolve place names only after checking full and qualified institution names.
    # An unrecognized qualifier must never turn into a comparison of the default pair.
    for place, buyer in PILOT_PLACES.items():
        pattern = rf"\b(?:(?:municipiul|judetul) )?{place}\b"
        if re.search(pattern, remaining):
            names.append(buyer)
            remaining = re.sub(pattern, "loc_pilot", remaining)
    if re.search(r"\b(?:municipiul|judetul)\b", remaining):
        return None
    # Resolve both ends of a location list, regardless of which one was named first.
    if re.search(r"\bpentru (?!loc_pilot\b|da\b|da\d|spital\w*\b|dgaspc\b|achiziti\w*\b|"
                 r"fis\w*\b|toate\b|ambele\b|cele\b|anul\b|trim\w*\b|(?:[tq]\s*)?\d|"
                 r"hartie\b|a4\b|un\b|o\b|fiecare\b|total\w*\b|pret\w*\b|cantitat\w*\b)"
                 r"[a-z]+(?:[ -][a-z]+)?(?=\s+(?:si|sau)\b|[,?.!]|$)", remaining):
        return None
    if re.search(r"\bloc_pilot,\s*(?!loc_pilot\b|da\d|spital\w*\b|dgaspc\b)[a-z]+[?.!]*$", remaining):
        return None
    if "loc_pilot" in remaining:
        for first, second in re.findall(r"\b([a-z_]+) (?:si|sau) ([a-z_]+)\b", remaining):
            pair = {first, second}
            if "loc_pilot" in pair and pair - {"loc_pilot", "dgaspc", "spital", "spitale"}:
                return None
    if re.search(r"\b(?:din|in|loc_pilot (?:si|sau)) (?!loc_pilot\b|da[ -]?\d+|[tq]\s*\d|trim\w*\b|"
                 r"anul\b|export\w*\b|catalog\w*\b|achiziti\w*\b|fis\w*\b|pilot\w*\b|extras\w*\b|"
                 r"cele\b|toate\b|ambele\b|total\w*\b|spital\w*\b|dgaspc\b|vanzare\b|care\b|"
                 r"lei\b|ron\b|afara\b|valoare\w*\b|suma\b)[a-z]+\b", remaining):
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
