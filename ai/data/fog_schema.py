
"""
FogShield AI - Common fog observation schema.

Standardises observations from INSAT, IMD, ERA5 and WiFEX.
All timestamps are stored in UTC.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional
import math


SUPPORTED_SOURCES = {
    "INSAT",
    "IMD",
    "ERA5",
    "WIFEX",
}


@dataclass
class FogObservation:
    # Geographic and temporal information
    latitude: float
    longitude: float
    timestamp_utc: datetime

    # Dataset identification
    source: str
    source_product: Optional[str] = None
    station_id: Optional[str] = None
    grid_id: Optional[str] = None

    # Weather variables
    temperature_c: Optional[float] = None
    relative_humidity_pct: Optional[float] = None
    dew_point_c: Optional[float] = None
    wind_speed_mps: Optional[float] = None
    pressure_hpa: Optional[float] = None
    cloud_cover_pct: Optional[float] = None

    # Fog prediction targets
    visibility_m: Optional[float] = None
    fog_present: Optional[bool] = None
    fog_intensity: Optional[str] = None

    # Original dataset identification
    source_record_id: Optional[str] = None

    def __post_init__(self):
        self.validate()

    def validate(self):
        if not math.isfinite(self.latitude):
            raise ValueError("Latitude must be finite.")

        if not math.isfinite(self.longitude):
            raise ValueError("Longitude must be finite.")

        if not -90 <= self.latitude <= 90:
            raise ValueError("Latitude must be between -90 and 90.")

        if not -180 <= self.longitude <= 180:
            raise ValueError("Longitude must be between -180 and 180.")

        if self.source.upper() not in SUPPORTED_SOURCES:
            raise ValueError(
                f"Unsupported source: {self.source}"
            )

        self.source = self.source.upper()

        if not isinstance(self.timestamp_utc, datetime):
            raise TypeError("timestamp_utc must be a datetime.")

        if self.timestamp_utc.tzinfo is None:
            raise ValueError(
                "Timestamp must include timezone information."
            )

        self.timestamp_utc = self.timestamp_utc.astimezone(
            timezone.utc
        )

        numeric_fields = {
            "temperature_c": self.temperature_c,
            "relative_humidity_pct": self.relative_humidity_pct,
            "dew_point_c": self.dew_point_c,
            "wind_speed_mps": self.wind_speed_mps,
            "pressure_hpa": self.pressure_hpa,
            "cloud_cover_pct": self.cloud_cover_pct,
            "visibility_m": self.visibility_m,
        }

        for name, value in numeric_fields.items():
            if value is not None:
                if not math.isfinite(value):
                    raise ValueError(f"{name} must be finite.")

        if self.relative_humidity_pct is not None:
            if not 0 <= self.relative_humidity_pct <= 100:
                raise ValueError("Humidity must be between 0 and 100.")

        if self.cloud_cover_pct is not None:
            if not 0 <= self.cloud_cover_pct <= 100:
                raise ValueError("Cloud cover must be between 0 and 100.")

        if self.wind_speed_mps is not None:
            if self.wind_speed_mps < 0:
                raise ValueError("Wind speed cannot be negative.")

        if self.pressure_hpa is not None:
            if self.pressure_hpa <= 0:
                raise ValueError("Pressure must be positive.")

        if self.visibility_m is not None:
            if self.visibility_m < 0:
                raise ValueError("Visibility cannot be negative.")

        if self.fog_present is not None:
            if not isinstance(self.fog_present, bool):
                raise TypeError("fog_present must be boolean.")

    def to_dict(self):
        """Return a serialisable observation dictionary."""

        result = self.__dict__.copy()

        result["timestamp_utc"] = (
            self.timestamp_utc.isoformat()
        )

        return result
