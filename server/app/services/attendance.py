"""Turns raw sightings into a day register."""

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AttendanceMark, Organization, Person


def day_bounds(day: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tz)
    end = datetime.combine(day + timedelta(days=1), time.min, tz)
    return start.astimezone(UTC), end.astimezone(UTC)


def today(org: Organization) -> date:
    return datetime.now(ZoneInfo(org.timezone)).date()


def summarize(marks: list[AttendanceMark], org: Organization, day: date) -> dict:
    """First arrival, last departure and time on site for one person and one day. marks are in time order.

    Cameras set to "in" or "out" are trusted for direction. A camera set to "both" cannot tell, so the
    first sighting counts as arrival and the last one as departure.
    """
    tz = ZoneInfo(org.timezone)
    if not marks:
        return {"status": "absent", "first_in": None, "last_out": None, "minutes": 0, "late_minutes": 0}
    arrivals = [m for m in marks if m.direction in ("in", "both")]
    first = (arrivals or marks)[0].occurred_at
    leaves = [m for m in marks if m.direction in ("out", "both") and m.occurred_at > first]
    last_out = leaves[-1].occurred_at if leaves else None
    # Came back in after the last exit: still on site.
    if last_out and any(m.direction == "in" and m.occurred_at > last_out for m in marks):
        last_out = None
    hh, mm = map(int, org.shift_start.split(":"))
    due = datetime.combine(day, time(hh, mm), tz)
    late = int((first - due).total_seconds() // 60)
    return {
        "status": "late" if late > org.grace_minutes else "present",
        "first_in": first,
        "last_out": last_out,
        "minutes": int((last_out - first).total_seconds() // 60) if last_out else 0,
        "late_minutes": late if late > org.grace_minutes else 0,
    }


def register(db: Session, org: Organization, start: date, end: date) -> list[dict]:
    """One row per active person per day, newest day first."""
    tz = ZoneInfo(org.timezone)
    lo, hi = day_bounds(start, tz)[0], day_bounds(end, tz)[1]
    grouped = defaultdict(list)
    for m in db.scalars(
        select(AttendanceMark)
        .where(AttendanceMark.org_id == org.id, AttendanceMark.occurred_at >= lo, AttendanceMark.occurred_at < hi)
        .order_by(AttendanceMark.occurred_at)
    ):
        grouped[(m.person_id, m.occurred_at.astimezone(tz).date())].append(m)
    people = db.scalars(select(Person).where(Person.org_id == org.id).order_by(Person.name)).all()
    rows, day = [], end
    while day >= start:
        for p in people:
            marks = grouped.get((p.id, day), [])
            joined = p.created_at.astimezone(tz).date()
            if not marks and (not p.active or day < joined):
                continue
            rows.append(
                {
                    "day": day,
                    "person_id": p.id,
                    "name": p.name,
                    "code": p.code,
                    "department": p.department,
                    "marks": len(marks),
                    "source": marks[0].source if marks else "",
                    **summarize(marks, org, day),
                }
            )
        day -= timedelta(days=1)
    return rows
