"""Reviewed fixed warning templates; no free-form machine translation."""
TEMPLATES={"en":{"HIGH":"High fog risk near {location}. Drive slowly and use low-beam headlights.","SEVERE":"Severe fog risk near {location}. Avoid travel if possible."},"hi":{"HIGH":"{location} के पास कोहरे का उच्च जोखिम है। धीरे चलें।","SEVERE":"{location} के पास घने कोहरे का गंभीर जोखिम है। संभव हो तो यात्रा टालें।"},"ta":{"HIGH":"{location} அருகே அதிக மூடுபனி அபாயம் உள்ளது. மெதுவாகச் செல்லவும்.","SEVERE":"{location} அருகே கடுமையான மூடுபனி அபாயம் உள்ளது. முடிந்தால் பயணத்தைத் தவிர்க்கவும்."}}
def translate_alert(severity,location,language="en"):
    lang=language.lower(); used=lang if lang in TEMPLATES else "en"; template=TEMPLATES[used].get(severity.upper())
    if not template: raise ValueError("Only HIGH and SEVERE templates are supported")
    return {"language":used,"text":template.format(location=location),"template_based":True}
def handler(event,context):
    import json
    return {"statusCode":200,"body":json.dumps(translate_alert(event["severity"],event["location"],event.get("language","en")),ensure_ascii=False)}
