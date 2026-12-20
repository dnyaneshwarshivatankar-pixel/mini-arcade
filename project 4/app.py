import math
import re
import sqlite3
from datetime import date, datetime

from flask import Flask, flash, g, redirect, render_template, request, url_for

app = Flask(__name__)
app.secret_key = "change-this-secret-key"

DB = "db.sqlite"
PER_PAGE = 5
GST = 0.12  # 12% tax added on the room charges

# Rate templates: the total cost is calculated from these automatically
ROOMS = {
    "Standard": {"rate": 2000, "max": 2},
    "Deluxe": {"rate": 3500, "max": 3},
    "Suite": {"rate": 6000, "max": 4},
    "Family": {"rate": 4500, "max": 6},
}
STATUSES = ["Booked", "Checked-in", "Checked-out", "Cancelled"]

NAME_RE = re.compile(r"^[A-Za-z][A-Za-z .'-]{1,59}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^[6-9]\d{9}$")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with sqlite3.connect(DB) as con:
        con.execute(
            """CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guest_name TEXT NOT NULL,
                email TEXT NOT NULL,
                phone TEXT NOT NULL,
                room_type TEXT NOT NULL,
                guests INTEGER NOT NULL,
                check_in TEXT NOT NULL,
                check_out TEXT NOT NULL,
                nights INTEGER NOT NULL,
                rate REAL NOT NULL,
                total_cost REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'Booked'
            )"""
        )


def calculate_cost(room_type, check_in, check_out):
    nights = (check_out - check_in).days
    rate = ROOMS[room_type]["rate"]
    total = round(nights * rate * (1 + GST), 2)
    return nights, rate, total


def validate(form, editing=False):
    errors, data = {}, {}

    data["guest_name"] = form.get("guest_name", "").strip()
    if not NAME_RE.match(data["guest_name"]):
        errors["guest_name"] = "Enter a valid name (letters only, 2 to 60 characters)."

    data["email"] = form.get("email", "").strip().lower()
    if not EMAIL_RE.match(data["email"]):
        errors["email"] = "Enter a valid email address, like name@example.com."

    phone = re.sub(r"[\s-]", "", form.get("phone", ""))
    if phone.startswith("+91"):
        phone = phone[3:]
    data["phone"] = phone
    if not PHONE_RE.match(phone):
        errors["phone"] = "Enter a 10-digit mobile number starting with 6, 7, 8 or 9."

    data["room_type"] = form.get("room_type", "")
    if data["room_type"] not in ROOMS:
        errors["room_type"] = "Choose a room type."

    try:
        data["guests"] = int(form.get("guests", ""))
        max_guests = ROOMS.get(data["room_type"], {"max": 6})["max"]
        if not 1 <= data["guests"] <= max_guests:
            errors["guests"] = f"This room holds 1 to {max_guests} guests."
    except ValueError:
        data["guests"] = form.get("guests", "")
        errors["guests"] = "Enter the number of guests."

    ci = co = None
    data["check_in"] = form.get("check_in", "")
    data["check_out"] = form.get("check_out", "")
    try:
        ci = datetime.strptime(data["check_in"], "%Y-%m-%d").date()
        if not editing and ci < date.today():
            errors["check_in"] = "Check-in can’t be in the past."
    except ValueError:
        errors["check_in"] = "Enter a valid check-in date."
    try:
        co = datetime.strptime(data["check_out"], "%Y-%m-%d").date()
        if ci and co <= ci:
            errors["check_out"] = "Check-out must be after check-in."
    except ValueError:
        errors["check_out"] = "Enter a valid check-out date."

    data["status"] = form.get("status", "Booked")
    if data["status"] not in STATUSES:
        errors["status"] = "Choose a valid status."

    if not errors:
        data["nights"], data["rate"], data["total_cost"] = calculate_cost(
            data["room_type"], ci, co
        )
    return data, errors


