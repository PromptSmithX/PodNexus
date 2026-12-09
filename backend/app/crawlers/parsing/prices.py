import re
from decimal import Decimal, InvalidOperation

# ISO 4217 codes accepted without converting currency or guessing a country from '$'.
CURRENCIES = frozenset(
    "AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BOV BRL BSD BTN BWP BYN BZD CAD CDF CHE CHF CHW CLF CLP CNY COP COU CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MXV MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD USN UYI UYU UYW UZS VED VES VND VUV WST XAF XAG XAU XBA XBB XBC XBD XCD XCG XDR XOF XPD XPF XPT XSU XTS XUA XXX YER ZAR ZMW ZWG".split()
)


def parse_decimal(raw: str | int | float | None, locale: str | None = None) -> Decimal | None:
    if raw is None or isinstance(raw, bool):
        return None
    match = re.search(r"[-+]?\d[\d\s\u00a0\u202f.,']*", str(raw))
    if not match:
        return None
    value = re.sub(r"[\s\u00a0\u202f']", "", match.group()).rstrip(".,")
    comma_decimal = bool(
        locale
        and locale.lower().split("-")[0].split("_")[0] in {"de", "fr", "es", "it", "pt", "nl", "vi"}
    )
    if "," in value and "." in value:
        decimal_separator = "," if value.rfind(",") > value.rfind(".") else "."
        value = value.replace("." if decimal_separator == "," else ",", "")
        value = value.replace(decimal_separator, ".")
    elif "," in value:
        tail = value.rsplit(",", 1)[1]
        value = value.replace(",", "." if len(tail) != 3 or comma_decimal else "")
    elif "." in value and (
        value.count(".") > 1 or (comma_decimal and len(value.rsplit(".", 1)[1]) == 3)
    ):
        value = value.replace(".", "")
    try:
        result = Decimal(value)
        return result if result.is_finite() else None
    except InvalidOperation:
        return None


def currency_code(raw: str | None) -> str | None:
    if not raw:
        return None
    if raw.strip().upper() in CURRENCIES:
        return raw.strip().upper()
    tokens: list[str] = re.findall(r"\b[A-Z]{3}\b", raw)
    for token in tokens:
        if token in CURRENCIES:
            return token
    if "€" in raw:
        return "EUR"
    if "£" in raw:
        return "GBP"
    # '$' and '¥' alone are ambiguous; a separate observed code must disambiguate.
    return None


def parse_count(raw: str | int | float | None) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    value = str(raw).strip()
    if re.search(r"\d\s*[kKmM+]", value):
        return None
    match = re.fullmatch(r"\d+(?:[, .\u00a0]\d{3})*", value)
    return int(re.sub(r"\D", "", value)) if match else None
