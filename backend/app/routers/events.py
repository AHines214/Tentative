from datetime import datetime, timezone
from datetime import date, time, timedelta
from typing import List, Optional
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session
from app.adapters.ics_exporter import generate_google_calendar_url, generate_ics
from app.core.dependencies import get_current_user, get_current_user_optional
from app.database import get_db
from app.models.event import Event, EventCoHost
from app.models.calendar_connection import CalendarConnection
from app.models.shareable_url import ShareableURL
from app.models.user import User
from app.schemas.event import (
    ChangeLogOut,
    CoHostAddPayload,
    EventCreatePayload,
    EventOut,
    EventUpdatePayload,
    FinalizeEventPayload,
)
from app.services.event_service import event_service
from app.services.invitee_service import invitee_service
from app.services.notification_service import notification_service
from app.core.timefmt import format_local
from app.services.calendar_service import GOOGLE_EVENTS_SCOPE, google_calendar_service, invitee_connection_key
from pydantic import BaseModel

router = APIRouter(prefix="/api/events", tags=["Events"])


class CalendarAutofillPayload(BaseModel):
    provider: str = "google"
    edit_token: Optional[str] = None


class ConnectedCalendarPayload(BaseModel):
    provider: str = "google"


@router.post("/{event_id}/connected-calendar")
def add_event_to_connected_calendar(
    event_id: int,
    payload: ConnectedCalendarPayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.provider.lower() != "google":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only Google Calendar is currently supported.")
    event = event_service.get_event(event_id, current_user, db)
    connection = db.query(CalendarConnection).filter_by(
        connection_key=f"user:{current_user.id}", provider="google"
    ).first()
    if connection is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Connect Google Calendar before adding events.")
    if GOOGLE_EVENTS_SCOPE not in (connection.scopes or []):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Reconnect Google Calendar and grant calendar.events permission to add events.")
    created = google_calendar_service.insert_event(connection, event, db)
    return {"status": "created", "provider": "google", "event_id": event.id,
            "calendar_event_id": created.get("id"), "html_link": created.get("htmlLink")}


@router.post("/{event_id}/availability/autofill")
def autofill_availability_from_calendar(
    event_id: int,
    payload: CalendarAutofillPayload,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """Return free slots from Google free/busy without writing availability rows."""
    if payload.provider.lower() != "google":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only Google Calendar is currently supported.")
    event = db.query(Event).filter(Event.id == event_id).first()
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found.")
    if event.status != "collecting":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Calendar availability is only available while responses are being collected.")

    connection_key = None
    if payload.edit_token:
        connection_key = invitee_connection_key(event_id, payload.edit_token)
    elif current_user:
        connection_key = f"user:{current_user.id}"
    else:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="An invitee link or signed-in account is required.")

    connection = db.query(CalendarConnection).filter_by(connection_key=connection_key, provider="google").first()
    if connection is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Connect Google Calendar before using calendar autofill.")
    busy = google_calendar_service.free_busy(connection, event, db)

    zone = ZoneInfo(event.timezone)
    start_hour, start_minute = map(int, event.daily_start_time.split(":")[:2])
    end_hour, end_minute = map(int, event.daily_end_time.split(":")[:2])
    duration = timedelta(minutes=event.slot_duration_minutes)
    available_slots = []
    for candidate_date in event.candidate_dates:
        day = date.fromisoformat(candidate_date)
        cursor = datetime.combine(day, time(start_hour, start_minute), zone)
        end_window = datetime.combine(day, time(end_hour, end_minute), zone)
        while cursor + duration <= end_window:
            slot_end = cursor + duration
            start_utc = cursor.astimezone(timezone.utc)
            end_utc = slot_end.astimezone(timezone.utc)
            overlaps_busy = any(
                datetime.fromisoformat(period["start"].replace("Z", "+00:00")) < end_utc
                and datetime.fromisoformat(period["end"].replace("Z", "+00:00")) > start_utc
                for period in busy
            )
            if not overlaps_busy:
                available_slots.append({"start_time": start_utc.isoformat(), "end_time": end_utc.isoformat()})
            cursor = slot_end

    return {
        "banner": "Filled from Google Calendar. Review and tap Submit.",
        "connected": True,
        "available_slots": available_slots,
        "busy_slots": busy,
    }


def _format_event_out(event: Event, current_user: Optional[User], db: Session) -> EventOut:
    active_url = db.query(ShareableURL).filter(
        ShareableURL.event_id == event.id,
        ShareableURL.is_active == True
    ).first()

    is_host = current_user is not None and event.created_by_id == current_user.id
    is_cohost = False
    if current_user and not is_host:
        ch = db.query(EventCoHost).filter(
            EventCoHost.event_id == event.id,
            EventCoHost.user_id == current_user.id
        ).first()
        is_cohost = ch is not None

    cohost_names = [ch.user.name for ch in event.co_hosts if ch.user]
    unique_respondents = len({a.participant_name for a in event.availabilities})

    # "Surprise party" feature: if details hidden and event not finalized and user is neither host nor cohost
    description = event.description
    location = event.location
    if event.is_hidden_details and event.status != "finalized" and not (is_host or is_cohost):
        description = "Surprise Event! Full details will be revealed once the time is finalized."
        location = "Location will be revealed upon finalization."

    return EventOut(
        id=event.id,
        title=event.title,
        description=description,
        location=location,
        timezone=event.timezone,
        candidate_dates=event.candidate_dates,
        daily_start_time=event.daily_start_time,
        daily_end_time=event.daily_end_time,
        slot_duration_minutes=event.slot_duration_minutes,
        deadline=event.deadline,
        deadline_display=format_local(event.deadline, event.timezone) if event.deadline else None,
        capacity_limit=event.capacity_limit,
        is_hidden_details=event.is_hidden_details,
        status=event.status,
        finalized_start_time=event.finalized_start_time,
        finalized_end_time=event.finalized_end_time,
        created_by_id=event.created_by_id,
        creator_name=event.creator.name if event.creator else "Unknown",
        created_at=event.created_at,
        updated_at=event.updated_at,
        active_token=active_url.token if active_url else None,
        expires_at=active_url.expires_at if active_url else None,
        is_host=is_host,
        is_cohost=is_cohost,
        respondents_count=unique_respondents,
        co_hosts=cohost_names,
        ready_to_finalize=event.status == "collecting" and invitee_service.all_responded(event, db),
    )


@router.post("", response_model=EventOut)
def create_event(
    payload: EventCreatePayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Create a new event with candidate dates, slot settings, and auto-generated expiring URL."""
    event = event_service.create_event(payload=payload, creator=current_user, db=db)
    return _format_event_out(event, current_user, db)


@router.get("", response_model=List[EventOut])
def list_my_events(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """List events created by current host or where host is a co-host."""
    cohosted_ids = [ch.event_id for ch in db.query(EventCoHost).filter(EventCoHost.user_id == current_user.id).all()]
    events = db.query(Event).filter(
        (Event.created_by_id == current_user.id) | (Event.id.in_(cohosted_ids))
    ).order_by(Event.created_at.desc()).all()

    return [_format_event_out(e, current_user, db) for e in events]


@router.get("/{event_id}", response_model=EventOut)
def get_event_by_id(
    event_id: int,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    """Get single event details."""
    event = event_service.get_event(event_id, current_user, db)
    return _format_event_out(event, current_user, db)


@router.patch("/{event_id}", response_model=EventOut)
def update_event(
    event_id: int,
    payload: EventUpdatePayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Update event properties (host or co-host)."""
    event = event_service.update_event(event_id, payload, current_user, db)
    return _format_event_out(event, current_user, db)


@router.post("/{event_id}/finalize", response_model=EventOut)
def finalize_event(
    event_id: int,
    payload: FinalizeEventPayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Lock in final event time and optionally notify all participants."""
    event = event_service.finalize_event(
        event_id=event_id,
        start_time=payload.start_time,
        end_time=payload.end_time,
        user=current_user,
        db=db
    )

    if payload.notify_participants:
        notification_service.notify_all_invitees(
            event=event,
            message=f"Event '{event.title}' is finalized for {event.finalized_start_time.strftime('%b %d at %I:%M %p')}.",
            notification_type="finalized",
            db=db
        )
        invitee_service.notify_finalized(event, db)  # FR-22: texted in each invitee's timezone

    return _format_event_out(event, current_user, db)


@router.post("/{event_id}/cancel", response_model=EventOut)
def cancel_event(
    event_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Cancel event and alert participants."""
    event = event_service.cancel_event(event_id=event_id, user=current_user, db=db)
    notification_service.notify_all_invitees(
        event=event,
        message=f"Event '{event.title}' was canceled by the host.",
        notification_type="canceled",
        db=db
    )
    return _format_event_out(event, current_user, db)


@router.delete("/{event_id}")
def delete_event(
    event_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Permanently delete event (creator only)."""
    event_service.delete_event(event_id=event_id, user=current_user, db=db)
    return {"message": "Event permanently deleted."}


@router.post("/{event_id}/cohosts")
def add_cohost(
    event_id: int,
    payload: CoHostAddPayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Add a co-host to the event."""
    added = event_service.add_cohost(event_id, payload.identifier, current_user, db)
    return {"message": f"Added {added.name} as co-host.", "user_id": added.id}


@router.post("/{event_id}/block")
def block_user(
    event_id: int,
    identifier: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Block a user from RSVP or submitting availability."""
    event_service.block_user(event_id, identifier, current_user, db)
    return {"message": f"Blocked user '{identifier}'."}


@router.get("/{event_id}/changelog", response_model=List[ChangeLogOut])
def get_changelog(
    event_id: int,
    db: Session = Depends(get_db)
):
    """Get audit change history for this event."""
    event = db.query(Event).filter(Event.id == event_id).first()
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
    
    entries = event.changelog_entries
    result = []
    for en in sorted(entries, key=lambda x: x.timestamp, reverse=True):
        result.append(ChangeLogOut(
            id=en.id,
            action=en.action,
            details=en.details,
            user_name=en.user.name if en.user else "System",
            timestamp=en.timestamp
        ))
    return result


@router.get("/{event_id}/export.ics")
def export_ics(event_id: int, db: Session = Depends(get_db)):
    """Backward-compatible calendar export URL."""
    event = db.query(Event).filter(Event.id == event_id).first()
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    start_time = event.finalized_start_time or datetime.now(timezone.utc)
    end_time = event.finalized_end_time or start_time
    content = generate_ics(
        event_id=event.id,
        title=event.title,
        description=event.description or "",
        location=event.location or "",
        start_time=start_time,
        end_time=end_time,
    )
    return Response(
        content=content,
        media_type="text/calendar",
        headers={"Content-Disposition": f'attachment; filename="tentative-{event.id}.ics"'},
    )


@router.get("/{event_id}/google-calendar-url")
def get_google_calendar_url(
    event_id: int,
    db: Session = Depends(get_db)
):
    """Return quick web URL for 'Add to Google Calendar'."""
    event = db.query(Event).filter(Event.id == event_id).first()
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    st = event.finalized_start_time or datetime.now(timezone.utc)
    et = event.finalized_end_time or st

    url = generate_google_calendar_url(
        title=event.title,
        description=event.description or "",
        location=event.location or "",
        start_time=st,
        end_time=et
    )
    return {"url": url}
