"""Ψάχνει νέα ΦΕΚ και εγκυκλίους με το Firecrawl και τα βάζει στο index.html.
Το κλειδί διαβάζεται από το μυστικό FIRECRAWL_API_KEY του GitHub. Δεν γράφεται πουθενά εδώ."""
import datetime as dt, functools, io, json, os, re, subprocess, sys, tempfile, time, unicodedata, urllib.error, urllib.parse, urllib.request

PAGE, SEEN = "index.html", "seen.json"
KEY = os.environ.get("FIRECRAWL_API_KEY", "").strip()
MAX_NEW = 8      # πόσα νέα δημοσιεύματα διαβάζει κάθε φορά (όριο για τα δωρεάν credits)
PDF_PAGES = 20   # από πόσες σελίδες κάθε PDF βγαίνει η περίληψη (περίπου 1 credit η σελίδα)
PDF_LESS = 8     # τόσες όταν λιγοστεύουν τα credits του μήνα ή όταν το μεγάλο διάβασμα αποτύχει
LOW_CREDITS = 300  # κάτω από τόσα credits θεωρούνται λίγα
TODAY = dt.date.today()
# Δέχεται ό,τι βγήκε μέσα στη σχολική χρονιά, και πάντα τις τελευταίες 60 ημέρες
OLDEST = min(dt.date(TODAY.year - (TODAY.month < 9), 9, 1), TODAY - dt.timedelta(days=60))

# (όνομα, σελίδα με λίστα, ποιοι σύνδεσμοι είναι δημοσιεύματα)
SOURCES = [
    ("Υπουργείο, εγκύκλιοι", "https://www.minedu.gov.gr/grafeio-typoy-kai-dimosion-sxeseon/anakoinoseis",
     r"minedu\.gov\.gr/.*(view=article&id=\d+|/\d{5}-)"),
    ("Υπουργείο, μετακινήσεις", "https://www.minedu.gov.gr/protovathmia-defterovathmia/fysiki-agogi-kai-thesmiko-plaisio-foitisis-metakiniseon-mathiton-trion-eortastikon-ekdiloseon-mathima-fysikis-agogis-kolymvisi-fysiki-agogi",
     r"minedu\.gov\.gr/.*/\d{5}-"),
    ("Διεύθυνση Δυτ. Θεσσαλονίκης", "https://srv-dide-v.thess.sch.gr/portal/", r"srv-dide-v\.thess\.sch\.gr/portal/.*\d+-"),
    ("esos, εγκύκλιοι", "https://www.esos.gr/katigories/defterovathmia-ekpaidefsi/egkyklioi-defterovathmia-ekpaidefsi",
     r"esos\.gr/(arthra/\d+/)?[a-z0-9]+(-[a-z0-9]+){4,}$"),
    ("esos, νομοθεσία", "https://www.esos.gr/katigories/nomothesia/deyterovathmia",
     r"esos\.gr/(arthra/\d+/)?[a-z0-9]+(-[a-z0-9]+){4,}$"),
    ("alfavita, Υπουργείο Παιδείας", "https://www.alfavita.gr/ypoyrgeio-paideias", r"alfavita\.gr/ekpaideysi/([a-z-]+/)?\d+_"),
]
# Το alfavita έχει πολλές ειδήσεις: διαβάζονται μόνο όσες μιλούν για επίσημο έγγραφο
OFFICIAL = re.compile(r"εγκ[υύ]κλι|ΦΕΚ|υπουργική απόφαση|ΚΥΑ|οδηγίες|διευκριν|egkykli|(^|[-_])fek([-_]|$)|ypoyrgiki-apofasi|odigies|dieykrin", re.I)
SKIP = re.compile(r"πανεπιστ|φοιτητ|νηπιαγωγ|ΣΑΕΚ|πανελλ[αά]δικ|μεταπτυχ|στρατιωτικ", re.I)
KEEP = re.compile(r"δευτεροβ[αά]θμ|γυμν[αά]σι|όλα τα σχολεία|σχολικές μονάδες", re.I)  # αυτά δεν τα προσπερνά ποτέ
# Φετινά που στην πρώτη εκδοχή σημειώθηκαν ως γνωστά ή απορρίφθηκαν χωρίς εξήγηση: τα ξαναδιαβάζει μία φορά
RECHECK = [
    "https://www.esos.gr/arthra/102710/egkyklios-gia-episkepseis-mathiton-se-epal-kai-ergastiriaka-kentra-eos-tis-23",
    "https://www.esos.gr/arthra/101264/egkyklios-gia-tin-epilogi-kai-armodiotites-ypeythynoyis-sholikoy-ergastirioy-fysikon",
    "https://www.esos.gr/arthra/101393/yp-paideias-pros-ekpaideytikoys-kai-dieythynseis-ekpaideysis-tha-epistrefontai-ta",
    "https://www.esos.gr/arthra/102314/egkyklios-epimisthio-kai-stoys-idiotikoys-ekpaideytikoys-poy-didaskoyn-sto",
    "https://www.minedu.gov.gr/?view=article&id=70916:28-09-26-epharmoge-tou-programmatos-spoudon-ps-draseis-energou-polite-sto-nepiagogeio-to-demotiko-to-gymnasio-kai-to-lykeio-kai-draseon-topikes-istorias-kai-topikes-geographias-sto-demotiko-kai-to-gymnasio&catid=1307",
]
AGAIN = ("ok", "όχι: δεν έχει εκδοθεί ακόμη", "όχι: δεν είναι ΦΕΚ ή εγκύκλιος")
CATS = {"met": "εκδρομές, μετακινήσεις, επισκέψεις", "pro": "προσωπικό: άδειες, αποσπάσεις, αναπληρωτές, ωράριο, καθήκοντα",
        "lei": "λειτουργία σχολείου: έναρξη και λήξη έτους, αργίες, εγγραφές, απουσίες, ωρολόγιο, υγεία και ασθένειες, ασφάλεια, κυλικείο, προγράμματα, οργάνωση", "axi": "εξετάσεις και αξιολόγηση"}
