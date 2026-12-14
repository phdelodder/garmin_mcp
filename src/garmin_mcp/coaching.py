"""
Read-only coaching insight tools for Garmin Connect MCP Server.

Trends a coach needs over a period (FTP, power curve, training load, recovery,
sleep, race predictions) for cycling and running. Kept in one module so merges
from upstream stay simple.
"""
import json
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

# The garmin_client will be set by the main file
garmin_client = None

MAX_RANGE_DAYS = 366

# Account and device identifiers that only add noise to a tool result.
_NOISE_KEYS = frozenset(
    {
        "userProfilePK",
        "userProfilePk",
        "userProfileId",
        "userId",
        "deviceId",
        "ownerId",
    }
)


def configure(client):
    """Configure the module with the Garmin client instance"""
    global garmin_client
    garmin_client = client


def _clean(value: Any) -> Any:
    """Drop identifiers and null fields, at any depth."""
    if isinstance(value, dict):
        return {
            key: _clean(item)
            for key, item in value.items()
            if item is not None and key not in _NOISE_KEYS
        }
    if isinstance(value, list):
        return [_clean(item) for item in value]
    return value


def _result(data: Any, empty_message: str) -> str:
    if not data:
        return empty_message
    return json.dumps(_clean(data), indent=2)


def _today() -> str:
    return date.today().isoformat()


def _check_range(start_date: str, end_date: str) -> None:
    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)
    if end < start:
        raise ValueError("end_date must not be before start_date")
    if (end - start).days > MAX_RANGE_DAYS:
        raise ValueError(f"date range is limited to {MAX_RANGE_DAYS} days")


def _pick(item: Dict[str, Any], keys: tuple) -> Dict[str, Any]:
    return {key: item.get(key) for key in keys}


_READINESS_KEYS = (
    "calendarDate",
    "score",
    "level",
    "feedbackShort",
    "sleepScore",
    "recoveryTime",
    "acuteLoad",
    "hrvWeeklyAverage",
    "acwrFactorFeedback",
    "hrvFactorFeedback",
    "sleepHistoryFactorFeedback",
    "stressHistoryFactorFeedback",
    "inputContext",
)

_SEARCH_KEYS = (
    "activityId",
    "activityName",
    "startTimeLocal",
    "distance",
    "duration",
    "elevationGain",
    "averageHR",
    "maxHR",
    "avgPower",
    "normPower",
    "averageSpeed",
    "activityTrainingLoad",
    "trainingEffectLabel",
)


