"""Validate telemetry and persist to DynamoDB only when configured."""
import math,os
REQUIRED=("sensor_id","timestamp","latitude","longitude","temperature_c","relative_humidity_pct","wind_speed_mps","pressure_hpa","pm25_ug_m3")
def validate_reading(item):
    missing=[k for k in REQUIRED if k not in item]
    if missing: raise ValueError("Missing fields: "+", ".join(missing))
    lat=float(item["latitude"]); lon=float(item["longitude"])
    if not -90<=lat<=90 or not -180<=lon<=180: raise ValueError("Invalid coordinates")
    for key in REQUIRED[4:]:
        value=float(item[key])
        if not math.isfinite(value): raise ValueError(f"{key} must be finite")
    if not 0<=float(item["relative_humidity_pct"])<=100: raise ValueError("Humidity must be 0..100")
    if float(item["wind_speed_mps"])<0 or float(item["pressure_hpa"])<=0 or float(item["pm25_ug_m3"])<0: raise ValueError("Invalid sensor measurement")
    return {**item,"latitude":lat,"longitude":lon}
def handler(event,context):
    records=event.get("records") or [event]; valid=[validate_reading(x) for x in records]; table=os.getenv("TELEMETRY_TABLE")
    if table:
        import boto3
        target=boto3.resource("dynamodb").Table(table)
        with target.batch_writer() as batch:
            for item in valid: batch.put_item(Item=item)
    return {"status":"accepted","count":len(valid),"persisted":bool(table),"records":valid}
