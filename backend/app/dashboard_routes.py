"""Dashboard endpoints. Demo data is labelled and never represented as live observation."""
from datetime import datetime,timezone
from typing import Optional
from fastapi import APIRouter,Query
from pydantic import BaseModel,EmailStr,Field
router=APIRouter(tags=["dashboard"])
def now(): return datetime.now(timezone.utc).isoformat()
ZONES=[{"cell_id":"DEMO-NCR-001","name":"North Delhi","latitude":28.7041,"longitude":77.1025,"risk_score":82,"risk_level":"HIGH"},{"cell_id":"DEMO-NCR-002","name":"Central Delhi","latitude":28.6139,"longitude":77.209,"risk_score":58,"risk_level":"MODERATE"},{"cell_id":"DEMO-NCR-003","name":"Gurugram","latitude":28.4595,"longitude":77.0266,"risk_score":31,"risk_level":"LOW"}]
@router.get("/grid")
def grid(): return {"type":"FeatureCollection","features":[],"source":"demo_placeholder","is_demo":True,"message":"Connect the verified India grid feed to publish GeoJSON features."}
@router.get("/risk")
def risk(level:Optional[str]=None,limit:int=Query(100,ge=1,le=1000)):
    rows=ZONES if not level else [z for z in ZONES if z["risk_level"].lower()==level.lower()]
    return {"status":"ok","is_demo":True,"generated_at":now(),"count":len(rows[:limit]),"zones":rows[:limit]}
@router.get("/forecast")
def forecast(hours:int=Query(24,ge=1,le=72)): return {"status":"not_configured","is_demo":False,"generated_at":now(),"hours_requested":hours,"forecast":[],"message":"No verified fog forecast feed or trained fog model is configured."}
@router.get("/alerts")
def alerts(severity:Optional[str]=None,limit:int=Query(50,ge=1,le=200)):
    rows=[{"id":"DEMO-ALERT-001","severity":"High","location":"North Delhi (demo)","timestamp":now(),"message":"Illustrative high-risk zone. Not a live warning.","is_demo":True}]
    if severity: rows=[x for x in rows if x["severity"].lower()==severity.lower()]
    return {"status":"ok","is_demo":True,"count":len(rows[:limit]),"alerts":rows[:limit]}
class Subscription(BaseModel):
    email:EmailStr
    location:Optional[str]=Field(None,max_length=160)
    channels:list[str]=Field(default_factory=lambda:["email"])
@router.post("/subscribe")
def subscribe(payload:Subscription): return {"status":"accepted_for_demo","stored":False,"notification_sent":False,"email":payload.email,"message":"Validation succeeded; configure persistent storage and SES/SNS before delivery."}
class Point(BaseModel):
    latitude:float=Field(ge=-90,le=90)
    longitude:float=Field(ge=-180,le=180)
class RouteRequest(BaseModel):
    coordinates:list[Point]=Field(min_length=2,max_length=500)
@router.post("/score-route")
def score_route(payload:RouteRequest): return {"status":"not_configured","is_demo":True,"risk_score":None,"risk_level":"UNKNOWN","points_received":len(payload.coordinates),"message":"A verified geospatial forecast service is required before route scoring."}
