"""
Tests for the training status history, cycling VO2 max, and the extra fields on
get_training_status and get_activities_by_date. Payload shapes mirror
garminconnect 0.3.21 responses.
"""
import json

import pytest
from mcp.server.fastmcp import FastMCP

from garmin_mcp import activity_management, training


def _app(module, client):
    module.configure(client)
    return module.register_tools(FastMCP("test"))


async def _call(app, name, args):
    result = await app.call_tool(name, args)
    content = result[0] if isinstance(result, tuple) else result
    return content[0].text


def _record(date, status, phrase, primary=True, timestamp=1):
    return {
        "calendarDate": date,
        "sinceDate": None,
        "trainingStatus": status,
        "trainingStatusFeedbackPhrase": phrase,
        "trainingPaused": False,
        "sport": "CYCLING",
        "fitnessTrend": 1,
        "fitnessTrendSport": "CYCLING",
        "primaryTrainingDevice": primary,
        "timestamp": timestamp,
        "acuteTrainingLoadDTO": {
            "dailyTrainingLoadAcute": 600,
            "dailyTrainingLoadChronic": 660,
            "dailyAcuteChronicWorkloadRatio": 0.9,
            "acwrStatus": "OPTIMAL",
            "acwrStatusFeedback": "FEEDBACK_2",
        },
    }


HISTORY = {
    "userId": 99,
    "recordedDevices": [
        {"deviceId": 111, "deviceName": "Watch"},
        {"deviceId": 222, "deviceName": "Bike computer"},
    ],
    "reportData": {
        "111": [
            _record("2026-11-23", 4, "MAINTAINING_1"),
            _record("2026-11-24", 2, "UNPRODUCTIVE_1"),
            _record("2026-11-30", 2, "UNPRODUCTIVE_5"),
            _record("2026-12-01", 2, "UNPRODUCTIVE_5"),
        ],
        # Same date from a non-primary device must lose
        "222": [_record("2026-11-24", 7, "PRODUCTIVE_1", primary=False, timestamp=9)],
    },
}


@pytest.mark.asyncio
async def test_weekly_training_status_weekly(mock_garmin_client):
    mock_garmin_client.get_weekly_training_status.return_value = HISTORY
    app = _app(training, mock_garmin_client)

    text = await _call(
        app,
        "get_weekly_training_status",
        {"start_date": "2026-11-23", "end_date": "2026-12-01"},
    )
    data = json.loads(text)

    mock_garmin_client.get_weekly_training_status.assert_called_once_with(
        "2026-11-23", "2026-12-01"
    )
    assert [(c["date"], c["training_status"]) for c in data["status_changes"]] == [
        ("2026-11-23", 4),
        ("2026-11-24", 2),
    ]
    assert [h["date"] for h in data["history"]] == ["2026-11-24", "2026-12-01"]
    first = data["history"][0]
    assert first["device_name"] == "Watch"
    assert first["training_paused"] is False
    assert first["acwr_status_feedback"] == "FEEDBACK_2"
    assert first["fitness_trend_sport"] == "CYCLING"
    assert "99" not in text


@pytest.mark.asyncio
async def test_weekly_training_status_daily_and_limits(mock_garmin_client):
    mock_garmin_client.get_weekly_training_status.return_value = HISTORY
    app = _app(training, mock_garmin_client)

    data = json.loads(
        await _call(
            app,
            "get_weekly_training_status",
            {"start_date": "2026-11-23", "end_date": "2026-12-01", "granularity": "daily"},
        )
    )
    assert len(data["history"]) == 4

    mock_garmin_client.get_weekly_training_status.reset_mock()
    for args in (
        {"start_date": "2026-01-01", "end_date": "2026-06-01", "granularity": "daily"},
        {"start_date": "2024-01-01", "end_date": "2026-01-01"},
        {"start_date": "2026-02-01", "end_date": "2026-01-01"},
        {"start_date": "nope", "end_date": "2026-01-01"},
    ):
        text = await _call(app, "get_weekly_training_status", args)
        assert not text.startswith("{")
    mock_garmin_client.get_weekly_training_status.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [None, {}, {"reportData": None}])
async def test_weekly_training_status_no_data(mock_garmin_client, payload):
    mock_garmin_client.get_weekly_training_status.return_value = payload
    app = _app(training, mock_garmin_client)

    text = await _call(
        app,
        "get_weekly_training_status",
        {"start_date": "2026-11-23", "end_date": "2026-12-01"},
    )

    assert text.startswith("No training status history")


