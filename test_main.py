import threading

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import main


@pytest.fixture
def client(tmp_path, monkeypatch):
    # every test gets its own fresh database file
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "test.db"))
    with TestClient(main.app) as c:
        yield c


def create_event(client, capacity=2):
    r = client.post("/events", json={"name": "Tech Talk", "date": "2026-12-20", "capacity": capacity})
    assert r.status_code == 201
    return r.json()["id"]


def test_create_and_get_event(client):
    event_id = create_event(client, capacity=5)
    r = client.get(f"/events/{event_id}")
    assert r.status_code == 200
    assert r.json() == {
        "id": event_id, "name": "Tech Talk", "date": "2026-12-20",
        "capacity": 5, "registered_count": 0, "available_spots": 5,
    }


def test_create_event_validation(client):
    assert client.post("/events", json={"name": "X", "date": "2026-12-20", "capacity": 0}).status_code == 422
    assert client.post("/events", json={"name": "", "date": "2026-12-20", "capacity": 5}).status_code == 422
    assert client.post("/events", json={"name": "X", "date": "not-a-date", "capacity": 5}).status_code == 422


def test_register_success(client):
    event_id = create_event(client)
    r = client.post(f"/events/{event_id}/registrations", json={"name": "Ali", "email": "ali@mail.com"})
    assert r.status_code == 201
    info = client.get(f"/events/{event_id}").json()
    assert info["registered_count"] == 1
    assert info["available_spots"] == 1


def test_duplicate_email(client):
    event_id = create_event(client)
    client.post(f"/events/{event_id}/registrations", json={"name": "Ali", "email": "ali@mail.com"})
    r = client.post(f"/events/{event_id}/registrations", json={"name": "Ali", "email": "ALI@mail.com"})
    assert r.status_code == 409
    assert "already registered" in r.json()["detail"]


def test_event_full(client):
    event_id = create_event(client, capacity=1)
    client.post(f"/events/{event_id}/registrations", json={"name": "Ali", "email": "ali@mail.com"})
    r = client.post(f"/events/{event_id}/registrations", json={"name": "Aysel", "email": "aysel@mail.com"})
    assert r.status_code == 409
    assert r.json()["detail"] == "Event is full"


def test_event_not_found(client):
    assert client.get("/events/999").status_code == 404
    r = client.post("/events/999/registrations", json={"name": "Ali", "email": "ali@mail.com"})
    assert r.status_code == 404


def test_invalid_email(client):
    event_id = create_event(client)
    r = client.post(f"/events/{event_id}/registrations", json={"name": "Ali", "email": "not-an-email"})
    assert r.status_code == 422


def test_last_seat_race(client):
    """20 people try to take the single last seat at the same time -> exactly 1 wins."""
    event_id = create_event(client, capacity=1)
    results = []
    start = threading.Barrier(20)

    def attempt(i):
        start.wait()  # all threads start together
        try:
            main.register_for_event(event_id, main.RegistrationCreate(name=f"P{i}", email=f"p{i}@mail.com"))
            results.append(201)
        except HTTPException as e:
            results.append(e.status_code)

    threads = [threading.Thread(target=attempt, args=(i,)) for i in range(20)]
    for t in threads: t.start()
    for t in threads: t.join()

    assert results.count(201) == 1
    assert results.count(409) == 19
    assert client.get(f"/events/{event_id}").json()["registered_count"] == 1
