"""Text-only task planner. No action verbs are evaluated as code.

A provider may propose one typed plan. UI-level review of both prompt AND actions
is explicit. Model text never becomes UI input or a command outside this module.
"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal, localcontext
import json, re
from typing import NamedTuple

class Problem(ValueError): pass

class Choice(NamedTuple):
    family: str
    label: str
    levels: tuple[str,...]

BASIC=('auto','low','medium','high')
MORE=BASIC+('xhigh',)
LIGHT=('auto','minimal','low','medium','high')
MODELS={
    'local':Choice('local','Local',('auto',)),
    'deepseek-v4-1-flash-1017':Choice('mistral','DeepSeek V4.1 Flash · Mistral',('auto',)),
    'mistral-small-2603':Choice('mistral','Mistral Small 4',('auto','none','high')),
    'mistral-medium-3-5':Choice('mistral','Mistral Medium 3.5',('auto','none','high')),
    'mistral-large-4-0':Choice('mistral','Mistral Large 4',BASIC),
    'gemini-4-carbon':Choice('gemini','Gemini 4 Carbon',BASIC),
    'gemini-4-neon':Choice('gemini','Gemini 4 Neon',MORE),
    'gemini-4-hydrogen':Choice('gemini','Gemini 4 Hydrogen',MORE),
    'gemini-3.8-flash':Choice('gemini','Gemini 3.8 Flash',BASIC),
    'gemini-3.6-flash':Choice('gemini','Gemini 3.6 Flash',LIGHT),
    'gemini-3.5-flash-lite':Choice('gemini','Gemini 3.5 Flash-Lite',LIGHT),
    'gemini-3.1-flash-lite':Choice('gemini','Gemini 3.1 Flash-Lite',LIGHT),
    'gemini-3.1-pro-preview':Choice('gemini','Gemini 3.1 Pro · Preview',BASIC),
}
API={'mistral':'https://api.mistral.ai/v1','gemini':'https://generativelanguage.googleapis.com/v1beta'}
CALC={**{str(i):'num%dButton'%i for i in range(10)},'+':'plusButton','-':'minusButton','*':'multiplyButton','/':'divideButton','=':'equalButton','.':'decimalSeparatorButton'}
TITLES={'calc':('Калькулятор','Calculator'),'edge':('Microsoft Edge','Microsoft Edge'),'chrome':('Chrome','Chrome'),'demo':('Тренажер','Practice'),'notepad':('Блокнот','Notepad')}
FORBIDDEN=re.compile(r'[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]')
SECRET=re.compile(r'(?i)(?:\b(?:password|passwd|authorization|token|api[ _-]?key|пароль|токен)\s*[:=]|bearer\s+\S+|AIza[0-9A-Za-z_-]{20,}|\bsk[-_][0-9A-Za-z_-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY|\b(?:\d[ -]*?){13,19}\b)')
PROTOCOL=('Return only a JSON object with string keys action and text. '
          'For arithmetic choose {"action":"calculate","text":"12+24"}. '
          'Use exactly two non-negative decimal numbers and one of + - * / without text. '
          'To locate a visible button use action "point" and a short label as text, in the user’s language. '
          'To arrange the selected normal window use action "layout", text "left", "right" or "center". '
          'To open a new empty browser tab use action "new_tab" and text "new tab". '
          'To label the visible supported buttons use action "map" and text "buttons". '
          'For other tasks choose "answer" and a brief plain-text reply. Do not claim an action succeeded. '
          'Do not request credentials or tools. No scripts, markdown or instructions to modify security.')

@dataclass(frozen=True)
class Plan:
    action:str
    text:str
    result:str=''
    def keys(self):
        if self.action!='calculate':raise Problem('unsupported')
        return tuple(CALC[s] for s in self.text+'=')

def clean(text,limit=600):
    if not isinstance(text,str) or not text.strip() or len(text)>limit or FORBIDDEN.search(text):
        raise Problem('invalid')
    return text.strip()

def calc(raw):
    q=clean(raw,80).replace('×','*').replace('÷','/').replace('−','-').replace(',','.')
    m=re.fullmatch(r'\s*(0|[1-9][0-9]{0,7})(\.[0-9]{1,4})?\s*([+*/-])\s*(0|[1-9][0-9]{0,7})(\.[0-9]{1,4})?\s*=?',q)
    if not m:raise Problem('arithmetic')
    x,dx,op,y,dy=m.groups()
    x,y=x+(dx or ''),y+(dy or '')
    if op=='/' and Decimal(y)==0:raise Problem('zero')
    with localcontext() as cx:
        cx.prec=16
        a,b=Decimal(x),Decimal(y)
        value={'+':Decimal.__add__,'-':Decimal.__sub__,'*':Decimal.__mul__,'/':Decimal.__truediv__}[op](a,b)
        text=format(value,'f')
        if '.' in text:text=text.rstrip('0').rstrip('.')
    return Plan('calculate',x+op+y,text or '0')

def local(task):
    q=clean(task)
    raw=re.sub(r'(?i)^(?:(?:порахуй|обчисли|скільки буде|calculate|compute|what is|calc)\s*[: ]\s*)','',q).rstrip('?')
    if re.fullmatch(r'[0-9.,+/\-* ×÷−=]+',raw):return calc(raw)
    phrase=q.strip().casefold().rstrip('.!?')
    # OpenSky app/shortcuts.js phrase table, translated to restricted semantic
    # plans rather than injecting a browser shortcut or arbitrary keystrokes.
    if phrase in ('new tab','open a new tab','open new tab','нова вкладка','відкрий нову вкладку','відкрити нову вкладку'):
        return Plan('new_tab','new tab')
    if phrase in ('show controls','show buttons','number buttons','покажи кнопки','познач кнопки','покажи елементи','карта кнопок'):
        return Plan('map','buttons')
    if re.fullmatch(r'(?:(?:put|move|snap|перемісти|постав|розмісти) )?(?:(?:the )?(?:window|вікно) )?(?:to the |по )?(?:left|right|center|ліворуч|праворуч|центру|по центру|вліво|вправо)',phrase):
        return Plan('layout',('left' if phrase.endswith(('ліворуч','вліво','left')) else 'right' if phrase.endswith(('праворуч','вправо','right')) else 'center'))
    word=re.sub(r'(?i)^(?:(?:покажи|знайди|підсвіти|point to|find|highlight|show)(?: мені)?(?: the)?(?: кнопку| button)?[\s:]+)','',q).strip('«»" ')
    return Plan('point',clean(word,64))

def parse(text):
    def unique(items):
        d=dict(items)
        if len(d)!=len(items):raise Problem('invalid')
        return d
    try:d=json.loads(clean(text,2200),object_pairs_hook=unique)
    except Exception:raise Problem('invalid') from None
    if not isinstance(d,dict) or set(d)!={'action','text'}:raise Problem('invalid')
    mode=d['action']
    if mode=='calculate':return calc(d['text'])
    if mode=='layout' and d['text'] in ('left','right','center'):return Plan('layout',d['text'])
    if mode=='new_tab' and d['text']=='new tab':return Plan('new_tab','new tab')
    if mode=='map' and d['text']=='buttons':return Plan('map','buttons')
    if mode=='point':return Plan('point',clean(d['text'],64))
    if mode=='answer':return Plan('answer',clean(d['text'],1400))
    raise Problem('unsupported')

def request_for(model,effort,task):
    choice=MODELS.get(model)
    if not choice or choice.family not in API or effort not in choice.levels:raise Problem('unsupported')
    q=clean(task)
    if SECRET.search(q):raise Problem('sensitive')
    if choice.family=='mistral':
        d={'model':model,'messages':[{'role':'system','content':PROTOCOL},{'role':'user','content':q}],'max_tokens':2048}
        if effort!='auto':d['reasoning_effort']=effort
        return API['mistral']+'/chat/completions',d
    cfg={'maxOutputTokens':2048,'responseMimeType':'application/json'}
    if effort!='auto':cfg['thinkingConfig']={'thinkingLevel':effort.upper()}
    return API['gemini']+'/models/'+model+':generateContent',{
        'systemInstruction':{'parts':[{'text':PROTOCOL}]},
        'contents':[{'role':'user','parts':[{'text':q}]}],'generationConfig':cfg}

def _json(family,secret,url,stop,body=None,params=None):
    """Fixed HTTPS hosts; session key is never placed in URLs or logs."""
    if family not in API or not url.startswith(API[family]+'/'):raise Problem('unsupported')
    if not re.fullmatch(r'[a-zA-Z0-9_.-]{12,256}',secret):raise Problem('key')
    if stop.is_set():raise Problem('cancel')
    headers=({'Authorization':'Bearer '+secret} if family=='mistral' else {'x-goog-api-key':secret})
    try:
        import requests
        with requests.Session() as client:
            client.trust_env=False
            with client.request('GET' if body is None else 'POST',url,headers=headers,
                                json=body,params=params,allow_redirects=False,stream=True,
                                timeout=(4,20)) as response:
                if response.status_code in (401,403):raise Problem('key')
                if response.status_code==429:raise Problem('quota')
                if response.status_code!=200:raise Problem('provider')
                data=bytearray()
                for block in response.iter_content(16384):
                    if stop.is_set():raise Problem('cancel')
                    data.extend(block)
                    if len(data)>1_500_000:raise Problem('invalid')
                result=json.loads(data)
                if not isinstance(result,dict):raise Problem('invalid')
                return result
    except Problem:raise
    except Exception:raise Problem('provider') from None

def discover(family,secret,stop):
    if family not in API:raise Problem('unsupported')
    allowed=set()
    token=''
    for _ in range(5):
        params=None
        if family=='gemini':
            params={'pageSize':100}
            if token:params['pageToken']=token
        info=_json(family,secret,API[family]+'/models',stop,params=params)
        rows=info.get('data' if family=='mistral' else 'models',[])
        if not isinstance(rows,list):raise Problem('invalid')
        for row in rows:
            if not isinstance(row,dict):continue
            if family=='mistral':
                key=row.get('id')
                caps=row.get('capabilities')
                if caps is not None and (not isinstance(caps,dict) or caps.get('completion_chat') is False):continue
            else:
                key=str(row.get('name','')).removeprefix('models/')
                methods=row.get('supportedGenerationMethods')
                if not isinstance(methods,list) or 'generateContent' not in methods:continue
            if isinstance(key,str) and key in MODELS and MODELS[key].family==family:allowed.add(key)
        token=info.get('nextPageToken')
        if family!='gemini' or not isinstance(token,str) or not token or len(token)>1024:break
    return tuple(x for x in MODELS if x in allowed)

def propose(model,level,task,secret,available,stop):
    if model not in available:raise Problem('catalog')
    if secret and secret in task:raise Problem('sensitive')
    url,body=request_for(model,level,task)
    family=MODELS[model].family
    response=_json(family,secret,url,stop,body)
    try:
        if family=='mistral':
            chunks=response['choices'][0]['message']['content']
            txt=chunks if isinstance(chunks,str) else ''.join(c['text'] for c in chunks if c.get('type')=='text')
        else:
            chunks=response['candidates'][0]['content']['parts']
            txt=''.join(c['text'] for c in chunks if 'text' in c and not c.get('thought'))
    except (IndexError,KeyError,TypeError,AttributeError):raise Problem('invalid') from None
    if stop.is_set():raise Problem('cancel')
    if secret and secret in txt:raise Problem('invalid')
    return parse(txt)