@pytest.mark.asyncio
async def test_cycling_vo2max_has_no_carry_forward(mock_garmin_client):
    mock_garmin_client.get_max_metrics_range.return_value = [
        {"generic": None, "cycling": {"calendarDate": "2026-12-04", "vo2MaxValue": 51.0, "vo2MaxPreciseValue": 50.9}},
        {"generic": {"calendarDate": "2026-11-20", "vo2MaxValue": 50.0}, "cycling": None},
        {"generic": None, "cycling": {"calendarDate": "2026-11-15", "vo2MaxValue": 53.0, "vo2MaxPreciseValue": 52.8}},
    ]
    app = _app(training, mock_garmin_client)

    data = json.loads(
        await _call(
            app, "get_cycling_vo2max", {"start_date": "2026-11-01", "end_date": "2026-12-07"}
        )
    )

    mock_garmin_client.get_max_metrics_range.assert_called_once_with(
        "2026-11-01", "2026-12-07", sport="cycling"
    )
    assert data["measurements"] == [
        {"date": "2026-11-15", "vo2_max": 53.0, "vo2_max_precise": 52.8},
        {"date": "2026-12-04", "vo2_max": 51.0, "vo2_max_precise": 50.9},
    ]


@pytest.mark.asyncio
async def test_training_status_keeps_history_and_acclimation_fields(mock_garmin_client):
    record = _record("2026-12-07", 2, "UNPRODUCTIVE_5")
    record["sinceDate"] = "2026-11-24"
    record["deviceId"] = 111
    mock_garmin_client.get_training_status.return_value = {
        "mostRecentTrainingStatus": {"latestTrainingStatusData": {"111": record}},
        "mostRecentVO2Max": {
            "generic": {"calendarDate": "2026-12-06", "vo2MaxValue": 50.0},
            "cycling": {"calendarDate": "2026-12-04", "vo2MaxValue": 51.0},
            "heatAltitudeAcclimation": {
                "heatAcclimationPercentage": 0,
                "altitudeAcclimation": 0,
                "heatTrend": None,
            },
        },
    }
    mock_garmin_client.get_devices.return_value = [{"deviceId": 111, "primaryDevice": True}]
    app = _app(training, mock_garmin_client)

    data = json.loads(await _call(app, "get_training_status", {"date": "2026-12-07"}))

    assert data["since_date"] == "2026-11-24"
    assert data["training_paused"] is False
    assert data["fitness_trend_sport"] == "CYCLING"
    assert data["acwr_status_feedback"] == "FEEDBACK_2"
    assert data["vo2_max_date"] == "2026-12-06"
    assert data["cycling_vo2_max_date"] == "2026-12-04"
    assert data["acclimation"] == {
        "heat_acclimation_percent": 0,
        "altitude_acclimation_meters": 0,
    }


@pytest.mark.asyncio
async def test_activities_by_date_includes_performance_fields(mock_garmin_client):
    mock_garmin_client.connectapi.return_value = [
        {
            "activityId": 1,
            "activityType": {"typeKey": "road_biking"},
            "vO2MaxValue": 51.0,
            "avgPower": 180.0,
            "normPower": 200.0,
            "max20MinPower": 230.5,
            "minTemperature": 0.0,
            "maxTemperature": 17.0,
            "aerobicTrainingEffect": 3.5999999046325684,
            "anaerobicTrainingEffect": 0.0,
            "trainingEffectLabel": "AEROBIC_BASE",
            "activityTrainingLoad": 150.04229736328125,
        }
    ]
    app = _app(activity_management, mock_garmin_client)

    data = json.loads(
        await _call(
            app, "get_activities_by_date", {"start_date": "2026-12-01", "end_date": "2026-12-07"}
        )
    )

    assert data["activities"][0] == {
        "id": 1,
        "type": "road_biking",
        "vo2_max": 51.0,
        "avg_power_watts": 180.0,
        "normalized_power_watts": 200.0,
        "max_20min_power_watts": 230.5,
        "min_temperature_c": 0.0,
        "max_temperature_c": 17.0,
        "aerobic_training_effect": 3.6,
        "anaerobic_training_effect": 0.0,
        "training_effect_label": "AEROBIC_BASE",
        "activity_training_load": 150.0,
    }
