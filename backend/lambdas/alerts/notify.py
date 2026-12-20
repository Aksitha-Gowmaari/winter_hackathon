"""SNS adapter. No message is sent unless SNS_TOPIC_ARN is configured."""
import json,os
def handler(event,context):
    topic=os.getenv("SNS_TOPIC_ARN")
    if not topic: return {"status":"disabled","sent":False,"reason":"SNS_TOPIC_ARN is not configured"}
    import boto3
    response=boto3.client("sns").publish(TopicArn=topic,Message=json.dumps(event,ensure_ascii=False),Subject="MistMap risk alert")
    return {"status":"sent","sent":True,"message_id":response.get("MessageId")}
