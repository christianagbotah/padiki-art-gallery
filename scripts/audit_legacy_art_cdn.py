"""Compare every recognised historical WordPress artwork on CDN and VPS origin.

A mismatch flags an old edge-cached art copy; requires Cloudflare zone purge.
Never examines personal/gallery/story photographs.
"""
import hashlib,json,subprocess
from pathlib import Path
from urllib.parse import quote
ROOT=Path("/home/lightworld/webapps/padiki-wagtail/var/legacy")
paths=set()
for name in ("products","artworks"):
    for row in json.loads((ROOT / (name+".json")).read_text()):
        if row.get("image"):
            paths.add(row["image"])
changed=missing=matched=0
for rel in sorted(paths):
    path="/wp-content/uploads/"+quote(rel,safe="/")
    public="https://padikiartgallery.com"+path
    outputs=[]
    statuses=[]
    for origin in (False,True):
        cmd=["curl","-k","-sS","-L","--max-time","16","-o","-", "-w", "\n%{http_code}", public]
        if origin:
            cmd[1:1]=["--resolve","padikiartgallery.com:443:163.245.212.15"]
        try:
            p=subprocess.run(cmd, capture_output=True, timeout=20)
            body,_,status=p.stdout.rpartition(b"\n")
            outputs.append(hashlib.sha256(body).hexdigest())
            statuses.append(status.decode(errors="replace").strip())
        except (subprocess.TimeoutExpired,OSError):
            outputs.append(None);statuses.append("timeout")
    if statuses!=["200","200"]:
        missing+=1
        print("UNCHECKED",rel,"status",statuses)
    elif outputs[0] == outputs[1]:
        matched+=1
    else:
        changed+=1
        print("CDN-STALE",rel)
print(f"Compared legacy artwork assets: {matched} matched, {changed} stale, {missing} unavailable")
raise SystemExit(2 if changed else 0)
