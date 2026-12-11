"""
main.py - VoiceBridge backend
=============================
  1. App setup         - create the FastAPI app and plug in contacts.py
  2. Phone signaling   - one number rings another, then both join a private room
  3. Translation rooms - live translation between 2 people (WebSocket)
  4. Text-to-speech    - turn translated text into audio
  5. Frontend          - serve index.html (at /) and speech-to-text.js (at /static/)
"""

import json
import secrets
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import edge_tts

# load_dotenv() must run BEFORE importing translator / contacts.
load_dotenv()
from translator import LANGUAGES, translate                  # noqa: E402
from contacts import router as contacts_router, PHONE_RE     # noqa: E402


# ==========================================================================
# 1. APP SETUP
# ==========================================================================
app = FastAPI(title="VoiceBridge")
app.include_router(contacts_router)

# The folder that holds the web page: voicebridge/frontend
FRONTEND = Path(__file__).parent.parent / "frontend"

# room name -> {client_id: {"ws": connection, "lang": ..., "name": ...}}
rooms: dict[str, dict[str, dict]] = {}


@app.get("/api/languages")
def languages():
    """Return the supported languages."""
    return LANGUAGES


# ==========================================================================
# 2. PHONE SIGNALING
# ==========================================================================
# phone number -> {"ws": connection, "name": ..., "lang": ..., "busy": bool}
phones: dict[str, dict] = {}

# (caller_number, callee_number) -> room name   (calls ringing right now)
pending: dict[tuple[str, str], str] = {}


async def _send(ws: WebSocket, payload: dict):
    """Send JSON to one user. Ignore errors (e.g. the user already left)."""
    try:
        await ws.send_text(json.dumps(payload))
    except Exception:
        pass


async def broadcast_online():
    """Tell everyone which numbers are online and which are busy."""
    payload = {
        "type": "online",
        "numbers": list(phones),
        "busy": [number for number, phone in phones.items() if phone["busy"]],
    }
    for phone in list(phones.values()):
        await _send(phone["ws"], payload)


@app.websocket("/ring/{number}")
async def ring_endpoint(ws: WebSocket, number: str, name: str = "", lang: str = "en"):
    """One connection per signed-in user: ringing, accepting, declining, cancelling."""
    await ws.accept()

    if not PHONE_RE.match(number):
        await _send(ws, {"type": "error", "message": "Number must be exactly 10 digits."})
        await ws.close()
        return
    if lang not in LANGUAGES:
        lang = "en"

    # Already signed in elsewhere? The newest login wins.
    old_session = phones.get(number)
    if old_session:
        await _send(old_session["ws"], {"type": "replaced"})
        try:
            await old_session["ws"].close()
        except Exception:
            pass

    me = {
        "ws": ws,
        "name": name.strip()[:30] or number,
        "lang": lang,
        "busy": False,
    }
    phones[number] = me
    await broadcast_online()

    try:
        while True:
            try:
                msg = json.loads(await ws.receive_text())
            except ValueError:
                continue

            msg_type = msg.get("type")
            other = str(msg.get("to", ""))  # the other person's number

            if msg_type == "status":
                me["busy"] = bool(msg.get("busy"))
                await broadcast_online()

            elif msg_type == "call":
                callee = phones.get(other)
                already_ringing = any(callee_no == other for (_, callee_no) in pending)

                if not PHONE_RE.match(other) or other == number:
                    await _send(ws, {"type": "unavailable", "to": other, "reason": "invalid"})
                elif not callee:
                    await _send(ws, {"type": "unavailable", "to": other, "reason": "offline"})
                elif callee["busy"] or already_ringing:
                    await _send(ws, {"type": "unavailable", "to": other, "reason": "busy"})
                else:
                    room = f"{number}-{other}-{secrets.token_hex(3)}"
                    pending[(number, other)] = room
                    await _send(callee["ws"], {
                        "type": "incoming", "from": number,
                        "name": me["name"], "lang": me["lang"], "room": room,
                    })
                    await _send(ws, {
                        "type": "ringing", "to": other,
                        "name": callee["name"], "lang": callee["lang"],
                    })

            elif msg_type == "accept":
                room = pending.pop((other, number), None)  # "other" is the caller
                caller = phones.get(other)
                if room and caller:
                    await _send(caller["ws"], {"type": "accepted", "from": number, "room": room})

            elif msg_type == "decline":
                pending.pop((other, number), None)
                caller = phones.get(other)
                if caller:
                    await _send(caller["ws"], {
                        "type": "declined", "from": number,
                        "reason": msg.get("reason", "declined"),
                    })

            elif msg_type == "cancel":
                pending.pop((number, other), None)  # "other" is the callee
                callee = phones.get(other)
                if callee:
                    await _send(callee["ws"], {"type": "cancelled", "from": number})

    except WebSocketDisconnect:
        pass

    finally:
        # Only clean up if this connection is still the registered one.
        if phones.get(number) is me:
            phones.pop(number, None)

            for (caller_no, callee_no) in list(pending):
                if caller_no == number:
                    pending.pop((caller_no, callee_no), None)
                    callee = phones.get(callee_no)
                    if callee:
                        await _send(callee["ws"], {"type": "cancelled", "from": number})
                elif callee_no == number:
                    pending.pop((caller_no, callee_no), None)
                    caller = phones.get(caller_no)
                    if caller:
                        await _send(caller["ws"], {"type": "declined", "from": number, "reason": "busy"})

            await broadcast_online()


