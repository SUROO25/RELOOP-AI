import os, re, uuid, secrets, pathlib, bcrypt, psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from fastapi import FastAPI, Header, HTTPException, Depends
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from .ai import llm, understand, CATS

app=FastAPI(title="ReLoop AI")
DB=os.getenv("DATABASE_URL","postgresql://postgres:reloop@db/reloop")
def db(): return psycopg.connect(DB,row_factory=dict_row)
def fail(msg,code=400): raise HTTPException(code,msg)
def note(c,uid,msg): c.execute("INSERT INTO notifications(user_id,message) VALUES(%s,%s)",(uid,msg))

def user(authorization:str=Header("")):
    with db() as c: u=c.execute("SELECT id,name FROM users WHERE token=%s",(authorization,)).fetchone()
    return u or fail("Please log in",401)

class Login(BaseModel): email:str; password:str=Field(min_length=8,max_length=72); name:str=""
class Listing(BaseModel):
    title:str; category:str; quantity:int=Field(gt=0); condition:str="Good"; location:str; sharing:str="Free"
class Need(BaseModel): text:str; location:str
class Req(BaseModel): need_id:int; resource_id:int; quantity:int=Field(gt=0)

@app.get("/")
def home(): return FileResponse(pathlib.Path(__file__).resolve().parent.parent/"static"/"index.html")

@app.post("/register")
def register(x:Login):
    h=bcrypt.hashpw(x.password.encode(),bcrypt.gensalt()).decode(); t=secrets.token_urlsafe(32)
    try:
        with db() as c: c.execute("INSERT INTO users(name,email,pw,token) VALUES(%s,%s,%s,%s)",(x.name,x.email,h,t))
    except psycopg.errors.UniqueViolation: fail("Email already registered")
    return {"token":t}

@app.post("/login")
def login(x:Login):
    with db() as c:
        u=c.execute("SELECT * FROM users WHERE email=%s",(x.email,)).fetchone()
        if not u or not bcrypt.checkpw(x.password.encode(),u["pw"].encode()): fail("Wrong email or password",401)
        t=secrets.token_urlsafe(32); c.execute("UPDATE users SET token=%s WHERE id=%s",(t,u["id"]))
    return {"token":t}

@app.post("/resources")
def add(x:Listing,u=Depends(user)):
    if x.category not in CATS or x.sharing not in("Free","Donation","Paid"): fail("Invalid category or sharing type")
    with db() as c:
        return c.execute("INSERT INTO resources(owner_id,title,category,quantity,condition,location,sharing) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING *",
          (u["id"],x.title,x.category,x.quantity,x.condition,x.location,x.sharing)).fetchone()

def words(s): return {w.rstrip("s") for w in re.findall(r"\w+",s.lower())}
def score(n,r):
    a,b=words(n["item"]),words(r["title"])
    return round(30*(n["category"]==r["category"])+25*len(a&b)/max(len(a),1)+15*(n["location"].lower()==r["location"].lower())
      +15*min(r["quantity"]/n["quantity"],1)+10*(r["condition"] in("New","Very Good","Good"))+5*(r["quantity"]>0))

def pool(matches,wanted):
    """Unique feature 1: combine several owners to fill one need."""
    plan=[]
    for m in matches:
        if wanted<=0: break
        take=min(m["quantity"],wanted); wanted-=take
        plan.append({"resource_id":m["id"],"title":m["title"],"take":take})
    return {"plan":plan,"unfilled":wanted}

def retrieve(q):
    # keyword retrieval; swap for pgvector similarity once an embedding provider is verified
    with db() as c:
        return c.execute("""SELECT source,body FROM chunks, to_tsquery('english',%s) t
          WHERE to_tsvector('english',body)@@t ORDER BY ts_rank(to_tsvector('english',body),t) DESC LIMIT 3""",
          (" | ".join(re.findall(r"\w+",q)) or "none",)).fetchall()

ROOT=pathlib.Path(__file__).resolve().parent.parent

def setup():
    """Create missing tables and load the knowledge files."""
    sql=(ROOT/"schema.sql").read_text().replace("CREATE EXTENSION vector;","").replace(", embedding vector","")
    with db() as c:
        c.execute("SELECT pg_advisory_xact_lock(1)")
        c.execute(sql.replace("CREATE TABLE ","CREATE TABLE IF NOT EXISTS "))
        c.execute("DELETE FROM chunks")
        for f in (ROOT/"knowledge").glob("*.md"):
            for part in f.read_text().split("\n\n"):
                c.execute("INSERT INTO chunks(source,body) VALUES(%s,%s)",(f.name,part.strip()))

@app.on_event("startup")
def startup():
    try: setup()
    except Exception as e: print("STARTUP DB ERROR:",type(e).__name__,e)

@app.get("/health")
def health():
    if not os.getenv("DATABASE_URL"): return {"ok":False,"problem":"DATABASE_URL is not set"}
    try:
        setup(); return {"ok":True}
    except Exception as e:
        print("DB ERROR:",type(e).__name__,e)
        return {"ok":False,"problem":type(e).__name__+": check DATABASE_URL and the logs"}

