
from nlp_pipeline import process_query

EXAM_KEYS = [
    "jee", "neet", "upsc", "cbse", "icse", "gate", "cat", "ssc",
    "class 10", "class 11", "class 12", "10th", "11th", "12th",
]

TOKENS = {
    "subjects": [
        "math","maths","mathematics","algebra","geometry","trigonometry",
        "calculus","arithmetic","statistics","probability","number theory",
        "physics","mechanics","kinematics","dynamics","thermodynamics",
        "optics","electrostatics","magnetism","electromagnetism","waves",
        "modern physics","nuclear physics","quantum",
        "chemistry","organic chemistry","inorganic chemistry","physical chemistry",
        "electrochemistry","chemical bonding","thermochemistry","equilibrium",
        "acids","bases","salts","periodic table","atomic structure",
        "biology","botany","zoology","genetics","ecology","cell biology",
        "human physiology","plant physiology","evolution","biotechnology",
        "biochemistry","microbiology",
        "english","grammar","vocabulary","comprehension","writing",
        "literature","essay","prose","poetry","tenses","punctuation",
        "hindi","sanskrit","urdu",
        "history","ancient history","medieval history","modern history",
        "world history","indian history","independence","revolution",
        "geography","physical geography","human geography","climate",
        "soil","rivers","mountains","maps","continent",
        "economics","microeconomics","macroeconomics","gdp","inflation",
        "demand","supply","market","budget","money",
        "political science","polity","constitution","civics","government",
        "parliament","judiciary","democracy","federalism",
        "computer science","programming","algorithm","data structure",
        "python","java","coding","software","database","networking",
        "environmental science","environment","pollution","ecosystem",
        "social science","sociology","psychology","philosophy",
        "accountancy","business studies","commerce",
    ],
    "exams": [
        "jee","jee mains","jee advanced","neet","neet ug","neet pg",
        "upsc","ias","ips","civil services",
        "cat","mat","xat","gmat","gre",
        "ssc","ssc cgl","ssc chsl","banking","ibps","sbi po",
        "rrb","railway","ntpc","gate","ese",
        "clat","law","board exam","cbse","icse","isc","state board",
        "class 10","class 11","class 12","10th","11th","12th",
        "sat","act","o level","a level",
        "olympiad","kvpy","ntse","scholarship",
        "entrance exam","competitive exam",
    ],
    "study_concepts": [
        "concept","theorem","formula","equation","definition","law",
        "principle","postulate","axiom","corollary","lemma",
        "derivation","proof","solution","method","technique",
        "chapter","topic","unit","lesson","syllabus","curriculum",
        "notes","summary","revision","practice","exercise","problem",
        "question","answer","explanation","doubt","clarification",
        "example","solved example","sample","model",
        "diagram","graph","chart","table","figure",
        "reaction","experiment","hypothesis","observation",
    ],
    "study_activities": [
        "study","learn","understand","memorize","revise","review",
        "prepare","practice","solve","calculate","derive","analyze",
        "compare","evaluate","explain","describe","define","list",
        "quiz","test","mock test","previous year","pyq","past paper",
        "flashcard","mindmap","study plan","timetable","schedule",
        "homework","assignment","project","research",
    ],
    "difficulty": [
        "easy","medium","hard","difficult","advanced","basic",
        "beginner","intermediate","expert","simple","complex","tricky","important",
    ],
}

ALL_TOKENS: set = set()
for _cat, _list in TOKENS.items():
    for _t in _list:
        ALL_TOKENS.add(_t.lower())

TOPIC_SUGGESTIONS = [
    "Newton's Laws of Motion","Quadratic Equations","Organic Chemistry Reactions",
    "Human Digestive System","Indian Independence Movement","English Grammar Tenses",
    "JEE Mains Trigonometry","NEET Biology Cell Division",
    "UPSC Polity Fundamentals","Data Structures & Algorithms",
]

def tokenize_query(text: str, subject_context: str = "") -> dict:
    """Validates query using NLP pipeline + token matching."""

    nlp = process_query(text, subject_context)

    if nlp.get("blocked"):
        return {
            "is_valid": False, "matched_tokens": [], "matched_categories": {},
            "token_count": 0, "nlp": nlp,
            "block_reason": nlp["spam"].get("reason", "Blocked"),
        }

    normalized = nlp["clean_text"]
    all_forms  = set(nlp["tokens_data"]["all_forms"])
    phrases    = nlp["syntax"].get("noun_phrases", [])

    matched = []
    matched_categories = {}

    for category, token_list in TOKENS.items():
        cat_matches = []
        for token in token_list:
            if (token in normalized or
                (" " not in token and token in all_forms) or
                token in phrases):
                cat_matches.append(token)
        if cat_matches:
            matched.extend(cat_matches)
            matched_categories[category] = cat_matches

    matched = list(dict.fromkeys(matched))

    return {
        "is_valid":           len(matched) > 0,
        "matched_tokens":     matched,
        "matched_categories": matched_categories,
        "token_count":        len(matched),
        "nlp":                nlp,
    }

def get_token_registry() -> dict:
    return TOKENS
