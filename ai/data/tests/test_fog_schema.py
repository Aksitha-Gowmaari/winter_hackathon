from datetime import datetime, timezone, timedelta

import pytest

from ai.data.fog_schema import FogObservation


def create_observation(**overrides):
    data = {
        "latitude": 28.61,
        "longitude": 77.20,
        "timestamp_utc": datetime(
            2026, 12, 20, 5, 0,
            tzinfo=timezone.utc
        ),
        "source": "IMD",
        "visibility_m": 350.0,
        "fog_present": True,
    }
    data.update(overrides)
    return FogObservation(**data)


@pytest.mark.parametrize("source", ["INSAT", "IMD", "ERA5", "WIFEX"])
def test_all_supported_sources(source):
    observation = create_observation(source=source)
    assert observation.source == source


def test_valid_observation():
    observation = create_observation()

    assert observation.latitude == 28.61
    assert observation.longitude == 77.20
    assert observation.visibility_m == 350.0
    assert observation.fog_present is True


@pytest.mark.parametrize("latitude", [-91, 91])
def test_invalid_latitude(latitude):
    with pytest.raises(ValueError):
        create_observation(latitude=latitude)


@pytest.mark.parametrize("longitude", [-181, 181])
def test_invalid_longitude(longitude):
    with pytest.raises(ValueError):
        create_observation(longitude=longitude)


def test_negative_visibility_rejected():
    with pytest.raises(ValueError):
        create_observation(visibility_m=-10)


def test_invalid_humidity_rejected():
    with pytest.raises(ValueError):
        create_observation(relative_humidity_pct=110)


def test_missing_weather_values_allowed():
    observation = create_observation()

    assert observation.temperature_c is None
    assert observation.dew_point_c is None
    assert observation.wind_speed_mps is None


def test_timestamp_converted_to_utc():
    ist = timezone(timedelta(hours=5, minutes=30))

    observation = create_observation(
        timestamp_utc=datetime(
            2026, 12, 20, 10, 30,
            tzinfo=ist
        )
    )

    assert observation.timestamp_utc.hour == 5
    assert observation.timestamp_utc.minute == 0
    assert observation.timestamp_utc.utcoffset() == timedelta(0)


def test_timezone_required():
    with pytest.raises(ValueError):
        create_observation(
            timestamp_utc=datetime(2026, 12, 20, 5, 0)
        )
        