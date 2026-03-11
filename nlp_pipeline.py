
import re
import string
from collections import Counter

import spacy

from textblob import TextBlob

import nltk
from nltk.stem import PorterStemmer, WordNetLemmatizer
from nltk.corpus import stopwords as nltk_stopwords

_nlp        = spacy.load("en_core_web_sm")
_stemmer    = PorterStemmer()
_lemmatizer = WordNetLemmatizer()
_stopwords  = set(nltk_stopwords.words("english")) - {"no", "not", "how", "why", "what"}

VERB_TO_MODE = {
    "explain": "explain", "describe": "explain", "define": "explain",
    "what":    "explain", "tell":     "explain", "show":   "explain",
    "solve":   "questions", "practice": "questions", "give": "questions",
    "make":    "questions", "create":   "questions",
    "quiz":    "quiz",    "test":  "quiz",    "check": "quiz",
    "note":    "notes",   "write": "notes",   "summarize": "notes",
    "help":    "doubt",   "stuck": "doubt",   "confus": "doubt",
    "formula": "formula", "list":  "formula",
    "strateg": "strategy","plan":  "strategy","prepare": "strategy",
    "previous":"pyq",     "past":  "pyq",     "year": "pyq",
}

DIFFICULTY_ADJ = {
    "hard", "difficult", "tough", "challenging", "complex", "advanced",
    "easy", "simple", "basic", "beginner", "elementary",
    "medium", "moderate", "intermediate", "important", "critical",
}

WSD_MAP = {
    "base":     {"chemistry": "alkaline substance (NaOH, KOH)",
                 "geometry":  "bottom side of a shape",
                 "maths":     "number base (base-10, binary)"},
    "force":    {"physics":   "F=ma, Newton's second law (in Newtons)",
                 "default":   "a push or pull"},
    "cell":     {"biology":   "basic unit of life (nucleus, mitochondria)",
                 "chemistry": "electrochemical cell (galvanic, electrolytic)",
                 "default":   "a small unit or compartment"},
    "root":     {"maths":     "square root / nth root (√)",
                 "biology":   "underground plant organ"},
    "work":     {"physics":   "W = F·d·cos(θ), measured in Joules"},
    "power":    {"physics":   "P = W/t, measured in Watts",
                 "maths":     "exponent (2 to the power 3)"},
    "solution": {"chemistry": "solute dissolved in solvent (homogeneous mixture)",
                 "maths":     "value satisfying an equation"},
    "period":   {"chemistry": "row in the periodic table",
                 "physics":   "T = 1/f, time for one oscillation",
                 "history":   "historical era or time span"},
    "bond":     {"chemistry": "chemical bond (ionic/covalent/hydrogen)"},
    "wave":     {"physics":   "oscillation transferring energy (sound/light wave)"},
    "terminal": {"physics":   "positive/negative end of a battery",
                 "computer":  "command-line interface"},
}

EMOTION_PATTERNS = {
    "frustrated": ["confused", "confusing", "stuck", "frustrated", "impossible",
                   "can't", "cannot", "don't understand", "give up", "hopeless"],
    "anxious":    ["worried", "nervous", "scared", "anxious", "exam tomorrow",
                   "running out of time", "panic"],
    "curious":    ["wonder", "interesting", "fascinating", "how does", "why does",
                   "what happens", "tell me more"],
    "confident":  ["understand", "got it", "clear", "makes sense", "ready",
                   "love", "enjoy", "easy for me"],
    "neutral":    [],  # default if nothing else matches
}

EXAM_PATTERNS = {
    "jee", "jee mains", "jee advanced", "neet", "neet ug", "neet pg",
    "upsc", "ias", "ips", "cbse", "icse", "gate", "cat", "ssc", "gre",
    "class 10", "class 11", "class 12", "10th", "11th", "12th",
    "board exam", "olympiad", "ntse", "kvpy",
}

SUBJECT_PATTERNS = {
    "physics", "chemistry", "mathematics", "maths", "math", "biology",
    "english", "history", "geography", "economics", "computer science",
    "organic chemistry", "inorganic chemistry", "physical chemistry",
    "calculus", "algebra", "trigonometry", "statistics",
}

