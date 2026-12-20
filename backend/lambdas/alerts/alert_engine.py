"""Create validated, auditable alert records."""
from datetime import datetime,timezone
from uuid import uuid4
SEVERITIES={"LOW","MODERATE","HIGH","SEVERE"}
def build_alert(event):
    if not isinstance(event,dict): raise TypeError("event must be a dictionary")
    severity=str(event.get("severity","")).upper()
    if severity not in SEVERITIES: raise ValueError("severity must be LOW, MODERATE, HIGH or SEVERE")
    location=event.get("location"); message=event.get("message")
    if not isinstance(location,str) or not location.strip(): raise ValueError("location is required")
    if not isinstance(message,str) or not message.strip(): raise ValueError("message is required")
    return {"alert_id":str(uuid4()),"severity":severity,"location":location.strip(),"message":message.strip(),"created_at":datetime.now(timezone.utc).isoformat(),"source":event.get("source","mistmap"),"is_demo":bool(event.get("is_demo",False)),"delivery_status":"NOT_SENT"}
def handler(event,context):
    import json
    body=event.get("body",event)
    if isinstance(body,str): body=json.loads(body)
    return {"statusCode":200,"headers":{"Content-Type":"application/json"},"body":json.dumps(build_alert(body))}