SCHEMA = {"type": "object", "properties": {
    "gymnasium": {"type": "boolean"}, "until": {"type": "string"}, "kind": {"type": "string", "enum": ["fek", "circular", "other"]},
    "fek_series": {"type": "string", "enum": ["Α", "Β", ""]}, "fek_number": {"type": "integer"},
    "date": {"type": "string"}, "protocol": {"type": "string"}, "title": {"type": "string"},
    "summary": {"type": "string"}, "related_feks": {"type": "array", "items": {"type": "string"}}, "points": {"type": "array", "items": {"type": "string"}},
    "ask": {"type": "array", "items": {"type": "string"}}, "words": {"type": "array", "items": {"type": "string"}},
    "categories": {"type": "array", "items": {"type": "string", "enum": list(CATS)}}},
    "required": ["gymnasium", "kind", "date", "protocol", "title", "summary", "points", "categories"]}
PROMPT = ("Η σελίδα αφορά ίσως ένα επίσημο έγγραφο για την ελληνική εκπαίδευση. Απάντησε μόνο από το κείμενο, χωρίς να συμπληρώνεις τίποτα. "
    "kind: fek για νόμο ή απόφαση σε ΦΕΚ, circular για εγκύκλιο ή έγγραφο οδηγιών Υπουργείου προς τα σχολεία για οποιοδήποτε θέμα, other για ειδήσεις, απόψεις, αντιδράσεις, ανακοινώσεις εκδηλώσεων και πίνακες ονομάτων. "
    "gymnasium=true αν αφορά έστω και εν μέρει Γυμνάσια: μία τάξη, μαθητές, εκπαιδευτικούς ή τη διεύθυνση του σχολείου. Ισχύει και όταν απευθύνεται γενικά στη Δευτεροβάθμια ή σε όλα τα σχολεία, και όταν αφορά μαζί και άλλους τύπους σχολείων. "
    "gymnasium=false αν αφορά μόνο άλλες βαθμίδες, μόνο ΕΠΑΛ ή Λύκεια, ή αν όσα ζητά τα κάνουν μόνο υπηρεσίες, Δήμοι ή Διευθύνσεις Εκπαίδευσης και όχι ο διευθυντής του σχολείου. "
    "until: YYYY-MM-DD, η τελευταία ημερομηνία μετά την οποία το έγγραφο δεν χρειάζεται πια σε κανέναν. Κενό αν ισχύει όλη τη χρονιά ή αν δεν γράφεται. "
    "date: ημερομηνία ΤΟΥ ΕΓΓΡΑΦΟΥ ως YYYY-MM-DD (για ΦΕΚ, η ημερομηνία του ΦΕΚ). "
    "protocol: ο αριθμός πρωτοκόλλου ή απόφασης ΑΥΤΟΥ του εγγράφου. Ποτέ ο αριθμός άλλου εγγράφου που απλώς αναφέρεται. Αν δεν γράφεται, κενό. "
    "title: έως 60 χαρακτήρες, με δικά σου απλά λόγια και όχι αντιγραφή του θέματος, π.χ. Επισκέψεις της Γ΄ Γυμνασίου σε ΕΠΑΛ. summary: δύο σύντομες προτάσεις που λένε σε διευθυντή Γυμνασίου τι αλλάζει ή τι πρέπει να κάνει. "
    "related_feks: μόνο για εγκύκλιο, το ΦΕΚ που εξηγεί ή εφαρμόζει, γραμμένο ως Β 5237/2026 (έως 3, αλλιώς κενό). "
    "points: έως 5 ολόκληρες προτάσεις, η καθεμία με κάτι συγκεκριμένο: ποιος κάνει τι, έως πότε, πόσοι. Ημερομηνίες και αριθμοί ακριβώς όπως γράφονται. Όχι τίτλοι κεφαλαίων και όχι γενικότητες. "
    "ask: 5 έως 8 σύντομες ερωτήσεις που θα έκανε προφορικά ένας διευθυντής και τις απαντά το ίδιο το έγγραφο, με καθημερινά λόγια. "
    "words: έως 10 καθημερινές λέξεις ή συνώνυμα για το θέμα που δεν υπάρχουν στον τίτλο, π.χ. πούλμαν για το λεωφορείο. categories: " +
    "; ".join(f"{k} = {v}" for k, v in CATS.items()))


