"""Forecast Lambda returns unavailable until a verified feed/model is configured."""
import json
def handler(event,context): return {"statusCode":503,"headers":{"Content-Type":"application/json","Access-Control-Allow-Origin":"*"},"body":json.dumps({"status":"not_configured","forecast":[],"message":"No verified fog forecast feed or trained fog model is configured."})}
