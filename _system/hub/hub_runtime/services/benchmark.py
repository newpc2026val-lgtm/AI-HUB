"""Local number-only benchmark export. Never sends a prompt or an answer."""
from datetime import datetime, timezone
import os
import re
import secrets
from hub_storage import checked, folder, plain, valid_root

MIN_COUNT, MAX_COUNT = 292, 332
MAX_REQUEST = 14000
SEQ=re.compile(r"[1-9][0-9]{0,2}(?:[,\s]+[1-9][0-9]{0,2})*", re.ASCII)
SPLIT=re.compile(r"[,\s]+", re.ASCII)

def validated(body):
    if not isinstance(body, dict) or set(body)!={"counts","answers"}:
        raise ValueError("Invalid benchmark format")
    counts,answers=body["counts"],body["answers"]
    if not isinstance(counts,list) or not isinstance(answers,list) or len(counts)!=3 or len(answers)!=3:
        raise ValueError("Three benchmark blocks required")
    if any(type(k) is not int or not MIN_COUNT<=k<=MAX_COUNT for k in counts) or len(set(counts))!=3:
        raise ValueError("Invalid benchmark counts")
    out=[]
    for i,(count,answer) in enumerate(zip(counts,answers),1):
        if not isinstance(answer,str) or len(answer)>3000 or not SEQ.fullmatch(answer.strip()):
            raise ValueError(f"Block {i}: enter only comma/space-separated integers")
        nums=[int(x) for x in SPLIT.split(answer.strip())]
        if len(nums)!=count or any(n>355 for n in nums):
            raise ValueError(f"Block {i}: expected {count} integers from 1–355")
        out.append(", ".join(map(str,nums))+"\n")
    return out

def save_answers(root,payload):
    clean=validated(payload)
    root=valid_root(root)
    lane=folder(checked(root,"Agents/tests/model-checks"))
    ident=datetime.now(timezone.utc).strftime("round-%Y%m%d-%H%M%S-")+secrets.token_hex(5)
    ordinary=checked(root,str(lane.relative_to(root)/ident))
    ordinary.mkdir(mode=0o700,exist_ok=False)
    plain(ordinary)
    written=[]
    try:
        for i,body in enumerate(clean,1):
            f=checked(root,str(ordinary.relative_to(root)/(f"{i:02d}.txt")))
            with f.open("x",encoding="ascii",newline="\n") as stream:
                written.append(f)
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
    except BaseException:
        for f in written:
            target=checked(root,str(f.relative_to(root)))
            if target.is_file():
                target.unlink()
        ordinary.rmdir()
        raise
    return {"folder":ordinary.relative_to(root).as_posix(),"files":["01.txt","02.txt","03.txt"]}

def vision_pairs(root, directories, image_suffixes):
    """Owner-added samples win. Legacy test inputs remain readable as fixtures."""
    root=valid_root(root)
    seen=set()
    for source,rel in directories:
        try:
            base=checked(root,rel)
            if not base.is_dir():
                continue
            entries=sorted(base.iterdir(),key=lambda f:f.name.casefold())
        except (RuntimeError,OSError):
            continue
        for file in entries[:1000]:
            stem=file.stem
            if file.suffix.lower() not in image_suffixes or stem.casefold() in seen:
                continue
            try:
                pic=checked(root,str(file.relative_to(root)))
                txt=checked(root,str((base/(stem+".txt")).relative_to(root)))
                if not (pic.is_file() and txt.is_file() and 0<txt.stat().st_size<=4_000_000 and 0<pic.stat().st_size<=50_000_000):
                    continue
                yield {"name":stem,"image":str(pic),"desc":str(txt),"source":source}
                seen.add(stem.casefold())
            except (RuntimeError,OSError):
                continue
