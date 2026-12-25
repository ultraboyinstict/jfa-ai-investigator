import os
import re
import json
import time
import base64
import sqlite3
import mimetypes
import secrets
import getpass
from functools import wraps
from pathlib import Path

import requests
from flask import Flask, request, jsonify, session, send_from_directory
from werkzeug.utils import secure_filename

try:
    from pypdf import PdfReader
except Exception:
    PdfReader = None

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "jfa_data.db"
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

APP_NAME = "J.F.A AI Investigator"
CREATOR = "Irakoze Habimana Yannick"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

# Keep the API key on the Python server. Never put it in index.html.
OPENROUTER_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()

app = Flask(__name__, static_folder=None)
app.secret_key = os.environ.get("JFA_SESSION_SECRET") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 15 * 1024 * 1024  # 15 MB upload limit

SYSTEM = f"""You are J.F.A AI Investigator, an AI research and investigation assistant.
Your creator is {CREATOR}. If asked who created you, answer exactly:
"I was created by {CREATOR}."

Help with lawful, ethical research, education, coding, document understanding,
and analysis of information supplied by the user. Distinguish facts, claims,
inferences, and unknowns. Never invent sources, quotations, laws, or evidence.
When information is uncertain, say so. Do not present allegations as proven facts.
For legal topics, provide general educational information and encourage checking
the current official law or consulting a qualified legal professional.
Use concise, clear answers unless the user requests detail.
"""

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def ensure_column(conn, table, column, definition):
    names = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in names:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                title TEXT NOT NULL,
                notes TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        ensure_column(conn, "cases", "user_id", "INTEGER NOT NULL DEFAULT 1")
        ensure_column(conn, "cases", "title", "TEXT NOT NULL DEFAULT 'Untitled'")
        ensure_column(conn, "cases", "notes", "TEXT DEFAULT ''")
        ensure_column(conn, "cases", "created_at", "TEXT DEFAULT CURRENT_TIMESTAMP")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                title TEXT NOT NULL,
                reference TEXT DEFAULT '',
                summary TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        ensure_column(conn, "sources", "user_id", "INTEGER NOT NULL DEFAULT 1")
        ensure_column(conn, "sources", "title", "TEXT NOT NULL DEFAULT 'Untitled'")
        ensure_column(conn, "sources", "reference", "TEXT DEFAULT ''")
        ensure_column(conn, "sources", "summary", "TEXT DEFAULT ''")
        ensure_column(conn, "sources", "created_at", "TEXT DEFAULT CURRENT_TIMESTAMP")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS activity (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                action TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()

def guest_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        # Single-device Guest workspace. This is convenient for local use,
        # but it is not account authentication for a public internet server.
        session["user_id"] = 1
        session["username"] = "Guest"
        return fn(*args, **kwargs)
    return wrapper

def log_activity(action):
    try:
        with db() as conn:
            conn.execute(
                "INSERT INTO activity(user_id, action) VALUES(?,?)",
                (1, str(action)[:500])
            )
    except Exception:
        pass

def require_key():
    if not OPENROUTER_KEY:
        raise RuntimeError(
            "OpenRouter API key is not loaded. Stop app.py, restart it, "
            "and enter your key when prompted."
        )

def ask_openrouter(messages, model="openrouter/free", max_tokens=450):
    require_key()
    model = (model or "openrouter/free").strip()
    if len(model) > 150 or not re.fullmatch(r"[A-Za-z0-9._:/+-]+", model):
        raise ValueError("Invalid model ID. Enter a valid OpenRouter model slug.")

    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max(80, min(int(max_tokens), 1200)),
        "temperature": 0.4
    }
    headers = {
        "Authorization": f"Bearer {OPENROUTER_KEY}",
        "Content-Type": "application/json",
        "HTTP-Referer": "http://localhost:5000",
        "X-Title": APP_NAME
    }

    last_error = None
    # One retry for brief mobile-network interruptions.
    for attempt in range(2):
        try:
            response = requests.post(
                OPENROUTER_URL,
                headers=headers,
                json=payload,
                timeout=(10, 55)
            )
            if not response.ok:
                try:
                    detail = response.json().get("error", {}).get("message", response.text[:500])
                except Exception:
                    detail = response.text[:500]
                raise RuntimeError(f"OpenRouter error ({response.status_code}): {detail}")

            data = response.json()
            answer = data.get("choices", [{}])[0].get("message", {}).get("content")
            if isinstance(answer, list):
                answer = "\n".join(
                    part.get("text", "") for part in answer
                    if isinstance(part, dict)
                )
            if not answer:
                raise RuntimeError("OpenRouter returned an empty answer.")
            return str(answer).strip()

        except (requests.Timeout, requests.ConnectionError) as exc:
            last_error = exc
            if attempt == 0:
                time.sleep(1)
                continue
            raise RuntimeError(
                "Connection to OpenRouter was interrupted. Check your internet "
                "connection and try again."
            ) from exc

    raise RuntimeError(str(last_error or "OpenRouter request failed."))

