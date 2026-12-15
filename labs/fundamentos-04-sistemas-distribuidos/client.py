import json,random,time,urllib.request,urllib.error
class Circuit:
    def __init__(self):
        self.failures=0
        self.until=0
    def fetch(self):
        if time.monotonic()<self.until:
            raise RuntimeError("circuit open")
        deadline=time.monotonic()+2.5
        # O orçamento inclui todos os retries; somente GET seguro.
        for attempt in range(3):
            remaining=deadline-time.monotonic()
            if remaining<=0: break
            try:
                with urllib.request.urlopen("http://gateway/catalog/book",timeout=min(1.1,remaining)) as r:
                    data=json.load(r)
                    assert data["sku"]=="book" and data["price_cents"]==1200
                    self.failures=0
                    self.until=0
                    return data
            except urllib.error.HTTPError as e:
                if e.code not in (502,503,504): raise
                print("retry",attempt,e.code)
            except OSError as e: print("network",e)
            time.sleep(random.uniform(0,min(.15*2**attempt,max(0,deadline-time.monotonic()))))
        self.failures+=1
        if self.failures>=2: self.until=time.monotonic()+3
        raise RuntimeError("retry budget exhausted")
c=Circuit()
for i in range(40):
    try: print(i,c.fetch())
    except RuntimeError as e: print(i,e)
    time.sleep(.5)
