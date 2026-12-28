from datetime import datetime, timedelta, timezone

from jose import jwt

from app.config import settings
from app.core.encryption import decrypt_sensitive
from app.models.calendar_connection import CalendarConnection
from app.models.rsvp import RSVP
from app.services.calendar_service import google_calendar_service
from tests.helpers import create_event, register_user


def test_event_poll_is_saved_and_available_on_event(client):
    host = register_user(client, phone="+19725550142", name="Poll Host")
    event = create_event(client, host)

    created = client.post(
        f"/api/aaron/events/{event['id']}/polls",
        json={"question": "Which room?", "options": ["A", "B"], "category": "Location"},
        headers=host,
    )

    assert created.status_code == 201
    poll = created.json()
    assert poll["event_id"] == event["id"]
    assert poll["tally"] == {"A": 0, "B": 0}
    assert client.get(f"/api/aaron/events/{event['id']}/polls").json() == [poll]


def test_only_host_or_cohost_can_create_poll_or_alter_event(client):
    host = register_user(client, phone="+19725550142", name="Host")
    other = register_user(client, phone="+19725550143", name="Other")
    event = create_event(client, host)

    poll_response = client.post(
        f"/api/aaron/events/{event['id']}/polls",
        json={"question": "Which room?", "options": ["A", "B"]},
        headers=other,
    )
    window_response = client.patch(
        f"/api/aaron/events/{event['id']}/cohost-alteration",
        json={"window_start": "10:00", "window_end": "16:00", "capacity": 8},
        headers=other,
    )

    assert poll_response.status_code == 403
    assert window_response.status_code == 403


def test_cohost_alteration_updates_real_event(client):
    host = register_user(client, phone="+19725550142", name="Host")
    cohost = register_user(client, phone="+19725550143", name="Co-Host")
    event = create_event(client, host)
    added = client.post(f"/api/events/{event['id']}/cohosts", json={"identifier": "+19725550143"}, headers=host)
    assert added.status_code == 200

    changed = client.patch(
        f"/api/aaron/events/{event['id']}/cohost-alteration",
        json={"window_start": "10:00", "window_end": "16:00", "capacity": 8},
        headers=cohost,
    )

    assert changed.status_code == 200
    assert changed.json()["window_start"] == "10:00"
    fetched = client.get(f"/api/events/{event['id']}", headers=cohost).json()
    assert fetched["daily_start_time"] == "10:00"
    assert fetched["daily_end_time"] == "16:00"
    assert fetched["capacity_limit"] == 8


def test_rsvp_contact_is_encrypted_in_database_and_decrypted_in_responses(client, db_session):
    host = register_user(client)
    event = create_event(client, host)
    response = client.post(
        f"/api/events/{event['id']}/rsvp",
        json={"participant_name": "Guest", "participant_email_or_phone": "+14695550188", "status": "going"},
    )

    stored = db_session.query(RSVP).one()
    assert stored.participant_email_or_phone != "+14695550188"
    assert decrypt_sensitive(stored.participant_email_or_phone) == "+14695550188"
    assert response.json()["participant_email_or_phone"] == "+14695550188"
    summary = client.get(f"/api/events/{event['id']}/rsvp").json()
    assert summary["rsvps"][0]["participant_email_or_phone"] == "+14695550188"


def test_google_oauth_callback_encrypts_and_saves_calendar_tokens(client, db_session, monkeypatch):
    scopes = ["https://www.googleapis.com/auth/calendar.freebusy"]
    state = jwt.encode({
        "provider": "google",
        "connection_key": "test-calendar-identity",
        "user_id": None,
        "event_id": None,
        "scopes": scopes,
        "return_path": "/events",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
    }, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    monkeypatch.setattr(google_calendar_service, "exchange_code", lambda _code: {
        "access_token": "plain-access-token",
        "refresh_token": "plain-refresh-token",
        "expires_in": 3600,
    })

    response = client.get("/api/calendar/google/callback", params={"code": "test-code", "state": state},
                          follow_redirects=False)

    assert response.status_code == 303
    connection = db_session.query(CalendarConnection).one()
    assert connection.access_token_encrypted != "plain-access-token"
    assert decrypt_sensitive(connection.access_token_encrypted) == "plain-access-token"
    assert decrypt_sensitive(connection.refresh_token_encrypted) == "plain-refresh-token"
    assert connection.scopes == scopes
