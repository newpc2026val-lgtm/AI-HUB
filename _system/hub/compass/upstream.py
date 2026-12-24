"""Selected upstream ports; original paths & complete licenses: .notices.
Translated for Python/Qt, local snapshot IDs, restricted scope. Dec 2026.
OpenSky MIT, Copyright (c) 2026 Saad Kamal and Opensky contributors.
agent-desktop by vercel-labs, Apache License 2.0.
"""
from dataclasses import dataclass
from math import ceil, hypot
import re, secrets
from .engine import Problem

# opensky/app/bar-bounds.js, BarBounds.place: translate to the bottom anchor
# of the chosen Qt screen, preserve the anchor when the panel size changes.
class BarBounds:
    def __init__(self):self.last=None
    def place(self, area, current, height, expanded=False):
        ax,ay,aw,ah=area
        width=min(aw,792 if expanded else 692)
        height=min(ah,670,max(62,ceil(height)))
        if not current or self.last is None:
            self.center=ax+aw/2
            self.bottom=ay+ah-24
        elif current[:2]!=self.last[:2]:
            x,y,w,h=current
            self.center=x+w/2
            self.bottom=y+h
        x=max(ax,min(round(self.center-width/2),ax+aw-width))
        y=max(ay,min(self.bottom-height,ay+ah-height))
        self.last=x,y,width,height
        return self.last

# opensky/app/input-guard.js: the original fixed-baseline drag guard, not
# incremental motion. Never move the physical pointer. Used by layout preview.
def moved(expected,current,mode='standard'):
    return hypot(expected[0]-current[0],expected[1]-current[1])>{'sensitive':5,'standard':10,'controller':16}.get(mode,10)

# opensky/app/pointing.js matchLabel: adapted for high-confidence accessibility
# labels instead of OCR. Unicode labels and bilingual UI synonyms are supported.
def match_label(rows,wanted):
    def clean(s):return re.sub(r'[^\w]+',' ',s.casefold()).strip()
    full=clean(wanted).removeprefix('the ')
    name=re.sub(r' (button|tab|link)$','',full)
    if len(name)<2 and not (len(name)==1 and name.isdigit()):return None
    aliases=({'назад','back'},{'вперед','forward'},{'new tab','нова вкладка'},{'reload','refresh','оновити','перезавантажити'},{'settings','параметри','налаштування'})
    names={full,name}
    for terms in aliases:
        if name in terms or full in terms:names.update(terms)
    matches=[r for r in rows if clean(r.label) in names]
    return matches[0] if len(matches)==1 else None

# vercel-labs/agent-desktop crates/core/src/refs/ref_token.rs.
# This session uses 12 random hex digits instead of CLI snapshot IDs.
def qualify_ref_id(snapshot,local):
    value=f"@{snapshot}:{local.removeprefix('@')}"
    resolve_ref_target(value)
    return value
def resolve_ref_target(value):
    m=re.fullmatch(r'@(s[0-9a-f]{12}):e([0-9]{1,10})',value) if isinstance(value,str) else None
    if not m or not 0<int(m[2])<=4294967295:raise Problem('stale')
    return m[1],'@e'+m[2]

# vercel-labs/agent-desktop crates/core/src/refs/ref_tree_index.rs.
class TreeIndex:
    def __init__(self,children,roots):
        n=len(children);self.parents=[None]*n;self.tin=[0]*n;self.tout=[0]*n;self.order=[]
        for i,kids in enumerate(children):
            for child in kids:
                if 0<=child<n:self.parents[child]=i
        time=0
        for start in (*roots,*range(n)):
            if not 0<=start<n or self.tin[start]:continue
            stack=[(start,False)]
            while stack:
                node,exiting=stack.pop()
                if exiting:
                    self.tout[node]=time;continue
                if self.tin[node]:continue
                time+=1;self.tin[node]=time;self.order.append(node)
                stack.append((node,True))
                for child in reversed(children[node]):
                    if 0<=child<n and not self.tin[child]:stack.append((child,False))
    def inside(self,node,scope):
        return 0<=node<len(self.tin) and 0<=scope<len(self.tin) and self.tin[scope]<=self.tin[node]<=self.tout[scope]

class Snapshot:
    """Live, window-qualified capability list, never writable by a web route."""
    def __init__(self,target,controls):
        self.target=target;self.sid='s'+secrets.token_hex(6)
        groups={};kids=[[]];rows={}
        for control in controls:
            parent=0
            for item in getattr(control,'branch',()):
                if (parent,item) not in groups:
                    groups[parent,item]=len(kids);kids[parent].append(len(kids));kids.append([])
                parent=groups[parent,item]
            rows[len(kids)]=control;kids[parent].append(len(kids));kids.append([])
        self.index=TreeIndex(kids,[0])
        self.nodes=[n for n in self.index.order if n in rows and self.index.inside(n,0)]
        self.refs={qualify_ref_id(self.sid,'@e'+str(i+1)):rows[n] for i,n in enumerate(self.nodes)}
    def resolve(self,token,target,live):
        if target!=self.target or resolve_ref_target(token)[0]!=self.sid:raise Problem('stale')
        ref=self.refs.get(token)
        if ref is None or sum(v==ref for v in live)!=1:raise Problem('stale')
        return ref
