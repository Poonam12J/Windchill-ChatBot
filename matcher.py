"""
matcher.py
----------
Fuzzy-match a user's free-text question against the extracted Q&A pairs.
Uses rapidfuzz for fast, production-ready string similarity scoring.
"""

from rapidfuzz import fuzz, process

# Minimum similarity score (0-100) required to accept a match as "from document"
MATCH_THRESHOLD = 75


def find_best_match(query: str, qa_data: list, threshold: int = MATCH_THRESHOLD):
    """
    Return the best-matching Q&A entry for *query*.

    Parameters
    ----------
    query     : the user's question string
    qa_data   : list of Q&A dicts (each with at least a "question" key)
    threshold : minimum score to accept; default 75

    Returns
    -------
    (matched_qa, score) — matched_qa is None and score is 0 when no match
    qualifies.
    """
    if not qa_data or not query:
        return None, 0

    questions = [qa["question"] for qa in qa_data]

    # token_sort_ratio handles word-order variations well (e.g. "how recall QR"
    # vs "How to do a QR recall").  score_cutoff filters out weak matches early.
    result = process.extractOne(
        query,
        questions,
        scorer=fuzz.token_sort_ratio,
        score_cutoff=threshold,
    )

    if result is not None:
        _matched_text, score, idx = result
        return qa_data[idx], score

    return None, 0