# ==========================================================================
# 3. TRANSLATION ROOMS
# ==========================================================================
async def broadcast_presence(room: str):
    """Tell everyone in the room who is inside (name + language)."""
    members = rooms.get(room, {}).values()
    peers = [{"name": m["name"], "lang": m["lang"]} for m in members]
    for member in members:
        await member["ws"].send_text(json.dumps({"type": "presence", "peers": peers}))


@app.websocket("/ws/{room}/{name}")
async def ws_endpoint(ws: WebSocket, room: str, name: str, lang: str = "en"):
    """One connection per person inside a room."""
    await ws.accept()
    if lang not in LANGUAGES:
        lang = "en"

    members = rooms.setdefault(room, {})
    if len(members) >= 2:  # one-to-one calls only
        await ws.send_text(json.dumps({"type": "error", "message": "Room is full (2 people max)."}))
        await ws.close()
        return

    my_id = f"{name}-{id(ws)}"
    members[my_id] = {"ws": ws, "lang": lang, "name": name}
    await broadcast_presence(room)

    try:
        while True:
            msg = json.loads(await ws.receive_text())

            if msg.get("type") == "speech":
                text = msg.get("text", "")
                is_final = bool(msg.get("final"))

                if not is_final:
                    continue  # translate only finished sentences

                for peer_id, peer in list(members.items()):
                    if peer_id == my_id:
                        continue

                    translated = await translate(text, lang, peer["lang"])

                    if not translated:
                        await ws.send_text(json.dumps({
                            "type": "notice",
                            "message": "Translation service is busy. Please wait a minute and try again.",
                        }))
                        continue

                    await peer["ws"].send_text(json.dumps({
                        "type": "translation",
                        "from": name,
                        "original": text,
                        "translated": translated,
                        "final": is_final,
                        "src_lang": lang,
                        "tgt_lang": peer["lang"],
                    }))

    except WebSocketDisconnect:
        pass

    finally:
        members.pop(my_id, None)
        if members:
            await broadcast_presence(room)
        else:
            rooms.pop(room, None)


# ==========================================================================
# 4. TEXT-TO-SPEECH
# ==========================================================================
VOICES = {
    "en": "en-IN-NeerjaNeural",
    "hi": "hi-IN-SwaraNeural",
    "mr": "mr-IN-AarohiNeural",
}


@app.get("/api/tts")
async def tts(text: str, lang: str = "en"):
    """Return the given text as an MP3 audio file."""
    voice = VOICES.get(lang, VOICES["en"])
    communicate = edge_tts.Communicate(text, voice)

    audio = b""
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio += chunk["data"]

    return Response(audio, media_type="audio/mpeg")


# ==========================================================================
# 5. FRONTEND
#   /                          -> frontend/index.html
#   /static/speech-to-text.js  -> frontend/speech-to-text.js
# ==========================================================================
@app.get("/")
def index():
    """Serve the main page. no-store = always load the latest version."""
    return FileResponse(FRONTEND / "index.html", headers={"Cache-Control": "no-store"})


# Keep this LAST, after all other routes.
app.mount("/static", StaticFiles(directory=FRONTEND), name="static")
