"""
translator.py - the TRANSLATION layer of VoiceBridge.
Tries several free services one after another:
    1. Google (direct web call)
    2. Google (via deep_translator)
    3. MyMemory (via deep_translator)
main.py uses:  LANGUAGES  and  translate()
"""

import asyncio
import json
import os
import urllib.parse
import urllib.request
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()

LANGUAGES = {
    "en": {"name": "English",          "locale": "en-IN"},
    "hi": {"name": "हिन्दी (Hindi)",    "locale": "hi-IN"},
    "mr": {"name": "मराठी (Marathi)",   "locale": "mr-IN"},
}

MYMEMORY_CODES = {"en": "en-GB", "hi": "hi-IN", "mr": "mr-IN"}
MYMEMORY_EMAIL = os.getenv("MYMEMORY_EMAIL")

# Allow only 2 translations at the same time.
_translation_limit = asyncio.Semaphore(2)


def _google_gtx(text: str, src: str, tgt: str) -> str:
    """Service 1: Google Translate's public web address."""
    url = "https://translate.googleapis.com/translate_a/single?" + urllib.parse.urlencode({
        "client": "gtx", "sl": src, "tl": tgt, "dt": "t", "q": text,
    })
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=8) as response:
        data = json.loads(response.read().decode("utf-8"))
    return "".join(piece[0] for piece in data[0] if piece[0])


def _google_deep(text: str, src: str, tgt: str) -> str:
    """Service 2: Google Translate through deep_translator."""
    from deep_translator import GoogleTranslator
    return GoogleTranslator(source=src, target=tgt).translate(text)


def _mymemory(text: str, src: str, tgt: str) -> str:
    """Service 3: MyMemory through deep_translator."""
    from deep_translator import MyMemoryTranslator
    extra_options = {"email": MYMEMORY_EMAIL} if MYMEMORY_EMAIL else {}
    translator = MyMemoryTranslator(
        source=MYMEMORY_CODES[src], target=MYMEMORY_CODES[tgt], **extra_options,
    )
    return translator.translate(text)


@lru_cache(maxsize=2048)
def _translate_sync(text: str, src: str, tgt: str) -> str:
    """Try each service in order and return the first good result."""
    errors = []
    for service in (_google_gtx, _google_deep, _mymemory):
        try:
            translated = service(text, src, tgt)
            if translated and translated.strip():
                return translated
        except Exception as error:
            errors.append(f"{service.__name__}: {str(error)[:80]}")
            print("translator failed ->", errors[-1])
    raise RuntimeError("; ".join(errors))


async def translate(text: str, src: str, tgt: str) -> str:
    """Translate text from src to tgt. Returns "" if all services failed."""
    if not text.strip() or src == tgt:
        return text
    async with _translation_limit:
        try:
            return await asyncio.to_thread(_translate_sync, text, src, tgt)
        except Exception as error:
            print("ALL translators failed:", str(error)[:200])
            return ""
