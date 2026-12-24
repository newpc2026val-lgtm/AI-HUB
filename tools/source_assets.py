"""Generate source-only development icons and exact catalog envelopes. No network or external modules."""
from pathlib import Path
import hashlib, io, json, math, struct, sys, zipfile, zlib, re
ROOT=Path(__file__).resolve().parents[1]
SIZE=256

def write_new(path,data):
    if path.is_symlink(): raise ValueError("refused link")
    if path.exists():
        if path.read_bytes()!=data: raise ValueError("refusing replacement: "+path.name)
        return
    with path.open("xb") as out:out.write(data)

def rounded(x,y,left,top,right,bottom,r):
    qx=abs(x-(left+right)/2)-(right-left)/2+r
    qy=abs(y-(top+bottom)/2)-(bottom-top)/2+r
    return math.hypot(max(qx,0),max(qy,0))+min(max(qx,qy),0)-r

def cover(d):return max(0.,min(1.,0.5-d))
def mix(a,b,k):return tuple(round(v+(w-v)*k) for v,w in zip(a,b))
def chunk(t,d):return struct.pack(">I",len(d))+t+d+struct.pack(">I",zlib.crc32(t+d)&0xffffffff)
def icon():
    # The source mark is an original geometric H: two upright rounded bars
    # and a shorter bridge. No private bitmap or encoded image is embedded.
    rows=bytearray()
    for iy in range(SIZE):
        rows.append(0)
        for ix in range(SIZE):
            x,y=ix+.5,iy+.5
            bg=rounded(x,y,7,7,249,249,54)
            edge=cover(bg)
            shade=1-min(1,math.hypot(x-64,y-36)/280)
            base=mix((27,30,47),(65,73,104),shade)
            base=mix(base,(139,150,185),cover(abs(bg+1.25)-.85)*.65)
            strokes=min(rounded(x,y,61,60,92,196,15.5),rounded(x,y,164,60,195,196,15.5),
                        rounded(x,y,78,111,180,142,15.5))
            mark=mix((100,174,255),(193,227,255),1-iy/SIZE)
            rgb=mix(base,mark,cover(strokes)); rows.extend((*rgb,round(255*edge)))
    png=b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",SIZE,SIZE,8,6,0,0,0))+chunk(b"IDAT",zlib.compress(bytes(rows),9))+chunk(b"IEND",b"")
    ico=struct.pack("<3H4B2H2I",0,1,1,0,0,0,0,1,32,len(png),22)+png
    return png,ico

def catalog(root):
    c=root/"catalog"
    for i,pin in enumerate(json.loads((c/"index.json").read_bytes())):
        if set(pin)=={"size","sha256","version"}: src=c/("demo-"+str(i+1)+".json"); file="pulse-"+str(i)+".zip"
        else:
            file=pin["file"]
            if not re.fullmatch(r"[a-z0-9-]+-\d+\.\d+\.\d+\.zip",file):raise ValueError("invalid catalog filename")
            src=c/(file[:-4]+".json")
        raw=src.read_bytes()
        if len(raw)>65536:raise ValueError("manifest too large")
        with io.BytesIO() as b:
            with zipfile.ZipFile(b,"w") as z:z.writestr(zipfile.ZipInfo("module.json"),raw)
            package=b.getvalue()
        if len(package)!=pin["size"] or hashlib.sha256(package).hexdigest()!=pin["sha256"]:
            raise ValueError("generated catalog differs from index: "+file)
        write_new(c/file,package)

if __name__=="__main__":
    p,i=icon()
    write_new(ROOT/"core/app-icon.png",p)
    write_new(ROOT/"desktop/hub.ico",i)
    catalog(ROOT)
    print("Generated development icon and exact catalog packages from readable source.")
