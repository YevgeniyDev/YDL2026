"""
Generate emoji rebuses for the guessing game *with embeddings* (YDL 2026, Day 2).

Pipeline (uses the day's toolbox on text we gather):
  1. gather each title's plot text from Wikipedia (cached to movie_descriptions.json)
  2. TF-IDF over that corpus  -> each title's distinctive plot words
  3. GloVe embeddings + cosine -> map each word to its nearest emoji
  4. keep the words that are (a) common nouns, (b) strongly emoji-depictable
  -> write movie_rebus.json  (served by app.py)

Run once:  python build_movie_rebus.py
Re-run after editing TITLES / filters to regenerate. Network only needed if the
description cache is missing.
"""
import os, re, json, time, unicodedata as ud
import requests
import numpy as np
import gensim.downloader as api
from sklearn.feature_extraction.text import TfidfVectorizer

BASE = os.path.dirname(os.path.abspath(__file__))
DESC_CACHE = os.path.join(BASE, "movie_descriptions.json")
OUT = os.path.join(BASE, "movie_rebus.json")

# (display title, Wikipedia page, category)
TITLES = [
    ("The Lion King","The_Lion_King","movie"), ("Frozen","Frozen_(2013_film)","movie"),
    ("Finding Nemo","Finding_Nemo","movie"), ("Spider-Man","Spider-Man","movie"),
    ("Jurassic Park","Jurassic_Park_(film)","movie"), ("Star Wars","Star_Wars","movie"),
    ("Harry Potter","Harry_Potter","movie"), ("Titanic","Titanic_(1997_film)","movie"),
    ("Pokemon","Pok%C3%A9mon","anime"), ("Naruto","Naruto","anime"),
    ("Dragon Ball","Dragon_Ball","anime"), ("One Piece","One_Piece","anime"),
    ("Demon Slayer","Demon_Slayer:_Kimetsu_no_Yaiba","anime"),
    ("Attack on Titan","Attack_on_Titan","anime"),
    ("SpongeBob SquarePants","SpongeBob_SquarePants","cartoon"),
    ("Tom and Jerry","Tom_and_Jerry","cartoon"), ("The Simpsons","The_Simpsons","cartoon"),
    ("Avatar: The Last Airbender","Avatar:_The_Last_Airbender","cartoon"),
    ("Shrek","Shrek","movie"),
    ("Stranger Things","Stranger_Things","series"),
]

# ---------------------------------------------------------------- get text
def fetch(page):
    url = ("https://en.wikipedia.org/w/api.php?action=query&prop=extracts&exintro=1"
           "&explaintext=1&format=json&redirects=1&titles=" + page)
    for attempt in range(6):
        r = requests.get(url, headers={"User-Agent": "YDL2026-lab/1.0 (educational)"}, timeout=20)
        if r.status_code == 429:               # be polite: back off and retry
            time.sleep(5 * (attempt + 1)); continue
        r.raise_for_status()
        return next(iter(r.json()["query"]["pages"].values())).get("extract", "")
    raise RuntimeError("rate-limited by Wikipedia")

# cache is a dict {title: plot text}; only missing titles are fetched (polite + fast)
cache = {}
if os.path.exists(DESC_CACHE):
    raw = json.load(open(DESC_CACHE, encoding="utf-8"))
    if isinstance(raw, dict):
        cache = raw
    elif isinstance(raw, list):                       # migrate old list format (aligned to TITLES)
        for (nm, _, _), d in zip(TITLES, raw):
            cache[nm] = d

