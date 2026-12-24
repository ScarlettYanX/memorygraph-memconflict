import re

def expand(question, rules):
    """Apply the frozen topic vocabulary using only the original question."""
    matched = [terms for pattern, terms in rules if re.search(r"\b(?:" + pattern + r")\b", question.lower())]
    return " ".join(dict.fromkeys(" ".join(matched).split())) if matched else question
