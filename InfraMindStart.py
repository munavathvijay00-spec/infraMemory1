import os, time, secrets, base64, getpass
from pathlib import Path
import subprocess,sys,socket,webbrowser,threading
os.chdir(Path(__file__).resolve().parent)
if __name__=="__main__":
    import httpx
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1",5190))==0:
            webbrowser.open("http://127.0.0.1:5190/")
            sys.exit("Port 5190 is occupied. Check the existing server.")
    subprocess.run(["docker","compose","up","-d","--no-recreate","uptime-kuma","backend"],check=True)
    for attempt in range(50):
        try:
            r=httpx.get("http://127.0.0.1:8100/statistics",timeout=2,trust_env=False)
            if r.is_success and "total_events" in r.json():break
        except (httpx.HTTPError,ValueError):pass
        time.sleep(1)
    else:sys.exit("Backend unavailable. Run docker compose logs --tail 30 backend")

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, Response
from fastapi.middleware.trustedhost import TrustedHostMiddleware
import InfraMindLab as lab
from backend import dashboard as desk

os.umask(0o077)
lab.init()
app = FastAPI(openapi_url=None)
lab.PAGE = lab.PAGE.replace("fetch(path,", "fetch('/lab'+path,").replace("http://127.0.0.1:5174","/")
assert "fetch('/lab'+path," in lab.PAGE
app.mount("/lab", lab.app)
cache = {}
original = desk.backend

async def cached(path, payload=None):
    if payload is not None or not path.startswith("/analysis/"):
        return await original(path,payload)
    key = (path,lab.DB.stat().st_mtime_ns,lab.LAB.stat().st_mtime_ns)
    if key in cache and time.monotonic()-cache[key][0]<30:
        return cache[key][1]
    result = await original(path)
    if len(cache)>=32: cache.clear()
    cache[key]=(time.monotonic(),result)
    return result

desk.backend = cached

@app.get("/favicon.ico")
def icon():
    return Response(status_code=204)

@app.get("/metrics/{mid}")
def metrics(mid:int):
    rows=[r for r in lab.timeline() if str(r["monitor_id"])==str(mid)]
    if not rows: return {"summary":"No recorded transitions"}
    rows=[r for r in rows if lab.scope(r)==lab.scope(rows[0])]
    start=None
    durations=[]
    for r in sorted(rows,key=lambda x:lab.stamp(x["event_time"])):
        t=lab.stamp(r["event_time"])
        if r["state"]=="DOWN" and start is None:
            start=t
        elif r["state"]=="UP" and start is not None and t>start:
            durations.append((t-start).total_seconds())
            start=None
    mean=f"{sum(durations)/len(durations):.3f} s" if durations else "—"
    return {"summary":f"Completed outages: {len(durations)} · Mean recovery: {mean} · Open outage: {'Yes' if start else 'No'}"}

@app.get("/")
def home():
    page=Path("frontend/index.html").read_text()
    page=page.replace("<aside>",'<aside><a href="/lab/">✦ Memory Lab</a>',1)
    page=page.replace('<section id="activity">','<section><h2>Recovery overview</h2><p id="mttr"></p><small>Selected service · latest 2,000 transitions across monitors</small></section><section id="activity">')
    page=page.replace("</body>",'''<script>
    async function recovery(){
      const id=document.getElementById('service').value
      if(!id)return
      try{
        const r=await fetch('/metrics/'+encodeURIComponent(id))
        if(!r.ok)throw Error()
        const x=await r.json()
        if(document.getElementById('service').value===id)
          document.getElementById('mttr').textContent=x.summary
      }catch{document.getElementById('mttr').textContent='Metrics unavailable'}
    }
    document.getElementById('service').addEventListener('change',recovery)
    setTimeout(recovery,800);setInterval(recovery,15000)
    </script></body>''')
    return HTMLResponse(page)

app.mount("/",desk.app)
password=secrets.token_urlsafe(15)
auth="Basic "+base64.b64encode(("vijay:"+password).encode()).decode()

@app.middleware("http")
async def login(request,next_call):
    if not secrets.compare_digest(request.headers.get("authorization","").encode(),auth.encode()):
        return Response(status_code=401,headers={"WWW-Authenticate":'Basic realm="InfraMind"'})
    response=await next_call(request)
    response.headers["Cache-Control"]="no-store"
    return response

app.add_middleware(TrustedHostMiddleware,allowed_hosts=["localhost","127.0.0.1"])
if __name__=="__main__":
    import uvicorn
    print("Username: vijay. Choose a temporary dashboard password for this run.")
    password=getpass.getpass("Password (12+ ASCII characters): ")
    if len(password)<12 or not password.isascii() or password!=getpass.getpass("Repeat password: "):
        sys.exit("Passwords must match and have at least 12 ASCII characters. Run again.")
    auth="Basic "+base64.b64encode(("vijay:"+password).encode()).decode()
    threading.Timer(1,lambda:webbrowser.open("http://127.0.0.1:5190/")).start()
    uvicorn.run(app,host="127.0.0.1",port=5190,access_log=False)
