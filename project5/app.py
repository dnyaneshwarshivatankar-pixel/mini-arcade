import os
import re
import sqlite3
from datetime import date, timedelta

from flask import Flask, render_template, request, redirect, url_for, flash, g

app = Flask(__name__)
app.secret_key = "change-this-secret-key"

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "db.sqlite")

LOAN_DAYS = 14          # standard borrowing period
FINE_PER_DAY = 5        # Rs. 5 per overdue day
PER_PAGE = 5            # rows per page
SECTIONS = ("books", "students", "issues")

CATEGORIES = ["Programming", "Database", "Networking", "Mathematics",
              "Science", "Literature", "History", "Management"]
DEPARTMENTS = ["BCA", "BCom", "BSc", "BA", "MCA", "MBA"]
SEMESTERS = [f"Semester {n}" for n in range(1, 9)]

NAME_RE = re.compile(r"[A-Za-z][A-Za-z .'-]{1,59}")
PHONE_RE = re.compile(r"[6-9]\d{9}")                      # 10-digit Indian mobile
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
ISBN_RE = re.compile(r"\d{9}[\dX]|\d{13}")                # ISBN-10 or ISBN-13
YEAR_RE = re.compile(r"\d{4}")
QTY_RE = re.compile(r"\d{1,4}")
PRICE_RE = re.compile(r"\d{1,6}(\.\d{1,2})?")

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    author TEXT NOT NULL,
    publisher TEXT NOT NULL,
    isbn TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL,
    year INTEGER NOT NULL,
    total_qty INTEGER NOT NULL CHECK (total_qty >= 0),
    available_qty INTEGER NOT NULL CHECK (available_qty >= 0),
    price REAL NOT NULL CHECK (price >= 0),
    status TEXT NOT NULL DEFAULT 'Available'
);
CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    phone TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    department TEXT NOT NULL,
    semester TEXT NOT NULL,
    address TEXT NOT NULL,
    reg_date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    issue_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    return_date TEXT,
    status TEXT NOT NULL DEFAULT 'Issued',
    fine INTEGER NOT NULL DEFAULT 0
);
"""


# ---------------------------------------------------------------- database
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with sqlite3.connect(DB) as con:
        con.executescript(SCHEMA)
        seed(con)


def seed(con):
    """Insert sample data only when the library is empty."""
    if con.execute("SELECT COUNT(*) FROM books").fetchone()[0] > 0:
        return
    today = date.today()
    ago = lambda n: (today - timedelta(days=n)).isoformat()

    con.executemany(
        """INSERT INTO books (title, author, publisher, isbn, category, year,
                              total_qty, available_qty, price, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Available')""",
        [
            ("Python Crash Course", "Eric Matthes", "No Starch Press", "9781593279288", "Programming", 2019, 5, 5, 899),
            ("Database System Concepts", "Abraham Silberschatz", "McGraw Hill", "9780078022159", "Database", 2019, 4, 4, 750),
            ("Computer Networks", "Andrew Tanenbaum", "Pearson", "9780132126953", "Networking", 2010, 3, 3, 650),
            ("Discrete Mathematics", "Kenneth Rosen", "McGraw Hill", "9780073383095", "Mathematics", 2011, 4, 4, 600),
            ("Let Us C", "Yashavant Kanetkar", "BPB Publications", "9788183331630", "Programming", 2008, 6, 6, 399),
            ("Wings of Fire", "A. P. J. Abdul Kalam", "Universities Press", "9788173711466", "Literature", 1999, 3, 3, 250),
            ("Principles of Management", "Harold Koontz", "McGraw Hill", "9780070151391", "Management", 2004, 3, 3, 450),
            ("A Brief History of Time", "Stephen Hawking", "Bantam", "9780553380163", "Science", 1998, 2, 2, 499),
        ],
    )
    con.executemany(
        """INSERT INTO students (name, phone, email, department, semester, address, reg_date)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        [
            ("Rohan Patil", "9876543210", "rohan.patil@example.com", "BCA", "Semester 5", "Shivaji Nagar, Belagavi", ago(200)),
            ("Sneha Kulkarni", "9123456780", "sneha.kulkarni@example.com", "BCA", "Semester 3", "Tilakwadi, Belagavi", ago(150)),
            ("Amit Jadhav", "9988776655", "amit.jadhav@example.com", "BSc", "Semester 2", "Camp Road, Belagavi", ago(120)),
            ("Pooja Deshmukh", "9765432109", "pooja.deshmukh@example.com", "MCA", "Semester 1", "Udyambag, Belagavi", ago(90)),
            ("Vikram More", "8899001122", "vikram.more@example.com", "BCom", "Semester 4", "Khanapur Road, Belagavi", ago(60)),
        ],
    )
    # (student_id, book_id, issue_date, due_date, return_date, status, fine)
    con.executemany(
        """INSERT INTO issues (student_id, book_id, issue_date, due_date, return_date, status, fine)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        [
            (1, 1, ago(20), ago(6), None, "Issued", 0),                      # overdue
            (2, 2, ago(3), ago(-11), None, "Issued", 0),                     # not yet due
            (3, 5, ago(30), ago(16), ago(12), "Returned", 4 * FINE_PER_DAY),  # returned late
            (4, 3, ago(40), ago(26), ago(30), "Returned", 0),                # returned on time
        ],
    )
    con.execute("UPDATE books SET available_qty = available_qty - 1 WHERE id IN (1, 2)")


