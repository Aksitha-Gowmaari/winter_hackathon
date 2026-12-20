"""Read alerts from DynamoDB when configured."""
import json,os
def handler(event,context):
    name=os.getenv("ALERTS_TABLE")
    if not name: body={"status":"not_configured","alerts":[],"message":"ALERTS_TABLE is not configured"}
    else:
        import boto3
        params=event.get("queryStringParameters") or {}; rows=boto3.resource("dynamodb").Table(name).scan(Limit=min(int(params.get("limit",50)),200)).get("Items",[])
        body={"status":"ok","alerts":rows,"count":len(rows)}
    return {"statusCode":200,"headers":{"Content-Type":"application/json","Access-Control-Allow-Origin":"*"},"body":json.dumps(body,default=str)}
