"""
Event Registration API
FastAPI + SQLite (standard library sqlite3, no ORM).
"""
import os
import sqlite3
from contextlib import asynccontextmanager, closing
from datetime import date

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, EmailStr, Field

DB_PATH = os.getenv("DB_PATH", "events.db")


# ---------------------------------------------------------------- database
def get_connection() -> sqlite3.Connection:
    # isolation_level=None -> we manage transactions ourselves (BEGIN / COMMIT)
    # timeout=10 -> if the DB is locked by another writer, wait up to 10 seconds
    conn = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row  # access columns by name: row["capacity"]
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with closing(get_connection()) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS events (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                name     TEXT    NOT NULL,
                date     TEXT    NOT NULL,
                capacity INTEGER NOT NULL CHECK (capacity > 0)
            );

            CREATE TABLE IF NOT EXISTS registrations (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id   INTEGER NOT NULL REFERENCES events(id),
                name       TEXT    NOT NULL,
                email      TEXT    NOT NULL,
                created_at TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (event_id, email)  -- same email cannot register twice for one event
            );
            """
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()  # create tables when the server starts
    yield


app = FastAPI(title="Event Registration API", lifespan=lifespan)


# ------------------------------------------------------------ request models
class EventCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    date: date
    capacity: int = Field(gt=0)


class RegistrationCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    email: EmailStr


# ---------------------------------------------------------- error handling
@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    """Return a short, readable message instead of FastAPI's long default error."""
    err = exc.errors()[0]
    field = ".".join(str(p) for p in err["loc"] if p != "body")
    return JSONResponse(
        status_code=422,
        content={"detail": f"Invalid value for '{field}': {err['msg']}"},
    )


# --------------------------------------------------------------- endpoints
@app.post("/events", status_code=201)
def create_event(event: EventCreate):
    with closing(get_connection()) as conn:
        cur = conn.execute(
            "INSERT INTO events (name, date, capacity) VALUES (?, ?, ?)",
            (event.name, event.date.isoformat(), event.capacity),
        )
        return {
            "id": cur.lastrowid,
            "name": event.name,
            "date": event.date.isoformat(),
            "capacity": event.capacity,
        }


@app.post("/events/{event_id}/registrations", status_code=201)
def register_for_event(event_id: int, registration: RegistrationCreate):
    email = registration.email.lower()  # "Ali@Mail.com" and "ali@mail.com" are the same person

    with closing(get_connection()) as conn:
        # BEGIN IMMEDIATE takes the database write lock right away.
        # Only one registration can run the block below at a time, so two people
        # can never both see "1 seat left" and both get in (no overbooking).
        conn.execute("BEGIN IMMEDIATE")
        try:
            event = conn.execute(
                "SELECT capacity FROM events WHERE id = ?", (event_id,)
            ).fetchone()
            if event is None:
                raise HTTPException(status_code=404, detail="Event not found")

            registered = conn.execute(
                "SELECT COUNT(*) FROM registrations WHERE event_id = ?", (event_id,)
            ).fetchone()[0]
            if registered >= event["capacity"]:
                raise HTTPException(status_code=409, detail="Event is full")

            cur = conn.execute(
                "INSERT INTO registrations (event_id, name, email) VALUES (?, ?, ?)",
                (event_id, registration.name, email),
            )
            conn.execute("COMMIT")
        except sqlite3.IntegrityError:
            # UNIQUE (event_id, email) was violated
            conn.execute("ROLLBACK")
            raise HTTPException(
                status_code=409,
                detail="This email is already registered for this event",
            )
        except Exception:
            conn.execute("ROLLBACK")
            raise

    return {
        "id": cur.lastrowid,
        "event_id": event_id,
        "name": registration.name,
        "email": email,
    }


@app.get("/events/{event_id}")
def get_event(event_id: int):
    with closing(get_connection()) as conn:
        event = conn.execute(
            "SELECT id, name, date, capacity FROM events WHERE id = ?", (event_id,)
        ).fetchone()
        if event is None:
            raise HTTPException(status_code=404, detail="Event not found")

        registered = conn.execute(
            "SELECT COUNT(*) FROM registrations WHERE event_id = ?", (event_id,)
        ).fetchone()[0]

    return {
        "id": event["id"],
        "name": event["name"],
        "date": event["date"],
        "capacity": event["capacity"],
        "registered_count": registered,
        "available_spots": event["capacity"] - registered,
    }
