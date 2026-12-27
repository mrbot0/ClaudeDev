"""Dati strutturati JSON-LD di pagine HTML già scaricate o costruite (S15 del piano 2F). Nessuna rete.

`RULES` è una tabella chiusa: per ogni tipo le proprietà che Google dichiara obbligatorie per il risultato
arricchito, con la pagina da cui vengono. Un tipo che non c'è si dichiara, non si approva. La tabella copia la
documentazione alla data di `CHECKED`: quando cambia, si rilegge la fonte e si aggiornano righe e data.

Vale solo il JSON-LD che un motore di ricerca legge: non quello in un commento, in un `<template>` o in un
altro elemento che il browser non interpreta. Il testo della pagina è un dato: nei messaggi entrano tipi e
nomi di proprietà, mai i valori."""
import datetime
import json
import re
from pathlib import Path

from avt import inputs
from avt.errors import AvtError
from avt.paths import rel_posix
from avt.redact import redact
from avt.result import Detail
from avt.text import CappedDetails, clip
from avt.walk import bounded_walk

SOURCE = "https://developers.google.com/search/docs/appearance/structured-data/"
CHECKED = "2026-12-27"
# tipo -> (pagina della fonte, proprietà). `a|b`: almeno una; `a.b`: dentro ogni valore di `a`. Le offerte si
# controllano da chi le contiene: solo un prodotto o un'applicazione devono dire il prezzo.
RULES: dict[str, tuple[str, tuple[str, ...]]] = {
    "AggregateRating": ("review-snippet", ("ratingValue", "ratingCount|reviewCount")),
    "AggregateOffer": ("product-snippet", ()),
    "Article": ("article", ()),
    "BreadcrumbList": ("breadcrumb", ("itemListElement",)),
    "Dataset": ("dataset", ("name", "description")),
    "DiscussionForumPosting": ("discussion-forum", ("author.name", "datePublished", "text|image|video|url")),
    "Event": ("event", ("name", "startDate", "location.address")),
    "JobPosting": ("job-posting", ("title", "description", "datePosted", "hiringOrganization",
                                   "jobLocation|applicantLocationRequirements")),
    "LocalBusiness": ("local-business", ("name", "address")),
    "Offer": ("product-snippet", ()),
    "Organization": ("organization", ()),
    "Product": ("product-snippet", ("name", "review|aggregateRating|offers")),
    "ProfilePage": ("profile-page", ("mainEntity.name|mainEntity.alternateName",)),
    "QAPage": ("qapage", ("mainEntity.name", "mainEntity.answerCount",
                          "mainEntity.acceptedAnswer.text|mainEntity.suggestedAnswer.text")),
    "Recipe": ("recipe", ("name", "image")),
    "Review": ("review-snippet", ("author", "reviewRating.ratingValue")),
    "SoftwareApplication": ("software-app", ("name", "offers.price", "aggregateRating|review")),
    "VideoObject": ("video", ("name", "thumbnailUrl", "uploadDate")),
    "WebSite": ("../site-names", ("name", "url")),
}
# non tutti i sottotipi: quelli che le stesse pagine nominano, e `Dentist`, che lo è per schema.org
_SAME = {"NewsArticle": "Article", "BlogPosting": "Article", "SocialMediaPosting": "DiscussionForumPosting",
         "MobileApplication": "SoftwareApplication", "WebApplication": "SoftwareApplication",
         "OnlineStore": "Organization", **dict.fromkeys((
             "DaySpa", "Dentist", "Electrician", "HealthClub", "Locksmith", "Pharmacy", "Plumber", "Restaurant",
             "Store"), "LocalBusiness")}