def answer_with_context(prompt, model="openrouter/free", context=""):
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": (context + "\n\n" if context else "") + prompt}
    ]
    return ask_openrouter(messages, model=model, max_tokens=500)

@app.get("/")
def home():
    return send_from_directory(BASE_DIR, "index.html")

@app.get("/api/me")
@guest_required
def me():
    return jsonify(ok=True, username="Guest", creator=CREATOR, app=APP_NAME)

@app.get("/api/health")
def health():
    return jsonify(ok=True, app=APP_NAME, creator=CREATOR, api_key_loaded=bool(OPENROUTER_KEY))

@app.post("/api/chat")
@guest_required
def chat():
    data = request.get_json(silent=True) or {}
    prompt = str(data.get("prompt") or "").strip()
    if not prompt:
        return jsonify(error="Enter a question."), 400
    if len(prompt) > 12000:
        return jsonify(error="Your message is too long. Please shorten it."), 400

    context = ""
    case_id = data.get("case_id")
    if case_id:
        try:
            with db() as conn:
                row = conn.execute(
                    "SELECT title, notes FROM cases WHERE id=? AND user_id=?",
                    (int(case_id), 1)
                ).fetchone()
            if row:
                context = f"Research record: {row['title']}\nNotes: {row['notes']}"
        except (ValueError, TypeError):
            return jsonify(error="Invalid research record ID."), 400

    try:
        model = data.get("model") or "openrouter/free"
        answer = answer_with_context(prompt, model=model, context=context)
        log_activity("AI chat")
        return jsonify(answer=answer, model=model)
    except Exception as exc:
        return jsonify(error=str(exc)), 502

@app.get("/api/cases")
@guest_required
def get_cases():
    with db() as conn:
        rows = conn.execute(
            "SELECT id, title, notes, created_at FROM cases WHERE user_id=? ORDER BY id DESC",
            (1,)
        ).fetchall()
    return jsonify(cases=[dict(row) for row in rows])

@app.post("/api/cases")
@guest_required
def create_case():
    data = request.get_json(silent=True) or {}
    title = str(data.get("title") or "").strip()
    notes = str(data.get("notes") or "")
    if not title:
        return jsonify(error="Add a research record title."), 400
    if len(title) > 200 or len(notes) > 30000:
        return jsonify(error="The title or notes are too long."), 400
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO cases(user_id, title, notes) VALUES(?,?,?)",
            (1, title, notes)
        )
        record_id = cur.lastrowid
    log_activity("Created research record")
    return jsonify(ok=True, id=record_id)

@app.post("/api/sources")
@guest_required
def create_source():
    data = request.get_json(silent=True) or {}
    title = str(data.get("title") or "").strip()
    if not title:
        return jsonify(error="Add a source title."), 400
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO sources(user_id,title,reference,summary) VALUES(?,?,?,?)",
            (1, title, str(data.get("reference") or ""), str(data.get("summary") or ""))
        )
    log_activity("Added research source")
    return jsonify(ok=True, id=cur.lastrowid)

