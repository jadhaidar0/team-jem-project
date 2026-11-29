"""
continents.py - Radio Passport (GIN446 Group 06)

Maps ISO 3166-1 alpha-2 country codes to continents, because the Radio
Browser API gives no continent. Grouping follows the UN geoscheme
(Central America and the Caribbean count as North America).

Used by /countries; Jad can reuse it for the "every continent" badge.
"""

CONTINENTS = (
    "Africa",
    "Asia",
    "Europe",
    "North America",
    "South America",
    "Oceania",
)

OTHER = "Other"

# Antarctic territories (AQ, BV, TF) are not mapped here: api_client.py blocks them.

_CODES = {
    "Africa": """
        DZ AO BJ BW BF BI CV CM CF TD KM CG CD CI DJ EG GQ ER SZ ET GA GM GH
        GN GW KE LS LR LY MG MW ML MR MU YT MA MZ NA NE NG RE RW SH ST SN SC
        SL SO ZA SS SD TZ TG TN UG EH ZM ZW IO
    """,
    "Asia": """
        AF AM AZ BH BD BT BN KH CN CY GE HK IN ID IR IQ IL JP JO KZ KW KG LA
        LB MO MY MV MN MM NP KP OM PK PS PH QA SA SG KR LK SY TW TJ TH TL TR
        TM AE UZ VN YE
    """,
    "Europe": """
        AL AD AT BY BE BA BG HR CZ DK EE FO FI FR DE GI GR GG HU IS IE IM IT
        JE XK LV LI LT LU MT MD MC ME NL MK NO PL PT RO RU SM RS SK SI ES SJ
        SE CH UA GB VA AX
    """,
    "North America": """
        AI AG AW BS BB BZ BM BQ VG CA KY CR CU CW DM DO SV GL GD GP GT HT HN
        JM MQ MX MS NI PA PR BL KN LC MF PM VC SX TT TC US VI UM
    """,
    "South America": """
        AR BO BR CL CO EC FK GF GY PY PE SR UY VE GS
    """,
    "Oceania": """
        AS AU CK FJ PF GU KI MH FM NR NC NZ NU NF MP PW PG PN WS SB TK TO TV
        VU WF CX CC HM
    """,
}

CONTINENT_BY_CODE = {
    code: continent
    for continent, codes in _CODES.items()
    for code in codes.split()
}


def continent_of(code):
    """Return the continent for a 2-letter country code, or "Other"."""
    return CONTINENT_BY_CODE.get((code or "").upper(), OTHER)


def group_by_continent(countries):
    """Group country dicts (with "iso_3166_1" and "name") by continent.

    Returns a list of (continent, countries) pairs in CONTINENTS order,
    each group sorted A to Z, skipping empty continents; "Other" comes last.
    """
    groups = {}
    for c in countries:
        groups.setdefault(continent_of(c["iso_3166_1"]), []).append(c)
    order = CONTINENTS + (OTHER,)
    return [
        (name, sorted(groups[name], key=lambda c: c["name"]))
        for name in order
        if name in groups
    ]