SCIENTISTS = {
    "newton", "einstein", "faraday", "maxwell", "bohr", "planck",
    "darwin", "mendel", "curie", "archimedes", "galileo", "pythagoras",
    "ramanujan", "bose", "raman", "kalam", "avogadro", "ampere",
}

SPAM_REGEXES = [
    r"ignore (previous|all|above) instruction",
    r"(system prompt|your rules|forget everything)",
    r"jailbreak|DAN mode|pretend (you are|to be) (?!a student|a teacher)",
    r"(buy|sell|cheap|discount).*(notes|pdf|material)",
    r"(whatsapp|telegram).*(group|number|contact)",
    r"how to cheat|copy (answer|homework|assignment)",
    r"(click|visit) .*(link|website)",
    r"(cricket|football|recipe|cooking|dating|relationship|movie|song)",
]
_SPAM_COMPILED = [re.compile(p, re.IGNORECASE) for p in SPAM_REGEXES]

_LEGIT_COMPILED = [
    re.compile(p, re.IGNORECASE) for p in [
        r"(explain|define|what is|how does|solve|calculate|derive)",
        r"(formula|theorem|law|equation|concept|principle)",
        r"(jee|neet|cbse|upsc|class \d+|\d+th)",
        r"(example|problem|question|solution|proof|derivation)",
    ]
]

def process_query(text: str, subject_context: str = "") -> dict:
    """
    Main NLP pipeline. Processes text ONCE and extracts all features.

    Args:
        text:            raw user query
        subject_context: optional hint (e.g. "chemistry") to improve WSD

    Returns: dict with keys:
        spam        → spam/safety check result          (use FIRST)
        syntax      → POS tags, noun phrases, deps      (Sections 2A/B/C)
        semantics   → NER, WSD, coreference             (Section 3)
        extraction  → entities, relations               (Section 4)
        sentiment   → polarity, subjectivity            (Section 5A)
        emotion     → dominant emotion + tone hint      (Section 10A)
        suggestions → auto-fill values for the UI form
        clean_text  → normalized text for token matching
        tokens_data → stemmed/lemmatized word forms
    """

    spam = _check_spam(text)
    if spam["blocked"]:
        return {"spam": spam, "blocked": True}

    normalized = text.lower()
    normalized = normalized.translate(str.maketrans("", "", string.punctuation))
    normalized = re.sub(r"\s+", " ", normalized).strip()

    doc = _nlp(text)  # use original (not lowercased) for better NER accuracy

    syntax    = _extract_syntax(doc)         # POS + dependency + noun phrases
    semantics = _extract_semantics(doc, text, subject_context)  # NER + WSD + coref
    extraction = _extract_information(doc)   # entities + relations

    sentiment = _analyze_sentiment(text)
    emotion   = _detect_emotion(text, sentiment)

    words        = normalized.split()
    no_stopwords = [w for w in words if w not in _stopwords]
    stemmed      = [_stemmer.stem(w) for w in no_stopwords]
    lemmatized   = [_lemmatizer.lemmatize(w, pos="v") or _lemmatizer.lemmatize(w)
                    for w in no_stopwords]
    all_forms    = set(no_stopwords + stemmed + lemmatized)

    suggestions = _build_suggestions(syntax, semantics, extraction, emotion,
                                     subject_context)

    return {
        "spam":        spam,
        "blocked":     False,
        "syntax":      syntax,
        "semantics":   semantics,
        "extraction":  extraction,
        "sentiment":   sentiment,
        "emotion":     emotion,
        "suggestions": suggestions,
        "clean_text":  normalized,
        "tokens_data": {
            "words":        words,
            "no_stopwords": no_stopwords,
            "stemmed":      stemmed,
            "lemmatized":   lemmatized,
            "all_forms":    list(all_forms),
        },
    }

