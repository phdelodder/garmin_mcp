"""
Integration tests for the coaching module MCP tools, with a mocked Garmin client.
"""
import json

import pytest
from mcp.server.fastmcp import FastMCP

from garmin_mcp import coaching

RANGE = {"start_date": "2026-09-01", "end_date": "2026-09-30"}

# tool, arguments, client method, mocked response, text expected in the result
CASES = [
    ("get_ftp_history", RANGE, "get_functional_threshold_power_range", [{"value": 226.0}], "226.0"),
    ("get_power_curve", RANGE, "get_power_curve", {"entries": [{"duration": 1, "power": 649}]}, "649"),
    ("get_activity_power_curve", {"activity_id": 1}, "get_activity_power_curve", {"maxAvgPower_1": 433}, "433"),
    ("get_power_zones", {}, "get_power_zones", [{"sport": "CYCLING"}], "CYCLING"),
    ("get_power_zones", {"sport": "running"}, "get_power_zones_for_sport", {"sport": "RUNNING"}, "RUNNING"),
    ("get_power_to_weight_history", RANGE, "get_power_to_weight_range", [{"value": 3.3}], "3.3"),
    ("get_cycling_ability", {}, "get_cycling_ability", {"aerobicEndurance": 81}, "81"),
    ("get_cycling_ability", {"start_date": "2026-09-01", "date": "2026-09-30"}, "get_cycling_ability_range",
     {"cyclingAbilitiesMap": {"2026-09-21": {"aerobicEndurance": 88}}}, "88"),
    ("get_stamina_curve", {}, "get_stamina_curve", {"points": 1}, "points"),
    ("get_stamina_curve", {"start_date": "2026-09-01", "date": "2026-09-30"}, "get_stamina_curve_change",
     {"earliest": 1}, "earliest"),
    ("get_running_economy", {}, "get_running_economy", {"score": 212}, "212"),
    ("get_running_economy", {"start_date": "2026-09-01", "date": "2026-09-30"}, "get_running_economy_range",
     [{"score": 213}], "213"),
    ("get_race_prediction_history", RANGE, "get_race_predictions",
     [{"calendarDate": "2026-09-02", "time5K": 1437}], "1437"),
    ("get_fastest_splits", RANGE, "get_fastest_splits", [{"distance": 1000, "time": 251.2}], "251.2"),
    ("get_training_load_activities", RANGE, "get_training_load_activities", [{"activityTrainingLoad": 59.1}], "59.1"),
    ("get_training_readiness_history", RANGE, "get_training_readiness_range",
     [{"calendarDate": "2026-09-02", "score": 55}], "55"),
    ("get_rhr_trend", RANGE, "get_rhr_daily", [{"value": 45.0}], "45.0"),
    ("get_hrv_range", RANGE, "get_hrv_data_range", {"hrvSummaries": [{"lastNightAvg": 64}]}, "64"),
    ("get_health_status", {}, "get_health_status", {"outliersCount": 0}, "outliersCount"),
    ("get_health_status", {"start_date": "2026-09-01", "date": "2026-09-30"}, "get_health_status_range",
     [{"outliersCount": 2}], "outliersCount"),
    ("get_heat_altitude_acclimation_history", RANGE, "get_heat_altitude_acclimation_range",
     [{"heatAcclimationPercentage": 12}], "12"),
    ("get_sleep_score_history", RANGE, "get_sleep_scores_daily", [{"value": 88}], "88"),
    ("get_sleep_stats", RANGE, "get_sleep_stats_overall", {"overallStats": {"averageSleepScore": 81.0}}, "81.0"),
    ("get_naps", {"date": "2026-09-01"}, "get_naps", [{"duration": 1200}], "1200"),
    ("get_upcoming_events", {}, "get_upcoming_events", [{"eventName": "Gran Fondo"}], "Gran Fondo"),
    ("get_activity_workout", {"activity_id": 1}, "get_activity_workouts", [{"workoutName": "Z2"}], "Z2"),
    ("search_activities", {}, "search_activities", [{"activityName": "Loop Z2"}], "Loop Z2"),
]
IDS = [f"{case[0]}-{case[2]}" for case in CASES]


