"""Serve a GeoJSON grid object from S3 when configured."""
import json,os
def handler(event,context):
    bucket=os.getenv("GRID_BUCKET"); key=os.getenv("GRID_OBJECT_KEY","india_grid.geojson")
    if not bucket: body={"type":"FeatureCollection","features":[],"status":"not_configured","message":"Set GRID_BUCKET and GRID_OBJECT_KEY"}
    else:
        import boto3
        body=json.loads(boto3.client("s3").get_object(Bucket=bucket,Key=key)["Body"].read())
    return {"statusCode":200,"headers":{"Content-Type":"application/geo+json","Access-Control-Allow-Origin":"*"},"body":json.dumps(body)}
