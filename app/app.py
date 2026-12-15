import os
import sqlite3
from datetime import date
from flask import Flask, g, jsonify, redirect, render_template, request, url_for

DB_PATH = os.environ.get("DB_PATH", "library.db")
APP_ENV = os.environ.get("APP_ENV", "local")
APP_VERSION = os.environ.get("APP_VERSION", "dev")

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    author TEXT NOT NULL,
    isbn TEXT,
    copies INTEGER NOT NULL DEFAULT 1,
    available INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL
);
CREATE TABLE IF NOT EXISTS loans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL REFERENCES books(id),
    member_id INTEGER NOT NULL REFERENCES members(id),
    issued_on TEXT NOT NULL,
    returned_on TEXT
);
"""


def create_app(db_path=None):
    app = Flask(__name__)
    app.config["DB_PATH"] = db_path or DB_PATH

    def get_db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DB_PATH"])
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    with app.app_context():
        get_db().executescript(SCHEMA)
        get_db().commit()

    # ---------- Health / info (used by Kubernetes probes) ----------
    @app.get("/healthz")
    def healthz():
        return jsonify(status="ok")

    @app.get("/readyz")
    def readyz():
        try:
            get_db().execute("SELECT 1")
            return jsonify(status="ready")
        except Exception as e:  # pragma: no cover
            return jsonify(status="not-ready", error=str(e)), 503

    @app.get("/api/info")
    def info():
        return jsonify(app="library-management", env=APP_ENV, version=APP_VERSION)

    # ---------- Web UI ----------
    @app.get("/")
    def index():
        db = get_db()
        books = db.execute("SELECT * FROM books ORDER BY title").fetchall()
        members = db.execute("SELECT * FROM members ORDER BY name").fetchall()
        loans = db.execute(
            """SELECT l.id, b.title, m.name, l.issued_on
               FROM loans l JOIN books b ON b.id=l.book_id JOIN members m ON m.id=l.member_id
               WHERE l.returned_on IS NULL ORDER BY l.id DESC"""
        ).fetchall()
        return render_template("index.html", books=books, members=members,
                               loans=loans, env=APP_ENV, version=APP_VERSION)

    @app.post("/books")
    def add_book_form():
        add_book(request.form)
        return redirect(url_for("index"))

    @app.post("/members")
    def add_member_form():
        add_member(request.form)
        return redirect(url_for("index"))

    @app.post("/issue")
    def issue_form():
        issue(request.form)
        return redirect(url_for("index"))

    @app.post("/return/<int:loan_id>")
    def return_form(loan_id):
        return_book(loan_id)
        return redirect(url_for("index"))

    # ---------- Core logic ----------
    def add_book(data):
        copies = int(data.get("copies") or 1)
        db = get_db()
        cur = db.execute(
            "INSERT INTO books(title,author,isbn,copies,available) VALUES (?,?,?,?,?)",
            (data["title"], data["author"], data.get("isbn"), copies, copies),
        )
        db.commit()
        return cur.lastrowid

    def add_member(data):
        db = get_db()
        cur = db.execute("INSERT INTO members(name,email) VALUES (?,?)",
                         (data["name"], data["email"]))
        db.commit()
        return cur.lastrowid

    def issue(data):
        db = get_db()
        book = db.execute("SELECT * FROM books WHERE id=?", (data["book_id"],)).fetchone()
        if not book or book["available"] < 1:
            return None
        cur = db.execute(
            "INSERT INTO loans(book_id,member_id,issued_on) VALUES (?,?,?)",
            (data["book_id"], data["member_id"], date.today().isoformat()),
        )
        db.execute("UPDATE books SET available=available-1 WHERE id=?", (data["book_id"],))
        db.commit()
        return cur.lastrowid

    def return_book(loan_id):
        db = get_db()
        loan = db.execute("SELECT * FROM loans WHERE id=? AND returned_on IS NULL",
                          (loan_id,)).fetchone()
        if not loan:
            return False
        db.execute("UPDATE loans SET returned_on=? WHERE id=?",
                   (date.today().isoformat(), loan_id))
        db.execute("UPDATE books SET available=available+1 WHERE id=?", (loan["book_id"],))
        db.commit()
        return True

    # ---------- REST API ----------
    @app.get("/api/books")
    def api_books():
        rows = get_db().execute("SELECT * FROM books ORDER BY id").fetchall()
        return jsonify([dict(r) for r in rows])

    @app.post("/api/books")
    def api_add_book():
        data = request.get_json(force=True)
        if not data.get("title") or not data.get("author"):
            return jsonify(error="title and author are required"), 400
        return jsonify(id=add_book(data)), 201

    @app.get("/api/members")
    def api_members():
        rows = get_db().execute("SELECT * FROM members ORDER BY id").fetchall()
        return jsonify([dict(r) for r in rows])

    @app.post("/api/members")
    def api_add_member():
        data = request.get_json(force=True)
        if not data.get("name") or not data.get("email"):
            return jsonify(error="name and email are required"), 400
        try:
            return jsonify(id=add_member(data)), 201
        except sqlite3.IntegrityError:
            return jsonify(error="email already registered"), 409

    @app.post("/api/issue")
    def api_issue():
        loan_id = issue(request.get_json(force=True))
        if loan_id is None:
            return jsonify(error="book unavailable or not found"), 409
        return jsonify(loan_id=loan_id), 201

    @app.post("/api/return/<int:loan_id>")
    def api_return(loan_id):
        if not return_book(loan_id):
            return jsonify(error="active loan not found"), 404
        return jsonify(status="returned")

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