@pytest.fixture
def app(mock_garmin_client):
    coaching.configure(mock_garmin_client)
    mock_garmin_client.get_primary_event.return_value = None
    return coaching.register_tools(FastMCP("Test Coaching"))


async def _call(app, tool, args):
    result = await app.call_tool(tool, args)
    return result[0][0].text


@pytest.mark.asyncio
@pytest.mark.parametrize("tool,args,method,response,expected", CASES, ids=IDS)
async def test_tool_returns_data(app, mock_garmin_client, tool, args, method, response, expected):
    getattr(mock_garmin_client, method).return_value = response
    assert expected in await _call(app, tool, args)


@pytest.mark.asyncio
@pytest.mark.parametrize("tool,args,method,response,expected", CASES, ids=IDS)
async def test_tool_reports_api_error(app, mock_garmin_client, tool, args, method, response, expected):
    getattr(mock_garmin_client, method).side_effect = Exception("API Error")
    text = await _call(app, tool, args)
    assert text.startswith("Error") and "API Error" in text


@pytest.mark.asyncio
@pytest.mark.parametrize("tool,args,method,response,expected", CASES, ids=IDS)
async def test_tool_handles_empty_response(app, mock_garmin_client, tool, args, method, response, expected):
    getattr(mock_garmin_client, method).return_value = None
    text = await _call(app, tool, args)
    assert text.startswith(("No ", "This activity"))


@pytest.mark.asyncio
async def test_every_tool_has_a_case(app):
    assert {tool.name for tool in await app.list_tools()} == {case[0] for case in CASES}


@pytest.mark.asyncio
async def test_identifiers_and_nulls_are_dropped(app, mock_garmin_client):
    mock_garmin_client.get_cycling_ability.return_value = {
        "userProfilePk": 1, "deviceId": 2, "profileType": "ENDURANCE_SPECIALIST", "x": None,
    }
    data = json.loads(await _call(app, "get_cycling_ability", {}))
    assert data == {"profileType": "ENDURANCE_SPECIALIST"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "start,end,message",
    [("2026-09-30", "2026-09-01", "before"), ("2024-01-01", "2026-09-01", "limited")],
)
async def test_bad_range_is_rejected_without_a_call(app, mock_garmin_client, start, end, message):
    text = await _call(app, "get_rhr_trend", {"start_date": start, "end_date": end})
    assert message in text
    mock_garmin_client.get_rhr_daily.assert_not_called()


@pytest.mark.asyncio
async def test_readiness_history_prefers_the_wake_up_reading(app, mock_garmin_client):
    day = "2026-09-02"
    mock_garmin_client.get_training_readiness_range.return_value = [
        {"calendarDate": day, "timestamp": f"{day}T18:00:00", "score": 5,
         "inputContext": "AFTER_POST_EXERCISE_RESET"},
        {"calendarDate": day, "timestamp": f"{day}T06:00:00", "score": 70,
         "inputContext": "AFTER_WAKEUP_RESET"},
    ]
    data = json.loads(await _call(app, "get_training_readiness_history", RANGE))
    assert [row["score"] for row in data] == [70]


@pytest.mark.asyncio
async def test_race_history_keeps_the_last_prediction_of_each_week(app, mock_garmin_client):
    mock_garmin_client.get_race_predictions.return_value = [
        {"calendarDate": "2026-09-08", "time5K": 1430},
        {"calendarDate": "2026-09-02", "time5K": 1440},
        {"calendarDate": "2026-09-01", "time5K": 1450},
        {"calendarDate": "2026-09-20", "time5K": None},
    ]
    data = json.loads(await _call(app, "get_race_prediction_history", RANGE))
    assert [row["time5K"] for row in data] == [1440, 1430]
    mock_garmin_client.get_race_predictions.assert_called_once_with("2026-09-01", "2026-09-30", "daily")


@pytest.mark.asyncio
async def test_search_passes_only_given_filters(app, mock_garmin_client):
    mock_garmin_client.search_activities.return_value = []
    await _call(app, "search_activities", {"activity_type": "running", "limit": 5})
    mock_garmin_client.search_activities.assert_called_once_with(0, 5, activityType="running")
