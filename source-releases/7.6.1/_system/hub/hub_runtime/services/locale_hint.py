"""Country-derived language hints with no network access or saved IP addresses.

Windows region is an offline fallback. A country suggestion is just one bit
(UK vs EN), and never overrides a user-selected language.
"""
import ctypes
import json
import os
import re
from functools import lru_cache

PREF = "startup_language_country_v1"
VALID = {"uk", "en"}
LOCALE = re.compile(r"^[a-zA-Z]{2,3}(?:[-_][a-zA-Z0-9]{2,8})*$", re.ASCII)
CODE = re.compile(r"^[A-Z]{2}$", re.ASCII)


def country_language(code):
    if not isinstance(code, str) or not CODE.fullmatch(code) or code in ("XX", "ZZ"):
        return ""
    return "uk" if code == "UA" else "en"


def decode_country(data):
    """Validate at most one small HTTPS response; ignore and discard IP."""
    if not isinstance(data, bytes) or not 1 <= len(data) <= 256:
        return ""
    try:
        value = json.loads(data.decode("utf-8", errors="strict"))
    except (UnicodeError, ValueError, RecursionError):
        return ""
    return country_language(value.get("country")) if isinstance(value, dict) else ""


@lru_cache(maxsize=1)
def windows_region():
    if os.name == "nt":
        try:
            value = ctypes.create_unicode_buffer(12)
            if ctypes.windll.kernel32.GetUserDefaultGeoName(value, len(value)) > 1:
                return value.value.strip().upper()
        except (AttributeError, OSError):
            pass
    return ""


def device_hint(region="", locale=""):
    language = country_language(region)
    if language:
        return language, "region"
    if isinstance(locale, str) and LOCALE.fullmatch(locale):
        tags = locale.lower().replace("_", "-").split("-")
        return ("uk" if tags[0] == "uk" or "ua" in tags[1:] else "en"), "locale"
    return "en", "default"


def status(config):
    value = config.get(PREF)
    return value if value in ("uk", "en", "offline", "failed") else "none"


def region_state(config, region, locale):
    st = status(config)
    fallback, why = device_hint(region, locale)
    return {
        "device": fallback, "source": why,
        "lookup": "ok" if st in VALID else st,
        "suggestion": st if st in VALID else "",
    }


def resolve(config, region, locale):
    mode = config.get("language")
    if mode in ("uk", "en"):
        return mode
    st = status(config)
    return st if st in VALID else device_hint(region, locale)[0]