# che cosa serve a un'offerta di un prodotto o di un'applicazione
_OFFERS = {"Offer": ("price|priceSpecification.price",), "AggregateOffer": ("lowPrice", "priceCurrency")}
_SELLERS = {"Product": "product-snippet", "SoftwareApplication": "software-app"}
# in più, per una pagina dove si compra (il prezzo deve anche essere maggiore di zero)
MERCHANT = ("merchant-listing", ("image", "offers.priceCurrency|offers.priceSpecification.priceCurrency"))
_RETIRED = {"FAQPage": "dal 7 maggio 2026 Google non mostra più i risultati arricchiti delle FAQ"}
# dentro un altro nodo si controllano solo questi: gli altri descrivono il nodo che li contiene
_NESTED = {"AggregateRating", "Review", "VideoObject"}
# il valore di queste proprietà deve essere un nodo di questi tipi
_VALUES = {"offers": ("Offer", "AggregateOffer"), "aggregateRating": ("AggregateRating",), "review": ("Review",)}
_FORMATS = {"price": "price", "lowPrice": "price", "highPrice": "price", "priceCurrency": "currency",
            "ratingValue": "rating", "ratingCount": "count", "reviewCount": "count", "answerCount": "count",
            "startDate": "date", "uploadDate": "date", "datePosted": "date", "datePublished": "date"}
_EXPECTED = {"price": "un numero con il punto decimale, senza simbolo né migliaia", "count": "un numero intero",
             "currency": "un codice ISO 4217 di tre lettere (EUR)",
             "rating": "un numero con il punto decimale, una frazione (6 / 10) o una percentuale (60%)",
             "date": "una data ISO 8601 (2026, 2026-12-27 o 2026-12-27T19:30:00+01:00)"}
_PATTERNS = {"price": re.compile(r"\d{1,15}(?:\.\d{1,10})?"),
             "rating": re.compile(r"\d{1,9}(?:\.\d{1,10})?(?: ?%| ?/ ?\d{1,9})?"),
             "count": re.compile(r"\d{1,15}"), "currency": re.compile(r"[A-Z]{3}")}
_DATE = re.compile(r"(\d{4}-\d\d-\d\d)(?:T(\d\d:\d\d(?::\d\d)?)(?:\.\d{1,9})?(?:Z|[+-]\d\d:?\d\d)?)?")

MAX_WALK_ENTRIES = 50_000
MAX_FILES = 5000
MAX_TOTAL_BYTES = 200 * 1024 * 1024
MAX_NODES = 100_000
MAX_DEPTH = 50
_KIND = "application/ld+json"
_CONTEXT = re.compile(r"https?://(?:www\.)?schema\.org/?", re.I)
_TYPE = re.compile(r"[A-Za-z][A-Za-z0-9]{0,99}")

# ---- HTML: solo ciò che serve a trovare gli script vivi, a costo lineare
_TAG = re.compile(r"<(/?)([A-Za-z][^\s/>]*)")
_NAME = re.compile(r"[\s/]*([^\s/>=][^\s/>=]*)\s*(=)?\s*")
_BARE = re.compile(r"[^\s>]*")
# il contenuto di questi elementi non è marcatura, o non fa parte della pagina
_INERT = {name: re.compile(rf"</{name}(?=[\s/>])", re.I) for name in (
    "script", "style", "textarea", "title", "noscript", "template", "iframe", "xmp", "noembed", "noframes")}


def _attributes(text: str, at: int) -> tuple[dict[str, str], int]:
    """(attributi, posizione dopo `>`) di un tag; `-1` se il file finisce prima che si chiuda."""
    found: dict[str, str] = {}
    while True:
        match = _NAME.match(text, at)
        if not match:
            end = text.find(">", at)
            return found, end + 1 if end >= 0 else -1
        name, at, value = match[1].lower(), match.end(), ""
        if match[2]:
            if text[at:at + 1] in ("'", '"'):
                end = text.find(text[at], at + 1)
                if end < 0:
                    return found, -1
                value, at = text[at + 1:end], end + 1
            else:
                bare = _BARE.match(text, at)
                value, at = bare[0], bare.end()
        found.setdefault(name, value)


def _scripts(text: str) -> tuple[list[tuple[int, str]], bool]:
    """([(riga, testo) degli script JSON-LD vivi], la pagina ha anche microdata o RDFa)."""
    out, other, at, line, last = [], False, 0, 1, 0
    while (at := text.find("<", at)) >= 0:
        if text.startswith("<!--", at):
            short = text[at + 4:at + 6]
            end = at + 4 if short[:1] == ">" else at + 5 if short == "->" else text.find("-->", at + 4)
            if end < 0:
                break
            at = end + 1 if text[end] == ">" else end + 3
            continue
        tag = _TAG.match(text, at)
        if not tag:
            at += 1
            continue
        name, start = tag[2].lower(), at
        attributes, at = _attributes(text, tag.end())
        if at < 0:
            break
        if tag[1]:
            continue
        other = other or "itemscope" in attributes or "typeof" in attributes
        if name in _INERT:
            end = _INERT[name].search(text, at)
            if not end:
                break
            if name == "script" and attributes.get("type", "").split(";")[0].strip().lower() == _KIND:
                line, last = line + text.count("\n", last, start), start
                out.append((line, text[at:end.start()]))
            at = end.start()
    return out, other