def register_tools(app):
    """Register all coaching insight tools with the MCP server app"""

    # ---------------------------------------------------------------- power --

    @app.tool()
    async def get_ftp_history(
        start_date: str,
        end_date: str,
        sport: str = "cycling",
        aggregation: str = "monthly",
    ) -> str:
        """Get how functional threshold power (FTP, watts) changed over a period.

        Args:
            start_date: First date, YYYY-MM-DD.
            end_date: Last date, YYYY-MM-DD.
            sport: cycling or running.
            aggregation: daily, weekly, monthly or yearly.
        """
        try:
            _check_range(start_date, end_date)
            data = garmin_client.get_functional_threshold_power_range(
                start_date, end_date, sport=sport.upper(), aggregation=aggregation
            )
            return _result(data, f"No FTP history for {sport} in this period.")
        except Exception as e:
            return f"Error retrieving FTP history: {str(e)}"

    @app.tool()
    async def get_power_curve(
        start_date: str, end_date: str, sport: str = "cycling"
    ) -> str:
        """Get Garmin's best power per duration over a period, without FIT downloads.

        Each entry has the duration in seconds, the watts and the activity
        that set it. Garmin supports cycling and rowing only, not running.

        Args:
            start_date: First date, YYYY-MM-DD.
            end_date: Last date, YYYY-MM-DD.
            sport: cycling or rowing.
        """
        try:
            _check_range(start_date, end_date)
            data = garmin_client.get_power_curve(start_date, end_date, sport.lower())
            if not data or not data.get("entries"):
                return f"No power data for {sport} in this period."
            return _result(data, "")
        except Exception as e:
            return f"Error retrieving power curve: {str(e)}"

    @app.tool()
    async def get_activity_power_curve(activity_id: int) -> str:
        """Get the peak average power per duration of one activity.

        Keys maxAvgPower_N are watts over N seconds.

        Args:
            activity_id: ID of an activity recorded with power.
        """
        try:
            data = garmin_client.get_activity_power_curve(activity_id)
            return _result(data, "No power curve for this activity.")
        except Exception as e:
            return f"Error retrieving activity power curve: {str(e)}"

    @app.tool()
    async def get_power_zones(sport: Optional[str] = None) -> str:
        """Get the saved power zones and FTP per sport.

        zoneNFloor is the lowest wattage of zone N.

        Args:
            sport: Optional sport such as cycling or running; all when omitted.
        """
        try:
            if sport is None:
                data = garmin_client.get_power_zones()
            else:
                data = garmin_client.get_power_zones_for_sport(sport.upper())
            return _result(data, "No power zones found.")
        except Exception as e:
            return f"Error retrieving power zones: {str(e)}"

    @app.tool()
    async def get_power_to_weight_history(
        start_date: str,
        end_date: str,
        sport: str = "cycling",
        aggregation: str = "weekly",
    ) -> str:
        """Get power-to-weight (W/kg at threshold) over a period.

        Args:
            start_date: First date, YYYY-MM-DD.
            end_date: Last date, YYYY-MM-DD.
            sport: cycling or running.
            aggregation: daily, weekly, monthly or yearly.
        """
        try:
            _check_range(start_date, end_date)
            data = garmin_client.get_power_to_weight_range(
                start_date, end_date, aggregation, sport.lower()
            )
            return _result(data, f"No power-to-weight data for {sport}.")
        except Exception as e:
            return f"Error retrieving power-to-weight history: {str(e)}"

    # ------------------------------------------------------------- profile --

    @app.tool()
    async def get_cycling_ability(
        date: Optional[str] = None,
        start_date: Optional[str] = None,
        aggregation: str = "weekly",
    ) -> str:
        """Get Garmin's Cycling Ability profile: rider type and strengths.

        Scores aerobic endurance, aerobic capacity and anaerobic capacity, with
        the deficit Garmin sees in each.

        Args:
            date: Date YYYY-MM-DD, today when omitted.
            start_date: When set, return the history from this date up to date.
            aggregation: History step: daily, weekly or monthly.
        """
        try:
            end = date or _today()
            if start_date:
                _check_range(start_date, end)
                data = garmin_client.get_cycling_ability_range(
                    start_date, end, aggregation
                )
                data = (data or {}).get("cyclingAbilitiesMap")
            else:
                data = garmin_client.get_cycling_ability(end)
            return _result(data, "No Cycling Ability data.")
        except Exception as e:
            return f"Error retrieving cycling ability: {str(e)}"

    @app.tool()
    async def get_stamina_curve(
        sport: str = "cycling",
        date: Optional[str] = None,
        start_date: Optional[str] = None,
    ) -> str:
        """Get the stamina curve: how long each effort level can be held.

        Needs a watch that records stamina; other accounts return no data.

        Args:
            sport: cycling or running.
            date: Date YYYY-MM-DD, today when omitted.
            start_date: When set, compare the earliest and latest curve between
                this date and date.
        """
        try:
            end = date or _today()
            if start_date:
                _check_range(start_date, end)
                data = garmin_client.get_stamina_curve_change(start_date, end)
            else:
                data = garmin_client.get_stamina_curve(end, sport.lower())
            return _result(data, "No stamina curve data.")
        except Exception as e:
            return f"Error retrieving stamina curve: {str(e)}"

    # ------------------------------------------------------------- running --

    @app.tool()
    async def get_running_economy(
        date: Optional[str] = None,
        start_date: Optional[str] = None,
        aggregation: str = "weekly",
    ) -> str:
        """Get Garmin's running economy score.

        Needs a running-economy capable sensor; other accounts return no data.

        Args:
            date: Date YYYY-MM-DD, today when omitted.
            start_date: When set, return the history from this date up to date.
            aggregation: History step: daily or weekly.
        """
        try:
            end = date or _today()
            if start_date:
                _check_range(start_date, end)
                data = garmin_client.get_running_economy_range(
                    start_date, end, aggregation
                )
            else:
                data = garmin_client.get_running_economy(end)
            return _result(data, "No running economy data.")
        except Exception as e:
            return f"Error retrieving running economy: {str(e)}"

    @app.tool()
    async def get_race_prediction_history(
        start_date: str, end_date: str, interval: str = "weekly"
    ) -> str:
        """Get how predicted 5K, 10K, half and marathon times changed (seconds).

        Args:
            start_date: First date, YYYY-MM-DD, at most one year before end_date.
            end_date: Last date, YYYY-MM-DD.
            interval: daily, or weekly (the last prediction of each week).
        """
        try:
            _check_range(start_date, end_date)
            if interval not in ("daily", "weekly"):
                raise ValueError("interval must be daily or weekly")
            data = garmin_client.get_race_predictions(start_date, end_date, "daily")
            times = ("time5K", "time10K", "timeHalfMarathon", "timeMarathon")
            # Days before the first prediction come back with every time null.
            rows = sorted(
                (row for row in data or [] if any(row.get(k) for k in times)),
                key=lambda row: row.get("calendarDate", ""),
            )
            if interval == "weekly":
                weeks = {
                    date.fromisoformat(row["calendarDate"]).isocalendar()[:2]: row
                    for row in rows
                }
                rows = list(weeks.values())
            rows = [_pick(row, ("calendarDate", *times)) for row in rows]
            return _result(rows, "No race predictions in this period.")
        except Exception as e:
            return f"Error retrieving race prediction history: {str(e)}"

    @app.tool()
    async def get_fastest_splits(
        start_date: str,
        end_date: str,
        activity_type: str = "running",
        number_of_bests: int = 3,
    ) -> str:
        """Get the fastest times per distance (meters, seconds) in a period.

        Args:
            start_date: First date, YYYY-MM-DD.
            end_date: Last date, YYYY-MM-DD.
            activity_type: running or cycling.
            number_of_bests: How many results per distance.
        """
        try:
            _check_range(start_date, end_date)
            data = garmin_client.get_fastest_splits(
                start_date, end_date, activity_type, number_of_bests
            )
            return _result(data, "No splits found in this period.")
        except Exception as e:
            return f"Error retrieving fastest splits: {str(e)}"

    # ------------------------------------------------------ load, recovery --

    @app.tool()
    async def get_training_load_activities(start_date: str, end_date: str) -> str:
        """Get the training load and training effect label of each activity.

        Args:
            start_date: First date, YYYY-MM-DD.
            end_date: Last date, YYYY-MM-DD.
        """
        try:
            _check_range(start_date, end_date)
            data = garmin_client.get_training_load_activities(start_date, end_date)
            return _result(data, "No activities with training load in this period.")
        except Exception as e:
            return f"Error retrieving training load: {str(e)}"

    @app.tool()
    async def get_training_readiness_history(start_date: str, end_date: str) -> str:
        """Get one training readiness score per day over a period.

        Uses the wake-up reading of each day, or the earliest one without it.
        recoveryTime is in minutes.

        Args:
            start_date: First date, YYYY-MM-DD.
            end_date: Last date, YYYY-MM-DD.
        """
        try:
            _check_range(start_date, end_date)
            data = garmin_client.get_training_readiness_range(start_date, end_date)
            days: Dict[str, Dict] = {}
            for entry in sorted(data or [], key=lambda e: e.get("timestamp") or ""):
                day = entry.get("calendarDate")
                if (
                    day not in days
                    or entry.get("inputContext") == "AFTER_WAKEUP_RESET"
                ):
                    days[day] = entry
            rows = [_pick(days[day], _READINESS_KEYS) for day in sorted(days)]
            return _result(rows, "No training readiness data in this period.")
        except Exception as e:
            return f"Error retrieving training readiness history: {str(e)}"

    @app.tool()
    async def get_rhr_trend(start_date: str, end_date: str) -> str:
        """Get daily resting heart rate over a period of up to one year.

        Args:
            start_date: First date, YYYY-MM-DD.
            end_date: Last date, YYYY-MM-DD.
        """
        try:
            _check_range(start_date, end_date)
            data = garmin_client.get_rhr_daily(start_date, end_date)
            return _result(data, "No resting heart rate data in this period.")
        except Exception as e:
            return f"Error retrieving resting heart rate trend: {str(e)}"

    @app.tool()
    async def get_hrv_range(start_date: str, end_date: str) -> str:
        """Get nightly HRV summaries over a long period in one call.

        For rolling averages over a few weeks use get_hrv_trend.

        Args:
            start_date: First date, YYYY-MM-DD.
            end_date: Last date, YYYY-MM-DD.
        """
        try:
            _check_range(start_date, end_date)
            data = garmin_client.get_hrv_data_range(start_date, end_date)
            rows: List[Dict] = [
                {k: v for k, v in row.items() if k != "createTimeStamp"}
                for row in (data or {}).get("hrvSummaries") or []
            ]
            return _result(rows, "No HRV data in this period.")
        except Exception as e:
            return f"Error retrieving HRV range: {str(e)}"

    @app.tool()
    async def get_health_status(
        date: Optional[str] = None, start_date: Optional[str] = None
    ) -> str:
        """Get overnight metrics compared with the personal baseline.

        Outliers can be an early sign of illness or overload. Status ONBOARDING
        means Garmin has no baseline yet.

        Args:
            date: Date YYYY-MM-DD, today when omitted.
            start_date: When set, return every day from this date up to date.
        """
        try:
            end = date or _today()
            if start_date:
                _check_range(start_date, end)
                data = garmin_client.get_health_status_range(start_date, end)
            else:
                data = garmin_client.get_health_status(end)
            return _result(data, "No health status data.")
        except Exception as e:
            return f"Error retrieving health status: {str(e)}"

    @app.tool()
    async def get_heat_altitude_acclimation_history(
        start_date: str, end_date: str, aggregation: str = "weekly"
    ) -> str:
        """Get heat and altitude acclimation over a period.

        Args:
            start_date: First date, YYYY-MM-DD.
            end_date: Last date, YYYY-MM-DD.
            aggregation: daily, weekly or monthly.
        """
        try:
            _check_range(start_date, end_date)
            data = garmin_client.get_heat_altitude_acclimation_range(
                start_date, end_date, aggregation
            )
            return _result(data, "No acclimation data in this period.")
        except Exception as e:
            return f"Error retrieving acclimation history: {str(e)}"

    # --------------------------------------------------------------- sleep --

    @app.tool()
    async def get_sleep_score_history(start_date: str, end_date: str) -> str:
        """Get the sleep score of each night over a long period in one call.

        Args:
            start_date: First date, YYYY-MM-DD.
            end_date: Last date, YYYY-MM-DD.
        """
        try:
            _check_range(start_date, end_date)
            data = garmin_client.get_sleep_scores_daily(start_date, end_date)
            return _result(data, "No sleep scores in this period.")
        except Exception as e:
            return f"Error retrieving sleep score history: {str(e)}"

    @app.tool()
    async def get_sleep_stats(start_date: str, end_date: str) -> str:
        """Get average sleep duration, need, score and heart rate over a period.

        Args:
            start_date: First date, YYYY-MM-DD.
            end_date: Last date, YYYY-MM-DD.
        """
        try:
            _check_range(start_date, end_date)
            data = garmin_client.get_sleep_stats_overall(start_date, end_date)
            return _result(
                (data or {}).get("overallStats"), "No sleep data in this period."
            )
        except Exception as e:
            return f"Error retrieving sleep statistics: {str(e)}"

    @app.tool()
    async def get_naps(date: str) -> str:
        """Get the naps recorded on a day.

        Args:
            date: Date YYYY-MM-DD.
        """
        try:
            data = garmin_client.get_naps(date)
            return _result(data, f"No naps recorded on {date}.")
        except Exception as e:
            return f"Error retrieving naps: {str(e)}"

    # --------------------------------------------- races, workouts, search --

    @app.tool()
    async def get_upcoming_events(days_forward: int = 180, limit: int = 10) -> str:
        """Get the next races and events, and the primary (goal) race.

        Args:
            days_forward: How far ahead to look.
            limit: Maximum number of events.
        """
        try:
            events = garmin_client.get_upcoming_events(
                days_forward=days_forward, limit=limit
            )
            primary = garmin_client.get_primary_event()

            def summary(event):
                custom = event.get("eventCustomization") or {}
                start = event.get("eventTimeLocal") or {}
                return {
                    "id": event.get("id"),
                    "name": event.get("eventName"),
                    "date": event.get("date"),
                    "event_type": event.get("eventType"),
                    "race": event.get("race"),
                    "primary": custom.get("isPrimaryEvent"),
                    "training_event": custom.get("isTrainingEvent"),
                    "start_time_local": start.get("startTimeHhMm"),
                    "target": event.get("completionTarget"),
                    "goal": custom.get("customGoal"),
                    "location": event.get("location"),
                    "course_id": event.get("courseId"),
                }

            if not events and not primary:
                return "No upcoming events."
            return _result(
                {
                    "primary_event": summary(primary) if primary else None,
                    "upcoming": [summary(event) for event in events or []],
                },
                "No upcoming events.",
            )
        except Exception as e:
            return f"Error retrieving upcoming events: {str(e)}"

    @app.tool()
    async def get_activity_workout(activity_id: int) -> str:
        """Get the planned workout an activity was recorded from.

        Compare its steps and targets with the activity's splits to judge how
        well the plan was executed.

        Args:
            activity_id: ID of the activity.
        """
        try:
            data = garmin_client.get_activity_workouts(activity_id)
            return _result(data, "This activity was not recorded from a workout.")
        except Exception as e:
            return f"Error retrieving the activity's workout: {str(e)}"

    @app.tool()
    async def search_activities(
        text: Optional[str] = None,
        activity_type: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        min_distance_m: Optional[int] = None,
        max_distance_m: Optional[int] = None,
        min_duration_s: Optional[int] = None,
        max_duration_s: Optional[int] = None,
        favorites_only: bool = False,
        start: int = 0,
        limit: int = 20,
    ) -> str:
        """Search activities by name, type, date, distance or duration.

        Args:
            text: Free text, matched against the activity name.
            activity_type: For example running or cycling.
            start_date: First date, YYYY-MM-DD.
            end_date: Last date, YYYY-MM-DD.
            min_distance_m: Minimum distance in meters.
            max_distance_m: Maximum distance in meters.
            min_duration_s: Minimum duration in seconds.
            max_duration_s: Maximum duration in seconds.
            favorites_only: Only favorite activities.
            start: Results to skip, for paging.
            limit: Maximum results (1-100).
        """
        try:
            if not 1 <= limit <= 100:
                raise ValueError("limit must be between 1 and 100")
            filters = {
                "search": text,
                "activityType": activity_type,
                "startDate": start_date,
                "endDate": end_date,
                "minDistance": min_distance_m,
                "maxDistance": max_distance_m,
                "minDuration": min_duration_s,
                "maxDuration": max_duration_s,
                "favorite": 1 if favorites_only else None,
            }
            data = garmin_client.search_activities(
                start,
                limit,
                **{k: v for k, v in filters.items() if v is not None},
            )
            rows = []
            for activity in data or []:
                row = _pick(activity, _SEARCH_KEYS)
                row["type"] = (activity.get("activityType") or {}).get("typeKey")
                rows.append(row)
            return _result(rows, "No activities matched.")
        except Exception as e:
            return f"Error searching activities: {str(e)}"

    return app
