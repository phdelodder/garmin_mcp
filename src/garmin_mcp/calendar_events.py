"""
Calendar event (race) functions for Garmin Connect MCP Server
"""
import json
import re
from datetime import date
from typing import Any, Dict, List, Optional

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# The garmin_client will be set by the main file
garmin_client = None

# Garmin's calendar-service groups every calendar entry under an itemType.
# Races the user added or subscribed to arrive as "event"; workouts, weigh-ins
# and badges share the same feed and are ignored here.
EVENT_ITEM_TYPE = "event"

# Garmin's calendar-service sends completionTarget.unit as one of these
# strings (Connect's custom-event picker: meter, kilometer, yard, mile).
# Always report meters; unknown units become None.
_DISTANCE_UNIT_TO_METERS = {
    "meter": 1.0,
    "kilometer": 1000.0,
    "yard": 0.9144,
    "mile": 1609.344,
}


# eventType values for user-created events. cycling and mountain_biking were
# seen on real events; the others follow Garmin Connect's event picker and are
# unverified (Garmin answers an unknown eventType with an HTTP 500, no side
# effect). A fixed set keeps free-form strings away from the API.
EVENT_TYPES = (
    "cycling",
    "mountain_biking",
    "running",
    "trail_running",
    "swimming",
    "hiking",
    "walking",
    "triathlon",
)
DEFAULT_TIME_ZONE = "Europe/Brussels"
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_ZONE_RE = re.compile(r"^[A-Za-z_]+(/[A-Za-z0-9_+-]+){1,2}$")


def configure(client):
    """Configure the module with the Garmin client instance"""
    global garmin_client
    garmin_client = client


def _validate_date(value: str, field: str = "date") -> date:
    if not _DATE_RE.match(value):
        raise ValueError(f"Invalid {field} '{value}': expected YYYY-MM-DD")
    return date.fromisoformat(value)


def _validate_event_fields(
    event_type=None, start_time=None, time_zone=None, url=None
) -> None:
    if event_type is not None and event_type not in EVENT_TYPES:
        raise ValueError(
            f"Invalid event_type '{event_type}': choose one of {', '.join(EVENT_TYPES)}"
        )
    if start_time is not None and not _TIME_RE.match(start_time):
        raise ValueError(f"Invalid start_time '{start_time}': expected HH:MM (24h)")
    if time_zone is not None and not _ZONE_RE.match(time_zone):
        raise ValueError(
            f"Invalid time_zone '{time_zone}': expected an IANA name like Europe/Brussels"
        )
    if url is not None and url != "" and not url.startswith(("http://", "https://")):
        raise ValueError("Invalid url: must start with http:// or https://")


def _event_summary(event: Dict[str, Any]) -> Dict[str, Any]:
    """Compact view of a raw calendar-service event (as create/read return it)."""
    event_time = _as_dict(event.get("eventTimeLocal"))
    return {
        "id": event.get("id"),
        "name": event.get("eventName"),
        "date": event.get("date"),
        "event_type": event.get("eventType"),
        "start_time_local": event_time.get("startTimeHhMm"),
        "time_zone": event_time.get("timeZoneId"),
        "location": _clean_str(event.get("location")),
        "url": event.get("url"),
        "note": _clean_str(event.get("note")),
        "privacy": _as_dict(event.get("eventPrivacy")).get("label"),
        "is_race": bool(event.get("race")),
        "created_by_user": bool(event.get("eventOrganizer")),
        "subscribed": bool(event.get("subscribed")),
    }


def _month_range(start: date, end: date):
    """Yield (year, month) pairs covering start..end inclusive."""
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        yield year, month
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


def _fetch_month(year: int, month: int) -> List[Dict[str, Any]]:
    """Return the raw calendar items for one month.

    Despite its name, the library's get_scheduled_workouts returns the whole
    calendar feed for a month, events included. It takes a 1-indexed month and
    converts it to the 0-indexed month Garmin's calendar-service expects.
    """
    data = garmin_client.get_scheduled_workouts(year, month)
    if not isinstance(data, dict):
        return []
    items = data.get("calendarItems")
    return items if isinstance(items, list) else []


