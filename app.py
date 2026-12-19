import os
import sqlite3
import hmac
from functools import wraps
from flask import Flask, render_template, request, abort, url_for, redirect, session

app = Flask(__name__)

DB = os.environ.get("DB_PATH", "words.db")
app.secret_key = os.environ["FLASK_SECRET_KEY"]
ADMIN_PASSWORD = os.environ["ADMIN_PASSWORD"]  # no fallback: the app stops if it's missing

# Set HTTPS=1 on the hosted server so the login cookie is only sent over HTTPS.
# Leave it unset on your computer so login still works on 127.0.0.1.
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("HTTPS", "0") == "1"

SECTIONS = {
    "english-to-garo": {
        "title": "English to Garo Dictionary",
        "label1": "English word",
        "label2": "Garo word",
        "need_en": True,
        "layout": "table",
    },
    "garo-to-english": {
        "title": "Garo to English Dictionary",
        "label1": "Garo word",
        "label2": "English word",
        "need_en": True,
        "layout": "table",
    },
    "parts-of-speech": {
        "title": "Parts of Speech",
        "label1": "Part of speech",
        "label2": "Garo term",
        "need_en": True,
        "layout": "table",
    },
    "articles": {
        "title": "Articles",
        "label1": "Article",
        "label2": "Garo term",
        "need_en": True,
        "layout": "table",
    },
    "idioms": {
        "title": "English Idioms",
        "label1": "English idiom",
        "label2": "Meaning",
        "need_en": True,
        "layout": "table",
    },
    "agan": {
        "title": "Agan Me·apa (Garo Idioms)",
        "label1": "Garo idiom",
        "label2": "Miksongani",
        "need_en": False,
        "layout": "agan",
    },
    "katta": {
        "title": "Katta Ku·jikse (Related Words)",
        "label1": "Word",
        "label2": "Related word",
        "need_en": False,
        "layout": "katta",
    },
}