def render_index(form=None, errors=None, edit_id=None, view_id=None):
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    room = request.args.get("room", "")
    page = request.args.get("page", 1, type=int)

    clauses, params = [], []
    if q:
        clauses.append("(guest_name LIKE ? OR email LIKE ? OR phone LIKE ?)")
        params += [f"%{q}%"] * 3
    if status in STATUSES:
        clauses.append("status = ?")
        params.append(status)
    if room in ROOMS:
        clauses.append("room_type = ?")
        params.append(room)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""

    db = get_db()
    total = db.execute(f"SELECT COUNT(*) FROM bookings {where}", params).fetchone()[0]
    pages = max(1, math.ceil(total / PER_PAGE))
    page = min(max(page, 1), pages)
    bookings = db.execute(
        f"SELECT * FROM bookings {where} ORDER BY id DESC LIMIT ? OFFSET ?",
        params + [PER_PAGE, (page - 1) * PER_PAGE],
    ).fetchall()

    if edit_id and form is None:
        row = db.execute("SELECT * FROM bookings WHERE id = ?", (edit_id,)).fetchone()
        if row is None:
            flash("Booking not found.", "danger")
            return redirect(url_for("index"))
        form = dict(row)

    viewed = None
    if view_id:
        viewed = db.execute("SELECT * FROM bookings WHERE id = ?", (view_id,)).fetchone()

    return render_template(
        "index.html",
        bookings=bookings, total=total, page=page, pages=pages,
        q=q, status=status, room=room,
        form=form or {}, errors=errors or {}, edit_id=edit_id, viewed=viewed,
        rooms=ROOMS, statuses=STATUSES, gst=int(GST * 100), today=date.today().isoformat(),
    )


@app.route("/")
def index():
    return render_index(
        edit_id=request.args.get("edit", type=int),
        view_id=request.args.get("view", type=int),
    )


@app.route("/add", methods=["POST"])
def add():
    data, errors = validate(request.form)
    if errors:
        return render_index(form=request.form.to_dict(), errors=errors)
    db = get_db()
    db.execute(
        """INSERT INTO bookings (guest_name, email, phone, room_type, guests, check_in,
           check_out, nights, rate, total_cost, status)
           VALUES (:guest_name, :email, :phone, :room_type, :guests, :check_in,
           :check_out, :nights, :rate, :total_cost, :status)""",
        data,
    )
    db.commit()
    flash(f"Booking added. Total cost: ₹{data['total_cost']:,.2f}", "success")
    return redirect(url_for("index"))


@app.route("/update/<int:id>", methods=["POST"])
def update(id):
    data, errors = validate(request.form, editing=True)
    if errors:
        return render_index(form=request.form.to_dict(), errors=errors, edit_id=id)
    data["id"] = id
    db = get_db()
    db.execute(
        """UPDATE bookings SET guest_name=:guest_name, email=:email, phone=:phone,
           room_type=:room_type, guests=:guests, check_in=:check_in, check_out=:check_out,
           nights=:nights, rate=:rate, total_cost=:total_cost, status=:status
           WHERE id=:id""",
        data,
    )
    db.commit()
    flash(f"Booking updated. Total cost: ₹{data['total_cost']:,.2f}", "success")
    return redirect(url_for("index"))


@app.route("/delete/<int:id>", methods=["POST"])
def delete(id):
    db = get_db()
    db.execute("DELETE FROM bookings WHERE id = ?", (id,))
    db.commit()
    flash("Booking deleted.", "warning")
    return redirect(url_for("index"))


@app.route("/dashboard")
def dashboard():
    db = get_db()
    stats = db.execute(
        """SELECT COUNT(*) AS total,
                  COALESCE(SUM(CASE WHEN status != 'Cancelled' THEN total_cost END), 0) AS revenue,
                  COALESCE(AVG(nights), 0) AS avg_nights,
                  COALESCE(SUM(status IN ('Booked', 'Checked-in')), 0) AS active
           FROM bookings"""
    ).fetchone()

    by_status = {s: 0 for s in STATUSES}
    for r in db.execute("SELECT status, COUNT(*) c FROM bookings GROUP BY status"):
        by_status[r["status"]] = r["c"]

    revenue_by_room = {r: 0 for r in ROOMS}
    for r in db.execute(
        """SELECT room_type, SUM(total_cost) s FROM bookings
           WHERE status != 'Cancelled' GROUP BY room_type"""
    ):
        revenue_by_room[r["room_type"]] = round(r["s"], 2)

    monthly = db.execute(
        """SELECT strftime('%Y-%m', check_in) m, COUNT(*) c FROM bookings
           GROUP BY m ORDER BY m"""
    ).fetchall()

    return render_template(
        "dashboard.html",
        stats=stats,
        status_labels=list(by_status.keys()),
        status_values=list(by_status.values()),
        room_labels=list(revenue_by_room.keys()),
        room_values=list(revenue_by_room.values()),
        month_labels=[r["m"] for r in monthly],
        month_values=[r["c"] for r in monthly],
    )


if __name__ == "__main__":
    init_db()
    app.run(debug=True)