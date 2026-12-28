from datetime import datetime, timezone
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import RedirectResponse
from jose import JWTError, jwt
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.adapters.ics_exporter import generate_ics
from app.config import settings
from app.core.dependencies import get_current_user_optional
from app.database import get_db
from app.models.event import Event
from app.models.event import Event
from app.models.user import User
from app.services.calendar_service import (
    GOOGLE_FREEBUSY_SCOPE,
    GOOGLE_EVENTS_SCOPE,
    google_calendar_service,
    invitee_connection_key,
)

router = APIRouter(prefix="/api/calendar", tags=["Event Export"])


@router.get("/google/connect")
def connect_google_calendar(
    purpose: str = Query("freebusy", pattern="^(freebusy|events|both)$"),
    event_id: Optional[int] = Query(None),
    edit_token: Optional[str] = Query(None),
    return_path: Optional[str] = Query(None),
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """Start Google OAuth with the minimum requested Calendar scopes."""
    if purpose == "freebusy":
        scopes = [GOOGLE_FREEBUSY_SCOPE]
    elif purpose == "events":
        scopes = [GOOGLE_EVENTS_SCOPE]
    else:
        scopes = [GOOGLE_FREEBUSY_SCOPE, GOOGLE_EVENTS_SCOPE]

    if current_user:
        identity = f"user:{current_user.id}"
        user_id = current_user.id
        linked_event_id = None
    else:
        if event_id is None or not edit_token:
            raise HTTPException(status_code=401, detail="Sign in or provide an invitee event link to connect a calendar.")
        if db.query(Event.id).filter(Event.id == event_id).first() is None:
            raise HTTPException(status_code=404, detail="Event not found.")
        identity = invitee_connection_key(event_id, edit_token)
        user_id = None
        linked_event_id = event_id

    payload = {
        "provider": "google",
        "connection_key": identity,
        "user_id": user_id,
        "event_id": linked_event_id,
        "scopes": scopes,
        "return_path": return_path if return_path and return_path.startswith("/events/") and not return_path.startswith("//") else "/events",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
    }
    state = jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    configured = bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)
    auth_url = google_calendar_service.authorization_url(state, scopes) if configured else None
    return {"provider": "google", "scopes": scopes, "configured": configured, "authorization_url": auth_url}


@router.get("/google/callback")
def google_calendar_callback(code: str, state: str, db: Session = Depends(get_db)):
    try:
        oauth_state = jwt.decode(state, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if oauth_state.get("provider") != "google":
            raise HTTPException(status_code=400, detail="Invalid OAuth provider.")
    except JWTError as exc:
        raise HTTPException(status_code=400, detail="Invalid or expired calendar authorization state.") from exc
    token_data = google_calendar_service.exchange_code(code)
    google_calendar_service.save_connection(
        oauth_state["connection_key"], "google", token_data, db,
        user_id=oauth_state.get("user_id"), event_id=oauth_state.get("event_id"),
        scopes=oauth_state.get("scopes", []),
    )
    return_path = oauth_state.get("return_path", "/events")
    destination = f"{settings.PUBLIC_APP_URL.rstrip('/')}{return_path}?calendar_connected=1"
    return RedirectResponse(destination, status_code=status.HTTP_303_SEE_OTHER)


@router.get("/events/{event_id}.ics")
def export_event_ics(event_id: int, db: Session = Depends(get_db)):
    """Download an event as an RFC 5545 iCalendar file."""
    event = db.query(Event).filter(Event.id == event_id).first()
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found.")

    start_time = event.finalized_start_time or datetime.now(timezone.utc)
    end_time = event.finalized_end_time or start_time
    ics_data = generate_ics(
        event_id=event.id,
        title=event.title,
        description=event.description or "",
        location=event.location or "",
        start_time=start_time,
        end_time=end_time,
        organizer_name=event.creator.name if event.creator else "Tentative Team",
    )
    return Response(
        content=ics_data,
        media_type="text/calendar",
        headers={"Content-Disposition": f'attachment; filename="tentative-{event.id}.ics"'},
    )