def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                section TEXT NOT NULL,
                text1 TEXT NOT NULL,
                text2 TEXT NOT NULL,
                explain_en TEXT NOT NULL DEFAULT '',
                explain_garo TEXT NOT NULL DEFAULT '',
                word_type TEXT NOT NULL DEFAULT ''
            )
        """)
        # Add word_type to databases created before this column existed.
        columns = [r["name"] for r in conn.execute("PRAGMA table_info(entries)")]
        if "word_type" not in columns:
            conn.execute("ALTER TABLE entries ADD COLUMN word_type TEXT NOT NULL DEFAULT ''")


init_db()


def admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapper


@app.route("/")
def home():
    return render_template("index.html", sections=SECTIONS)


@app.route("/search/")
def search():
    q = request.args.get("q", "").strip()
    results = []
    if q:
        like = "%" + q.lower() + "%"
        with get_db() as conn:
            results = [dict(r) for r in conn.execute(
                "SELECT * FROM entries "
                "WHERE LOWER(text1) LIKE ? OR LOWER(text2) LIKE ? "
                "OR LOWER(explain_en) LIKE ? OR LOWER(explain_garo) LIKE ? "
                "ORDER BY text1",
                (like, like, like, like),
            ).fetchall()]
    return render_template(
        "list.html", title="Search", q=q, results=results, sections=SECTIONS,
        layout="table", label1="", label2="",
    )


@app.route("/section/<key>/")
def section_page(key):
    info = SECTIONS.get(key)
    if info is None:
        abort(404)
    q = request.args.get("q", "").strip()
    like = "%" + q.lower() + "%"
    with get_db() as conn:
        results = [dict(r) for r in conn.execute(
            "SELECT * FROM entries WHERE section = ? "
            "AND (LOWER(text1) LIKE ? OR LOWER(text2) LIKE ? "
            "OR LOWER(explain_en) LIKE ? OR LOWER(explain_garo) LIKE ?) "
            "ORDER BY text1",
            (key, like, like, like, like),
        ).fetchall()]
    return render_template(
        "list.html", title=info["title"], q=q, results=results, sections=SECTIONS,
        layout=info["layout"], label1=info["label1"], label2=info["label2"],
    )


@app.route("/admin/login/", methods=["GET", "POST"])
def admin_login():
    message = None
    if request.method == "POST":
        typed = request.form.get("password", "")
        # compare_digest checks the password without leaking timing information
        if hmac.compare_digest(typed.encode(), ADMIN_PASSWORD.encode()):
            session["is_admin"] = True
            return redirect(url_for("manage"))
        message = "Wrong password."
    return render_template("login.html", message=message, sections=SECTIONS)


@app.route("/admin/logout/")
def admin_logout():
    session.clear()
    return redirect(url_for("home"))


@app.route("/admin/add/", methods=["GET", "POST"])
@admin_required
def add_entry():
    message = None
    if request.method == "POST":
        section = request.form.get("section", "")
        text1 = request.form.get("text1", "").strip()
        text2 = request.form.get("text2", "").strip()
        explain_en = request.form.get("explain_en", "").strip()
        explain_garo = request.form.get("explain_garo", "").strip()
        word_type = request.form.get("word_type", "").strip()

        if section not in SECTIONS:
            message = "Unknown section."
        elif not text1 or not text2:
            message = "Please fill both main fields."
        else:
            # Agan and Katta have no English explanation
            if not SECTIONS[section]["need_en"]:
                explain_en = ""
            with get_db() as conn:
                conn.execute(
                    "INSERT INTO entries "
                    "(section, text1, text2, explain_en, explain_garo, word_type) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (section, text1, text2, explain_en, explain_garo, word_type),
                )
                conn.commit()
            message = "Saved: " + text1 + " = " + text2
    return render_template("add.html", message=message, sections=SECTIONS)


@app.route("/admin/manage/", methods=["GET", "POST"])
@admin_required
def manage():
    message = request.args.get("msg")
    editing = None

    if request.method == "POST":
        action = request.form.get("action", "")
        entry_id = request.form.get("id", "")
        if not entry_id.isdigit():
            abort(400)

        if action == "delete":
            with get_db() as conn:
                conn.execute("DELETE FROM entries WHERE id = ?", (entry_id,))
                conn.commit()
            return redirect(url_for("manage", msg="Deleted."))

        if action == "save":
            values = {
                "section": request.form.get("section", ""),
                "text1": request.form.get("text1", "").strip(),
                "text2": request.form.get("text2", "").strip(),
                "explain_en": request.form.get("explain_en", "").strip(),
                "explain_garo": request.form.get("explain_garo", "").strip(),
                "word_type": request.form.get("word_type", "").strip(),
            }
            if values["section"] not in SECTIONS:
                message = "Unknown section."
            elif not values["text1"] or not values["text2"]:
                message = "Please fill both main fields."
            else:
                if not SECTIONS[values["section"]]["need_en"]:
                    values["explain_en"] = ""
                with get_db() as conn:
                    conn.execute(
                        "UPDATE entries SET section = ?, text1 = ?, text2 = ?, "
                        "explain_en = ?, explain_garo = ?, word_type = ? WHERE id = ?",
                        (values["section"], values["text1"], values["text2"],
                         values["explain_en"], values["explain_garo"],
                         values["word_type"], entry_id),
                    )
                    conn.commit()
                return redirect(url_for(
                    "manage",
                    msg="Saved: " + values["text1"] + " = " + values["text2"],
                ))
            # Validation failed: keep the typed values in the edit box.
            editing = dict(values, id=entry_id)

    # Open the edit box when an Edit link was clicked.
    if editing is None and request.args.get("edit", "").isdigit():
        with get_db() as conn:
            row = conn.execute(
                "SELECT * FROM entries WHERE id = ?", (request.args["edit"],)
            ).fetchone()
        if row is None:
            abort(404)
        editing = dict(row)

    with get_db() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM entries ORDER BY id DESC"
        ).fetchall()]

    return render_template(
        "manage.html", rows=rows, message=message,
        sections=SECTIONS, editing=editing,
    )


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")