class NoCredits(Exception):
    pass


def scrape(url, formats, tries=3, **extra):
    body = json.dumps({"url": url, "formats": formats, **extra}).encode()
    for attempt in range(tries):
        req = urllib.request.Request("https://api.firecrawl.dev/v2/scrape", body,
            {"Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                data = json.load(r).get("data") or {}
            code = (data.get("metadata") or {}).get("statusCode") or 200
            if code >= 400:
                raise RuntimeError(f"η σελίδα απάντησε {code}")
            return data
        except urllib.error.HTTPError as e:
            if e.code == 401:
                sys.exit("Το κλειδί του Firecrawl δεν είναι σωστό. Έλεγξε το μυστικό FIRECRAWL_API_KEY.")
            if e.code == 402:
                raise NoCredits
            if e.code not in (408, 429, 500, 502, 503) or attempt == tries - 1:
                raise RuntimeError(f"Firecrawl {e.code}")
        except OSError as e:
            if attempt == tries - 1:
                raise RuntimeError(str(e))
        time.sleep(20 * (attempt + 1))


def read(url, **extra):
    d = scrape(url, [{"type": "json", "schema": SCHEMA, "prompt": PROMPT}, "links"], **extra)
    return d.get("json") or {}, d.get("links") or []


def credits_left():
    """Πόσα credits μένουν αυτόν τον μήνα, ή None αν δεν απαντήσει το Firecrawl."""
    req = urllib.request.Request("https://api.firecrawl.dev/v2/team/credit-usage", headers={"Authorization": "Bearer " + KEY})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return int(json.load(r)["data"]["remainingCredits"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def read_pdf(url):
    """Διαβάζει το έγγραφο για την περίληψη. Επιστρέφει (απάντηση, [σελίδες που διαβάστηκαν, σύνολο] ή None αν διαβάστηκε όλο)."""
    total, pages = PAGES.get(url, 0), PDF_PAGES
    if not 0 < total <= PDF_LESS:  # στα μικρά έγγραφα δεν αλλάζει τίποτα
        left = credits_left()
        if left is None or left < LOW_CREDITS:
            pages = PDF_LESS
            print(f"  φρένο: μένουν {'άγνωστα' if left is None else left} credits, η περίληψη βγαίνει από τις πρώτες {pages} σελίδες")
    ask = lambda n, **e: read(url, parsers=[{"type": "pdf", "maxPages": n}], timeout=170000, **e)[0]
    if pages > PDF_LESS:
        try:
            y = ask(pages, tries=1)
        except RuntimeError as e:
            print(f"  δεν διαβάστηκαν {pages} σελίδες ({e}), δοκιμάζω τις πρώτες {PDF_LESS}")
            pages, y = PDF_LESS, ask(PDF_LESS)
    else:
        y = ask(pages)
    return y, [pages, total] if total > pages else None


def fek_url(series, number, year):
    """Διεύθυνση του πρωτότυπου στο Εθνικό Τυπογραφείο."""
    t = {"Α": "01", "Β": "02"}[series]
    return f"https://ia37rg02wpsa01.blob.core.windows.net/fek/{t}/{year}/{year}{t}{number:05d}.pdf"


def is_pdf(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": "bytes=0-7"}), timeout=60) as r:
            return r.read(5) == b"%PDF-"
    except (OSError, ValueError):
        return False


def date_of(x):
    try:
        return dt.date.fromisoformat(str(x.get("date", ""))[:10])
    except ValueError:
        return None


def clean(x, n):
    return re.sub(r"\s+", " ", str(x or "")).strip()[:n]


def series_of(x):
    # Το μοντέλο μπορεί να γράψει λατινικό A ή B
    return {"A": "Α", "B": "Β", "Α": "Α", "Β": "Β"}.get(clean(x.get("fek_series"), 1).upper())


def key(f):
    if "΄" in f["no"]:
        return f["no"] + f["date"][:4]
    # Ίδια εγκύκλιος από δύο πηγές: συγκρίνεται ο αριθμός πρωτοκόλλου, όχι ο τρόπος που γράφτηκε
    n = re.search(r"\d{4,6}", f["act"])
    return n[0] + "/" + f["date"][:4] if n else re.sub(r"\W", "", f["title"]).upper()


# ---- Το ίδιο το έγγραφο: διαβάζεται δωρεάν, λέξη προς λέξη, και αυτό αποφασίζει ----
def plain(t):
    t = t.translate({0x2206: "Δ", 0x2126: "Ω", 0xB5: "μ"})  # τα PDF γράφουν μερικά γράμματα με σύμβολα
    t = re.sub(r"[-\u00ad\u2010]\s*\n\s*", "", t)  # λέξεις κομμένες στο τέλος της γραμμής
    t = "".join(c for c in unicodedata.normalize("NFD", t.lower()) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", t.replace("ς", "σ")).replace("ς", "σ")


def tight(t):
    """Χωρίς κανένα κενό, γιατί στα PDF οι λέξεις βγαίνουν συχνά σπασμένες: «Υπουρ γικής»."""
    return re.sub(r"\s", "", plain(t))


def load_pypdf():
    try:
        import pypdf
    except ImportError:
        lib = tempfile.mkdtemp()
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--target", lib, "pypdf==6.21.4"],
                       check=True, timeout=180, env={k: v for k, v in os.environ.items() if k != "FIRECRAWL_API_KEY"})
        sys.path.insert(0, lib)
        import pypdf
    return pypdf


PAGES = {}  # πόσες σελίδες έχει κάθε PDF που άνοιξε


@functools.lru_cache(maxsize=None)
def pdf_text(link):
    url = urllib.parse.quote(link, safe="%/:=&?~#+!$,;'@()*[]")
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=90) as r:
        pages = load_pypdf().PdfReader(io.BytesIO(r.read())).pages
    PAGES[link] = len(pages)
    return "\n".join(p.extract_text() or "" for p in pages)


MONTHS = ["ιανουαριου", "φεβρουαριου", "μαρτιου", "απριλιου", "μαιου", "ιουνιου", "ιουλιου", "αυγουστου", "σεπτεμβριου", "οκτωβριου", "νοεμβριου", "δεκεμβριου"]
DATE = r"(\d{1,2})(?:[ηνσ]*)(?:[-./](\d{1,2})[-./]|(" + "|".join(MONTHS) + r"))(20\d\d)"


def day_in(m):
    try:
        return dt.date(int(m[4]), int(m[2]) if m[2] else MONTHS.index(m[3]) + 1, int(m[1]))
    except ValueError:
        return None


def identify(text):
    """Τι έγγραφο είναι, από το κείμενό του: {"kind", "no", "act", "date"} ή None αν δεν είναι επίσημο έγγραφο."""
    t = tight(text)
    if "εφημεριδατησκυβερνησεωσ" in t[:3000]:
        n, v, d = re.search(r"αρ\.?φυλλου(\d+)", t[:4000]), re.search(r"τευχοσ(πρωτο|δευτερο)", t[:4000]), re.search(DATE, t[:4000])
        if n and v and d and day_in(d):
            return {"kind": "fek", "no": ("Α" if v[1] == "πρωτο" else "Β") + "΄ " + n[1], "act": "", "date": day_in(d)}
        return None
    if "υπουργειο" not in t[:6000] and "minedu.gov.gr" not in t[:6000] or "θεμα" not in t:
        return None
    act = ""
    for pat in (r"(?m)^[ \t]*(?:Α\.?Δ\.?Α\.?.{0,30})?Αρ[ιθμ.]*\s*\.?\s*Πρ[ωτ.]*\s*\.?\s*:?[ \t]*([^\n]+)", r"Αρ[ιθμ.]*\s*\.?\s*Πρωτ\s*\.?\s*:?\s*([^\n]+)"):
        for m in re.finditer(pat, unicodedata.normalize("NFC", text)):
            a = re.match(r"[\w.]+(?:\s?[/.]\s?[\w.]+|\s?οικ\.?\s?[\w.]+)*", re.split(r"\s{2,}", m[1].strip())[0])
            if a and re.search(r"\d{3}", a[0]):
                act = re.sub(r"\s", "", a[0]).strip("./")
                break
        if act:
            break
    # Ημερομηνία της επικεφαλίδας: «Μαρούσι, 25-11-2026», «Αθήνα, 2 Δεκεμβρίου 2026»
    d = re.search(r"(?:μαρουσι|αθηνα|θεσσαλονικη)[,:]*" + DATE, t)
    return {"kind": "circular", "no": "Εγκύκλιος", "act": act, "date": day_in(d) if d else None}


def for_gymnasium(text):
    """True αν το κείμενο το γράφει καθαρά, None αν δεν φαίνεται και πρέπει να απαντήσει το Firecrawl."""
    t, p = tight(text), plain(text)
    if re.search(r"γυμνασι(?!αρχ)", t):
        return True
    if re.search(r"δευτεροβαθμι|[δβ]/θμι", t) and not re.search(r"λυκει|γε\.λ|επα\.λ", t) and not re.search(r"\b(γελ|επαλ)\b", p):
        return True
    return None


# Πώς φαίνεται ότι μια εγκύκλιος πηγαίνει σε όλα τα σχολεία (χωρίς κενά, γιατί στα PDF οι λέξεις σπάνε)
TO_SCHOOLS = re.compile(r"σχολικεσμοναδεσ(τησ|π\.?ε|δ\.?ε|[πδ]/θμ|πρωτοβ|δευτεροβαθμιασ(?!επαγγ)|γενικησ|ολησ|αρμοδιοτητασ)"
    r"|(προσ:?|τουσ|στουσ)(κ\.κ\.)?(δ/ντ|διευθυντ)[^.;]{0,25}(σχολικων|σχολειων)|(ολατα|ολεστισ)(σχολεια|σχολικεσμοναδεσ)"
    r"|(ενημερω[σθ]|κοινοποι[ηθ]|διαβιβα[σ])[^.;]{0,80}(σχολικεσμοναδεσ|σχολεια|σχολικωνμοναδων|εκπαιδευτικουσ)")
OFFICES = re.compile(r"(περιφερειακεσ|[πδ]/θμιασ|βαθμιασ)?(διευθυνσεισ|δ/νσεισ)(π/θμ|δ/θμ|π\.?ε|δ\.?ε|πρωτοβ|δευτεροβ|εκπ)")


def not_for_schools(text):
    """Γιατί μια εγκύκλιος που δεν γράφει πουθενά «Γυμνάσιο» δεν αφορά διευθυντή Γυμνασίου. "" αν μπορεί να τον αφορά, None αν δεν είναι σίγουρο."""
    t = tight(text)
    if re.search(r"γυμνασι(?!αρχ)", t) or TO_SCHOOLS.search(t):
        return ""
    at = t.find("θεμα")
    subject = re.split(r"σχετ[.:]|κατοπιν|σεσυνεχεια|σασενημερ", t[at + 4:at + 260])[0] if at >= 0 else ""
    if re.search(r"επαγγελματικησεκπ|επα\.?λ|λυκει|γε\.λ|νηπιαγωγ|δημοτικ(α|ων)σχολ", subject):
        return "αφορά μόνο ΕΠΑΛ, Λύκεια ή άλλα σχολεία, όχι Γυμνάσια"
    if OFFICES.search(t):
        return None if re.search(r"σχολικεσμοναδεσ|σχολεια", t) else "απευθύνεται στις Διευθύνσεις Εκπαίδευσης, όχι στα σχολεία"
    return ""


def private_only(text):
    """True όταν το θέμα της εγκυκλίου είναι μόνο ιδιωτικά σχολεία ή τμήματα International Baccalaureate."""
    p = plain(text)
    at = p.find("θεμα")
    t = p[at:at + 350] if at >= 0 else ""
    return bool(re.search(r"ιδιωτικ|baccalaureate", t)) and "δημοσι" not in t


def short(x, n):
    """Κόβει σε ολόκληρη λέξη, όχι στη μέση."""
    x = clean(x, 400)
    return x if len(x) <= n else x[:n].rsplit(" ", 1)[0].rstrip(" ,.–-/(") + "…"


def linked(text, feks):
    """Τα ΦΕΚ της σελίδας που αναφέρει η εγκύκλιος. Αν κάποιο γράφεται στο θέμα της, μετράει μόνο αυτό."""
    p = plain(text)
    at = p.find("θεμα")
    hits = lambda part: [f"{f['no']}/{f['date'][:4]}" for f in feks if "΄" in f["no"] and mention(part, f) is not None]
    return (hits(p[at:at + 900]) if at >= 0 else [])[:3] or hits(p)[:3]


def written(day, text):
    """Γράφεται αυτή η ημερομηνία μέσα στο έγγραφο;"""
    return any(day_in(m) == day for m in re.finditer(DATE, tight(text)))


def process(url, have, feks):
    """Διαβάζει ένα δημοσίευμα. Επιστρέφει (εγγραφή, "") ή (None, γιατί δεν μπήκε)."""
    x, links = read(url)
    kind, day, doc, source, text, label, known, broken = x.get("kind"), date_of(x), None, None, "", None, "", 0
    s, n = series_of(x), x.get("fek_number")
    if kind == "fek" and s and isinstance(n, int) and 0 < n < 100000 and day:
        l = fek_url(s, n, day.year)
        if is_pdf(l):
            doc, source = {"kind": "fek", "no": f"{s}΄ {n}", "act": "", "date": day}, l
            if key({"no": doc["no"], "date": day.isoformat()}) in have:
                return None, f"υπάρχει ήδη ({doc['no']})"
            text = pdf_text(l)
    # Αλλιώς ψάχνει το επίσημο έγγραφο στα PDF της σελίδας. Δεν έχει σημασία τι γράφει το άρθρο.
    pdfs = [] if doc else [l for l in dict.fromkeys(links) if re.search(r"\.pdf($|\?)", l, re.I) and l.startswith("https://")][:8]
    scans = []
    for l in pdfs:
        try:
            t = pdf_text(l)
        except Exception as e:
            print("  δεν άνοιξε το PDF:", l, e)
            broken += 1
            continue
        if len(t) < 300:
            scans.append(l)
            continue
        d = identify(t)
        if not d:
            continue
        k = key({"no": d["no"], "act": d["act"], "date": str(d["date"] or day), "title": ""})
        if (d["act"] or d["kind"] == "fek") and k in have:
            known = d["act"] or d["no"]
            continue
        doc, source, text = d, l, t
        break
    if not doc and known:
        return None, f"υπάρχει ήδη ({known})"
    if not doc and broken:
        raise RuntimeError("δεν άνοιξε το PDF του εγγράφου")
    gym = for_gymnasium(text) if text else None
    if doc and doc["kind"] == "circular" and text:
        why = not_for_schools(text)
        if why:  # κρίνεται πριν διαβαστεί το έγγραφο από το Firecrawl, άρα δεν ξοδεύει credits
            return None, why
        if why is None:
            gym = None
    if doc and doc["date"] and doc["date"] < OLDEST:
        return None, f"παλιό, {doc['date'].isoformat()}"
    if not doc and scans:  # σαρωμένο έγγραφο, χωρίς κείμενο: το διαβάζει μόνο το Firecrawl
        source = scans[0]
    if not source and kind != "circular":
        return None, "δεν βρέθηκε επίσημο έγγραφο στη σελίδα"
    if source:
        y, cut = read_pdf(source)
        if not doc and not (y.get("kind") == "circular" and y.get("protocol") and date_of(y)):
            return None, "το PDF είναι σαρωμένο και δεν διαβάζεται σίγουρα"
        x = {**x, **{k: y[k] for k in ("title", "summary", "points", "related_feks", "categories", "ask", "words") if y.get(k)}, "gymnasium": y["gymnasium"] if isinstance(y.get("gymnasium"), bool) else x.get("gymnasium"), "until": y.get("until")}
        doc = doc or {"kind": "circular", "no": "Εγκύκλιος", "act": "", "date": None}
        act = doc["act"] or clean(y.get("protocol"), 60)
    else:
        cut, label, act = None, "Άνοιγμα του δημοσιεύματος", clean(x.get("protocol"), 60)
        doc = {"kind": "circular", "no": "Εγκύκλιος", "act": act, "date": None}
    day = doc["date"] or (date_of(y) if source else None) or day
    if not (gym if gym is not None else x.get("gymnasium")):
        return None, "δεν αφορά Γυμνάσιο"
    if doc["kind"] == "circular" and private_only(text):
        return None, "αφορά μόνο ιδιωτικά σχολεία ή τμήματα IB"
    if not day or day > TODAY + dt.timedelta(days=1):
        return None, "δεν βρέθηκε σωστή ημερομηνία"
    if day < OLDEST:
        return None, f"παλιό, {day.isoformat()}"
    until = date_of({"date": x.get("until")})
    if doc["kind"] == "circular" and until and day < until < TODAY and written(until, text):
        return None, f"έληξε στις {until.isoformat()}"
    cats = [c for c in CATS if c in (x.get("categories") or [])] or ["lei"]
    f = {"no": doc["no"], "date": day.isoformat(), "cats": cats, "act": act or (f"ΦΕΚ {doc['no']}/{day.year}" if doc["kind"] == "fek" else "Χωρίς αριθμό πρωτοκόλλου"),
         "title": short(x.get("title"), 90), "sum": clean(x.get("summary"), 400),
         "pts": [clean(p, 260) for p in (x.get("points") or [])[:6] if clean(p, 260)], "url": source or url, "auto": 1,
         # με αυτά το «Ρώτησέ με» καταλαβαίνει ερωτήσεις με απλά λόγια
         "ask": [clean(q, 140) for q in (x.get("ask") or [])[:8] if clean(q, 140)], "words": [clean(w, 40) for w in (x.get("words") or [])[:10] if clean(w, 40)]}
    if doc["kind"] == "circular":  # η σελίδα δείχνει μαζί την εγκύκλιο και το ΦΕΚ της
        refs = [re.search(r"([ΑΒAB])\W*(\d+)\s*/\s*(\d{4})", str(r)) for r in (x.get("related_feks") or [])[:3]]
        f["rel"] = linked(text, feks) or [f"{series_of({'fek_series': r[1]})}΄ {int(r[2])}/{r[3]}" for r in refs if r]
        home = [q for q in feks if f"{q['no']}/{q['date'][:4]}" in f["rel"]]
        if len(home) == 1:  # μπαίνει στα κλασέρ του ΦΕΚ που συνοδεύει
            f["cats"] = list(home[0]["cats"])
    if label:
        f["label"] = label
    if cut:
        f["cut"] = cut  # η κάρτα γράφει από πόσες σελίδες βγήκε η περίληψη
    if not f["title"] or not f["sum"]:
        return None, "δεν βγήκε περίληψη"
    if key(f) in have:
        return None, f"υπάρχει ήδη ({f['act']})"
    return f, ""


def report(log, left):
    """Ό,τι έγινε, με απλά λόγια, στη σελίδα της εκτέλεσης στο Actions."""
    rows = ["## Τι έκανε το ρομπότ σήμερα", ""]
    for head, kind in (("Μπήκαν στη σελίδα", "in"), ("Διαβάστηκαν και δεν μπήκαν", "no"), ("Προσπεράστηκαν μόνο από τον τίτλο", "skip")):
        got = [(t, l, w) for k, t, l, w in log if k == kind]
        rows += [f"### {head}: {len(got)}"] + [f"- [{re.sub(r'[][<>`]', ' ', t)[:140]}]({l})" + (f": **{w}**" if w else "") for t, l, w in got] + [""]
    if left:
        rows.append(f"Μένουν {left} για την επόμενη φορά.")
    print("\n".join(rows))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as h:
            h.write("\n".join(rows) + "\n")


# ---- Καταργήσεις: όταν ένα έγγραφο καταργεί ρητά και ολόκληρο κάποιο άλλο, το παλιό φεύγει από τη σελίδα ----
REPEAL = re.compile(r"καταργ(?:ειται|ουνται)|παυ(?:ει|ουν) να ισχυ(?:ει|ουν)|ανακαλ(?:ειται|ουνται)|αντικαθιστ(?:αται|ανται)")
PARTIAL = re.compile(r"αρθρ|\bπαρ\.|παραγραφ|\bπερ\.|περιπτωσ|εδαφι|κεφαλαι|παραρτημα|φραση|πινακα|διαταξ|ωσ προσ|τροποποι|οποι[αο]|συμφωνα|ισχυει|κατα το μερος")
STOP = re.compile(r"(?<!\bαρ)(?<!\bαριθ)(?<!\bαριθμ)(?<!\bπρωτ)(?<!\bστοιχ)(?<!\bοικ)(?<!\b[α-ω])\.\s+(?=[^\s\d]|\d+\.)|;|(?<!το )(?<!του )\bαρθρο \d+ ")


def clauses(text):
    """Τα κομμάτια του κειμένου που λένε τι καταργείται."""
    t = plain(text)
    for m in REPEAL.finditer(t):
        after = t[m.end():m.end() + 700]
        end = STOP.search(after)
        yield after[:end.start()] if end else after
        before = STOP.split(t[max(0, m.start() - 400):m.start()])[-1] or ""
        if re.search(r"(αποφαση|εγκυκλιοσ|αποφασεισ|εγκυκλιοι)[^,;]{0,60}$", before):  # «η τάδε απόφαση καταργείται»
            yield before


def mention(clause, f):
    """Θέση όπου η φράση αναφέρει το έγγραφο f με αριθμό και χρονιά, αλλιώς None."""
    year = f["date"][:4]
    m = re.match(r"([ΑΒ])΄ (\d+)", f["no"])
    spots = []
    if m:
        s = {"Α": "[αa]", "Β": "[βb]"}[m[1]]
        spots += re.finditer(rf"(?<!\w){s}\s?[΄’'′`´‘]?\s?{m[2]}(?!\d)", clause)
    n = re.search(r"\d{4,6}", f["act"])
    if n and not f["act"].startswith("Νόμος"):
        spots += re.finditer(rf"(?<!\d){n[0]}(?!\d)", clause)
    for x in sorted(spots, key=lambda x: x.start()):
        if year in clause[max(0, x.start() - 45):x.end() + 45]:
            return x.start()
    return None


def repealed_by(text, new, items):
    """(ολόκληρα καταργημένα, αναφορές που θέλουν μάτι)"""
    gone, check = [], []
    for c in clauses(text):
        for f in items:
            if f is new or f["date"] >= new["date"] or f in gone:
                continue
            at = mention(c, f)
            if at is not None:
                (check if PARTIAL.search(c[:at]) else gone).append(f)
    return gone, [f for f in check if f not in gone]


def drop_repealed(data, seen):
    """Κάθε έγγραφο ελέγχεται μία φορά, δωρεάν, χωρίς credits. Όσα φεύγουν κρατιούνται στο data["old"]."""
    for new in sorted(data["feks"], key=lambda f: f["date"]):
        k = "rep:" + key(new)
        if seen.get(k, 0) == "ok" or seen.get(k, 0) >= 3 or new.get("label"):  # label = άρθρο, όχι το ίδιο το έγγραφο
            continue
        try:
            text = pdf_text(new["url"])
            if len(text) < 300:
                raise ValueError("το PDF δεν έχει κείμενο, μάλλον είναι σαρωμένο")
        except Exception as e:
            seen[k] = seen.get(k, 0) + 1
            print(f"Κατάργηση, δεν διαβάστηκε {new['no']} {new['act']}: {e}")
            continue
        seen[k] = "ok"
        gone, check = repealed_by(text, new, data["feks"])
        for f in gone:
            data["feks"].remove(f)
            data.setdefault("old", []).append({**f, "by": f"{new['no']}, {new['act']}"})
            print(f"::notice::ΕΦΥΓΕ {f['no']} {f['act']} «{f['title']}», το κατάργησε {new['no']} {new['act']}")
        for f in check:
            print(f"::warning::ΔΕΣ ΤΟ: {new['no']} {new['act']} αλλάζει ή καταργεί ένα μέρος από {f['no']} {f['act']}. Έμεινε στη σελίδα.")


def main():
    if not KEY:
        sys.exit("Λείπει το μυστικό FIRECRAWL_API_KEY. Δες το βήμα 3 στις οδηγίες.")
    load_pypdf()  # χωρίς αυτό δεν διαβάζονται τα έγγραφα: καλύτερα να σταματήσει κόκκινο παρά να χάνει εγκυκλίους
    html = open(PAGE, encoding="utf-8").read()
    m = re.search(r'(<script type="application/json" id="data">)(.*?)(</script>)', html, re.S)
    data = json.loads(m[2])
    seen = json.load(open(SEEN, encoding="utf-8")) if os.path.exists(SEEN) else {}
    first, ok, log, names = not seen, 0, [], {}
    found = [l for l in RECHECK if seen.get(l) in AGAIN]
    try:
        for name, page, pattern in SOURCES:
            try:
                d = scrape(page, ["markdown"])
            except RuntimeError as e:
                print(f"{name}: δεν άνοιξε ({e})")
                continue
            ok += 1
            hits = []
            for text, link in re.findall(r'\[((?:[^\[\]]|\\.|\[[^\]]*\])*)\]\(<?([^)\s>]+)', d.get("markdown") or ""):
                link = urllib.parse.urljoin(page, link).split("#")[0]
                if not re.search(pattern, link) or link in seen or link in hits or link in found \
                        or ("alfavita" in page and not OFFICIAL.search(text) and not OFFICIAL.search(link)):
                    continue
                names[link] = clean(re.sub(r"!\[[^\]]*\]\([^)]*\)|[*_#\\\\]", " ", text), 140) or link
                if SKIP.search(text) and not KEEP.search(text):
                    seen[link] = "τίτλος"
                    log.append(("skip", names[link], link, ""))
                    continue
                hits.append(link)
            print(f"{name}: {len(hits)} νέα")
            if first:  # πρώτη φορά: ένα από κάθε πηγή για δοκιμή, τα υπόλοιπα θεωρούνται γνωστά
                for l in hits[1:]:
                    seen[l] = "ok"
                hits = hits[:1]
            found += hits
        if not ok:
            sys.exit("Δεν άνοιξε καμία πηγή.")
        found.sort(key=lambda l: l not in RECHECK and not re.search(r"egkykl|enkykl|fek", l))  # πρώτα όσα είναι σίγουρα εγκύκλιοι ή ΦΕΚ
        have = {key(f) for f in data["feks"] + data.get("old", [])}  # ό,τι καταργήθηκε δεν ξαναμπαίνει
        for link in found[:MAX_NEW]:
            print("Διαβάζω:", link)
            try:
                f, why = process(link, have, data["feks"])
            except RuntimeError as e:
                n = seen.get("fail:" + link, 0) + 1  # ξαναδοκιμάζει έως 3 φορές
                print("  πρόβλημα:", e)
                seen["fail:" + link] = n
                if n >= 3:
                    seen[link] = "ok"
                continue
            seen[link] = "μπήκε" if f else "όχι: " + why
            if f:
                have.add(key(f))
                data["feks"].append(f)
            log.append(("in", f"{f['no']} {f['act']}, {f['title']}", link, "") if f else ("no", names.get(link, link), link, why))
    except NoCredits:
        print("::warning::Τελείωσαν τα δωρεάν credits του Firecrawl για αυτόν τον μήνα.")
    report(log, max(0, len(found) - MAX_NEW))
    drop_repealed(data, seen)
    if ok:
        data["updated"] = TODAY.isoformat()
    data["feks"].sort(key=lambda f: f["date"], reverse=True)
    rows, old = (",\n".join(json.dumps(f, ensure_ascii=False).replace("<", "\\u003c") for f in data.get(k, [])) for k in ("feks", "old"))
    block = '\n{"updated":%s,"feks":[\n%s\n],"old":[\n%s\n]}\n' % (json.dumps(data["updated"]), rows, old)
    open(PAGE, "w", encoding="utf-8").write(html[:m.start(2)] + block + html[m.end(2):])
    json.dump(seen, open(SEEN, "w", encoding="utf-8"), ensure_ascii=False, indent=0)


if __name__ == "__main__":
    main()
