"""Route risk scoring contract; requires a configured risk engine."""
import json
def handler(event,context):
    raw=event.get("body") or "{}"; payload=json.loads(raw) if isinstance(raw,str) else raw; points=payload.get("coordinates",[])
    if len(points)<2: return {"statusCode":400,"headers":{"Content-Type":"application/json"},"body":json.dumps({"error":"At least two route coordinates are required"})}
    return {"statusCode":503,"headers":{"Content-Type":"application/json","Access-Control-Allow-Origin":"*"},"body":json.dumps({"status":"not_configured","risk_score":None,"risk_level":"UNKNOWN","message":"Connect verified geospatial forecast service before route scoring."})}