# ---- JSON-LD
class _Unreadable(Exception):
    pass


def _pairs(items: list) -> dict:
    out = dict(items)
    if len(out) != len(items):
        raise _Unreadable("una chiave è ripetuta nello stesso oggetto")
    return out


def _refuse(_name):
    raise _Unreadable("NaN e Infinity non sono JSON")


def _parse(text: str):
    try:
        return json.loads(text, object_pairs_hook=_pairs, parse_constant=_refuse)
    except json.JSONDecodeError as exc:
        raise _Unreadable(f"non è JSON valido (riga {exc.lineno} del blocco)") from None
    except (ValueError, RecursionError):
        raise _Unreadable("non è JSON valido") from None


def _is_schema_org(context) -> bool:
    if isinstance(context, list):
        return any(_is_schema_org(item) for item in context if not isinstance(item, list))
    if isinstance(context, dict):
        context = context.get("@vocab")
    return isinstance(context, str) and bool(_CONTEXT.fullmatch(context.strip()))


def _list(value) -> list:
    return value if isinstance(value, list) else [value]


def _types(node: dict) -> list[str]:
    """I tipi del nodo, senza il prefisso di schema.org; un tipo che non è un nome diventa `?`."""
    out = []
    for value in _list(node.get("@type")):
        name = re.sub(r"^(?:https?://(?:www\.)?schema\.org/|schema:)", "", value) if isinstance(value, str) else ""
        out.append(name if _TYPE.fullmatch(name) else "?")
    return out


def _empty(value) -> bool:
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, list):
        return all(_empty(item) for item in value)
    return value is None or value == {}