# ---------------------------------------------------------------- helpers
def parse_date(text):
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def late_days(due_text, end_date):
    """Number of overdue days (0 if not late)."""
    return max(0, (end_date - date.fromisoformat(due_text)).days)


def paginate(db, count_sql, select_sql, params):
    total = db.execute(count_sql, params).fetchone()[0]
    pages = max(1, -(-total // PER_PAGE))
    page = min(max(request.args.get("page", 1, type=int), 1), pages)
    rows = db.execute(select_sql + " LIMIT ? OFFSET ?",
                      params + [PER_PAGE, (page - 1) * PER_PAGE]).fetchall()
    return rows, total, page, pages


def fail(errors, section, form=None, edit_id=None):
    """Show every error as a Bootstrap alert and re-display the form with the user's input."""
    for e in errors:
        flash(e, "danger")
    return render_index(section, form=form, edit_id=edit_id, status_code=400)


# ---------------------------------------------------------------- validation
def validate_book(form, db, book_id=None):
    d = {k: form.get(k, "").strip() for k in
         ("title", "author", "publisher", "isbn", "category", "year", "total_qty", "price")}
    d["isbn"] = d["isbn"].replace("-", "").replace(" ", "").upper()
    errors = []

    if not 2 <= len(d["title"]) <= 150:
        errors.append("Book title must be 2 to 150 characters long.")
    if not NAME_RE.fullmatch(d["author"]):
        errors.append("Author name must be 2 to 60 characters: letters, spaces, . ' or - only.")
    if not 2 <= len(d["publisher"]) <= 100:
        errors.append("Publisher must be 2 to 100 characters long.")
    if not ISBN_RE.fullmatch(d["isbn"]):
        errors.append("ISBN must be 10 or 13 digits (hyphens are allowed).")
    elif db.execute("SELECT 1 FROM books WHERE isbn = ? AND id IS NOT ?", (d["isbn"], book_id)).fetchone():
        # "id IS NOT NULL" is true for every row, so when adding a new book any match is a duplicate.
        errors.append("A book with this ISBN already exists.")
    if d["category"] not in CATEGORIES:
        errors.append("Choose a valid category.")
    if not YEAR_RE.fullmatch(d["year"]) or not 1000 <= int(d["year"]) <= date.today().year:
        errors.append(f"Publication year must be between 1000 and {date.today().year}.")
    if not QTY_RE.fullmatch(d["total_qty"]) or not 1 <= int(d["total_qty"]) <= 1000:
        errors.append("Total quantity must be a whole number from 1 to 1000.")
    if not PRICE_RE.fullmatch(d["price"]):
        errors.append("Price must be a positive number with up to 2 decimals.")

    if not errors:
        d["year"], d["total_qty"], d["price"] = int(d["year"]), int(d["total_qty"]), float(d["price"])
    return d, errors


def validate_student(form, db, student_id=None):
    d = {k: form.get(k, "").strip() for k in
         ("name", "phone", "email", "department", "semester", "address")}
    d["email"] = d["email"].lower()
    errors = []

    if not NAME_RE.fullmatch(d["name"]):
        errors.append("Name must be 2 to 60 characters: letters, spaces, . ' or - only.")
    if not PHONE_RE.fullmatch(d["phone"]):
        errors.append("Phone number must be a 10-digit Indian mobile number starting with 6, 7, 8 or 9.")
    if not EMAIL_RE.fullmatch(d["email"]):
        errors.append("Enter a valid email address, for example name@example.com.")
    elif db.execute("SELECT 1 FROM students WHERE email = ? AND id IS NOT ?", (d["email"], student_id)).fetchone():
        errors.append("A student with this email already exists.")
    if d["department"] not in DEPARTMENTS:
        errors.append("Choose a valid department.")
    if d["semester"] not in SEMESTERS:
        errors.append("Choose a valid class / semester.")
    if not 5 <= len(d["address"]) <= 200:
        errors.append("Address must be 5 to 200 characters long.")
    return d, errors


# ---------------------------------------------------------------- main page
def render_index(section="books", form=None, edit_id=None, status_code=200):
    db = get_db()
    section = request.args.get("section", section)
    if section not in SECTIONS:
        section = "books"
    if edit_id is None and request.method == "GET":
        edit_id = request.args.get("edit", type=int)
    if section == "issues":
        edit_id = None

    today = date.today()
    args = {k: request.args.get(k, "").strip() for k in ("q", "category", "status", "department")}
    url_args = {k: v for k, v in args.items() if v}
    where, params = [], []

    if section == "books":
        if args["q"]:
            like = f"%{args['q']}%"
            where.append("(title LIKE ? OR author LIKE ? OR isbn LIKE ? OR category LIKE ? OR CAST(id AS TEXT) = ?)")
            params += [like, like, like, like, args["q"]]
        if args["category"]:
            where.append("category = ?")
            params.append(args["category"])
        if args["status"]:
            where.append("status = ?")
            params.append(args["status"])
        clause = "WHERE " + " AND ".join(where) if where else ""
        rows, total, page, pages = paginate(
            db, f"SELECT COUNT(*) FROM books {clause}",
            f"SELECT * FROM books {clause} ORDER BY id DESC", params)

    elif section == "students":
        if args["q"]:
            like = f"%{args['q']}%"
            where.append("(name LIKE ? OR phone LIKE ? OR email LIKE ? OR CAST(id AS TEXT) = ?)")
            params += [like, like, like, args["q"]]
        if args["department"]:
            where.append("department = ?")
            params.append(args["department"])
        clause = "WHERE " + " AND ".join(where) if where else ""
        rows, total, page, pages = paginate(
            db, f"SELECT COUNT(*) FROM students {clause}",
            f"SELECT * FROM students {clause} ORDER BY id DESC", params)

    else:  # issues
        base = "FROM issues i JOIN students s ON s.id = i.student_id JOIN books b ON b.id = i.book_id"
        if args["q"]:
            like = f"%{args['q']}%"
            where.append("(s.name LIKE ? OR b.title LIKE ? OR CAST(i.id AS TEXT) = ? "
                         "OR CAST(s.id AS TEXT) = ? OR CAST(b.id AS TEXT) = ?)")
            params += [like, like, args["q"], args["q"], args["q"]]
        if args["status"] == "Overdue":
            where.append("i.status = 'Issued' AND i.due_date < ?")
            params.append(today.isoformat())
        elif args["status"] in ("Issued", "Returned"):
            where.append("i.status = ?")
            params.append(args["status"])
        clause = "WHERE " + " AND ".join(where) if where else ""
        rows, total, page, pages = paginate(
            db, f"SELECT COUNT(*) {base} {clause}",
            f"SELECT i.*, s.name AS student_name, b.title AS book_title {base} {clause} ORDER BY i.id DESC",
            params)
        rows = [dict(r) for r in rows]
        for r in rows:
            end = today if r["status"] == "Issued" else date.fromisoformat(r["return_date"])
            r["late_days"] = late_days(r["due_date"], end)
            r["fine_now"] = r["late_days"] * FINE_PER_DAY      # automatic fine
            r["overdue"] = r["status"] == "Issued" and r["late_days"] > 0

    # Load the row being edited (books / students only)
    if edit_id and form is None and section in ("books", "students"):
        edit_row = db.execute(f"SELECT * FROM {section} WHERE id = ?", (edit_id,)).fetchone()
        if edit_row is None:
            flash("That record no longer exists.", "warning")
            return redirect(url_for("index", section=section))
        form = dict(edit_row)

    students_list, books_list = [], []
    if section == "issues":
        students_list = db.execute("SELECT id, name FROM students ORDER BY name").fetchall()
        books_list = db.execute(
            "SELECT id, title, available_qty FROM books WHERE available_qty > 0 ORDER BY title").fetchall()

    html = render_template(
        "index.html", section=section, rows=rows, total=total, page=page, pages=pages,
        args=args, url_args=url_args, form=form or {}, edit_id=edit_id,
        categories=CATEGORIES, departments=DEPARTMENTS, semesters=SEMESTERS,
        students_list=students_list, books_list=books_list,
        today=today.isoformat(), year=today.year,
        default_due=(today + timedelta(days=LOAN_DAYS)).isoformat(),
        loan_days=LOAN_DAYS, fine_per_day=FINE_PER_DAY)
    return html, status_code


@app.route("/")
def index():
    return render_index()


# ---------------------------------------------------------------- books
@app.route("/books/add", methods=["POST"])
def add_book():
    db = get_db()
    d, errors = validate_book(request.form, db)
    if errors:
        return fail(errors, "books", form=d)
    try:
        with db:
            db.execute(
                """INSERT INTO books (title, author, publisher, isbn, category, year,
                                      total_qty, available_qty, price, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Available')""",
                (d["title"], d["author"], d["publisher"], d["isbn"], d["category"],
                 d["year"], d["total_qty"], d["total_qty"], d["price"]))
    except sqlite3.Error as e:
        flash(f"Database error: {e}", "danger")
        return redirect(url_for("index", section="books"))
    flash("Book added successfully.", "success")
    return redirect(url_for("index", section="books"))


@app.route("/books/update/<int:id>", methods=["POST"])
def update_book(id):
    db = get_db()
    old = db.execute("SELECT * FROM books WHERE id = ?", (id,)).fetchone()
    if old is None:
        flash("Book not found.", "danger")
        return redirect(url_for("index", section="books"))
    d, errors = validate_book(request.form, db, book_id=id)
    if errors:
        return fail(errors, "books", form=d, edit_id=id)

    issued = old["total_qty"] - old["available_qty"]      # copies currently with students
    if d["total_qty"] < issued:
        return fail([f"Total quantity cannot be less than the {issued} copies currently issued."],
                    "books", form=d, edit_id=id)
    available = d["total_qty"] - issued
    try:
        with db:
            db.execute(
                """UPDATE books SET title=?, author=?, publisher=?, isbn=?, category=?, year=?,
                       total_qty=?, available_qty=?, price=?,
                       status = CASE WHEN ? > 0 THEN 'Available' ELSE 'Out of Stock' END
                   WHERE id=?""",
                (d["title"], d["author"], d["publisher"], d["isbn"], d["category"], d["year"],
                 d["total_qty"], available, d["price"], available, id))
    except sqlite3.Error as e:
        flash(f"Database error: {e}", "danger")
        return redirect(url_for("index", section="books"))
    flash("Book updated successfully.", "success")
    return redirect(url_for("index", section="books"))


@app.route("/books/delete/<int:id>", methods=["POST"])
def delete_book(id):
    db = get_db()
    active = db.execute("SELECT COUNT(*) FROM issues WHERE book_id = ? AND status = 'Issued'", (id,)).fetchone()[0]
    if active:
        flash("This book is currently issued to a student. Return it before deleting.", "danger")
        return redirect(url_for("index", section="books"))
    try:
        with db:
            db.execute("DELETE FROM books WHERE id = ?", (id,))
    except sqlite3.Error as e:
        flash(f"Database error: {e}", "danger")
        return redirect(url_for("index", section="books"))
    flash("Book deleted.", "success")
    return redirect(url_for("index", section="books"))


# ---------------------------------------------------------------- students
@app.route("/students/add", methods=["POST"])
def add_student():
    db = get_db()
    d, errors = validate_student(request.form, db)
    if errors:
        return fail(errors, "students", form=d)
    try:
        with db:
            db.execute(
                """INSERT INTO students (name, phone, email, department, semester, address, reg_date)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (d["name"], d["phone"], d["email"], d["department"], d["semester"],
                 d["address"], date.today().isoformat()))
    except sqlite3.Error as e:
        flash(f"Database error: {e}", "danger")
        return redirect(url_for("index", section="students"))
    flash("Student added successfully.", "success")
    return redirect(url_for("index", section="students"))


@app.route("/students/update/<int:id>", methods=["POST"])
def update_student(id):
    db = get_db()
    if db.execute("SELECT 1 FROM students WHERE id = ?", (id,)).fetchone() is None:
        flash("Student not found.", "danger")
        return redirect(url_for("index", section="students"))
    d, errors = validate_student(request.form, db, student_id=id)
    if errors:
        return fail(errors, "students", form=d, edit_id=id)
    try:
        with db:
            db.execute(
                """UPDATE students SET name=?, phone=?, email=?, department=?, semester=?, address=?
                   WHERE id=?""",
                (d["name"], d["phone"], d["email"], d["department"], d["semester"], d["address"], id))
    except sqlite3.Error as e:
        flash(f"Database error: {e}", "danger")
        return redirect(url_for("index", section="students"))
    flash("Student updated successfully.", "success")
    return redirect(url_for("index", section="students"))


@app.route("/students/delete/<int:id>", methods=["POST"])
def delete_student(id):
    db = get_db()
    active = db.execute("SELECT COUNT(*) FROM issues WHERE student_id = ? AND status = 'Issued'", (id,)).fetchone()[0]
    if active:
        flash("This student still has issued books. Return them before deleting.", "danger")
        return redirect(url_for("index", section="students"))
    try:
        with db:
            db.execute("DELETE FROM students WHERE id = ?", (id,))
    except sqlite3.Error as e:
        flash(f"Database error: {e}", "danger")
        return redirect(url_for("index", section="students"))
    flash("Student deleted.", "success")
    return redirect(url_for("index", section="students"))


# ---------------------------------------------------------------- issue / return
@app.route("/issues/add", methods=["POST"])
def issue_book():
    db = get_db()
    f = {k: request.form.get(k, "").strip() for k in ("student_id", "book_id", "issue_date", "due_date")}
    errors = []

    student = book = None
    if f["student_id"].isdigit():
        student = db.execute("SELECT * FROM students WHERE id = ?", (f["student_id"],)).fetchone()
    if student is None:
        errors.append("Select a valid student.")
    if f["book_id"].isdigit():
        book = db.execute("SELECT * FROM books WHERE id = ?", (f["book_id"],)).fetchone()
    if book is None:
        errors.append("Select a valid book.")

    issue_dt = parse_date(f["issue_date"])
    due_dt = None
    if issue_dt is None:
        errors.append("Enter a valid issue date.")
    elif issue_dt > date.today():
        errors.append("Issue date cannot be in the future.")
    else:
        if f["due_date"] == "":
            due_dt = issue_dt + timedelta(days=LOAN_DAYS)          # default: 14 days
        else:
            due_dt = parse_date(f["due_date"])
            if due_dt is None:
                errors.append("Enter a valid due date.")
            elif due_dt <= issue_dt:
                errors.append("Due date must be after the issue date.")
            elif (due_dt - issue_dt).days > LOAN_DAYS:
                errors.append(f"Due date cannot be more than {LOAN_DAYS} days after the issue date.")

    if book is not None and book["available_qty"] < 1:
        errors.append(f"\"{book['title']}\" is out of stock.")
    if student and book and db.execute(
            "SELECT 1 FROM issues WHERE student_id = ? AND book_id = ? AND status = 'Issued'",
            (student["id"], book["id"])).fetchone():
        errors.append("This student already has this book issued.")
    if errors:
        return fail(errors, "issues", form=f)

    try:
        with db:    # one transaction: both statements succeed or both are rolled back
            cur = db.execute(
                """UPDATE books SET available_qty = available_qty - 1,
                       status = CASE WHEN available_qty - 1 > 0 THEN 'Available' ELSE 'Out of Stock' END
                   WHERE id = ? AND available_qty > 0""", (book["id"],))
            if cur.rowcount == 0:
                raise ValueError("The book just went out of stock.")
            db.execute(
                """INSERT INTO issues (student_id, book_id, issue_date, due_date, status, fine)
                   VALUES (?, ?, ?, ?, 'Issued', 0)""",
                (student["id"], book["id"], issue_dt.isoformat(), due_dt.isoformat()))
    except ValueError as e:
        flash(str(e), "danger")
        return redirect(url_for("index", section="issues"))
    except sqlite3.Error as e:
        flash(f"Database error: {e}", "danger")
        return redirect(url_for("index", section="issues"))
    flash(f"Book issued to {student['name']}. Due date: {due_dt.isoformat()}.", "success")
    return redirect(url_for("index", section="issues"))


@app.route("/issues/return/<int:id>", methods=["POST"])
def return_book(id):
    db = get_db()
    issue = db.execute("SELECT * FROM issues WHERE id = ?", (id,)).fetchone()
    if issue is None or issue["status"] != "Issued":
        flash("This issue record is not pending, so it cannot be returned.", "danger")
        return redirect(url_for("index", section="issues"))

    ret = parse_date(request.form.get("return_date", "").strip())
    if ret is None:
        flash("Enter a valid return date.", "danger")
        return redirect(url_for("index", section="issues"))
    if ret > date.today():
        flash("Return date cannot be in the future.", "danger")
        return redirect(url_for("index", section="issues"))
    if ret < date.fromisoformat(issue["issue_date"]):
        flash("Return date cannot be before the issue date.", "danger")
        return redirect(url_for("index", section="issues"))

    days = late_days(issue["due_date"], ret)
    fine = days * FINE_PER_DAY
    try:
        with db:    # one transaction
            db.execute(
                "UPDATE issues SET return_date = ?, status = 'Returned', fine = ? WHERE id = ? AND status = 'Issued'",
                (ret.isoformat(), fine, id))
            db.execute(
                "UPDATE books SET available_qty = available_qty + 1, status = 'Available' WHERE id = ?",
                (issue["book_id"],))
    except sqlite3.Error as e:
        flash(f"Database error: {e}", "danger")
        return redirect(url_for("index", section="issues"))
    if fine:
        flash(f"Book returned {days} day(s) late. Fine to collect: ₹{fine}.", "warning")
    else:
        flash("Book returned on time. No fine.", "success")
    return redirect(url_for("index", section="issues"))


# ---------------------------------------------------------------- dashboard
@app.route("/dashboard")
def dashboard():
    db = get_db()
    today = date.today().isoformat()

    def one(sql, p=()):
        return db.execute(sql, p).fetchone()[0]

    stats = {
        "copies": one("SELECT COALESCE(SUM(total_qty), 0) FROM books"),
        "titles": one("SELECT COUNT(*) FROM books"),
        "students": one("SELECT COUNT(*) FROM students"),
        "available": one("SELECT COALESCE(SUM(available_qty), 0) FROM books"),
        "issued": one("SELECT COUNT(*) FROM issues WHERE status = 'Issued'"),
        "returned": one("SELECT COUNT(*) FROM issues WHERE status = 'Returned'"),
        "overdue": one("SELECT COUNT(*) FROM issues WHERE status = 'Issued' AND due_date < ?", (today,)),
        "fine": one("SELECT COALESCE(SUM(fine), 0) FROM issues WHERE status = 'Returned'"),
    }
    cats = db.execute("SELECT category, COUNT(*) AS c FROM books GROUP BY category ORDER BY category").fetchall()
    issues_m = db.execute(
        "SELECT substr(issue_date, 1, 7) AS m, COUNT(*) AS c FROM issues GROUP BY m ORDER BY m").fetchall()
    returns_m = db.execute(
        """SELECT substr(return_date, 1, 7) AS m, COUNT(*) AS c FROM issues
           WHERE return_date IS NOT NULL GROUP BY m ORDER BY m""").fetchall()

    return render_template(
        "dashboard.html", stats=stats,
        cat_labels=[r["category"] for r in cats], cat_counts=[r["c"] for r in cats],
        issue_labels=[r["m"] for r in issues_m], issue_counts=[r["c"] for r in issues_m],
        return_labels=[r["m"] for r in returns_m], return_counts=[r["c"] for r in returns_m],
        availability=[stats["available"], stats["copies"] - stats["available"]])


if __name__ == "__main__":
    init_db()
    app.run(debug=True)