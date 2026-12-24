"""One fixed HTTPS origin and schema. Never pass IDs, credentials in URLs or routing directives."""
import math
from .providers import Closed,MODELS,post
from .policy import eligible,PROFILES
def score(model,profile,text,key,send=post):
    if not key or model not in MODELS or profile not in PROFILES or not eligible(text):raise Closed("ineligible")
    result=send("https://generativelanguage.googleapis.com/v1beta/decisions",{"x-goog-api-key":key},{"model":model,"input":text,"questions":{"violation":{"type":"noul","instructions":PROFILES[profile]}}})
    try:
        ans=result["answers"];r=ans["violation"];p=r["noul"];c=r["confidence"]
        if set(ans)!={"violation"} or set(r)!={"type","noul","confidence"} or r["type"]!="noul" or any(type(z) not in (float,int) or not math.isfinite(z) or not 0<=z<=1 for z in (p,c)) or abs(c-max(p,1-p))>.011:raise ValueError()
        return ("violation" if p>=.97 else "allow" if p<=.03 else "review")
    except (KeyError,TypeError,ValueError,IndexError):raise Closed("invalid-decision") from None