class _Page:
    def __init__(self, rel: str, details: CappedDetails, count: dict[str, int]):
        self.rel, self.details, self.count = rel, details, count
        self.ids: dict[str, dict] = {}
        self.parts: dict[str, list[dict]] = {}  # i nodi con lo stesso `@id`, anche in blocchi diversi
        self.referenced: set[str] = set()  # `@id` a cui un altro nodo rimanda
        self.checked = 0
        self.nodes = 0
        self.unknown: dict[str, int] = {}

    def error(self, line: int, message: str) -> None:
        self.details.add(Detail("STRUCTURED_DATA_INVALID", "error", message, clip(f"{self.rel}:{line}")))

    def note(self, message: str, line: int | None = None) -> None:
        self.details.add(Detail("TYPE_NOT_CHECKED", "warning", message,
                                clip(self.rel + (f":{line}" if line else ""))))

    # ---- raccolta
    def block(self, line: int, text: str) -> list[tuple[int, dict]]:
        """I nodi principali di un blocco; i nodi con `@id` si ricordano per i riferimenti."""
        try:
            data = _parse(text)
        except _Unreadable as exc:
            self.error(line, f"JSON-LD illeggibile: {exc}")
            return []
        out = []
        for root in _list(data):
            if not isinstance(root, dict):
                self.error(line, "JSON-LD illeggibile: serve un oggetto o un elenco di oggetti")
                continue
            if not _is_schema_org(root.get("@context")):
                self.error(line, "Manca `@context`, o non è https://schema.org")
                continue
            graph = root.get("@graph")
            nodes = [root] if graph is None or "@type" in root else []
            nodes += [n for n in _list(graph) if isinstance(n, dict)] if graph is not None else []
            if not nodes:
                self.error(line, "`@graph` senza nodi")
            out += [(line, node) for node in nodes]
        return out

    def remember(self, line: int, node: dict) -> bool:
        """Registra gli `@id` dei nodi veri, a ogni livello. Falso se il blocco è troppo grande o profondo."""
        stack, named = [(node, 0)], []
        while stack:
            item, depth = stack.pop()
            self.nodes += 1
            if self.nodes > MAX_NODES or depth > MAX_DEPTH:
                self.error(line, f"Oltre {MAX_NODES} nodi o {MAX_DEPTH} livelli: non viene controllato")
                return False
            if isinstance(item, dict):
                name = item.get("@id")
                if isinstance(name, str) and len(item) > 1:
                    named.append(item)
                elif isinstance(name, str):
                    self.referenced.add(name)
                stack += [(v, depth + 1) for v in item.values() if isinstance(v, (dict, list))]
            else:
                stack += [(v, depth + 1) for v in item if isinstance(v, (dict, list))]
        for item in named:
            self.parts.setdefault(item["@id"], []).append(item)
        return True

    def join(self) -> None:
        """Le parti di un nodo diviso in più blocchi: per JSON-LD sono un nodo solo, con i valori di tutte."""
        for name, parts in self.parts.items():
            values: dict[str, dict[str, object]] = {}
            for part in parts if len(parts) > 1 else ():
                for key, value in part.items():
                    for item in _list(value):
                        values.setdefault(key, {}).setdefault(json.dumps(item, sort_keys=True), item)
            self.ids[name] = {key: list(found.values())[0] if len(found) == 1 else list(found.values())
                              for key, found in values.items()} or parts[0]

    def follow(self, value):
        """Il nodo intero di un oggetto con `@id`; con il solo `@id` è un rimando, che può non portare a niente."""
        if not isinstance(value, dict) or "@id" not in value:
            return value
        name = value["@id"]
        return self.ids.get(name if isinstance(name, str) else "", None if len(value) == 1 else value)

    # ---- regole
    def missing(self, node, path: str) -> bool:
        """La proprietà manca, o manca in uno dei valori lungo il percorso."""
        name, _, rest = path.partition(".")
        node = self.follow(node)
        value = node.get(name) if isinstance(node, dict) else None
        if _empty(value):
            return True
        if not rest:
            return all(self.follow(item) is None for item in _list(value))
        return any(self.missing(item, rest) for item in _list(value))

    def check(self, nodes: list[tuple[int, dict]]) -> None:
        """I nodi principali e quelli annidati che hanno regole proprie, ognuno una volta sola."""
        self.join()
        whole: dict[int, tuple[int, dict]] = {}
        for line, part in nodes:
            node = self.follow(part) or part
            whole.setdefault(id(node), (line, node))
        nodes = list(whole.values())
        for line, node in nodes:
            self.one(line, node, "", True)
        stack = [(line, value, f"{name}.") for line, node in reversed(nodes) for name, value in node.items()]
        seen = {id(node) for _, node in nodes}
        while stack:
            line, item, inside = stack.pop()
            item = self.follow(item) if not inside.startswith("@") else None
            if isinstance(item, list):
                stack += [(line, child, inside) for child in item]
            elif isinstance(item, dict) and id(item) not in seen:
                seen.add(id(item))
                self.one(line, item, inside, False)
                stack += [(line, value, name if name.startswith("@") else f"{inside}{name}.")
                          for name, value in item.items() if isinstance(value, (dict, list))]

    def one(self, line: int, node: dict, inside: str, top: bool) -> None:
        types = _types(node) if "@type" in node else []
        if top and not types:
            self.error(line, "Un nodo senza `@type`: i motori di ricerca lo ignorano")
        applied, dates = set(), set()
        for name in types:
            known = _SAME.get(name, name)
            if known not in RULES:
                if top:
                    self.unknown[name] = self.unknown.get(name, 0) + 1
                continue
            if top:
                self.checked += 1
                self.count[name] = self.count.get(name, 0) + 1
            if known in applied:
                continue
            applied.add(known)
            if known in _SELLERS:
                self.offers(line, known, node, clip(redact(inside), 80), top)
            if top or known in _NESTED:
                self.apply(line, known, node, clip(redact(inside), 80))
                dates |= {need for need in RULES[known][1] if _FORMATS.get(need) == "date"}
        self.formats(line, types[0] if types else "Nodo", node, clip(redact(inside), 80), dates)

    def offers(self, line: int, kind: str, node: dict, inside: str, top: bool) -> None:
        """Il prezzo di ciò che si vende, e per un prodotto ciò che serve in più alle pagine dove si compra."""
        offers = [offer for offer in map(self.follow, _list(node.get("offers"))) if isinstance(offer, dict)]
        for name, required in _OFFERS.items():
            for need in required:
                if any(name in _types(offer) and all(self.missing(offer, path) for path in need.split("|"))
                       for offer in offers):
                    self.error(line, f"{kind}: manca {inside}offers.{need.replace('|', ' o ')} (fonte: "
                               f"{_SELLERS[kind]})")
        if kind != "Product" or not top or not offers or not all("Offer" in _types(offer) for offer in offers):
            return
        source, required = MERCHANT
        lacks = [f"manca {need.replace('|', ' o ')}" for need in required
                 if all(self.missing(node, path) for path in need.split("|"))]
        if any(self.free(offer) for offer in offers):
            lacks.append("il prezzo deve essere maggiore di zero")
        if lacks:
            self.details.add(Detail("STRUCTURED_DATA_INVALID", "warning", "Product: se in questa pagina si compra, non "
                                    f"basta: {'; '.join(lacks)} (fonte: {source})", clip(f"{self.rel}:{line}")))

    def free(self, offer: dict) -> bool:
        """Il prezzo attivo è zero: `price`, o se non c'è quello di `priceSpecification`."""
        places = [offer] if not _empty(offer.get("price")) else map(self.follow, _list(offer.get("priceSpecification")))
        return any(self._fits("price", price) and float(price) == 0 for place in places if isinstance(place, dict)
                   for price in _list(place.get("price")))

    def apply(self, line: int, kind: str, node: dict, inside: str) -> None:
        source, required = RULES[kind]
        # la recensione dentro un prodotto parla del prodotto; da sola deve dire di che cosa
        if kind in ("AggregateRating", "Review") and not inside and node.get("@id") not in self.referenced:
            required += ("itemReviewed.name",)
        if kind == "JobPosting" and not _empty(node.get("jobLocation")):
            required += ("jobLocation.address.addressCountry",)
        elif kind == "JobPosting" and not _empty(node.get("applicantLocationRequirements")):
            required += ("jobLocationType",)
        elif kind == "QAPage" and self.unanswered(node):  # la domanda è valida, il risultato arricchito no
            required = required[:-1]
        for need in required:
            if all(self.missing(node, path) for path in need.split("|")):
                self.error(line, f"{kind}: manca {inside}{need.replace('|', ' o ')} (fonte: {source})")
        for name, allowed in _VALUES.items():
            for value in map(self.follow, _list(node[name]) if not _empty(node.get(name)) else ()):
                if not isinstance(value, dict) or not set(_types(value)) & set(allowed):
                    self.error(line, f"{kind}: {inside}{name} deve essere un nodo {' o '.join(allowed)}")
                    break
        if kind == "BreadcrumbList":
            self.crumbs(line, _list(node.get("itemListElement")))

    def unanswered(self, node: dict) -> bool:
        questions = [self.follow(item) for item in _list(node.get("mainEntity"))]
        return all(isinstance(q, dict) and str(q.get("answerCount")) == "0" for q in questions)

    def crumbs(self, line: int, items: list) -> None:
        items = [self.follow(item) for item in items]
        if len(items) < 2:
            self.error(line, "BreadcrumbList: servono almeno due ListItem (fonte: breadcrumb)")
        positions = []
        for number, item in enumerate(items, 1):
            item = item if isinstance(item, dict) else {}
            target = item.get("item")
            named = isinstance(target, dict) and not _empty(target.get("name"))
            if _empty(item.get("name")) and not named:
                self.error(line, f"BreadcrumbList: manca name nell'elemento {number} (fonte: breadcrumb)")
            if _empty(target) and number < len(items):
                self.error(line, f"BreadcrumbList: manca item nell'elemento {number}: solo l'ultimo può farne a meno")
            positions.append(str(item.get("position")))
        if positions != [str(n) for n in range(1, len(items) + 1)]:
            self.error(line, "BreadcrumbList: position deve contare 1, 2, 3 nell'ordine del percorso")

    def formats(self, line: int, kind: str, node: dict, inside: str, dates: set[str]) -> None:
        """I formati; di una data solo se la tabella la chiede: altrove può essere un anno, un secolo, un testo."""
        for name, form in _FORMATS.items():
            if form == "date" and name not in dates:
                continue
            for value in _list(node[name]) if name in node and not _empty(node[name]) else ():
                if isinstance(value, bool) or not self._fits(form, value):
                    self.error(line, f"{clip(kind, 60)}: {inside}{name} deve essere {_EXPECTED[form]}")
                    break

    @staticmethod
    def _fits(form: str, value) -> bool:
        if form == "date" and isinstance(value, str) and re.fullmatch(r"\d{4}", value):
            return True  # l'anno da solo: precisione ridotta di ISO 8601
        if form == "date":
            match = _DATE.fullmatch(value) if isinstance(value, str) else None
            try:
                return bool(match) and bool(datetime.datetime.fromisoformat(match[1] + "T" + (match[2] or "00:00")))
            except ValueError:
                return False
        if not isinstance(value, (str, int, float)) or form == "currency" and not isinstance(value, str):
            return False
        return bool(_PATTERNS[form].fullmatch(str(value)))


