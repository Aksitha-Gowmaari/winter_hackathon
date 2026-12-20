import pytest
from backend.lambdas.alerts.alert_engine import build_alert
def test_alert_builder():
    item=build_alert({"severity":"high","location":"Zone A","message":"Caution"})
    assert item["severity"]=="HIGH" and item["delivery_status"]=="NOT_SENT"
def test_invalid_severity():
    with pytest.raises(ValueError): build_alert({"severity":"urgent","location":"A","message":"B"})
