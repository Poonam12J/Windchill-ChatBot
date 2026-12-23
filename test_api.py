import requests, json

base = "http://127.0.0.1:5000"

# 1. Status
r = requests.get(f"{base}/api/status")
s = r.json()
print(f"Status: {s.get('status')}  |  Q&A count: {s.get('qa_count')}")
print()

# 2. Questions list
r2 = requests.get(f"{base}/api/questions")
for q in r2.json():
    print(f"  [{q['id']}] {q['question'][:70]}")
print()

# 3. Chat test – ECN
r3 = requests.post(f"{base}/api/ask", json={"question": "How do I create an ECN?"})
d = r3.json()
print(f"ECN query  -> confidence={d.get('confidence')}, source={d.get('source')}")
print(f"  Matched: {d.get('matched_question')}")
print(f"  Answer:  {str(d.get('answer',''))[:200]}")
print()

# 4. Chat test – QR approver
r4 = requests.post(f"{base}/api/ask", json={"question": "How to add approver in QR?"})
d4 = r4.json()
print(f"QR query   -> confidence={d4.get('confidence')}, source={d4.get('source')}")
print(f"  Matched: {d4.get('matched_question')}")
print(f"  Answer:  {str(d4.get('answer',''))[:200]}")
