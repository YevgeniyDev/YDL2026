"""
Emoji Embeddings - tiny web app game (YDL 2026, Day 2)

Two modes:
  1) Text -> Emoji   : live, powered by the GloVe emoji-vectors we built (any English word works)
  2) Guess the Title : a curated emoji-rebus quiz (movies / anime / cartoons)

Run:
    python app.py
then open http://127.0.0.1:5000  in your browser.
"""
import os
import unicodedata as ud
import numpy as np
import gensim.downloader as api
from flask import Flask, jsonify, request, send_from_directory

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# --------------------------------------------------------------- emoji engine
print("loading GloVe (cached)...")
wv = api.load("glove-wiki-gigaword-100")

NAME_STOP = {"face","sign","symbol","mark","selector","variation","with","and","of",
             "the","a","left","right","up","down","black","white","heavy","small",
             "large","light","button","type"}
COLOR_RANGES = [(0x1F300,0x1F5FF),(0x1F600,0x1F64F),(0x1F680,0x1F6FF),
                (0x1F900,0x1F9FF),(0x1FA70,0x1FAFF)]
SKIN_TONE = set(range(0x1F3FB, 0x1F400))

def _emoji_chars():
    for lo, hi in COLOR_RANGES:
        for cp in range(lo, hi + 1):
            if cp not in SKIN_TONE:
                yield chr(cp)

def _name_tokens(ch):
    try:
        nm = ud.name(ch).lower()
    except ValueError:
        return []
    toks = [t for t in nm.replace("-", " ").split() if t.isalpha()]
    return [t for t in toks if t not in NAME_STOP and t in wv.key_to_index]

emojis, vecs = [], []
for ch in _emoji_chars():
    toks = _name_tokens(ch)
    if toks:
        emojis.append(ch)
        vecs.append(np.mean([wv[t] for t in toks], axis=0))
E = np.vstack(vecs).astype(np.float32)
En = E / (np.linalg.norm(E, axis=1, keepdims=True) + 1e-9)
print(f"built {len(emojis)} emoji vectors")

TEXT_STOP = {"the","a","an","of","and","or","to","in","on","at","is","are","am","i",
             "you","it","this","that","my","me","we","he","she","they","for","with",
             "be","was","were","as","but","so","do","does","did","have","has","had"}

# Name-based vectors describe what an emoji *depicts*, so a few common feeling/social
# words (whose meaning lives in usage, not the emoji's Unicode name) map poorly
# (e.g. happy/love -> the literal "I love you hand sign"). Curated boosts for those.
OVERRIDE = {
    "happy":"\U0001F60A","love":"❤️","like":"\U0001F44D","sad":"\U0001F622",
    "cry":"\U0001F62D","angry":"\U0001F620","mad":"\U0001F620","laugh":"\U0001F602",
    "funny":"\U0001F602","cool":"\U0001F60E","hot":"\U0001F525","cold":"\U0001F976",
    "scared":"\U0001F628","scary":"\U0001F628","tired":"\U0001F634","sleepy":"\U0001F634",
    "sick":"\U0001F912","hungry":"\U0001F924","birthday":"\U0001F382","best":"\U0001F525",
    "good":"\U0001F44D","bad":"\U0001F44E","yes":"✅","no":"❌","think":"\U0001F914",
}

def word_to_emojis(word, k=3):
    embed = []
    if word in wv.key_to_index:
        q = wv[word]; q = q / (np.linalg.norm(q) + 1e-9)
        sims = En @ q
        embed = [emojis[i] for i in np.argsort(-sims)[:k]]
    if word in OVERRIDE:                       # curated emoji first, then live alternatives
        out = [OVERRIDE[word]] + [e for e in embed if e != OVERRIDE[word]]
        return out[:max(k, 1)]
    return embed

def translate(text):
    pairs = []                                   # [{word, emoji, alts}]
    for raw in text.split():
        w = "".join(c for c in raw.lower() if c.isalnum())
        if not w or w in TEXT_STOP:
            continue
        opts = word_to_emojis(w, 3)
        if opts:
            pairs.append({"word": raw, "emoji": opts[0], "alts": opts})
    return {"pairs": pairs, "emojis": "".join(p["emoji"] for p in pairs)}

# --------------------------------------------------------------- movie game (embedding-generated)
# Rebuses are produced by build_movie_rebus.py: TF-IDF over each title's Wikipedia plot
# text -> distinctive words -> nearest emoji in GloVe space. Re-run that script to refresh.
import json
REBUS_FILE = os.path.join(BASE_DIR, "movie_rebus.json")
if os.path.exists(REBUS_FILE):
    with open(REBUS_FILE, encoding="utf-8") as f:
        TITLES = json.load(f)
    print(f"loaded {len(TITLES)} embedding-generated rebuses")
else:
    TITLES = []
    print("WARNING: movie_rebus.json not found - run  python build_movie_rebus.py")

# --------------------------------------------------------------- web
app = Flask(__name__, static_folder=None)

@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")

@app.route("/api/translate")
def api_translate():
    return jsonify(translate(request.args.get("text", "")))

@app.route("/api/movies")
def api_movies():
    return jsonify(TITLES)

if __name__ == "__main__":
    print("\n  ready ->  http://127.0.0.1:5000\n")
    app.run(host="127.0.0.1", port=5000, debug=False)
