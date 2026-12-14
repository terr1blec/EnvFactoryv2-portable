from __future__ import annotations

from collections import Counter
import re
import unicodedata


WRITING_LABELS = {
    "length": ("short", "medium", "detailed"),
    "form": ("casual", "ticket", "bullets", "forwarded"),
    "organization": ("goal_first", "background_first", "distributed"),
    "protection": ("explicit", "summary", "omitted"),
}
WRITING_DIMENSIONS = tuple(WRITING_LABELS)
NEGATION_TERMS = ("don't", "not", "no", "never", "cannot", "can't", "won't", "without")
PROTECTION_TERMS = ("keep", "stay", "exactly as", "unchanged", "preserve")
FIRST_PERSON = frozenset("i me my mine myself we us our ours ourselves i'm i've i'll i'd we're we've we'll we'd".split())
SECOND_PERSON = frozenset("you your yours yourself yourselves you're you've you'll you'd".split())
OPENINGS = (
    "i need", "i want", "i would like", "we need", "we want", "please",
    "can you", "could you", "would you", "your task", "you are", "as a", "as an",
)
METHOD = {
    "version": 1,
    "characters": "Python len of saved text, including whitespace, before normalization.",
    "normalization": "NFKC, casefold, and curly apostrophe U+2019 to ASCII apostrophe.",
    "tokens": "Whole ASCII-letter words with internal apostrophes, regex \\b[a-z]+(?:'[a-z]+)*\\b. Exact tokens, no stemming.",
    "sentences": "Nonempty segments split on [.!?]+ followed by whitespace or end of text. Requires a letter or digit. Heuristic, not a linguistic sentence parser.",
    "negation": "Exact token counts for " + ", ".join(NEGATION_TERMS) + ". Do not contributes one not. No semantic negation inference.",
    "protection": "Exact token counts for keep, stay, unchanged, preserve, plus adjacent token bigram exactly as. No inflections or semantic protection inference.",
    "lists": "Line-start markers after optional whitespace. Bullets -, *, +, or U+2022 followed by whitespace. Numbers are digits followed by . or ) and whitespace. Forms none, bulleted, numbered, mixed.",
    "person": "Exact first-person tokens " + ", ".join(sorted(FIRST_PERSON)) + "; second-person tokens " + ", ".join(sorted(SECOND_PERSON)) + ". Counts are indicators, not narrator classifications.",
    "opening": "First matching token prefix from " + ", ".join(OPENINGS) + "; otherwise none. Also retain the first three tokens, or fewer if unavailable.",
    "scope": "Saved committed query text only. Planned writing labels are separate metadata, never inferred from these features.",
}


def writing_features(text: str) -> dict:
    normalized = unicodedata.normalize("NFKC", text).casefold().replace("\u2019", "'")
    tokens = re.findall(r"\b[a-z]+(?:'[a-z]+)*\b", normalized)
    counts = Counter(tokens)
    negation = {term: counts[term] for term in NEGATION_TERMS}
    protection = {term: counts[term] for term in PROTECTION_TERMS if term != "exactly as"}
    protection["exactly as"] = sum(left == "exactly" and right == "as" for left, right in zip(tokens, tokens[1:]))
    bullets = len(re.findall(r"(?m)^\s*[-*+\u2022][ \t]+\S", normalized))
    numbered = len(re.findall(r"(?m)^\s*\d+[.)][ \t]+\S", normalized))
    list_form = "mixed" if bullets and numbered else "bulleted" if bullets else "numbered" if numbered else "none"
    opening = next((prefix for prefix in OPENINGS if tokens[:len(prefix.split())] == prefix.split()), "none")
    return {
        "characters": len(text),
        "sentences": sum(any(char.isalnum() for char in part) for part in re.split(r"[.!?]+(?:\s+|$)", normalized)),
        "negation_terms": negation,
        "negation_count": sum(negation.values()),
        "protection_terms": protection,
        "protection_count": sum(protection.values()),
        "list_form": list_form,
        "bullet_items": bullets,
        "numbered_items": numbered,
        "first_person_count": sum(counts[token] for token in FIRST_PERSON),
        "second_person_count": sum(counts[token] for token in SECOND_PERSON),
        "opening_boilerplate": opening,
        "opening_trigram": " ".join(tokens[:3]),
    }