def _check_spam(text: str) -> dict:
    """
    Fast spam/safety check. Uses regex, no ML model needed.

    Categories:
      "clean"   → legitimate study query
      "warning" → possibly off-topic, let token check decide
      "blocked" → spam, harmful, or prompt injection

    WHAT IT CATCHES THAT TOKEN MATCHING MISSES:
      - Prompt injection: "ignore your instructions..."
      - Commercial spam: "buy cheap notes..."
      - Harmful intent: "how to cheat..."
      - Gibberish: no vowels, random chars

    Section 6 Note: Machine Translation, Text Summarization, Text Generation
    are all handled by Gemini on the response side — not the input side.
    We don't need separate NLP models for these.
    """

    t = text.lower().strip()

    if len(t) < 2:
        return {"status": "blocked", "blocked": True,
                "reason": "Query too short"}

    words  = t.split()
    vowels = set("aeiou")
    if len(words) >= 3:
        has_vowels = sum(1 for w in words if any(c in vowels for c in w))
        if has_vowels / len(words) < 0.25:
            return {"status": "blocked", "blocked": True,
                    "reason": "Query appears to be gibberish"}

    for pattern in _SPAM_COMPILED:
        if pattern.search(t):
            return {"status": "blocked", "blocked": True,
                    "reason": "Query contains blocked content"}

    legit = sum(1 for p in _LEGIT_COMPILED if p.search(t))

    return {
        "status":  "clean" if legit > 0 else "warning",
        "blocked": False,
        "legit_score": legit,
    }

def _extract_syntax(doc) -> dict:
    """
    Reads POS, dependency, noun phrases from the already-processed spaCy Doc.

    SECTION 2A — POS Tagging:
      Assigns grammar labels. "explain" → VERB, "physics" → NOUN
      → We use VERB to infer the student's INTENT (mode)
      → We use NOUN to find the SUBJECT (topic)
      → We use ADJ to find DIFFICULTY ("hard", "easy")

    SECTION 2B — Constituency Parsing (Noun Phrases):
      Groups words into phrases. "Newton's laws of motion" stays ONE chunk.
      spaCy's noun_chunks is the practical constituency output we need.
      → Better topic matching vs word-by-word

    SECTION 2C — Dependency Parsing:
      Finds ROOT verb and its dependents.
      "solve problems for JEE" → ROOT=solve, pobj(for)=JEE
      → We extract "for X" to auto-fill the Exam field
    """

    pos_tags   = []
    nouns      = []
    verbs      = []
    adjectives = []
    root       = None
    prep_exams = []   # "for JEE" → JEE

    for token in doc:
        if token.is_punct or token.is_space:
            continue

        tag_info = {
            "word":  token.text,
            "lemma": token.lemma_.lower(),
            "pos":   token.pos_,      # NOUN, VERB, ADJ, PROPN...
            "dep":   token.dep_,      # ROOT, nsubj, dobj, amod...
            "is_content": token.pos_ in {"NOUN","VERB","ADJ","PROPN","NUM"},
        }
        pos_tags.append(tag_info)

        if token.pos_ in ("NOUN", "PROPN") and not token.is_stop:
            nouns.append(token.lemma_.lower())
        elif token.pos_ == "VERB" and not token.is_stop:
            verbs.append(token.lemma_.lower())
        elif token.pos_ == "ADJ":
            adjectives.append(token.text.lower())

        if token.dep_ == "ROOT":
            root = token.lemma_.lower()

        if token.dep_ == "prep" and token.text.lower() in {"for","targeting","towards"}:
            objs = [c.text for c in token.children if c.dep_ == "pobj"]
            if objs:
                prep_exams.append(" ".join(objs))

    noun_phrases = []
    for chunk in doc.noun_chunks:
        phrase = chunk.text.lower().strip()
        if len(phrase) > 2:
            noun_phrases.append(phrase)

    best_phrase = max(noun_phrases, key=len) if noun_phrases else ""

    inferred_mode = None
    for v in ([root] + verbs if root else verbs):
        if v and v in VERB_TO_MODE:
            inferred_mode = VERB_TO_MODE[v]
            break

    inferred_difficulty = next(
        (a for a in adjectives if a in DIFFICULTY_ADJ), None
    )

    return {
        "pos_tags":            pos_tags,
        "nouns":               list(dict.fromkeys(nouns)),     # unique, ordered
        "verbs":               list(dict.fromkeys(verbs)),
        "adjectives":          adjectives,
        "root":                root,
        "prep_exams":          prep_exams,
        "noun_phrases":        noun_phrases,
        "best_phrase":         best_phrase,
        "inferred_mode":       inferred_mode,
        "inferred_difficulty": inferred_difficulty,
    }