def _files(root: Path, args: list[str], details: CappedDetails) -> list[tuple[str, bool]]:
    """[(percorso, indicato per nome)]: un file si prende sempre, di una cartella le pagine `.html` e `.htm`."""
    out: dict[str, bool] = {}
    size = 0
    for arg in args:
        base_root, base = inputs.resolve(root, arg, kind="any", label="--file", missing_code="INPUT_NOT_FOUND")
        if not base.is_dir():
            out[rel_posix(base_root, base)] = True
            continue
        found, truncated = bounded_walk(base_root, base, accept=lambda n: n.lower().endswith((".html", ".htm")),
                                        max_entries=MAX_WALK_ENTRIES, skipped=details,
                                        skip_dir=lambda n: n in (".git", "node_modules"))
        size += sum(info.st_size for _, info in found)
        if truncated or len(found) > MAX_FILES or size > MAX_TOTAL_BYTES:
            raise AvtError("INPUT_TOO_LARGE", f"--file: oltre {MAX_WALK_ENTRIES} voci, {MAX_FILES} pagine o "
                           f"{MAX_TOTAL_BYTES} byte: indica una cartella più precisa", status="fail")
        for path, _ in found:
            out.setdefault(rel_posix(base_root, path), False)
    return sorted(out.items())


def check(root: Path, args: list[str]) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi) delle pagine. `pass` vuol dire che ogni tipo della tabella ha le sue proprietà,
    non che Google mostrerà il risultato arricchito."""
    details, count = CappedDetails(), {}
    files = _files(root, args, details)
    checked = without = 0
    for rel, named in files:
        text = inputs.read_text(root, rel, label="--file", missing_code="INPUT_NOT_FOUND")[1]
        blocks, other = _scripts(text)
        page = _Page(rel, details, count)
        nodes = [item for line, block in blocks for item in page.block(line, block)]
        page.check([(line, node) for line, node in nodes if page.remember(line, node)])
        for name, times in page.unknown.items():
            why = _RETIRED.get(name, "non è nella tabella delle proprietà obbligatorie: controllalo sulla fonte")
            page.note(f"Tipo {name} non controllato ({times}): {why}")
        if other:
            page.note("La pagina ha anche dati in microdata o RDFa, che lo script non legge")
        if not blocks:
            without += 1
            if named:
                details.add(Detail("STRUCTURED_DATA_MISSING", "warning", "Nessun JSON-LD nella pagina. Se lo inserisce "
                                   "JavaScript, salva il documento dopo il caricamento e controlla quello", clip(rel)))
        checked += page.checked
    if not files:
        details.add(Detail("NO_FILES", "warning", "Nessuna pagina .html o .htm da controllare"))
    found = details.result()
    status = ("fail" if details.error_total else "pass" if checked and not any(
        d.code in ("STRUCTURED_DATA_MISSING", "FILE_SKIPPED") for d in found) else "not_run")
    return status, {"files": len(files), "without_data": without, "types": dict(sorted(count.items())),
                    "source": SOURCE + "search-gallery", "checked_on": CHECKED}, found