def image_data_url(file_storage):
    raw = file_storage.read()
    if not raw:
        raise ValueError("The selected file is empty.")
    mime = file_storage.mimetype or mimetypes.guess_type(file_storage.filename or "")[0] or ""
    if not mime.startswith("image/"):
        raise ValueError("This upload route currently supports image files and text-based PDFs only.")
    if len(raw) > 10 * 1024 * 1024:
        raise ValueError("Image is too large. Use an image smaller than 10 MB.")
    encoded = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{encoded}"

def extract_pdf_text(file_storage):
    if PdfReader is None:
        raise RuntimeError("PDF support is not installed. Run: pip install pypdf")
    raw = file_storage.read()
    if not raw:
        raise ValueError("The selected PDF is empty.")
    import io
    reader = PdfReader(io.BytesIO(raw))
    pages = []
    for index, page in enumerate(reader.pages[:35], start=1):
        text = (page.extract_text() or "").strip()
        if text:
            pages.append(f"[Page {index}]\n{text}")
    extracted = "\n\n".join(pages)
    if not extracted:
        raise RuntimeError("No selectable text was found. This may be a scanned PDF; OCR support is not included in this version.")
    return extracted[:45000]

@app.post("/api/analyze")
@guest_required
def analyze():
    uploaded = request.files.get("file")
    if not uploaded or not uploaded.filename:
        return jsonify(error="Choose a file."), 400

    prompt = str(request.form.get("prompt") or "Describe and analyze this material carefully.")
    model = str(request.form.get("model") or "openrouter/free")
    filename = secure_filename(uploaded.filename) or "uploaded_file"

    try:
        mime = uploaded.mimetype or mimetypes.guess_type(filename)[0] or ""
        if mime == "application/pdf" or filename.lower().endswith(".pdf"):
            extracted = extract_pdf_text(uploaded)
            question = prompt if prompt.strip() else "Summarize this PDF."
            answer = answer_with_context(
                question,
                model=model,
                context="Analyze the following extracted PDF text. Mention page numbers where possible. Do not invent details.\n\n" + extracted
            )
            log_activity("Analyzed PDF")
            return jsonify(ok=True, answer=answer, filename=filename, kind="pdf")

        if mime.startswith("image/"):
            require_key()
            data_url = image_data_url(uploaded)
            messages = [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": data_url}}
                ]}
            ]
            answer = ask_openrouter(messages, model=model, max_tokens=450)
            log_activity("Analyzed image")
            return jsonify(ok=True, answer=answer, filename=filename, kind="image")

        if mime.startswith("audio/") or mime.startswith("video/"):
            return jsonify(
                error="Audio/video analysis is not implemented in this backend yet. The model alone cannot transcribe or process these files."
            ), 501

        return jsonify(error="Unsupported file type. Upload an image or a text-based PDF."), 400

    except Exception as exc:
        return jsonify(error=str(exc)), 502

@app.get("/api/activity")
@guest_required
def get_activity():
    with db() as conn:
        rows = conn.execute(
            "SELECT action, created_at FROM activity WHERE user_id=? ORDER BY id DESC LIMIT 100",
            (1,)
        ).fetchall()
    return jsonify(items=[dict(row) for row in rows])

@app.errorhandler(413)
def too_large(_error):
    return jsonify(error="File too large. Maximum upload size is 15 MB."), 413

@app.errorhandler(404)
def not_found(_error):
    if request.path.startswith("/api/"):
        return jsonify(error="API route not found."), 404
    return "Page not found.", 404

def main():
    global OPENROUTER_KEY
    init_db()

    if not OPENROUTER_KEY:
        try:
            OPENROUTER_KEY = getpass.getpass("Paste your OpenRouter API key (input hidden): ").strip()
        except Exception:
            OPENROUTER_KEY = ""

    if not OPENROUTER_KEY:
        print("WARNING: No OpenRouter key loaded. The dashboard and local records work, but AI requests will fail.")
    else:
        print("OpenRouter API key loaded (hidden).")

    print(f"{APP_NAME} by {CREATOR}")
    print("Open on this device: http://127.0.0.1:5000")
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")), debug=False, threaded=True)

if __name__ == "__main__":
    main()
