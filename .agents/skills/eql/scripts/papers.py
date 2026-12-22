"""Bounded searches of public bibliographic indexes. No paper URLs are fetched."""

import html
import itertools
import json
import re
import time
import unicodedata
from datetime import date, timedelta
from http.client import HTTPException
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree as ET

ROWS = 12
MAX_BYTES = 3_000_000
STOP_WORDS = """the an a in is it are was were to from as with this that which for and of by or on
be we i show shows prove proves proven can be has have been than at into if then any proposed
result new eql using holds find found our there exists such"""
STOP = set(STOP_WORDS.split())


def clean(value):
    text = "".join(c if c.isprintable() else " " for c in str(value or ""))
    return " ".join(text.split())


def tokens(text):
    return re.findall(r"[^\W_]+(?:\.\d+)?", unicodedata.normalize("NFKC", text).casefold())


def words(text):
    return list(dict.fromkeys(t for t in tokens(text) if t not in STOP))


def pairs(text):
    # Preserve word order and repetitions, even when other ranking features use sets.
    terms = tokens(text)
    return {(a, b) for a, b in itertools.pairwise(terms) if a not in STOP and b not in STOP}


def queries(claim, custom):
    """Custom queries completely replace automatic terms for private projects."""
    if custom:
        if len(custom) > 3 or any(not words(q) or len(q) > 180 for q in custom):
            raise ValueError("use up to three search phrases of 1–180 characters")
        return list(dict.fromkeys(clean(q) for q in custom))
    terms = words(claim)
    focus = [w for w in terms if len(w) > 2 and not w.isnumeric()]
    if not terms:
        raise ValueError("supply a descriptive --query")
    broad = focus[:3] if len(focus) >= 3 else terms[:4]
    return list(dict.fromkeys(" ".join(q)[:180] for q in (terms[:10], broad)))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(url):
    request = Request(url, headers={"User-Agent": "eql/1.0 (literature search)"})
    with build_opener(NoRedirect()).open(request, timeout=10) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("oversized response")
    return data


def doi(value):
    name = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", clean(value).lower())
    return name if re.fullmatch(r"10\.\d{4,9}/\S+", name) else ""


def paper(title, abstract, authors, published, identifier, link):
    identifier = doi(identifier)
    if identifier and not link:
        link = "https://doi.org/" + quote(identifier, safe="/")
    return {
        "title": clean(title)[:600],
        "abstract": clean(abstract)[:5500],
        "authors": clean(", ".join(a for a in authors[:3] if a))[:240],
        "published": clean(published),
        "doi": identifier,
        "url": link,
    }


def arxiv(query, before):
    end = (before - timedelta(days=1)).strftime("%Y%m%d")
    terms = " AND ".join("all:" + term for term in words(query))
    params = {
        "search_query": f"{terms} AND submittedDate:[199001010000 TO {end}2359]",
        "max_results": ROWS,
        "sortBy": "relevance",
    }
    data = fetch("https://export.arxiv.org/api/query?" + urlencode(params))
    if b"<!DOCTYPE" in data.upper():
        raise ValueError("unexpected XML")
    root = ET.fromstring(data)
    if root.tag != "{http://www.w3.org/2005/Atom}feed":
        raise ValueError("invalid feed")
    for e in root.findall("{*}entry"):
        entry_id = e.findtext("{*}id", "")
        match = re.fullmatch(r"https?://arxiv\.org/abs/([a-zA-Z0-9./-]+)", entry_id)
        if not match or ".." in match[1]:
            raise ValueError("arXiv error entry")
        authors = [a.text or "" for a in e.findall("{*}author/{*}name")]
        # The retrieved abstract belongs to this revision, not necessarily version 1.
        yield paper(
            e.findtext("{*}title"),
            e.findtext("{*}summary"),
            authors,
            (e.findtext("{*}updated") or e.findtext("{*}published", ""))[:10],
            e.findtext("{*}doi"),
            "https://arxiv.org/abs/" + match[1],
        )


def openalex(query, before):
    params = {
        "search": query,
        "per_page": ROWS,
        "filter": f"to_publication_date:{before - timedelta(days=1)},is_retracted:false",
        "select": "id,title,authorships,publication_date,doi,abstract_inverted_index",
    }
    data = json.loads(fetch("https://api.openalex.org/works?" + urlencode(params)))
    if not isinstance(data["results"], list):
        raise TypeError("invalid OpenAlex response")
    for item in data["results"]:
        positions = [
            (pos, word)
            for word, indices in (item.get("abstract_inverted_index") or {}).items()
            for pos in indices
        ]
        abstract = " ".join(word for _, word in sorted(positions)[:1500])
        authors = [a["author"].get("display_name") or "" for a in item.get("authorships", [])]
        url = item["id"]
        if not re.fullmatch(r"https://openalex\.org/W\d+", url):
            raise ValueError("invalid OpenAlex ID")
        yield paper(
            item["title"],
            abstract,
            authors,
            item.get("publication_date"),
            item.get("doi"),
            "" if doi(item.get("doi")) else url,
        )


def crossref(query, before):
    params = {
        "query.bibliographic": query,
        "filter": f"until-pub-date:{before - timedelta(days=1)}",
        "rows": ROWS,
        "select": "DOI,title,abstract,author,published",
    }
    data = json.loads(fetch("https://api.crossref.org/works?" + urlencode(params)))
    if not isinstance(data["message"]["items"], list):
        raise TypeError("invalid Crossref response")
    for item in data["message"]["items"]:
        parts = item.get("published", {}).get("date-parts", [[]])[0]
        published = "-".join(f"{x:02d}" for x in parts if isinstance(x, int))
        authors = [a.get("family") or a.get("name") or "" for a in item.get("author", [])]
        abstract = html.unescape(re.sub("<[^>]+>", " ", item.get("abstract") or ""))
        yield paper((item.get("title") or [""])[0], abstract, authors, published, item["DOI"], "")


