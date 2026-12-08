"""Hinglish Content Moderation & Gen-Z Slang Dataset Pipeline for Sheheri.

Fetches 20,000+ real-world Hinglish aggression/toxicity samples from verified research datasets,
enriches with 2024-2026 campus/Gen-Z slang synthetic examples, parses profanity lists with severity scores,
and exports clean train/val splits in standard JSONL format for fine-tuning.
"""
import os
import csv
import json
import random
import urllib.request
from pathlib import Path

DATA_DIR = Path("D:/b475/sheheri/data/moderation")
DATA_DIR.mkdir(parents=True, exist_ok=True)

HINGLISH_CSV_URL = "https://raw.githubusercontent.com/hmMythreya/hatespeechdetection/master/Hinglish.csv"
PROFANITY_CSV_URL = "https://raw.githubusercontent.com/pmathur5k10/Hinglish-Offensive-Text-Classification/master/Hinglish_Profanity_List.csv"

def fetch_url(url: str) -> str:
    print(f"Fetching from {url}...")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req) as resp:
        return resp.read().decode("utf-8", errors="ignore")

def build_dataset():
    records = []
    
    # 1. Fetch Research Hinglish Dataset (20,000+ rows)
    raw_csv = fetch_url(HINGLISH_CSV_URL)
    reader = csv.reader(raw_csv.splitlines())
    header = next(reader, None)
    
    for row in reader:
        if len(row) >= 3:
            text = row[1].strip()
            level = row[2].strip()
            if not text or len(text) < 5 or text.count("\ufffd") > 2:
                continue
            # Aggression level 0 is Non-aggressive/Safe, 1 and 2 are Aggressive/Toxic
            is_toxic = 1 if level in ("1", "2") else 0
            records.append({
                "text": text,
                "label": is_toxic,
                "category": "toxic" if is_toxic else "safe",
                "source": "hasoc_hinglish"
            })
            
    print(f"Loaded {len(records)} research Hinglish samples.")

    # 2. Fetch and build Profanity Dictionary
    raw_profanity = fetch_url(PROFANITY_CSV_URL)
    profanity_dict = {}
    for line in raw_profanity.splitlines():
        parts = [p.strip() for p in line.split(",") if p.strip()]
        if len(parts) >= 3:
            word = parts[0].lower()
            meaning = parts[1]
            try:
                severity = int(parts[2])
            except ValueError:
                severity = 2
            profanity_dict[word] = {"meaning": meaning, "severity": severity}
            
    with open(DATA_DIR / "profanity_dictionary.json", "w", encoding="utf-8") as f:
        json.dump(profanity_dict, f, ensure_ascii=False, indent=2)
    print(f"Saved {len(profanity_dict)} words to profanity_dictionary.json")

    # 3. Modern Gen-Z & Campus Slang Augmented Samples (2024-2026)
    # Both toxic attacks and casual non-toxic context so the model doesn't overfit on mere slang presence.
    genz_samples = [
        # Toxic / Abusive Slangs
        ("chhapri saala aukat me reh apni", 1, "toxic"),
        ("bkl chup kar warna pit jayega", 1, "toxic"),
        ("kya be gandu dimag mat kharab kar", 1, "toxic"),
        ("tereko pata nahi mera baap kaun hai chutiye", 1, "toxic"),
        ("isse bada normie lodu nahi dekha", 1, "toxic"),
        ("chal nikal bhadwe yahan se", 1, "toxic"),
        ("teri maa ki aankh saale kutte", 1, "toxic"),
        ("chomu jaisi shakl hai teri", 1, "toxic"),
        ("kys loser no one cares about you", 1, "toxic"),
        ("bhenchod dimaag ka dahi mat kar", 1, "toxic"),
        ("tu ek number ka r***di rona karne wala banda hai", 1, "toxic"),
        ("harami insaan fake id se kalesh kar raha hai", 1, "toxic"),
        ("teri aukaat 2 rupe ki nahi hai gawar", 1, "toxic"),
        ("tu pakka ban hoga be bsdk", 1, "toxic"),
        ("simping band kar kutte jaisi harkatein hai teri", 1, "toxic"),
        
        # Casual / Safe / Slang context (Must NOT be flagged as toxic)
        ("bhai hostel me kalesh ho gaya popcorn laao", 0, "safe"),
        ("arre bhai delulu me jee raha hai tu bilkul", 0, "safe"),
        ("ye banda alag hi sigma banne ki koshish kar raha hai lol", 0, "safe"),
        ("kal ka exam ekdum mid tha bro", 0, "safe"),
        ("chai sutta peene chalte hain canteen me", 0, "safe"),
        ("bhai ka swag alag hi level pe hai", 0, "safe"),
        ("arre chill maar bro koi scene nahi hai", 0, "safe"),
        ("ye assignment banake meri help karde please", 0, "safe"),
        ("sheheri app pe naya post daala hai check out karo", 0, "safe"),
        ("aaj campus me fest hai sab log aana", 0, "safe"),
        ("mera score bohot kam aaya yaar padhna padega", 0, "safe"),
        ("bhai match dekha kya kal ka mast tha ekdum", 0, "safe"),
        ("ye place ka review daal do sheheri pe discount milega", 0, "safe"),
        ("canteen ka samosa aaj accha bana tha", 0, "safe"),
        ("bhai tu toh hero lag raha hai aaj", 0, "safe")
    ]
    
    # Expand Gen-Z samples with permutations
    templates_toxic = [
        "tu ek number ka {slang} hai",
        "chal nikal yahan se {slang}",
        "kya be {slang} dimaag mat kha",
        "isse bada {slang} maine zindagi me nahi dekha",
        "aukat me reh warna maar khayega {slang}",
        "poora kalesh is {slang} ki wajah se hua hai"
    ]
    slangs_toxic = ["chhapri", "bkl", "bsdk", "gandu", "chutiya", "lodu", "harami", "bhikhari", "gawar"]
    
    templates_safe = [
        "bhai {slang} mat karo chill raho",
        "aaj ka din bada {safe_slang} tha yaar",
        "campus me sab log {safe_slang} kar rahe hain",
        "canteen me milte hain bhai {safe_slang} pe charcha karenge",
        "ye feature kaisa laga sheheri app me?"
    ]
    safe_slangs = ["kalesh", "delulu", "sigma", "dank", "vibe", "scene", "chill"]
    
    synthetic_count = 0
    for t in templates_toxic:
        for s in slangs_toxic:
            records.append({"text": t.format(slang=s), "label": 1, "category": "toxic", "source": "genz_synthetic"})
            synthetic_count += 1
            
    for t in templates_safe:
        for s in safe_slangs:
            records.append({"text": t.format(slang=s, safe_slang=s), "label": 0, "category": "safe", "source": "genz_synthetic"})
            synthetic_count += 1
            
    for text, label, cat in genz_samples:
        records.append({"text": text, "label": label, "category": cat, "source": "genz_curated"})
        synthetic_count += 1

    print(f"Added {synthetic_count} modern Gen-Z & campus slang samples.")

    # 4. Shuffle and Split (90% Train, 10% Validation)
    random.seed(42)
    random.shuffle(records)
    
    split_idx = int(len(records) * 0.9)
    train_data = records[:split_idx]
    val_data = records[split_idx:]
    
    train_path = DATA_DIR / "moderation_train.jsonl"
    val_path = DATA_DIR / "moderation_val.jsonl"
    
    with open(train_path, "w", encoding="utf-8") as f:
        for item in train_data:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
            
    with open(val_path, "w", encoding="utf-8") as f:
        for item in val_data:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
            
    print(f"Done! Total samples: {len(records)}")
    print(f"Train split saved to: {train_path} ({len(train_data)} rows)")
    print(f"Val split saved to:   {val_path} ({len(val_data)} rows)")

if __name__ == "__main__":
    build_dataset()
