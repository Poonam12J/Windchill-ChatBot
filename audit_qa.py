import json

with open("data/qa_data.json", encoding="utf-8") as f:
    pairs = json.load(f)

empty = [p for p in pairs if not str(p.get("answer", "")).strip()]
good  = [p for p in pairs if str(p.get("answer", "")).strip()]

print(f"Total: {len(pairs)}  |  With answer: {len(good)}  |  Empty: {len(empty)}")
print()
print("--- EMPTY (will be removed) ---")
for p in empty:
    print(f"  [{p['id']}] {p['question'][:80]}")
print()
print("--- GOOD pairs ---")
for p in good:
    print(f"  [{p['id']}] {p['question'][:70]}")