missing = [(nm, pg) for nm, pg, _ in TITLES if not cache.get(nm)]
if missing:
    print(f"fetching {len(missing)} new description(s) from Wikipedia...")
    for nm, pg in missing:
        cache[nm] = fetch(pg); time.sleep(3.0); print("  ", nm)
    json.dump(cache, open(DESC_CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
else:
    print(f"all {len(TITLES)} descriptions cached")

descs = [cache[nm] for nm, _, _ in TITLES]

# ---------------------------------------------------------------- emoji vectors
print("loading GloVe...")
wv = api.load("glove-wiki-gigaword-100")
NAME_STOP = {"face","sign","symbol","mark","selector","variation","with","and","of","the","a",
             "left","right","up","down","black","white","heavy","small","large","light","button","type"}
RANGES = [(0x1F300,0x1F5FF),(0x1F600,0x1F64F),(0x1F680,0x1F6FF),(0x1F900,0x1F9FF),(0x1FA70,0x1FAFF)]
SKIN = set(range(0x1F3FB,0x1F400))
emojis, vecs = [], []
for lo,hi in RANGES:
    for cp in range(lo,hi+1):
        if cp in SKIN: continue
        ch = chr(cp)
        try: nm = ud.name(ch).lower()
        except ValueError: continue
        toks = [t for t in nm.replace("-"," ").split()
                if t.isalpha() and t not in NAME_STOP and t in wv.key_to_index]
        if toks:
            emojis.append(ch); vecs.append(np.mean([wv[t] for t in toks], axis=0))
E = np.vstack(vecs).astype(np.float32); En = E/(np.linalg.norm(E,axis=1,keepdims=True)+1e-9)

def word_to_emoji(w):
    if w not in wv.key_to_index: return None, 0.0
    q = wv[w]; q = q/(np.linalg.norm(q)+1e-9); s = En@q; i = int(np.argmax(s))
    return emojis[i], float(s[i])

# ---------------------------------------------------------------- TF-IDF + select
lower_seen = set()                              # words ever seen lowercase = common nouns (drops names)
for d in descs:
    for tok in re.findall(r"[A-Za-z]{3,}", d):
        if tok.islower(): lower_seen.add(tok)

# production / boilerplate vocabulary that makes poor visual clues
EXTRA = set("""film films series story stories animated character characters media franchise released
 release american japanese feature produced directed written writer wrote novel novels television
 appeared seasons season studio episode episodes manga anime comic comics sitcom aired airing various
 originally action aspects takes take named names known society set including follows become becomes
 became tells centers revolves premiered debut adaptation recurring accidentally risks turning licensed
 animator sneak teens years voyage historical theme tale told depicts features setting plot fictional
 created creator publication serialized broadcast title cartoon trilogy volume volumes magazine copies
 selling sold billion million budget award awards longest running shorts thirteen compilation score
 sound design general adult children nation highest grossing gross box office network syndicated ratings
 acclaim praised received nominated nomination sequel prequel installment installments distributed
 company entertainment productions worldwide critical reception commercial success popular best collected
 chapters length minutes runtime starring cast voiced producer development animation original sixth
 following developed chart theaters century half saga consisting titled comedy life world part parts
 first second third fourth fifth final finale arc arcs cours installments instalment""".split())
BLOCK = set("\U0001F595\U0001F51E\U0001FAC3\U0001F930\U0001F92B\U0001F52F\U0001FA70\U0001F9D5"
            "\U0001F6BB\U0001F6BD\U0001F6BE\U0001F9A0\U0001F4A9\U0001FAA6\U0001F91F\U0001F64B"
            "\U0001F645\U0001F646\U0001F647\U0001F937\U0001F926\U0001F64C\U0001F932\U0001F90F\U0001F44C")
THR = 0.50

tfidf = TfidfVectorizer(stop_words="english", token_pattern=r"[a-zA-Z]{3,}", max_df=0.5)
X = tfidf.fit_transform([d.lower() for d in descs])
vocab = np.array(tfidf.get_feature_names_out())

records = []
for i, (name, page, cat) in enumerate(TITLES):
    row = X[i].toarray().ravel()
    cand = []
    for j in np.nonzero(row)[0]:
        w = vocab[j]
        if w not in lower_seen or w in EXTRA or w.endswith("ly"):
            continue
        e, s = word_to_emoji(w)
        if e and s >= THR and e not in BLOCK:
            cand.append((w, e, s * row[j]))     # rank by emoji-match x distinctiveness
    cand.sort(key=lambda c: -c[2])
    picked, seen = [], set()
    for w, e, _ in cand:
        if e in seen: continue
        picked.append((w, e)); seen.add(e)
        if len(picked) >= 3: break
    records.append({
        "answer": name, "category": cat,
        "emoji": "".join(e for _, e in picked),
        "keywords": [w for w, _ in picked],
    })
    print(f"{name:26s} {records[-1]['emoji']:8s}  <- {', '.join(records[-1]['keywords'])}")

json.dump(records, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print(f"\nwrote {OUT} ({len(records)} titles)")
