import os, json, re, httpx
CATS=["Education","Electronics","Furniture","Clothing","Household","Sports","Toys and Games","Appliances","Office Supplies","Other Reusable Items"]

def llm(system,user):
    """OpenAI-style chat call. Returns None if unset or failing."""
    if not os.getenv("LLM_API_KEY"): return None
    try:
        r=httpx.post(os.environ["LLM_BASE_URL"].rstrip("/")+"/chat/completions",timeout=30,
          headers={"Authorization":"Bearer "+os.environ["LLM_API_KEY"]},
          json={"model":os.environ["LLM_MODEL"],"messages":[{"role":"system","content":system},{"role":"user","content":user}]})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]
    except Exception as e:
        print("LLM error",type(e).__name__); return None

def understand(text):
    out=llm(f'Reply only JSON {{"item":str,"quantity":int,"category":one of {CATS}}}',text)
    try:
        d=json.loads(re.search(r"\{.*\}",out,re.S)[0])
        assert d["category"] in CATS and int(d["quantity"])>0
        return {"item":str(d["item"]),"quantity":int(d["quantity"]),"category":d["category"],"source":"LLM"}
    except Exception:
        words={"one":1,"two":2,"three":3,"four":4,"five":5,"ten":10}
        q=next((int(w) if w.isdigit() else words[w] for w in re.findall(r"\w+",text.lower()) if w.isdigit() or w in words),1)
        item=re.sub(r"\b(i|need|want|a|an|the|some|\d+|one|two|three|four|five|ten)\b","",text.lower()).strip(" .")
        cat=next((c for c,k in [("Education","book"),("Furniture","table|chair"),("Electronics","keyboard|laptop"),("Sports","ball")] if re.search(k,item)),"Other Reusable Items")
        return {"item":item,"quantity":max(q,1),"category":cat,"source":"fallback rules"}
