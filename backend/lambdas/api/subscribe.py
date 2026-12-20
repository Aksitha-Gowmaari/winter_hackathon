"""Validate subscriptions; delivery is never claimed unless configured."""
import json,re,os
def handler(event,context):
    raw=event.get("body") or "{}"; data=json.loads(raw) if isinstance(raw,str) else raw; email=str(data.get("email","")).strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",email): return {"statusCode":422,"headers":{"Content-Type":"application/json"},"body":json.dumps({"error":"A valid email is required"})}
    name=os.getenv("SUBSCRIPTIONS_TABLE")
    if not name: result={"status":"accepted_for_demo","stored":False,"notification_sent":False}
    else:
        import boto3
        from datetime import datetime,timezone
        boto3.resource("dynamodb").Table(name).put_item(Item={"email":email,"created_at":datetime.now(timezone.utc).isoformat(),"location":str(data.get("location",""))})
        result={"status":"stored","stored":True,"notification_sent":False}
    return {"statusCode":202,"headers":{"Content-Type":"application/json","Access-Control-Allow-Origin":"*"},"body":json.dumps(result)}