def _as_dict(value: Any) -> Dict[str, Any]:
    """Return a dict for Garmin fields that may be null or another shape."""
    return value if isinstance(value, dict) else {}


def _target_distance_meters(item: Dict[str, Any]) -> Optional[float]:
    """Return the event's distance goal, if it is expressed as a distance."""
    target = _as_dict(item.get("completionTarget"))
    if target.get("unitType") != "distance":
        return None
    value = target.get("value")
    scale = _DISTANCE_UNIT_TO_METERS.get(target.get("unit"))
    if not isinstance(value, (int, float)) or isinstance(value, bool) or scale is None:
        return None
    return float(value) * scale


def _fetch_event_detail(item: Dict[str, Any]) -> Dict[str, Any]:
    """Fetch the event detail payload, which contains the custom goal."""
    event_id = item.get("id")
    event_uuid = _clean_str(item.get("shareableEventUuid"))
    if isinstance(event_id, (int, str)) and not isinstance(event_id, bool):
        path = f"/calendar-service/event/{event_id}"
    elif event_uuid:
        path = f"/calendar-service/event/{event_uuid}/shareable"
    else:
        return {}

    try:
        return _as_dict(garmin_client.connectapi(path))
    except Exception:
        # Event-detail availability must not make the calendar list unusable.
        return {}


def _goal_time_seconds(detail: Dict[str, Any]) -> Optional[float]:
    """Return the user's custom event goal when Garmin stores it as time."""
    customization = _as_dict(detail.get("eventCustomization"))
    goal = _as_dict(customization.get("customGoal"))
    value = goal.get("value")
    if (
        goal.get("unitType") != "time"
        or goal.get("unit") != "second"
        or not isinstance(value, (int, float))
        or isinstance(value, bool)
    ):
        return None
    return float(value)


def _clean_str(value: Any) -> Optional[str]:
    """Return a trimmed string, or None for the blanks Garmin sends."""
    if not isinstance(value, str):
        return None
    trimmed = value.strip()
    return trimmed or None


