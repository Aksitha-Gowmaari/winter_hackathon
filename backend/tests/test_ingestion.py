import pytest
from backend.lambdas.ingest.winterguard_ingest import validate_reading
def sample():
    return {"sensor_id":"S1","timestamp":"2026-12-20T10:00:00Z","latitude":28.6,"longitude":77.2,"temperature_c":8,"relative_humidity_pct":90,"wind_speed_mps":1,"pressure_hpa":1012,"pm25_ug_m3":35}
def test_valid_reading(): assert validate_reading(sample())["latitude"]==28.6
def test_bad_coordinates():
    item=sample(); item["latitude"]=120
    with pytest.raises(ValueError): validate_reading(item)
def test_missing_fields():
    with pytest.raises(ValueError): validate_reading({"sensor_id":"S1"})
