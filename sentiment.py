"""Candidate-level Indonesian stance baseline with a small Naive Bayes model."""

import math
import re
from collections import Counter

CANDIDATES = {"amran": "Andi Amran Sulaiman", "sugiono": "Sugiono"}
ALIASES = {
    "amran": re.compile(r"\b(?:amran|amaran|cawapres (?:no\.?\s*)?(?:1|satu)|nomor 1)\b"),
    "sugiono": re.compile(r"\b(?:sugiono|suhiono|sugiyono|cawapres (?:no\.?\s*)?(?:2|dua)|nomor 2)\b"),
}
CLAUSE = re.compile(r"[.!?,;]+|\b(?:tapi|tetapi|namun|sedangkan|daripada|ketimbang|kalau|kalo|kl)\b")
PREDICTION = re.compile(r"\b(?:sepertinya|kayaknya|tampaknya|prediksi|kemungkinan)\b")
PREFERENCE = re.compile(r"\b(?:dukung\w*|pilih\w*|semoga|mudah mudahan|berharap|merakyat|bagus|tegas|disiplin|layak|pantas)\b")
SLANG = {"yg": "yang", "jdi": "jadi", "smg": "semoga", "tetep": "tetap", "mudah2an": "mudah mudahan"}
SCORED = ("positif", "negatif", "netral")
COUNTS = (*SCORED, "tidak jelas")
UNRELATED = "di luar topik"

# Short authored training examples, independent of the KompasTV snapshot.
EXAMPLES = {
    "positif": (
        "saya pilih", "saya dukung", "pilihanku", "tetap dukung", "tetap pilih", "saya tetap",
        "bagus kinerjanya", "merakyat", "pantas memimpin", "layak memimpin",
        "orang yang tepat", "sangat kompeten", "tegas dan disiplin", "hebat",
        "semoga terpilih", "semoga menang", "mudah mudahan terpilih",
        "the next wapres", "insyaallah terpilih", "aamiin joss",
        "mantap maju terus", "ewako", "the best", "dekat dengan rakyat",
        "jelas kerjanya", "bisa dipercaya", "integritasnya bagus", "kami mendukung",
    ),
    "negatif": (
        "saya menolak", "saya tidak dukung", "nggak mendukung", "gak setuju",
        "tidak layak", "enggak layak", "kurang layak", "tidak pantas",
        "jangan pilih", "kurang meyakinkan", "tidak kompeten", "gagal total",
        "buruk kinerjanya", "kecewa dengan kebijakannya", "tidak tegas",
        "tidak merakyat", "cuma omong kosong", "gak becus", "pemimpin payah",
        "kebijakannya merugikan", "nggak bisa dipercaya", "tidak amanah",
        "tidak mampu", "cuma pencitraan", "bobrok", "terlalu lemah",
    ),
    "netral": (
        "nomor urut", "salah satu calon", "bakal calon", "dicalonkan",
        "menyampaikan pidato", "dijadwalkan hadir", "datang ke sidang",
        "kapan jadwal pemilihan", "siapa yang terpilih", "apakah sudah terpilih",
        "sepertinya yang terpilih", "prediksi saya", "kemungkinan jadi wapres", "akan jadi wapres",
        "menggantikan posisi pendahulunya", "bakal menjadi wapres", "akan menjabat wapres",
        "kemungkinan besar menang", "akan diumumkan", "dipilih oleh mpr",
        "dua kandidat", "masuk daftar calon", "sedang berbicara",
        "sudah sampai gedung", "menteri pertanian", "dua orang calon",
        "susah terpilih", "mana mungkin terpilih", "dari partai mana",
    ),
}


def features(text):
    words = re.findall(r"[^\W_]+", text)
    bigrams = [f"{left} {right}" for left, right in zip(words, words[1:])]
    return Counter([*words, *bigrams])


TRAINED = {
    label: sum((features(example) for example in examples), Counter())
    for label, examples in EXAMPLES.items()
}
VOCABULARY = set().union(*(counts.keys() for counts in TRAINED.values()))
TOTALS = {label: sum(counts.values()) + len(VOCABULARY) for label, counts in TRAINED.items()}


def predict(context):
    if PREDICTION.search(context) and not PREFERENCE.search(context):
        return "netral"
    tokens = features(context)
    known = tokens.keys() & VOCABULARY
    if not known:
        return "tidak jelas"
    scores = {
        label: sum((2 if " " in term else 1) * math.log((counts[term] + 1) / TOTALS[label])
                   for term in known)
        for label, counts in TRAINED.items()
    }
    first, second, _ = sorted(scores, key=scores.get, reverse=True)
    return first if scores[first] - scores[second] >= 0.65 else "tidak jelas"


def classify(message):
    text = message.casefold()
    text = re.sub(r"\b\w+\b", lambda match: SLANG.get(match[0], match[0]), text)
    found = [key for key, alias in ALIASES.items() if alias.search(text)]
    labels = dict.fromkeys(CANDIDATES, UNRELATED)
    if len(found) == 1:
        labels[found[0]] = predict(ALIASES[found[0]].sub(" ", text))
    if len(found) == 2:
        for key in found:
            other = next(candidate for candidate in found if candidate != key)
            contexts = [ALIASES[key].sub(" ", clause) for clause in CLAUSE.split(text)
                        if ALIASES[key].search(clause) and not ALIASES[other].search(clause)]
            if contexts:
                per_clause = {predict(context) for context in contexts} - {"tidak jelas"}
                labels[key] = per_clause.pop() if len(per_clause) == 1 else "tidak jelas"
            else:
                labels[key] = "tidak jelas"
    return labels