def _curate_event(
    item: Dict[str, Any], detail: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Curate one raw calendar event into a compact shape."""
    event_time = _as_dict(item.get("eventTimeLocal"))
    return {
        "id": item.get("id"),
        "title": item.get("title"),
        "date": item.get("date"),
        "is_race": bool(item.get("isRace")),
        "primary_event": bool(item.get("primaryEvent")),
        "subscribed": bool(item.get("subscribed")),
        "distance_meters": _target_distance_meters(item),
        "goal_time_seconds": _goal_time_seconds(detail or {}),
        "start_time_local": event_time.get("startTimeHhMm"),
        "time_zone": event_time.get("timeZoneId"),
        "location": _clean_str(item.get("location")),
        "url": item.get("url"),
        "event_uuid": item.get("shareableEventUuid"),
    }


def register_tools(app):
    """Register all calendar event tools with the MCP server app"""

    @app.tool()
    async def get_calendar_events(start_date: str, end_date: str) -> str:
        """Get races and events on the Garmin Connect calendar between two dates

        Returns calendar entries the user added or subscribed to in Garmin
        Connect, such as upcoming races. Use this to answer questions about
        which events or races are scheduled.

        These entries are not returned by get_scheduled_workouts, which covers
        only workouts, nor by get_goals. This is the only tool that exposes
        them.

        Each event reports its distance in meters when Garmin stores one,
        the user's custom goal time in seconds when set, the local start
        time when the organiser published it, and two flags: is_race marks
        the entry as a race rather than a general event, and primary_event
        marks the goal race that an active training plan targets. Goal time
        comes from a per-event detail request.

        Args:
            start_date: Start date in YYYY-MM-DD format
            end_date: End date in YYYY-MM-DD format
        """
        try:
            start = _validate_date(start_date, "start_date")
            end = _validate_date(end_date, "end_date")
            if start > end:
                return "start_date must be on or before end_date."

            events: List[Dict[str, Any]] = []
            seen = set()
            for year, month in _month_range(start, end):
                for item in _fetch_month(year, month):
                    if not isinstance(item, dict):
                        continue
                    if item.get("itemType") != EVENT_ITEM_TYPE:
                        continue
                    # The first and last month of the range extend past it.
                    day = item.get("date")
                    if not isinstance(day, str) or not start_date <= day <= end_date:
                        continue
                    # Multi-month responses can repeat an event at the seams.
                    key = (item.get("shareableEventUuid"), item.get("title"), day)
                    if key in seen:
                        continue
                    seen.add(key)
                    events.append(_curate_event(item, _fetch_event_detail(item)))

            events.sort(key=lambda event: (event["date"], event["title"] or ""))

            curated = {
                "count": len(events),
                "date_range": {"start": start_date, "end": end_date},
                "events": events,
            }
            return json.dumps(curated, indent=2, ensure_ascii=False)
        except ValueError as e:
            return str(e)
        except Exception as e:
            return f"Error retrieving calendar events: {str(e)}"

    @app.tool()
    async def create_calendar_event(
        name: str,
        date: str,
        event_type: str = "cycling",
        start_time: Optional[str] = None,
        time_zone: str = DEFAULT_TIME_ZONE,
        location: Optional[str] = None,
        url: Optional[str] = None,
        note: Optional[str] = None,
    ) -> str:
        """Create an event on the Garmin Connect calendar (e.g. a group ride)

        Creates a private custom event: Garmin sets privacy to PRIVATE, so it
        is not shared or discoverable. It shows in the calendar and
        get_calendar_events. Returns the new event id; use it with
        update_calendar_event / delete_calendar_event.

        Note: Garmin may rewrite the time zone to an equivalent one it knows
        (Europe/Brussels is stored as Europe/Paris). The returned time_zone is
        what Garmin saved.

        Args:
            name: Event title
            date: Event date in YYYY-MM-DD format
            event_type: One of cycling, mountain_biking, running, trail_running,
                swimming, hiking, walking, triathlon. Default cycling.
                (cycling and mountain_biking are verified; others unverified.)
            start_time: Optional local start time, HH:MM (24h)
            time_zone: IANA time zone for start_time, default Europe/Brussels
            location: Optional address / place text
            url: Optional http(s) link
            note: Optional free-text note
        """
        try:
            if not _clean_str(name):
                return "name must not be empty."
            _validate_date(date)
            _validate_event_fields(event_type, start_time, time_zone, url)
            payload: Dict[str, Any] = {
                "eventName": name.strip(),
                "date": date,
                "eventType": event_type,
                "race": False,
            }
            if start_time:
                payload["eventTimeLocal"] = {
                    "startTimeHhMm": start_time,
                    "timeZoneId": time_zone,
                }
            if location:
                payload["location"] = location
            if url:
                payload["url"] = url
            if note:
                payload["note"] = note
            created = garmin_client.create_calendar_event(payload)
            if not isinstance(created, dict) or created.get("id") is None:
                return f"Garmin returned an unexpected response: {created!r}"
            return json.dumps(
                {"status": "success", "event": _event_summary(created)},
                indent=2,
                ensure_ascii=False,
            )
        except ValueError as e:
            return str(e)
        except Exception as e:
            return f"Error creating calendar event: {str(e)}"

    @app.tool()
    async def update_calendar_event(
        event_id: int,
        name: Optional[str] = None,
        date: Optional[str] = None,
        event_type: Optional[str] = None,
        start_time: Optional[str] = None,
        time_zone: Optional[str] = None,
        location: Optional[str] = None,
        url: Optional[str] = None,
        note: Optional[str] = None,
    ) -> str:
        """Change fields of an existing Garmin Connect calendar event

        Only the fields you pass are changed; the rest of the event is kept.
        Pass an empty string for location, url or note to clear it. Get the
        event_id from create_calendar_event or from get_calendar_events
        (events there carry an id). Intended for events you created.

        Args:
            event_id: ID of the event
            name: New title
            date: New date, YYYY-MM-DD
            event_type: One of cycling, mountain_biking, running, trail_running,
                swimming, hiking, walking, triathlon
            start_time: New local start time, HH:MM (24h)
            time_zone: IANA time zone for start_time (default: keep existing,
                or Europe/Brussels when the event had no start time)
            location: New location text ("" clears)
            url: New http(s) link ("" clears)
            note: New note ("" clears)
        """
        try:
            changes = {
                "name": name, "date": date, "event_type": event_type,
                "start_time": start_time, "time_zone": time_zone,
                "location": location, "url": url, "note": note,
            }
            if all(v is None for v in changes.values()):
                return "Nothing to update: pass at least one field to change."
            if name is not None and not _clean_str(name):
                return "name must not be empty."
            if date is not None:
                _validate_date(date)
            _validate_event_fields(event_type, start_time, time_zone, url)

            event = _as_dict(garmin_client.get_calendar_event(event_id))
            if not event:
                return f"No calendar event found with id {event_id}."

            if name is not None:
                event["eventName"] = name.strip()
            if date is not None:
                event["date"] = date
            if event_type is not None:
                event["eventType"] = event_type
            if start_time is not None or time_zone is not None:
                current = _as_dict(event.get("eventTimeLocal"))
                hhmm = start_time or current.get("startTimeHhMm")
                if not hhmm:
                    return "time_zone needs a start_time (the event has none)."
                event["eventTimeLocal"] = {
                    "startTimeHhMm": hhmm,
                    "timeZoneId": time_zone or current.get("timeZoneId") or DEFAULT_TIME_ZONE,
                }
            for key, value in (("location", location), ("url", url), ("note", note)):
                if value is not None:
                    event[key] = value if value != "" else None
            if location is not None:
                event["locationStartPoint"] = None  # stale once the text changes

            garmin_client.update_calendar_event(event_id, event)
            updated = _as_dict(garmin_client.get_calendar_event(event_id))
            return json.dumps(
                {"status": "success", "event": _event_summary(updated)},
                indent=2,
                ensure_ascii=False,
            )
        except ValueError as e:
            return str(e)
        except Exception as e:
            return f"Error updating calendar event: {str(e)}"

    @app.tool()
    async def delete_calendar_event(event_id: int, confirm: bool = False) -> str:
        """Delete an event from the Garmin Connect calendar

        Removes the event from your calendar; this cannot be undone. Call once
        with confirm=false (the default) to preview the event, then call again
        with confirm=true to delete it. For a subscribed race (not created by
        you) this unsubscribes you from it. Workouts and activities are not
        touched.

        Args:
            event_id: ID of the event (from create_calendar_event)
            confirm: Must be true to actually delete. Default false returns a preview.
        """
        try:
            event = _as_dict(garmin_client.get_calendar_event(event_id))
            if not event:
                return f"No calendar event found with id {event_id}."
            summary = _event_summary(event)
            if not confirm:
                return json.dumps(
                    {
                        "status": "needs_confirmation",
                        "event": summary,
                        "message": (
                            "This removes the event from Garmin Connect and cannot "
                            "be undone. Call again with confirm=true to proceed."
                        ),
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            garmin_client.delete_calendar_event(event_id)
            return json.dumps(
                {
                    "status": "success",
                    "event": summary,
                    "message": f"Event {event_id} deleted",
                },
                indent=2,
                ensure_ascii=False,
            )
        except Exception as e:
            return f"Error deleting calendar event: {str(e)}"

    return app