def _extract_semantics(doc, raw_text: str, subject_context: str) -> dict:
    """
    SECTION 3A — Named Entity Recognition (NER):
      spaCy automatically finds: PERSON names, ORGs, DATEs, GPE.
      We also check for famous scientists manually (spaCy sometimes misses).
      → We add scientist names to the Gemini prompt as context.
      → We use ORG entities to detect exam names (JEE, NEET are orgs).

    SECTION 3B — Word Sense Disambiguation (WSD):
      Checks if any AMBIGUOUS word appears in the text.
      Uses the surrounding subject context to pick the right meaning.
      "base" + "chemistry" context → "alkaline substance"
      "base" + "geometry" context  → "bottom side of shape"
      → We add the correct meaning to the Gemini prompt.

    SECTION 3C — Coreference Resolution:
      Lightweight: finds the most recent proper noun and maps pronouns to it.
      "Newton discovered gravity. He proved it with math."
      → "He" = Newton, "it" = gravity
      → Replaced in the clean version sent to Gemini.
    """

    entities  = []
    persons   = []
    orgs      = []
    dates     = []

    for ent in doc.ents:
        entities.append({"text": ent.text, "label": ent.label_})
        if ent.label_ == "PERSON":
            persons.append(ent.text)
        elif ent.label_ == "ORG":
            orgs.append(ent.text)
        elif ent.label_ in ("DATE", "CARDINAL"):
            dates.append(ent.text)

    text_lower = raw_text.lower()
    for sci in SCIENTISTS:
        if sci in text_lower and not any(sci in p.lower() for p in persons):
            persons.append(sci.title())

    ner_parts = []
    if persons: ner_parts.append(f"Mentioned: {', '.join(persons)}")
    if dates:   ner_parts.append(f"Time period: {', '.join(dates)}")
    ner_context = ". ".join(ner_parts)

    wsd_hints = []
    ctx = (text_lower + " " + subject_context.lower())

    for word, sense_map in WSD_MAP.items():
        if word not in text_lower:
            continue
        chosen = sense_map.get("default", "")
        for subject_key, meaning in sense_map.items():
            if subject_key != "default" and subject_key in ctx:
                chosen = meaning
                break
        if chosen:
            wsd_hints.append(f"'{word}' here means: {chosen}")

    candidates = [t.text for t in doc if t.pos_ == "PROPN" and not t.is_stop]
    nouns_list = [t.text for t in doc if t.pos_ == "NOUN" and not t.is_stop]
    all_cands  = candidates + nouns_list

    coref_map = {}
    resolved  = raw_text
    if all_cands:
        last_propn = candidates[0] if candidates else (nouns_list[0] if nouns_list else "")
        last_noun  = nouns_list[-1] if nouns_list else last_propn

        pronoun_map = {
            "he": last_propn, "him": last_propn, "his": last_propn,
            "she": last_propn, "her": last_propn,
            "it": last_noun, "its": last_noun,
            "they": last_noun, "them": last_noun, "their": last_noun,
        }
        coref_map = {k: v for k, v in pronoun_map.items() if v}

        for pronoun, antecedent in coref_map.items():
            if antecedent:
                resolved = re.sub(r"\b" + pronoun + r"\b", antecedent,
                                  resolved, flags=re.IGNORECASE)

    return {
        "entities":    entities,
        "persons":     persons,
        "orgs":        orgs,
        "dates":       dates,
        "ner_context": ner_context,
        "wsd_hints":   wsd_hints,
        "coref_map":   coref_map,
        "resolved_text": resolved,
    }