@app.get("/ask")
def ask(q:str):
    found=retrieve(q)
    if not found: return {"answer":"I can't find enough approved information.","sources":[]}
    ctx="\n".join(f["body"] for f in found)
    ans=llm("Answer only from the context. If it is not there, say you don't know.",f"Context:\n{ctx}\nQuestion: {q}")
    return {"answer":ans or ctx,"sources":found}

@app.post("/needs")
def orchestrate(x:Need,u=Depends(user)):
    wf=str(uuid.uuid4()); log=[]
    def step(agent,out): log.append((agent,out)); return out
    n=step("Need Understanding",understand(x.text)); n["location"]=x.location
    if not n["item"]: fail("Tell us which item you need")
    with db() as c:
        need_id=c.execute("INSERT INTO needs(seeker_id,item,category,quantity,location) VALUES(%s,%s,%s,%s,%s) RETURNING id",
          (u["id"],n["item"],n["category"],n["quantity"],x.location)).fetchone()["id"]
        rows=step("Resource Discovery",c.execute("SELECT * FROM resources WHERE quantity>0 AND owner_id<>%s",(u["id"],)).fetchall())
        found=[r|{"score":score(n,r)} for r in rows if words(n["item"])&words(r["title"])]
        found=step("Matching",sorted(found,key=lambda r:-r["score"]))
        rules=step("Policy and Trust",retrieve("reserve quantity owner accepts"))
        for agent,out in log: c.execute("INSERT INTO agent_steps(workflow,agent,output) VALUES(%s,%s,%s)",(wf,agent,Jsonb(out)))
    return {"workflow":wf,"need_id":need_id,"need":n,"matches":found,"pooled":pool(found,n["quantity"]),"rules":rules}

@app.post("/requests")
def request(x:Req,u=Depends(user)):
    with db() as c:
        n=c.execute("SELECT 1 FROM needs WHERE id=%s AND seeker_id=%s",(x.need_id,u["id"])).fetchone()
        r=c.execute("SELECT * FROM resources WHERE id=%s",(x.resource_id,)).fetchone()
        if not n or not r or r["owner_id"]==u["id"] or x.quantity>r["quantity"]: fail("Request not allowed")
        note(c,r["owner_id"],f"New request for {r['title']}")
        return c.execute("INSERT INTO requests(need_id,resource_id,quantity) VALUES(%s,%s,%s) RETURNING *",(x.need_id,x.resource_id,x.quantity)).fetchone()

@app.post("/requests/{rid}/{action}")
def act(rid:int,action:str,u=Depends(user)):
    with db() as c:  # one transaction with row locks
        q=c.execute("""SELECT q.*,r.owner_id,r.quantity AS stock,r.title,n.seeker_id FROM requests q JOIN resources r ON r.id=q.resource_id
          JOIN needs n ON n.id=q.need_id WHERE q.id=%s FOR UPDATE OF q,r""",(rid,)).fetchone() or fail("Not found",404)
        rules={"accept":("Pending","Reserved","owner_id"),"reject":("Pending","Rejected","owner_id"),
               "complete":("Reserved","Completed","owner_id"),"pass":("Completed","Passed","seeker_id")}
        if action not in rules: fail("Unknown action")
        before,after,who=rules[action]
        if q["status"]!=before or q[who]!=u["id"]: fail("Action not allowed",403)
        if action=="accept":
            if q["stock"]<q["quantity"]: fail("Not enough left")
            c.execute("UPDATE resources SET quantity=quantity-%s WHERE id=%s",(q["quantity"],q["resource_id"]))
        if action=="pass":  # Unique feature 2: relist with lineage
            c.execute("""INSERT INTO resources(owner_id,title,category,quantity,condition,location,sharing,parent_id)
              SELECT %s,title,category,%s,condition,location,'Free',id FROM resources WHERE id=%s""",(u["id"],q["quantity"],q["resource_id"]))
        c.execute("UPDATE requests SET status=%s WHERE id=%s",(after,rid))
        note(c,q["seeker_id"],f"{q['title']}: {after}")
    return {"status":after}

@app.get("/dashboard")
def dashboard(u=Depends(user)):
    with db() as c:
        return {"requests":c.execute("""SELECT q.id,r.title,q.quantity,q.status,r.quantity AS left,r.owner_id=%(u)s AS mine FROM requests q
            JOIN resources r ON r.id=q.resource_id JOIN needs n ON n.id=q.need_id WHERE %(u)s IN(r.owner_id,n.seeker_id)""",{"u":u["id"]}).fetchall(),
          "notifications":c.execute("SELECT message FROM notifications WHERE user_id=%s ORDER BY id DESC LIMIT 5",(u["id"],)).fetchall(),
          "units_redistributed":c.execute("SELECT coalesce(sum(quantity),0) n FROM requests WHERE status IN('Completed','Passed')").fetchone()["n"]}
