"""
clean_qa.py
-----------
Post-process data/qa_data.json from the updated SOP:
  1. Remove empty-answer pairs
  2. Merge fragmented step-by-step pairs into single Q&As per CN type (ECN / MCN / MDCN)
  3. Renumber and save back to data/qa_data.json

Updated for new SOP structure (44 raw pairs):
  Pair 6  = CN types overview (has answer now)
  ECN steps: 8,9,13,14,15
  MCN steps: 20,28,29,30
  MDCN steps: 35,39,40,41
  Keep as-is: 1,2,3,4,5,43,44
"""
import json, copy

with open("data/qa_data.json", encoding="utf-8") as f:
    raw = json.load(f)

# Build lookup by original ID
by_id = {p["id"]: p for p in raw}

def ans(id_): return str(by_id.get(id_, {}).get("answer", "")).strip()
def imgs(id_): return by_id.get(id_, {}).get("images", [])

def merge_imgs(*ids):
    seen, out = set(), []
    for i in ids:
        for img in imgs(i):
            if img not in seen:
                seen.add(img)
                out.append(img)
    return out

# ── 1. Direct Q&A pairs (keep as-is) ──────────────────────────────────────
# 1-5: QR workflow  6: CN types overview  43: MDCN AML note  44: BOM download
keep_ids = [1, 2, 3, 4, 5, 6, 43, 44]

# ── 2. Merge ECN steps (8, 9, 13, 14, 15) ────────────────────────────────
ecn_answer = (
    "To create an Engineering Change Notice (ECN):\n\n"
    "STEP 1: " + ans(8) + "\n\n"
    "STEP 2: " + ans(9) + "\n\n"
    "Note: Ensure the name is always mentioned as per the template (ECN_). "
    "For project ID, refer to the CR created by the designer or PM.\n\n"
    "STEP 3: " + ans(13) + "\n\n"
    "STEP 4: " + ans(14) + "\n\n"
    "STEP 5: " + ans(15) + "\n\n"
    "Important notes:\n"
    "- Make sure to add affected item (6NC/10NC/12NC/C-DOC) in Resulting Objects, "
    "else it won't be released in Windchill.\n"
    "- Always add engineering part & AML under ECT."
)
ecn_pair = {
    "question": "How to create an ECN (Engineering Change Notice)?",
    "answer":   ecn_answer,
    "images":   merge_imgs(8, 9, 12, 13, 14, 18),
}

# ── 3. Merge MCN steps (20, 28, 29, 30) ──────────────────────────────────
mcn_answer = (
    "To create a Manufacturing Change Notice (MCN):\n\n"
    "STEP 1: " + ans(20) + "\n\n"
    "Note: Ensure the name is always mentioned as per the template (MCN_). "
    "For project ID, refer to the CR created by the designer or PM.\n"
    "Global Manufacturing View (GMV) is mandatory for released top-orderable Buy 12NC and FRU parts. "
    "Do not add distribution Target to GMV. "
    "Do not add DMRs & Structure in GMV (exception: VIP docs, Incoming inspection documents 9500 and above). "
    "If the 12NC is present in SAP NL92 and no manufacturing view was ever created, "
    "create and release it in the current release (Buy Parts & buy-in-buy FRU only).\n\n"
    "STEP 2: " + ans(28) + "\n\n"
    "STEP 3: " + ans(29) + "\n\n"
    "STEP 4: " + ans(30) + "\n\n"
    "Important notes:\n"
    "- Make sure to add affected item (6NC/10NC/12NC/C-DOC) in Resulting Objects, "
    "else it won't be released in Windchill.\n"
    "- Always add the Manufacturing part."
)
mcn_pair = {
    "question": "How to create an MCN (Manufacturing Change Notice)?",
    "answer":   mcn_answer,
    "images":   merge_imgs(20, 27, 28, 29, 33),
}

# ── 4. Merge MDCN steps (35, 39, 40, 41) ─────────────────────────────────
mdcn_answer = (
    "To create an MDCN (Master Data Change Notice):\n\n"
    "STEP 1: " + ans(35) + "\n\n"
    "Note: Ensure the name is always mentioned as per the template (MDCN_). "
    "For project ID, refer to the CR created by the designer or PM.\n\n"
    "STEP 2: " + ans(39) + "\n\n"
    "STEP 3: " + ans(40) + "\n\n"
    "STEP 4: " + ans(41) + "\n\n"
    "Important: Always add engineering part & AML under MDCN. "
    + ans(43)
)
mdcn_pair = {
    "question": "How to create an MDCN (Master Data Change Notice)?",
    "answer":   mdcn_answer,
    "images":   merge_imgs(35, 38, 39, 40, 43),
}

# ── 5. Build final list ──────────────────────────────────────────────────
final = []
for pid in keep_ids:
    if pid in by_id:
        final.append(copy.deepcopy(by_id[pid]))

final.append(ecn_pair)
final.append(mcn_pair)
final.append(mdcn_pair)

# Renumber from 1
for i, pair in enumerate(final, start=1):
    pair["id"] = i

with open("data/qa_data.json", "w", encoding="utf-8") as f:
    json.dump(final, f, indent=2, ensure_ascii=False)

print(f"Saved {len(final)} clean Q&A pairs to data/qa_data.json")
print()
for p in final:
    print(f"  [{p['id']}] {p['question'][:75]}")
    print(f"       Answer: {str(p['answer'])[:80]}...")
    print()