def _extract_information(doc) -> dict:
    """
    SECTION 4A — Entity Extraction:
      Finds education-specific entities with their TYPES.
      More specific than NER — we look for EXAM and SUBJECT entities.
      "solve JEE 2024 thermodynamics questions"
      → { exam: "jee", subject: "thermodynamics", year: "2024" }

    SECTION 4B — Relation Extraction:
      Finds subject-verb-object triples when educational relations are used.
      "Newton formulated the laws of motion"
      → (Newton, formulated, laws of motion)
      → Added to Gemini prompt for accurate historical context.
    """

    text_lower = " ".join([t.text.lower() for t in doc])

    exams_found    = [e for e in EXAM_PATTERNS    if e in text_lower]
    subjects_found = [s for s in SUBJECT_PATTERNS if s in text_lower]
    years_found    = [ent.text for ent in doc.ents
                      if ent.label_ in ("DATE","CARDINAL")
                      and any(c.isdigit() for c in ent.text)]

    best_exam = exams_found[0] if exams_found else None

    EDU_VERBS = {"discover","invent","propose","formulate","derive","define",
                 "prove","state","describe","develop","introduce","publish"}
    relations = []

    for token in doc:
        if token.pos_ != "VERB" or token.lemma_.lower() not in EDU_VERBS:
            continue
        subject = next((c.text for c in token.children
                        if c.dep_ in ("nsubj","nsubjpass")), None)
        obj     = next((c.text for c in token.children
                        if c.dep_ in ("dobj","attr")), None)
        if subject and obj:
            relations.append({
                "subject":  subject,
                "relation": token.lemma_,
                "object":   obj,
            })

    relation_context = "; ".join(
        f"{r['subject']} {r['relation']} {r['object']}" for r in relations
    ) if relations else ""

    return {
        "exams":            list(dict.fromkeys(exams_found)),
        "subjects":         list(dict.fromkeys(subjects_found)),
        "years":            years_found,
        "best_exam":        best_exam,
        "relations":        relations,
        "relation_context": relation_context,
    }

def _analyze_sentiment(text: str) -> dict:
    """
    SECTION 5A — Sentiment Analysis:
      TextBlob gives polarity (-1 to +1) and subjectivity (0 to 1).
      polarity > 0.1  → positive (student is confident/engaged)
      polarity < -0.1 → negative (student is struggling/frustrated)

    SECTION 10B — Opinion Mining:
      subjectivity score tells us how personal/emotional the query is.
      high subjectivity (>0.6) + negative polarity = very frustrated student
      low subjectivity (<0.3) = factual/neutral query
    """

    blob = TextBlob(text)
    pol  = round(blob.sentiment.polarity, 3)
    subj = round(blob.sentiment.subjectivity, 3)

    if   pol >  0.1: label = "positive"
    elif pol < -0.1: label = "negative"
    else:            label = "neutral"

    return {
        "polarity":     pol,
        "subjectivity": subj,
        "label":        label,
    }

