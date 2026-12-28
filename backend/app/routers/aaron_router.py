"""
Module: backend/app/routers/aaron_router.py
Project: Tentative — Group Scheduling Web App (CS 3354 Fall 2026)
Author / Contributor: Aaron (ahines214)
Description: FastAPI router endpoints for FR-1, FR-2, FR-3, FR-4, NF-6, and NF-8.
"""

from typing import Optional
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.core.dependencies import get_current_user
from app.database import get_db
from app.models.event import Event
from app.models.event_poll import EventPoll
from app.models.user import User
from app.services.aaron_service import AaronSchedulingAndPollService
from app.services.event_service import event_service

router = APIRouter(prefix="/api/aaron", tags=["Aaron Requirements (FR-1..4, NF-6, NF-8)"])


class RecurrenceRequest(BaseModel):
    start_date_str: str
    frequency: str
    occurrences: int


class CoHostAlterationRequest(BaseModel):
    window_start: str
    window_end: str
    capacity: Optional[int] = None


class InquiryRequest(BaseModel):
    author: str
    content: str
    is_host_reply: bool = False


class EventPollRequest(BaseModel):
    question: str
    options: list[str]
    category: str = "General"


class EventBackupRequest(BaseModel):
    event_data: dict


class AccessibilityCheckRequest(BaseModel):
    component: dict


@router.post("/recurrence/expand")
def expand_recurrence(payload: RecurrenceRequest):
    try:
        dates = AaronSchedulingAndPollService.expand_recurring_dates(
            payload.start_date_str, payload.frequency, payload.occurrences
        )
        return {"dates": dates}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.patch("/events/{event_id}/cohost-alteration")
def alter_event_as_cohost(
    event_id: int,
    payload: CoHostAlterationRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    event = event_service.get_event(event_id, current_user, db)
    if not event_service.is_host_or_cohost(event, current_user, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the host or a co-host may alter this event.")
    try:
        start = datetime.strptime(payload.window_start, "%H:%M").time()
        end = datetime.strptime(payload.window_end, "%H:%M").time()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Event window times must use HH:MM format.") from exc
    if start >= end:
        raise HTTPException(status_code=400, detail="The event window end must be after its start.")
    if payload.capacity is not None and payload.capacity < 1:
        raise HTTPException(status_code=400, detail="Capacity limit must be at least 1.")

    event.daily_start_time = payload.window_start
    event.daily_end_time = payload.window_end
    if payload.capacity is not None:
        event.capacity_limit = payload.capacity
    event.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(event)
    event_service.log_change(
        event.id,
        current_user.id,
        "cohost_altered_event",
        f"Availability window changed to {event.daily_start_time}-{event.daily_end_time}; capacity set to {event.capacity_limit}.",
        db,
    )
    return {
        "status": "updated",
        "event_id": event.id,
        "window_start": event.daily_start_time,
        "window_end": event.daily_end_time,
        "capacity": event.capacity_limit,
    }


@router.post("/inquiries/format")
def post_event_inquiry(payload: InquiryRequest):
    try:
        return AaronSchedulingAndPollService.format_event_inquiry(
            payload.author, payload.content, payload.is_host_reply
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/events/{event_id}/polls", status_code=status.HTTP_201_CREATED)
def create_poll(
    event_id: int,
    payload: EventPollRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    event = event_service.get_event(event_id, current_user, db)
    if not event_service.is_host_or_cohost(event, current_user, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the host or a co-host may create an event poll.")
    try:
        poll_data = AaronSchedulingAndPollService.create_event_poll(payload.question, payload.options, payload.category)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    poll = EventPoll(
        event_id=event.id,
        created_by_id=current_user.id,
        question=poll_data["question"],
        category=poll_data["category"],
        options=list(poll_data["tally"].keys()),
        tally=poll_data["tally"],
    )
    db.add(poll)
    db.commit()
    db.refresh(poll)
    return {"id": poll.id, "event_id": poll.event_id, "question": poll.question,
            "category": poll.category, "options": poll.options, "tally": poll.tally}


@router.get("/events/{event_id}/polls")
def list_event_polls(event_id: int, db: Session = Depends(get_db)):
    if db.query(Event.id).filter(Event.id == event_id).first() is None:
        raise HTTPException(status_code=404, detail="Event not found.")
    polls = db.query(EventPoll).filter(EventPoll.event_id == event_id).order_by(EventPoll.created_at.asc()).all()
    return [{"id": poll.id, "event_id": poll.event_id, "question": poll.question,
             "category": poll.category, "options": poll.options, "tally": poll.tally} for poll in polls]


@router.post("/backups/create")
def create_backup(payload: EventBackupRequest):
    try:
        return AaronSchedulingAndPollService.create_event_backup(payload.event_data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/accessibility/validate")
def validate_accessibility(payload: AccessibilityCheckRequest):
    try:
        return AaronSchedulingAndPollService.validate_wcag_aa_and_screen_reader(payload.component)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
