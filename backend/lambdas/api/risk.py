"""Risk query Lambda; no synthetic live risks are returned."""
import json,os
def handler(event,context):
    name=os.getenv("RISK_TABLE")
    if not name: body={"status":"not_configured","zones":[],"message":"RISK_TABLE is not configured"}
    else:
        import boto3
        params=event.get("queryStringParameters") or {}; rows=boto3.resource("dynamodb").Table(name).scan(Limit=min(int(params.get("limit",100)),1000)).get("Items",[])
        body={"status":"ok","zones":rows,"count":len(rows)}
    return {"statusCode":200,"headers":{"Content-Type":"application/json","Access-Control-Allow-Origin":"*"},"body":json.dumps(body,default=str)}