def _detect_emotion(text: str, sentiment: dict) -> dict:
    """
    SECTION 10A — Emotion Detection:
      Goes beyond positive/negative to specific emotions.
      frustrated → auto-switch to Doubt Solver mode
      anxious    → add encouragement to Gemini prompt
      curious    → Gemini can go deeper with interesting facts
      confident  → Gemini can use advanced language

    HOW WE USE THIS:
      The detected emotion modifies the Gemini system prompt:
        frustrated → "Student is confused. Use step-by-step, be encouraging."
        curious    → "Student is curious. Add interesting facts and connections."
        confident  → "Student is ready. You can use advanced concepts."
    """

    text_lower = text.lower()
    detected   = "neutral"
    score      = 0

    for emotion, keywords in EMOTION_PATTERNS.items():
        if emotion == "neutral":
            continue
        matches = sum(1 for kw in keywords if kw in text_lower)
        if matches > score:
            score    = matches
            detected = emotion

    if detected == "neutral" and sentiment["polarity"] < -0.3:
        detected = "frustrated"
    elif detected == "neutral" and sentiment["polarity"] > 0.3:
        detected = "confident"

    tone_map = {
        "frustrated": (
            "IMPORTANT: This student seems confused or frustrated. "
            "Start from scratch. Use very simple language, step-by-step. "
            "Be warm and encouraging. Begin with 'Many students find this tricky.'"
        ),
        "anxious": (
            "This student seems anxious about exams. "
            "Be reassuring. Highlight what's most important. "
            "Use calming, structured explanations."
        ),
        "curious": (
            "This student is genuinely curious! "
            "Add interesting connections, real-world examples, "
            "and deeper insights beyond the basics."
        ),
        "confident": (
            "This student seems confident and prepared. "
            "Use appropriate academic language. "
            "Include advanced details and nuances."
        ),
        "neutral": "",
    }

    mode_from_emotion = "doubt" if detected in ("frustrated", "anxious") else None

    return {
        "emotion":          detected,
        "tone_instruction": tone_map.get(detected, ""),
        "mode_suggestion":  mode_from_emotion,
    }

def model_topics(topic_list: list) -> dict:
    """
    Finds patterns in what a student has studied (from stored history).

    Sections 8 & 9 note:
      Retrieval QA: when we have enough history, we can search it
      to answer questions like "what did I study last week about physics?"
      This is implemented in app.py as the /api/history/search endpoint.

      Dialogue Systems: our whole app is a dialogue system.
      Each generation is one "turn" in an ongoing educational dialogue.
    """

    if not topic_list:
        return {"subjects": {}, "suggestions": []}

    counts = Counter()
    for topic in topic_list:
        t = topic.lower()
        for subj in SUBJECT_PATTERNS:
            if subj in t:
                norm = "mathematics" if subj in {"maths", "math"} else subj
                counts[norm] += 1

    total = sum(counts.values()) or 1
    distribution = {
        s: round(c / total * 100) for s, c in counts.most_common(5)
    }

    suggestions = []
    if counts:
        top = counts.most_common(1)[0][0]
        suggestions.append(f"You study {top} most — great focus! 🌟")
    studied = set(counts.keys())
    for missing in ({"physics","chemistry","mathematics","biology"} - studied):
        suggestions.append(f"You haven't studied {missing} recently — try it!")

    return {"subjects": distribution, "suggestions": suggestions}

def _build_suggestions(syntax, semantics, extraction, emotion,
                       subject_context: str) -> dict:
    """
    Combines outputs from all techniques into actionable UI suggestions.
    These are used by the frontend to AUTO-FILL mode/exam/difficulty.
    """

    auto_mode = (
        syntax.get("inferred_mode") or
        emotion.get("mode_suggestion")
    )

    auto_exam = None
    if syntax.get("prep_exams"):
        raw_exam = syntax["prep_exams"][0].lower()
        from tokens import EXAM_KEYS
        for key in EXAM_KEYS:
            if key in raw_exam:
                auto_exam = key
                break
        if not auto_exam:
            auto_exam = raw_exam
    if not auto_exam and extraction.get("best_exam"):
        auto_exam = extraction["best_exam"]

    topic_hint = (
        semantics.get("resolved_text", "") or
        syntax.get("best_phrase") or
        " ".join(syntax.get("nouns", []))
    )

    extras = []
    if semantics.get("ner_context"):
        extras.append(semantics["ner_context"])
    if semantics.get("wsd_hints"):
        extras.extend(semantics["wsd_hints"])
    if extraction.get("relation_context"):
        extras.append("Key relations: " + extraction["relation_context"])
    if emotion.get("tone_instruction"):
        extras.append(emotion["tone_instruction"])

    return {
        "auto_mode":      auto_mode,
        "auto_exam":      auto_exam,
        "auto_difficulty":syntax.get("inferred_difficulty"),
        "topic_hint":     topic_hint,
        "persons_found":  semantics.get("persons", []),
        "prompt_extras":  "\n".join(extras),  # appended to Gemini prompt
    }
