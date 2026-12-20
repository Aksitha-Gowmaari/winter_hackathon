"""Voice provider contract. Disabled until a provider is integrated and tested."""
import os
def handler(event,context):
    provider=os.getenv("VOICE_PROVIDER")
    if not provider: return {"status":"disabled","generated":False,"delivered":False,"reason":"VOICE_PROVIDER is not configured"}
    return {"status":"not_implemented","generated":False,"delivered":False,"provider":provider,"reason":"Implement and test provider adapter before enabling calls"}
