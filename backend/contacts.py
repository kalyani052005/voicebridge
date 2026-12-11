"""
contacts.py - the CONTACTS feature: list, add and delete contacts.
Contacts are saved in contacts.json (a simple temporary database).
main.py imports `router` and `PHONE_RE` from this file.
"""

import json
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from translator import LANGUAGES

router = APIRouter()

# A valid phone number is exactly 10 digits.
PHONE_RE = re.compile(r"^\d{10}$")

CONTACTS_FILE = Path(__file__).parent / "contacts.json"

DEFAULT_CONTACTS = [
    {"name": "Aarav Sharma",    "number": "9823014567", "lang": "hi"},
    {"name": "Sneha Patil",     "number": "9890123456", "lang": "mr"},
    {"name": "Rohan Deshmukh",  "number": "8087654321", "lang": "mr"},
    {"name": "Priya Verma",     "number": "7020345678", "lang": "hi"},
    {"name": "Riya Joshi",      "number": "9168452301", "lang": "en"},
    {"name": "Ananya Iyer",     "number": "9503217846", "lang": "en"},
    {"name": "Vikram Singh",    "number": "8830927415", "lang": "hi"},
    {"name": "Meera Kulkarni",  "number": "9764120358", "lang": "mr"},
    {"name": "Rahul Gaikwad",   "number": "7387465019", "lang": "mr"},
    {"name": "Neha Kapoor",     "number": "9921638047", "lang": "en"},
]


def save_contacts(contacts: list[dict]) -> None:
    """Write the full contact list to contacts.json."""
    CONTACTS_FILE.write_text(
        json.dumps(contacts, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_contacts() -> list[dict]:
    """Read contacts.json (creating it with defaults if missing)."""
    if not CONTACTS_FILE.exists():
        save_contacts(DEFAULT_CONTACTS)
    try:
        return json.loads(CONTACTS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return list(DEFAULT_CONTACTS)


class ContactIn(BaseModel):
    name: str
    number: str
    lang: str = "en"


@router.get("/api/contacts")
def list_contacts():
    """Return all saved contacts."""
    return load_contacts()


@router.post("/api/contacts", status_code=201)
def add_contact(new_contact: ContactIn):
    """Validate and save a new contact."""
    name = new_contact.name.strip()[:40]

    if not name:
        raise HTTPException(422, "Name is required.")
    if not PHONE_RE.match(new_contact.number):
        raise HTTPException(422, "Phone number must be exactly 10 digits.")
    if new_contact.lang not in LANGUAGES:
        raise HTTPException(422, "Unsupported language.")

    contacts = load_contacts()
    if any(c["number"] == new_contact.number for c in contacts):
        raise HTTPException(409, "This number is already saved.")

    contact = {"name": name, "number": new_contact.number, "lang": new_contact.lang}
    contacts.append(contact)
    save_contacts(contacts)
    return contact


@router.delete("/api/contacts/{number}")
def delete_contact(number: str):
    """Delete the contact with the given phone number."""
    contacts = load_contacts()
    remaining = [c for c in contacts if c["number"] != number]

    if len(remaining) == len(contacts):
        raise HTTPException(404, "Contact not found.")

    save_contacts(remaining)
    return {"ok": True}
