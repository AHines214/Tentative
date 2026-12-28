from datetime import datetime, timedelta, timezone
import hashlib
from typing import Any
from urllib.parse import urlencode

import requests
from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.config import settings
from app.core.encryption import decrypt_sensitive, encrypt_sensitive
from app.core.security import ensure_utc
from app.models.calendar_connection import CalendarConnection
from app.models.event import Event

GOOGLE_FREEBUSY_SCOPE = "https://www.googleapis.com/auth/calendar.freebusy"
GOOGLE_EVENTS_SCOPE = "https://www.googleapis.com/auth/calendar.events"
GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_CALENDAR_API = "https://www.googleapis.com/calendar/v3"


def invitee_connection_key(event_id: int, edit_token: str) -> str:
    digest = hashlib.sha256(edit_token.encode("utf-8")).hexdigest()
    return f"invitee:{event_id}:{digest}"


class GoogleCalendarService:
    def authorization_url(self, state: str, scopes: list[str] | None = None) -> str:
        if not settings.GOOGLE_CLIENT_ID:
            raise HTTPException(status_code=503, detail="Google Calendar is not configured. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET.")
        query = urlencode({
            "client_id": settings.GOOGLE_CLIENT_ID,
            "redirect_uri": settings.GOOGLE_REDIRECT_URI,
            "response_type": "code",
            "scope": " ".join(scopes or [GOOGLE_FREEBUSY_SCOPE]),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        })
        return f"{GOOGLE_AUTH_ENDPOINT}?{query}"

    def exchange_code(self, code: str) -> dict[str, Any]:
        if not settings.GOOGLE_CLIENT_ID or not settings.GOOGLE_CLIENT_SECRET:
            raise HTTPException(status_code=503, detail="Google Calendar OAuth credentials are not configured.")
        try:
            response = requests.post(GOOGLE_TOKEN_ENDPOINT, data={
                "code": code,
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "redirect_uri": settings.GOOGLE_REDIRECT_URI,
                "grant_type": "authorization_code",
            }, timeout=10)
            response.raise_for_status()
            return response.json()
        except requests.RequestException as exc:
            raise HTTPException(status_code=502, detail="Google Calendar authorization failed.") from exc

    @staticmethod
    def save_connection(connection_key: str, provider: str, token_data: dict[str, Any], db: Session,
                        user_id: int | None = None, event_id: int | None = None,
                        scopes: list[str] | None = None) -> CalendarConnection:
        record = db.query(CalendarConnection).filter_by(connection_key=connection_key, provider=provider).first()
        if record is None:
            record = CalendarConnection(connection_key=connection_key, provider=provider,
                                        user_id=user_id, event_id=event_id)
            db.add(record)
        record.access_token_encrypted = encrypt_sensitive(token_data["access_token"])
        record.scopes = scopes or []
        refresh_token = token_data.get("refresh_token")
        if refresh_token:
            record.refresh_token_encrypted = encrypt_sensitive(refresh_token)
        record.expires_at = datetime.now(timezone.utc) + timedelta(seconds=int(token_data.get("expires_in", 3600)))
        record.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(record)
        return record

    def access_token(self, connection: CalendarConnection, db: Session) -> str:
        now = datetime.now(timezone.utc)
        if connection.expires_at and ensure_utc(connection.expires_at) <= now + timedelta(minutes=1):
            if not connection.refresh_token_encrypted or not settings.GOOGLE_CLIENT_ID or not settings.GOOGLE_CLIENT_SECRET:
                raise HTTPException(status_code=401, detail="Google Calendar connection has expired; reconnect it.")
            try:
                response = requests.post(GOOGLE_TOKEN_ENDPOINT, data={
                    "client_id": settings.GOOGLE_CLIENT_ID,
                    "client_secret": settings.GOOGLE_CLIENT_SECRET,
                    "refresh_token": decrypt_sensitive(connection.refresh_token_encrypted),
                    "grant_type": "refresh_token",
                }, timeout=10)
                response.raise_for_status()
                refreshed = response.json()
            except requests.RequestException as exc:
                raise HTTPException(status_code=502, detail="Google Calendar token refresh failed.") from exc
            connection.access_token_encrypted = encrypt_sensitive(refreshed["access_token"])
            connection.expires_at = now + timedelta(seconds=int(refreshed.get("expires_in", 3600)))
            connection.updated_at = now
            db.commit()
        return decrypt_sensitive(connection.access_token_encrypted)

    @staticmethod
    def event_window(event: Event) -> tuple[datetime, datetime]:
        from zoneinfo import ZoneInfo
        from datetime import date, time

        zone = ZoneInfo(event.timezone)
        windows = []
        for date_str in event.candidate_dates:
            day = date.fromisoformat(date_str)
            start_h, start_m = map(int, event.daily_start_time.split(":")[:2])
            end_h, end_m = map(int, event.daily_end_time.split(":")[:2])
            start = datetime.combine(day, time(start_h, start_m), zone).astimezone(timezone.utc)
            end = datetime.combine(day, time(end_h, end_m), zone).astimezone(timezone.utc)
            windows.extend((start, end))
        if not windows:
            raise HTTPException(status_code=400, detail="The event has no candidate dates to check.")
        return min(windows), max(windows)

    def free_busy(self, connection: CalendarConnection, event: Event, db: Session) -> list[dict[str, str]]:
        start, end = self.event_window(event)
        token = self.access_token(connection, db)
        try:
            response = requests.post(
                f"{GOOGLE_CALENDAR_API}/freeBusy",
                headers={"Authorization": f"Bearer {token}"},
                json={"timeMin": start.isoformat(), "timeMax": end.isoformat(),
                      "items": [{"id": connection.calendar_id}]},
                timeout=10,
            )
            response.raise_for_status()
            calendars = response.json().get("calendars", {})
            return calendars.get(connection.calendar_id, {}).get("busy", [])
        except requests.RequestException as exc:
            raise HTTPException(status_code=502, detail="Google Calendar free/busy lookup failed.") from exc

    def insert_event(self, connection: CalendarConnection, event: Event, db: Session) -> dict[str, Any]:
        if not event.finalized_start_time or not event.finalized_end_time:
            raise HTTPException(status_code=400, detail="Finalize the event before adding it to a calendar.")
        token = self.access_token(connection, db)
        start = ensure_utc(event.finalized_start_time)
        end = ensure_utc(event.finalized_end_time)
        try:
            response = requests.post(
                f"{GOOGLE_CALENDAR_API}/calendars/{connection.calendar_id}/events",
                headers={"Authorization": f"Bearer {token}"},
                json={"summary": event.title, "description": event.description or "",
                      "location": event.location or "",
                      "start": {"dateTime": start.isoformat()}, "end": {"dateTime": end.isoformat()}},
                timeout=10,
            )
            response.raise_for_status()
            return response.json()
        except requests.RequestException as exc:
            raise HTTPException(status_code=502, detail="Google Calendar event creation failed.") from exc


google_calendar_service = GoogleCalendarService()
