"""ASCII folding, name tokens and draft slugs, after crmedr's rules (lowercase ASCII, no honorifics)."""
import re
import unicodedata

LIGATURES = {"æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ß": "ss", "ø": "o",
             "Ø": "O"}
HONORIFICS = {"sanctus", "sancta", "sancti", "sanctae", "sanctorum", "beatus", "beata", "beati", "beatae",
              "beatorum", "s", "b", "ss", "bb", "st", "sts"}

# Words that say nothing about who is celebrated: honorifics, titles, ranks and connectives, in the API's languages.
STOP = HONORIFICS | set("""
saint saints blessed bl bls san santo santa santi sante sant beato beata beati beate santos santas beatos beatas
sainte saintes bienheureux bienheureuse heilige heiliger heiligen selige seliger seligen heilig zalige h hh z zz
sw swiety swieta swietych blogoslawiony blogoslawiona szent boldog svaty svata blahoslaveny thanh chan phuoc
and e et ed y und en es i a o of the de di del della dello degli dei da la le il lo los las des du von van der den
zu het do dos das al au aux und und von vom
companion companions compagni compagne socii socio sociis compagnons companheiros companeros gefaehrten gezellen
martyr martyrs martire martiri martyres martyris martyrum martir martires martyre martelaar martelaren maertyrer
bishop bishops vescovo vescovi episcopus episcopi episcoporum obispo bispo eveque bischof bisschop
priest priests sacerdote sacerdoti presbyter presbyteri presbitero presbitro pretre priester
virgin virgins vergine vergini virgo virginis virginum virgen virgem vierge jungfrau maagd
pope papa papae pape paus
doctor doctors dottore dottori doctoris doctorum ecclesiae church chiesa iglesia igreja eglise kirche kerk
religious religiosa religioso religiosi abbot abate abbatis abad abbe abt abbess badessa monk monaco deacon diacono
diaconus diaken queen regina king re rex founder fondatore fondatrice widow vedova hermit eremita apostle apostolo
apostoli apostolus apostolorum apostol evangelist evangelista missionary missionario patron patrona patronus
patroness memorial memoria feast festa festum solemnity solennita sollemnitas
other others altri altre alii his her their suoi sue
""".split())


# Typographic apostrophes, which an ASCII fold would delete and so fuse two words (crmedr's Sant’Adriano).
APOSTROPHES = {"\u2019": "'", "\u2018": "'", "\u02bc": "'"}


def fold(text):
    """ASCII, lowercase: ligatures and stroke letters spelled out, accents dropped, apostrophes kept."""
    text = "".join(APOSTROPHES.get(ch, LIGATURES.get(ch, ch)) for ch in text)
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch)).encode("ascii", "ignore").decode().lower()


def words(text):
    return [w for w in re.split(r"[^a-z0-9]+", fold(text)) if w]


ROMAN_NUMERAL = re.compile(r"[ivxl]+")


def tokens(text):
    """The words of a name that can tell one subject from another, Roman numerals included (Paulus VI)."""
    return {w for w in words(text) if w not in STOP and (len(w) > 2 or ROMAN_NUMERAL.fullmatch(w))}


# Given names too common to identify a saint on their own (Ioannes on one day, another Ioannes on the same day).
COMMON_NAMES = set("""
ioann giova john juan jean joao jan janos ivan maria mary marie mari maryj petru pietr peter pierr pedro piotr pavel
paulu paolo paul pablo pawel iosep giuse josep jose josef jozef franc anton antoni iacob giaco james jacqu jakub
thoma tomma tomas andre andrz micha miche carol carlo charl karol ludov luigi louis luis
""".split())


def head(text):
    """The first word of a name that can identify its subject (the given name, or the feast's own word)."""
    return next((w for w in words(text) if w not in STOP and len(w) > 2), None)


def stems(toks):
    """Five-letter stems, so that Latin, Italian and English case endings meet (gregorius, gregorio, gregory)."""
    return {t[:5] if len(t) > 5 else t for t in toks}


# Rank words that open a title in the API's languages: dropped from a slug, so that a canonization keeps the ID.
RANKS = HONORIFICS | set("""
saint saints sainte saintes blessed bl bls san santo santa santi sante sant santos santas beato beata beati beate
beatos beatas sao bienheureux bienheureuse bienheureuses heilige heiliger heiligen selige seliger seligen zalige
zaligen h hh z zz sw swiety swieta swieci swietych blogoslawiony blogoslawiona blogoslawieni blogoslawione szent
boldog svaty svata svati blahoslaveny blahoslavena sveti sveta sveci blazeni blazena thanh chan phuoc
""".split())

# A rank opening a title says nothing about who is celebrated either.
STOP |= RANKS

# Openings of Marian and Christological titles, which name a celebration only with the part after them.
OPENERS = {"our-lady", "our-lord-jesus-christ", "maagd-maria", "onze-lieve-vrouw", "najswietsza-maryja-panna",
           "maryja-panna", "vergine-maria", "virgin-mary", "virgin-mary-mother-of-god", "maria", "mary",
           "notre-dame", "madonna", "domina-nostra", "dominus-noster-iesus-christus", "gospa"}


# Articles that may open a title before its rank (The Blessed Virgin Mary).
ARTICLES = {"the", "il", "lo", "la", "l", "le", "el", "het", "de", "die", "der"}


def _slug_of(text):
    ws = words(text)
    while ws and (ws[0] in RANKS or ws[0] in ARTICLES):
        ws.pop(0)
    return "-".join(ws) or "-".join(words(text))


def propose_slug(title, parts=1):
    """A draft slug from a title: folded, its opening rank words dropped, cut at the first comma.

    `parts` comma-separated parts are kept (one by default), to tell two titles with one opening apart; a Marian or
    Christological opening (Our Lady, …) always keeps the part after it. A placeholder for review: crmedr names
    subjects in the nominative, and a genitive title (Sancti Stanislai) cannot be turned into one mechanically.
    """
    pieces = title.split(",")
    if _slug_of(pieces[0]) in OPENERS:
        parts = max(parts, 2)
    return _slug_of(" ".join(pieces[:parts]))