PROVIDERS = {"arXiv": (arxiv, 3.1), "OpenAlex": (openalex, 0.2), "Crossref": (crossref, 1.1)}
ERRORS = (
    ImportError,
    OSError,
    HTTPException,
    ET.ParseError,
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    AttributeError,
)


def earlier(value, before):
    # A partial date qualifies only if its entire known period predates the cutoff.
    try:
        if len(value) == 4:
            return date(int(value), 12, 31) < before
        if len(value) == 7:
            month = date.fromisoformat(value + "-01")
            return ((month.replace(day=28) + timedelta(days=4)).replace(day=1)) <= before
        return date.fromisoformat(value) < before
    except (ValueError, OverflowError):
        return False


def collect(phrases, before, progress):
    papers, log, last, blocked = [], [], {}, set()
    for phrase in phrases:
        for name, (lookup, spacing) in PROVIDERS.items():
            if name in blocked:
                continue
            progress(f"Searching {name} · {phrase}")
            delay = last.get(name, 0) + spacing - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            entry = {"index": name, "query": phrase}
            try:
                results = list(lookup(phrase, before))
                accepted = 0
                for p in results:
                    if p["title"] and p["url"] and earlier(p["published"], before):
                        papers.append(dict(p, indexes=[name]))
                        accepted += 1
                entry.update(returned=len(results), accepted=accepted)
            except ERRORS as exc:
                code = getattr(exc, "code", None)
                entry["error"] = f"HTTP {code}" if code else type(exc).__name__
                blocked.add(name)
            last[name] = time.monotonic()
            log.append(entry)
    return papers, log


def lead_author(p):
    name = p["authors"].partition(",")[0].split()
    return name[-1].casefold() if name else ""


def merge(records):
    unique = []
    for p in records:
        title = p["title"].casefold()
        match = next(
            (
                old
                for old in unique
                if old["url"] == p["url"]
                or (p["doi"] and p["doi"] == old["doi"])
                or (
                    len(title) >= 18
                    and old["title"].casefold() == title
                    and lead_author(p)
                    and lead_author(p) == lead_author(old)
                )
            ),
            None,
        )
        if not match:
            unique.append(p.copy())
            continue
        indexes = sorted(set(match["indexes"] + p["indexes"]))
        # Keep date, text and locator together. Never backdate a later abstract.
        if (bool(p["abstract"]), p["url"].startswith("https://arxiv.org/"), len(p["abstract"])) > (
            bool(match["abstract"]),
            match["url"].startswith("https://arxiv.org/"),
            len(match["abstract"]),
        ):
            match.update(p)
        match["indexes"] = indexes
    return unique


def conflicting_terms(claim, missing, abstract):
    """Screen for absent quantities and opposing qualifiers before raising a wording alert."""
    if any(word[0].isdigit() for word in missing):
        return True

    # A shared method alone does not establish a result on a different dataset.
    for scope in re.findall(
        r"\b(?:evaluated|tested|trained|validated|benchmarked)\s+(?:on|using)\s+([^.,;!?]+)",
        claim,
        re.IGNORECASE,
    ):
        dataset = set(words(scope)) - {"data", "dataset", "datasets", "set", "test", "training"}
        if dataset and dataset <= missing:
            return True

    def qualifiers(text):
        return set(re.findall(r"\b(without|with|not)\s+(\w+)", text.casefold()))

    source = qualifiers(abstract)
    for qualifier, subject in qualifiers(claim):
        if (qualifier, subject) in source:
            continue
        if (
            qualifier == "not"
            or (("without" if qualifier == "with" else "with"), subject) in source
        ):
            return True
    return False


def rank(claim, records, phrases):
    target = set(words(claim))
    search = set(words(" ".join(phrases)))
    adjacent = set().union(*(pairs(phrase) for phrase in phrases))
    ranked = []
    for p in merge(records):
        title = set(words(p["title"]))
        abstract = set(words(p["abstract"]))
        common = target & (title | abstract)
        query_overlap = search & (title | abstract)
        if not common and not query_overlap:
            continue
        coverage = len(common) / max(1, len(target))
        score = (
            coverage * 5
            + len(title & target) * 2 / max(1, len(target))
            + len(query_overlap) / max(1, len(search))
            + 0.25 * bool(abstract)
        )
        if adjacent:
            if adjacent.intersection(pairs(p["title"])):
                score += 2
            elif adjacent.intersection(pairs(p["abstract"])):
                score += 1
        exact = len(target) >= 3 and any(
            clean(claim).rstrip(".") == sentence.rstrip(".")
            for sentence in re.split(r"(?<=[.!?])\s+", p["abstract"])
        )
        if exact:
            label = "matching sentence"
            score += 10
        elif (
            coverage >= 0.7
            and len(common) >= 3
            and abstract
            and not conflicting_terms(claim, target - common, p["abstract"])
        ):
            label = "close wording"
        else:
            label = "topic overlap"
        ranked.append(
            dict(
                p,
                score=round(score, 3),
                signal=label,
                overlap=sorted(common),
                missing=sorted(target - common),
            )
        )
    return sorted(ranked, key=lambda p: -p["score"])
