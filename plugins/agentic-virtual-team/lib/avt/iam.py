"""Permessi troppo ampi nelle politiche IAM di AWS, GCP e Azure (05 §5.5).

Legge file JSON e YAML, anche i modelli CloudFormation e SAM e i piani Terraform in JSON. Un testo
che si decodifica come JSON si legge come il resto. La regola e una: cio che ha un indizio di permesso
(`_clues`, `_text_clue`) e che nessun ramo ha letto per intero e un errore, mai un esito positivo.
Cio che si riconosce ma non si sa giudicare, come un riferimento a un ruolo definito altrove, lascia
un avviso. Nel dubbio sulle maiuscole si segnala: i nomi degli elementi e `Effect` si confrontano
senza distinguerle."""

import json
import re
import urllib.parse
from collections.abc import Iterator
from pathlib import Path

import yaml

from avt import inputs, options
from avt.errors import AvtError
from avt.paths import rel_posix
from avt.result import Detail
from avt.text import CappedDetails, clip
from avt.walk import bounded_walk

PROVIDERS = ("aws", "gcp", "azure")
MAX_WALK_ENTRIES = 10_000
MAX_TOTAL_BYTES = 50 * 1024 * 1024
_IGNORED = {".gitkeep", ".gitignore", ".ds_store"}
_SKIP_DIRS = {".git", ".terraform", "node_modules"}

_STATEMENT = {"sid", "effect", "principal", "notprincipal", "action", "notaction", "resource",
              "notresource", "condition"}
_EMBEDDED = {"policy", "policydocument", "document", "assumerolepolicydocument"}
_STATEMENT_LIKE = {"action", "actions", "notaction", "notactions", "resource", "resources",
                   "notresource", "principal", "principals"}
_LITERAL = re.compile(r"\$\{[*?$]\}")  # variabili di IAM per i caratteri veri
_KMS_FAMILY = re.compile(r"kms:[a-z]{3,}\*", re.I)
_PRINCIPALS = {"aws", "service", "federated", "canonicaluser"}
_ACCOUNT = re.compile(r"(?:arn:[\w-]+:iam::)?[0-9]{12}(?::root)?")
_ATTACHED = ("managedpolicyarns", "managedpolicies", "policyarns", "policyarn")
_ADMIN = {"administratoraccess", "poweruseraccess", "iamfullaccess"}
# tipi di risorsa con un sottotipo fisso: `loadbalancer/app/<nome>/<id>`
_SUBTYPED = re.compile(r"(?:loadbalancer|listener|listener-rule)/(?:app|net|gwy)/")
# fornitori con un nome proprio al posto di `oidc-provider/`: il destinatario distingue l'app
_SOCIAL = {"accounts.google.com", "cognito-identity.amazonaws.com", "www.amazon.com",
           "graph.facebook.com"}
_GITHUB = re.compile(r"token\.actions\.(?:githubusercontent\.com(?:/.*)?|[\w.-]+)")
# condizioni che, da sole, legano il token di GitHub a un proprietario; `actor`, `ref` o `environment`
# valgono in qualunque repository
_GITHUB_CLAIMS = {"repository", "repository_id", "repository_owner", "repository_owner_id",
                  "job_workflow_ref"}
_OPEN_SUBJECT = re.compile(r"[\w-]*:?/?|(?:repo|project_path):[^/]*|system:serviceaccount:?")

# Permessi scritti per esteso con cui ci si puo dare altri permessi: elenco breve, non completo.
_AWS_ESCALATION = {f"iam:{name}".casefold() for name in (
    "CreatePolicyVersion", "SetDefaultPolicyVersion", "PutUserPolicy", "PutRolePolicy",
    "PutGroupPolicy", "AttachUserPolicy", "AttachRolePolicy", "AttachGroupPolicy",
    "AddUserToGroup", "UpdateAssumeRolePolicy", "CreateAccessKey", "CreateLoginProfile",
    "UpdateLoginProfile", "DeleteRolePermissionsBoundary", "DeleteUserPermissionsBoundary")}
_GCP_ESCALATION = {f"roles/{name}".casefold() for name in (
    "iam.serviceAccountTokenCreator", "iam.serviceAccountUser", "iam.serviceAccountKeyAdmin",
    "iam.serviceAccountAdmin", "iam.securityAdmin", "iam.roleAdmin", "iam.organizationRoleAdmin",
    "resourcemanager.projectIamAdmin", "resourcemanager.folderIamAdmin",
    "resourcemanager.organizationAdmin")}
_GCP_ESCALATION_PERMISSIONS = {name.casefold() for name in (
    "iam.serviceAccounts.getAccessToken", "iam.serviceAccounts.getOpenIdToken",
    "iam.serviceAccounts.actAs", "iam.serviceAccounts.signBlob", "iam.serviceAccounts.signJwt",
    "iam.serviceAccounts.implicitDelegation", "iam.serviceAccountKeys.create",
    "iam.roles.update")}
_AZURE_ESCALATION = {f"microsoft.{name}" for name in (
    "authorization/roleassignments/write", "authorization/roledefinitions/write",
    "authorization/roleassignmentschedulerequests/write", "authorization/elevateaccess/action",
    "managedidentity/userassignedidentities/assign/action",
    "managedidentity/userassignedidentities/federatedidentitycredentials/write")}

_GCP_BASIC = {"roles/owner", "roles/editor", "roles/admin", "roles/writer"}
_GCP_ROLE = re.compile(r"(?:(?:projects|organizations)/[^/${}]+/)?roles/[^/${}]+")
_GCP_PERMISSION = re.compile(r"\*|[a-z]\w*(?:\.[\w*]+)+", re.I)
_GCP_READ = {"roles/viewer", "roles/reader"}
_GCP_PUBLIC = {"allusers", "allauthenticatedusers", "principalset://goog/public:all"}

_AZURE_ACTIONS = {"actions", "dataactions"}
_AZURE_LISTS = _AZURE_ACTIONS | {"notactions", "notdataactions"}
_AZURE_TYPOS = {"action", "dataaction", "notaction", "notdataaction"}
_AZURE_BROAD = {
    "8e3af657-a8ff-443c-a75c-2fe8c4bcb635": "Owner",
    "b24988ac-6180-42a0-ab88-20f7382dd24c": "Contributor",
    "18d7d88d-d35e-4fb5-a5c3-7773c20a72d9": "User Access Administrator",
    "f58310d9-a9f6-439a-9e8d-f62e7b41a168": "Role Based Access Control Administrator"}
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_SUBSCRIPTION = re.compile(r"/subscriptions/[^/]+/?", re.I)
_SCOPE = re.compile(r"/[^\[\]{}$*]*")
_WIDE_SCOPE = re.compile(r"/|/providers/microsoft\.management/managementgroups/.*", re.I)

# ---- indizi di permesso, uguali per i tre fornitori: vedi `_clues` e `_text_clue`
_ACTION_KEYS = {"action", "notaction"} | _AZURE_LISTS
_ACTION = re.compile(r"\*|(?!aws:)[\w-]+:[\w*?]+|(?:[\w*]+\.)+[\w*]+(?:/[\w*]+)+|\*/[\w*]+", re.I)
_GRANTEE = re.compile(
    r"\*|arn:[\w-]+:(?:iam|sts):.*|[0-9]{12}|[\w.-]+\.amazonaws\.com(?:\.cn)?", re.I)
_MEMBER = re.compile(r"(?:(?:user|group|serviceaccount|domain|principal|principalset|deleted):\S+"
                     r"|allusers|allauthenticatedusers)", re.I)
_ROLES = {"role", "roles", "rolearn", "iamrole", "iaminstanceprofile"}
_ROLE_TEXT = re.compile(r"(?:(?:projects|organizations)/[^/\s]+/)?roles/[\w.]+")
_GRANTED = {"scope", "principalid", "principal", "assignee"}  # accanto a `role`: un'assegnazione
_POLICY_ARN = re.compile(r"arn:[\w-]+:iam::(?:aws|[0-9]{12})?:policy/\S+", re.I)
# testi che da soli sono un'azione: solo servizi noti, perche `nome:Etichetta` e comune
_ACTION_TEXT = re.compile(
    r"\*:\*|(?:iam|sts|s3|ec2|kms|lambda|dynamodb|sqs|sns|rds|ecs|ecr|eks|logs|ssm|secretsmanager"
    r"|cloudformation|cloudfront|cloudwatch|route53|apigateway|execute-api|events|states|kinesis"
    r"|firehose|glue|athena|es|elasticache|organizations|sso|cognito-idp|acm|autoscaling|codebuild"
    r"|codepipeline|bedrock|sagemaker|redshift|elasticloadbalancing):(?:\*|[A-Za-z]+\*?)"
    r"|microsoft\.[\w.]+(?:/[\w*]+)+/(?:read|write|delete|action|\*)", re.I)
_TEXT_CLUE = re.compile(
    r"\b(?:statement|effect|(?:not_?)?(?:data_?)?actions?|bindings|members|included_?permissions"
    r"|role_?definition_?(?:name|id))\b[\"'\s]{0,20}[:={]", re.I)
_PROSE = {"description", "zipfile", "userdata", "comment", "comments", "message"}  # testo o codice
_FUNCTION = re.compile(r"Ref|Condition|Fn::\w+|references")
_PLACEHOLDER = re.compile(r"\$\{[^{}]*\}")
MAX_ENCODED = 5  # testo JSON che contiene un testo JSON che contiene...
MAX_DOCUMENTS_DEPTH = 20


class _Unrecognized(Exception):
    """Il file non ha la forma attesa: il testo dice perche."""


class _File:
    """Un file in esame: raccoglie i rilievi, conta le voci di permesso lette e ricorda le mappe gia
    giudicate, in cui la visita non entra."""

    def __init__(self, name: str, details: CappedDetails, provider: str) -> None:
        self.name, self.details, self.count, self.seen = name, details, 0, False
        self.provider = provider
        self.done: set[int] = set()
        self.used: set[str] = set()  # chiavi della mappa corrente lette per intero da un ramo
        # (posizione, documento, livelli di testo JSON); tenuti: `done` usa gli id degli oggetti
        self.documents: list[tuple[str, object, int]] = []
        self.unread = ""  # il primo indizio di permesso che nessun ramo ha letto
        self.roles = 0  # riferimenti a ruoli definiti altrove

    def add(self, detail: Detail, where: str) -> None:
        detail.where = clip(f"{self.name}{where}")
        self.details.add(detail)

    def nodes(self, data) -> Iterator[tuple[str, object, dict[str, object] | None]]:
        """(posizione, nodo, chiavi normalizzate) di ogni mappa e di ogni testo di `data` (senza
        chiavi), comprese le politiche scritte come testo JSON. Chi legge una mappa mette in `used`
        le chiavi lette o in `done` la mappa intera; il resto si cerca qui."""
        self.documents.append(("", data, 0))
        for base, document, level in self.documents:  # la lista cresce durante il giro
            if level > MAX_DOCUMENTS_DEPTH:
                raise _Unrecognized("troppi testi JSON uno dentro l'altro")
            stack = [(base, document)]
            while stack:
                where, node = stack.pop()
                if isinstance(node, str):
                    node = _decode(node)
                    if not isinstance(node, str):
                        self.documents.append((where, node, level + 1))
                        continue
                    yield where, node, None
                    _text_clue(self, where, node)
                    continue
                if not isinstance(node, (dict, list)) or id(node) in self.done:
                    continue
                if isinstance(node, dict):
                    low = _lower(node, plain=True)
                    self.used = _generated(low)
                    yield where, node, low
                    if id(node) in self.done:
                        continue
                    _clues(self, low)
                    children = [(f"{where}.{clip(key, 40)}", v) for key, v in node.items()
                                if _plain(key) not in self.used]
                else:
                    children = [(f"{where}[{i}]", value) for i, value in enumerate(node)]
                self.done.add(id(node))
                stack += [(path if len(path) < 200 else "…", child)
                          for path, child in reversed(children)]

    def leave(self, reason: str) -> None:
        self.unread = self.unread or reason


# ---------------------------------------------------------------- indizi

def _flat(value) -> list[str]:
    """I testi di un valore: un testo o quelli di una lista."""
    values = value if isinstance(value, list) else [value]
    return [v.strip() for v in values if isinstance(v, str)]


def _is_function(value) -> bool:
    """Una funzione di CloudFormation o un riferimento di Terraform, che qui non si valuta."""
    return isinstance(value, dict) and bool(value) and all(
        isinstance(key, str) and _FUNCTION.fullmatch(key) for key in value)


def _generated(low: dict[str, object]) -> set[str]:
    """Chiavi di un piano Terraform che ripetono altre: le espressioni, i cui valori stanno in
    `planned_values`, e le voci di `aws_iam_policy_document`, gia scritte in `json`."""
    if {"formatversion", "plannedvalues", "configuration"} <= set(low):
        return {"configuration"}
    if "statement" in low and isinstance(low.get("json"), str):
        written = _decode(low["json"])
        if isinstance(written, dict) and "statement" in map(_plain, written):
            return {"statement", "minifiedjson"}
    actions = _flat(low.get("actions"))
    if {"before", "after"} <= set(low) and actions and set(actions) <= {
            "no-op", "create", "read", "update", "delete", "forget"}:
        return {"actions"}
    return set()


def _clues(file: _File, low: dict[str, object]) -> None:
    """Cerca, tra le chiavi che nessun ramo ha letto, quelle che danno un permesso."""
    for key in low.keys() - file.used:
        value, texts = low[key], _flat(low[key])
        if (key == "statement" and value not in (None, [], "")
                or key == "effect" and any(t.casefold() in ("allow", "deny") for t in texts)
                or key in _ACTION_KEYS and any(map(_ACTION.fullmatch, texts))
                or key in ("principal", "principals", "notprincipal") and any(
                    map(_GRANTEE.fullmatch, texts))
                or key in ("member", "members") and any(map(_MEMBER.fullmatch, texts))
                or key == "scope" and file.provider != "azure" and any(
                    t.casefold().startswith("/subscriptions/") for t in texts)
                or _ROLE_TEXT.fullmatch(key)):
            file.leave(f"{clip(key, 60)}: permesso in una forma non riconosciuta")
        elif key in _ROLES and (texts or value is True or _is_function(value)
                                or isinstance(value, list) and any(map(_is_function, value))):
            if key == "role" and _GRANTED & set(low) and file.provider == "azure":
                file.leave("role: assegnazione in una forma non riconosciuta")
            elif not any(map(_ROLE_TEXT.fullmatch, texts)):  # quelli li segnala `_text_clue`
                file.roles += 1


def _text_clue(file: _File, where: str, text: str) -> None:
    """Lo stesso per un testo che nessun ramo ha letto."""
    text, key = text.strip(), _plain(re.sub(r"\[\d+\]$", "", where).rpartition(".")[2])
    if key in _PROSE:
        return
    if _POLICY_ARN.fullmatch(text) and file.provider == "aws":
        file.seen = True
        if key == "permissionsboundary":  # un limite, non un permesso
            file.add(Detail("POLICY_NOT_CHECKED", "warning", "Limite dei permessi per ARN: il suo "
                            "contenuto non è qui"), where)
        else:
            _attached(file, text, where)
    elif (_POLICY_ARN.fullmatch(text) or _ROLE_TEXT.fullmatch(text) or _ACTION_TEXT.fullmatch(text)
          or text.casefold() in _ADMIN or _TEXT_CLUE.search(text)):
        file.leave(f"testo con un permesso non riconosciuto: {clip(text, 60)}")


# ---------------------------------------------------------------- lettura

def _unique(pairs: list[tuple[str, object]]) -> dict:
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("chiave ripetuta")
    return out


class _StrictLoader(options._Loader):
    """Come `options.parse`, ma una chiave ripetuta e un errore: PyYAML terrebbe l'ultima. Le
    funzioni brevi di CloudFormation (`!Sub x`) diventano quelle estese (`{"Fn::Sub": x}`)."""

    def construct_mapping(self, node, deep=False):
        keys = [k.value for k, _ in node.value if isinstance(k, yaml.ScalarNode)]
        if len(set(keys)) != len(keys):
            raise yaml.YAMLError("chiave ripetuta")
        return super().construct_mapping(node, deep)


def _function(loader: _StrictLoader, suffix: str, node: yaml.Node):
    if not suffix.isalnum():
        raise yaml.YAMLError("etichetta sconosciuta")
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    return {suffix if suffix in ("Ref", "Condition") else f"Fn::{suffix}": value}


_StrictLoader.add_multi_constructor("!", _function)


def _decode(text: str):
    """Il valore JSON scritto in `text`, anche codificato piu volte o come in un URL; altrimenti il
    testo stesso. Un JSON illeggibile con un indizio di permesso e un errore."""
    for _ in range(MAX_ENCODED):
        plain = text.lstrip("\ufeff \t\r\n")
        if plain[:3].lower() in ("%7b", "%5b", "%22"):
            plain = urllib.parse.unquote(plain)
        if plain[:1] not in ("{", "[", '"'):
            return text
        try:
            value = json.loads(plain, object_pairs_hook=_unique)
        except (ValueError, RecursionError) as exc:
            if isinstance(exc, RecursionError) or _TEXT_CLUE.search(plain) or "\\u00" in plain:
                raise _Unrecognized("testo JSON non valido o con chiavi ripetute") from exc
            return text
        if not isinstance(value, str):
            return value
        text = value
    raise _Unrecognized("testo JSON codificato troppe volte")


def _json(text: str):
    try:
        return json.loads(text, object_pairs_hook=_unique)
    except (ValueError, RecursionError) as exc:
        raise _Unrecognized("JSON non valido o con chiavi ripetute") from exc


def _parse(name: str, text: str):
    if name.lower().endswith(".json"):
        data = _json(text)
    else:
        try:
            data = yaml.load(text, Loader=_StrictLoader)  # sottoclasse di SafeLoader
        except options.PARSE_ERRORS as exc:
            raise _Unrecognized("YAML non valido o con chiavi ripetute") from exc
    if options.count_nodes(data, options.MAX_NODES) > options.MAX_NODES:
        raise _Unrecognized(f"oltre {options.MAX_NODES} nodi")
    return data


def _plain(key) -> str:
    return str(key).strip().casefold().replace("_", "")


def _lower(node: dict, plain: bool = False) -> dict[str, object]:
    """Le chiavi senza maiuscole; con `plain` anche senza `_`, come le scrive Terraform."""
    out = {_plain(key) if plain else str(key).strip().casefold(): value
           for key, value in node.items()}
    if len(out) != len(node):
        raise _Unrecognized("chiavi uguali con maiuscole diverse")
    return out


def _texts(value, what: str) -> list[str]:
    """Un testo o una lista non vuota di testi."""
    values = [value] if isinstance(value, str) else value
    if not isinstance(values, list) or not values or not all(
            isinstance(v, str) and v.strip() for v in values):
        raise _Unrecognized(f"{what}: serve un testo o una lista di testi (una funzione di un "
                            "modello non si può valutare)")
    return [v.strip() for v in values]


def _wild(text: str) -> bool:
    return "*" in text or "?" in text


# ---------------------------------------------------------------- AWS

def _aws_resource(value: str) -> str | None:
    """Gravita di una risorsa: `error` se non nomina una risorsa precisa, `warning` se il carattere
    jolly segue un nome (`bucket/*`), `None` se e esatta."""
    text = _LITERAL.sub("x", value)
    if text.lower().startswith("execute-api:/"):  # nella politica di un'API vuol dire questa API
        return "warning" if _wild(text) else None
    if text.strip("*?") == "":
        return "error"
    if not text.lower().startswith("arn:"):
        return "error" if _wild(text) else None
    parts = text.split(":", 5)
    if len(parts) < 6:  # IAM completa con `*` i campi mancanti
        return "error"
    if not _wild(text):
        return None
    _, partition, service, _, account, name = parts
    if _wild(partition) or _wild(service) or _wild(account):
        return "error"
    if not _wild(name):
        return "warning"  # solo la regione
    literal = re.split(r"[*?]", name, maxsplit=1)[0].strip("/")
    literal = _SUBTYPED.sub("", literal + "/", count=1).strip("/") if _SUBTYPED.match(
        name) else literal
    # le altre risorse cominciano col tipo (`table/`, `function:`); bucket e API col nome
    named = service.lower() == "execute-api" or service.lower() == "s3" and not account
    if not named and not _SUBTYPED.match(name):
        kind = re.split(r"[/:]", literal, maxsplit=1)
        if name.lstrip("/")[len(kind[0]):len(kind[0]) + 1] in ("/", ":"):
            literal = kind[1] if len(kind) > 1 else ""
    return "warning" if literal else "error"


def _computed(value, what: str, unknown: list[str]) -> list[str]:
    """Come `_texts`, ma una funzione di CloudFormation e ammessa e finisce in `unknown`: di `Fn::Sub`
    si legge la parte fissa, delle altre niente."""
    out = []
    for item in value if isinstance(value, list) and value else [value]:
        if not _is_function(item) or len(item) != 1 or set(item) & {"Fn::If", "Condition"}:
            out += _texts(item, what)
            continue
        unknown.append(what)
        text = item.get("Fn::Sub")
        text = text[0] if isinstance(text, list) and text else text
        if isinstance(text, str):
            if text.startswith("${") and not text.startswith("${AWS::"):  # `${Bucket.Arn}/*`
                text = "arn:aws:s3:::x" + text[text.find("}") + 1:]
            text = text.replace("${AWS::AccountId}", "123456789012")
            out.append(_PLACEHOLDER.sub("x", text))
    return out


def _aws_principal(value, unknown: list[str]) -> list[tuple[str, str]]:
    """(tipo, valore) di ogni destinatario; `"*"` vale come `{"AWS": "*"}`."""
    if isinstance(value, str):
        if value.strip() != "*":
            raise _Unrecognized("Principal: serve \"*\" o una mappa")
        return [("aws", "*")]
    if not isinstance(value, dict) or not value:
        raise _Unrecognized("Principal: serve \"*\" o una mappa non vuota")
    kinds = _lower(value)
    if set(kinds) - _PRINCIPALS:
        raise _Unrecognized("Principal: tipo sconosciuto (una funzione di un modello non si può "
                            "valutare)")
    return [(kind, text) for kind, texts in kinds.items()
            for text in _computed(texts, "Principal", unknown)]


def _subject(value: str, literal: bool) -> int:
    """Quanto e aperto un valore di `sub`: 0 esatto, 1 con un carattere jolly dopo un nome, 2 senza
    un nome (`repo:*`, `repo:acme*`)."""
    if literal or not _wild(value):
        return 0
    fixed = re.split(r"[*?]", value, maxsplit=1)[0]
    return 2 if _OPEN_SUBJECT.fullmatch(fixed) else 1


def _github_owner(claim: str, value: str, literal: bool) -> bool:
    """Se `claim` con questo valore lega il token a un proprietario preciso."""
    if claim not in _GITHUB_CLAIMS:
        return False
    if literal or not _wild(value):
        return True
    owner, slash, _ = value.partition("/")
    return claim in ("repository", "job_workflow_ref") and bool(slash and owner) and not _wild(owner)


def _oidc(federated: list[str], condition) -> tuple[str, str] | None:
    """(gravita, motivo) di una fiducia verso un fornitore OIDC che non limita chi entra. Valgono
    solo le condizioni che chiedono un valore: `...IfExists` e `ForAllValues` passano anche senza.
    Limitano `sub`, per GitHub anche `_GITHUB_CLAIMS`, per i fornitori con un nome proprio l'app."""
    providers = [f.rpartition("oidc-provider/")[2].casefold() for f in federated
                 if ":saml-provider/" not in f]
    if not providers:
        return None
    if condition is not None and not isinstance(condition, dict):
        raise _Unrecognized("Condition deve essere una mappa")
    best, owner, audience = 3, False, False
    for operator, tests in (condition or {}).items():
        if not isinstance(tests, dict):
            raise _Unrecognized("Condition: ogni operatore ha una mappa")
        name = str(operator).casefold().removeprefix("foranyvalue:")
        if name not in ("stringequals", "stringequalsignorecase", "stringlike"):
            continue
        literal = name != "stringlike"
        for key, value in tests.items():
            provider, _, claim = str(key).casefold().rpartition(":")
            if provider not in providers:
                continue
            values = _texts(value, "Condition")
            if claim == "sub":
                best = min(best, max(_subject(v, literal) for v in values))
            elif claim in ("aud", "app_id"):
                audience = audience or literal or not any(map(_wild, values))
            elif _GITHUB.fullmatch(provider):
                owner = owner or all(_github_owner(claim, v, literal) for v in values)
    if best == 0 or best > 1 and audience and all(p in _SOCIAL for p in providers):
        return None
    if best == 1:
        return "warning", "la condizione su sub ha un carattere jolly: verifica chi comprende"
    if owner:
        return "warning", "nessuna condizione stretta su sub: verifica che le altre bastino"
    return "error", ("la condizione su sub comprende chiunque" if best == 2 else
                     "nessuna condizione su sub: entra chiunque abbia un token di quel fornitore")


def _aws_statement(file: _File, raw, where: str) -> None:
    if not isinstance(raw, dict):
        raise _Unrecognized("Statement: ogni voce deve essere una mappa")
    st = _lower(raw)
    unknown = set(st) - _STATEMENT
    if unknown:
        raise _Unrecognized(f"elemento sconosciuto in Statement: {clip(sorted(unknown)[0], 60)}")
    effect = st.get("effect")
    if not isinstance(effect, str) or effect.strip().casefold() not in ("allow", "deny"):
        raise _Unrecognized("Effect deve essere Allow o Deny")
    if ("action" in st) == ("notaction" in st):
        raise _Unrecognized("serve uno solo tra Action e NotAction")
    if "resource" in st and "notresource" in st or "principal" in st and "notprincipal" in st:
        raise _Unrecognized("un elemento e il suo contrario insieme")
    has_principal = "principal" in st or "notprincipal" in st
    if not has_principal and not ({"resource", "notresource"} & set(st)):
        raise _Unrecognized("manca Resource")
    actions = _texts(st.get("action", st.get("notaction")), "Action")
    unknown: list[str] = []  # elementi calcolati da una funzione del modello
    resources = _computed(st["resource"], "Resource", unknown) if "resource" in st else []
    if "notresource" in st:
        _computed(st["notresource"], "NotResource", unknown)
    principals = _aws_principal(
        st.get("principal", st.get("notprincipal")), unknown) if has_principal else []
    # in una politica di chiave KMS `Resource: "*"` e la chiave stessa, e il proprietario dell'account
    # con `kms:*` e la voce predefinita, che evita di perderne il controllo
    key_policy = has_principal and all(a.lower().startswith("kms:") for a in actions)
    owner = key_policy and resources == ["*"] and "principal" in st and bool(principals) and all(
        kind == "aws" and _ACCOUNT.fullmatch(text) for kind, text in principals)
    precise = key_policy and "principal" in st and not any(_wild(t) for _, t in principals)
    file.count += 1
    if effect.strip().casefold() == "deny":
        return
    if unknown:
        file.add(Detail("POLICY_NOT_CHECKED", "warning", f"{unknown[0]} calcolato da una funzione del "
                        "modello: verifica il valore finale"), where)
    if "notaction" in st:
        file.add(Detail("WILDCARD_ACTION", "error", "Allow con NotAction: permette ogni azione "
                                                    "non elencata, anche futura"), where)
    else:
        for action in actions:
            if _wild(action):
                # `kms:Encrypt*` a un destinatario preciso e nella politica standard della console
                mild = owner or precise and _KMS_FAMILY.fullmatch(action)
                file.add(Detail("WILDCARD_ACTION", "warning" if mild else "error",
                                f"Azione con carattere jolly: {clip(action)}"), where)
            elif action.casefold() in _AWS_ESCALATION:
                file.add(_escalation(action), where)
    if "notresource" in st:
        file.add(Detail("WILDCARD_RESOURCE", "error", "Allow con NotResource: vale per ogni "
                                                      "risorsa non elencata"), where)
    for resource in resources:
        severity = None if key_policy and resource == "*" else _aws_resource(resource)
        if severity:
            file.add(Detail("WILDCARD_RESOURCE", severity, "Risorsa con carattere jolly o ARN "
                            f"incompleto: {clip(resource)}"), where)
    if "notprincipal" in st:
        file.add(Detail("PUBLIC_ACCESS", "error", "Allow con NotPrincipal: vale per chiunque non "
                                                  "sia elencato"), where)
    elif any(_wild(text) for _, text in principals):
        note = " (c'è una Condition: verifica che escluda davvero gli estranei)" if st.get(
            "condition") else ""
        file.add(Detail("PUBLIC_ACCESS", "error", f"Principal con \"*\": accesso a chiunque{note}"),
                 where)
    else:
        trust = _oidc([text for kind, text in principals if kind == "federated"],
                      st.get("condition"))
        if trust:
            file.add(Detail("PUBLIC_ACCESS", trust[0], f"Fiducia OIDC: {trust[1]}"), where)


def _escalation(permission: str) -> Detail:
    return Detail("PRIVILEGE_ESCALATION", "warning", f"{clip(permission)}: chi lo ha può darsi altri "
                  "permessi; spiega perché serve")


def _aws_permission(file: _File, low: dict[str, object], where: str) -> None:
    """Una voce senza `Effect` che apre una risorsa, come `AWS::Lambda::Permission`."""
    principal, unknown = low["principal"], []
    texts = [principal] if isinstance(principal, str) else _computed(
        principal, "Principal", unknown) if _is_function(principal) else [
        text for _, text in _aws_principal(principal, unknown)]
    if unknown:
        file.add(Detail("POLICY_NOT_CHECKED", "warning", "Principal calcolato da una funzione del "
                        "modello: verifica il valore finale"), where)
    file.count += 1
    for action in _texts(low["action"], "Action"):
        if _wild(action):
            file.add(Detail("WILDCARD_ACTION", "error", f"Azione con carattere jolly: "
                            f"{clip(action)}"), where)
    if any(map(_wild, texts)):
        file.add(Detail("PUBLIC_ACCESS", "error", "Principal con \"*\": accesso a chiunque"), where)
    elif any(t.lower().endswith(".amazonaws.com") for t in texts) and not (
            low.get("sourcearn") or low.get("sourceaccount")):
        file.add(Detail("PUBLIC_ACCESS", "warning", "Servizio AWS senza SourceArn né SourceAccount: "
                        "può passare da un altro account"), where)


def _attached(file: _File, value, where: str) -> None:
    for arn in value if isinstance(value, list) else [value]:
        name = arn.rpartition("/")[2] if isinstance(arn, str) else ""
        if name.casefold() in _ADMIN:
            file.count += 1
            file.add(Detail("WILDCARD_ACTION", "error", f"Politica gestita {clip(name)}: permessi "
                            "da amministratore"), where)
        else:
            file.add(Detail("POLICY_NOT_CHECKED", "warning", "Politica collegata per ARN: il suo "
                            f"contenuto non è qui ({clip(name) or 'riferimento'})"), where)


def _policies(file: _File, value, where: str) -> None:
    """`Policies` di un ruolo o di una funzione SAM: nomi, ARN, modelli SAM o politiche intere."""
    for index, item in enumerate(value if isinstance(value, list) else [value]):
        item = _decode(item) if isinstance(item, str) else item
        template = isinstance(item, dict) and len(item) == 1 and str(
            next(iter(item))).endswith("Policy")
        if isinstance(item, str) or _is_function(item):
            file.seen = True
            _attached(file, item, where)
        elif template and isinstance(next(iter(item.values())), dict) and not (
                "statement" in map(_plain, next(iter(item.values())))):
            file.seen = True
            file.add(Detail("POLICY_NOT_CHECKED", "warning", "Modello di politica SAM "
                            f"{clip(next(iter(item)), 60)}: il suo contenuto non è qui"), where)
        else:
            file.documents.append((f"{where}.Policies[{index}]", item, 0))


def _aws(file: _File, data) -> None:
    for where, node, low in file.nodes(data):
        if low is None:
            continue
        if "statement" in low and "statement" not in file.used:
            file.seen = True
            raw = low["statement"]
            statements = raw if isinstance(raw, list) else [raw]
            if not statements:
                raise _Unrecognized("Statement vuoto")
            for index, statement in enumerate(statements):
                if id(statement) not in file.done:
                    _aws_statement(file, statement, f"{where}.Statement[{index}]")
                    file.done.add(id(statement))
            file.used.add("statement")
        elif "effect" in low and _STATEMENT_LIKE & set(low):  # una voce fuori da `Statement`
            file.seen = True
            _aws_statement(file, node, where)
            file.done.add(id(node))
            continue
        elif "action" in low and "principal" in low:
            file.seen = True
            _aws_permission(file, low, where)
            file.used |= {"action", "principal"}
        elif {"action", "notaction"} & set(low) and {"resource", "notresource"} & set(low):
            raise _Unrecognized("voce con Action e Resource ma senza Effect")
        for key in _EMBEDDED & set(low):
            value = low[key]
            if value is True:  # piano Terraform: noto solo dopo l'esecuzione
                file.seen = True
                file.add(Detail("POLICY_NOT_CHECKED", "warning", f"{key}: il piano non ne conosce "
                                "ancora il contenuto"), where)
            elif isinstance(value, str) and value and not value.startswith("arn:") and isinstance(
                    _decode(value), str):
                raise _Unrecognized(f"{key}: non è una politica")
        for key in _ATTACHED:
            if low.get(key):
                file.seen = True
                _attached(file, low[key], where)
                file.used |= {key, "policyname"}
        if low.get("policies"):
            _policies(file, low["policies"], where)
            file.used.add("policies")


# ---------------------------------------------------------------- GCP

def _gcp_binding(file: _File, raw, where: str) -> None:
    low = _lower(raw, plain=True) if isinstance(raw, dict) else {}
    role = low.get("role")
    if not isinstance(role, str):
        raise _Unrecognized("ogni voce di bindings ha role e members")
    if not _GCP_ROLE.fullmatch(role.strip()):
        raise _Unrecognized("role deve essere roles/... o un ruolo personalizzato")
    members = _texts(low.get("members", low.get("member")), "members")
    file.count += 1
    role = role.strip().partition("_withcond_")[0]
    if role.lower() in _GCP_BASIC:
        file.add(Detail("WILDCARD_ACTION", "error", f"Ruolo di base {role}: migliaia di permessi su "
                        "ogni servizio; usa un ruolo predefinito o personalizzato"), where)
    elif role.lower() in _GCP_READ:
        file.add(Detail("WILDCARD_ACTION", "warning", f"Ruolo di base {role}: legge ogni servizio; "
                        "usa un ruolo predefinito"), where)
    elif role.lower() in _GCP_ESCALATION:
        file.add(_escalation(role), where)
    for member in members:
        if member.lower() in _GCP_PUBLIC:
            file.add(Detail("PUBLIC_ACCESS", "error", f"{clip(role)} a {clip(member)}: accesso a "
                            "chiunque (allAuthenticatedUsers comprende ogni account Google)"),
                     where)
        elif "/workloadidentitypools/" in member.lower() and member.endswith("/*"):
            file.add(Detail("PUBLIC_ACCESS", "warning", f"{clip(role)} a un intero pool di "
                            "identità: verifica la condizione sugli attributi del fornitore"), where)


def _gcp(file: _File, data) -> None:
    for where, node, low in file.nodes(data):
        if low is None:
            # `allUsers` in una voce di altra forma (ACL, accessi di BigQuery); non tra i negati
            if node.strip().lower() in _GCP_PUBLIC and not re.search(r"denied|exempt", where, re.I):
                file.seen = True
                file.add(Detail("PUBLIC_ACCESS", "error", f"{clip(node)}: accesso a chiunque"), where)
            continue
        permissions = low.get("includedpermissions")
        if "includedpermissions" not in low and {"roleid", "title"} & set(low):  # Terraform
            permissions = low.get("permissions")
        if permissions is not None:
            file.seen = True
            for permission in _texts(permissions, "includedPermissions"):
                file.count += 1
                if _wild(permission):
                    file.add(Detail("WILDCARD_ACTION", "error", "Permesso con carattere jolly: "
                                    f"{clip(permission)}"), where)
                elif (permission.casefold() in _GCP_ESCALATION_PERMISSIONS
                        or permission.casefold().endswith(".setiampolicy")):
                    file.add(_escalation(permission), where)
            file.used |= {"includedpermissions", "permissions", "name", "id", "roleid"}
        elif any(_GCP_PERMISSION.fullmatch(t) for t in _flat(low.get("permissions"))):
            file.leave("permissions: permesso in una forma non riconosciuta")
        if "bindings" in low:
            if not isinstance(low["bindings"], list):
                raise _Unrecognized("bindings deve essere una lista")
            file.seen = True
            for index, binding in enumerate(low["bindings"]):
                if id(binding) not in file.done:
                    _gcp_binding(file, binding, f"{where}.bindings[{index}]")
                    file.done.add(id(binding))
            file.used.add("bindings")
        elif "role" in low and {"member", "members"} & set(low):
            file.seen = True
            _gcp_binding(file, node, where)
            file.done.add(id(node))


# ---------------------------------------------------------------- Azure

def _azure_assignment(file: _File, low: dict[str, object], where: str) -> None:
    name, ident = low.get("roledefinitionname"), low.get("roledefinitionid")
    ids = _UUID.findall(ident.lower()) if isinstance(ident, str) else []
    if not (isinstance(name, str) and name.strip()) and not ids:
        raise _Unrecognized("ruolo assegnato non leggibile (parametro o funzione di un modello)")
    file.count += 1
    known = {n.casefold(): n for n in _AZURE_BROAD.values()}
    broad = known.get(name.strip().casefold()) if isinstance(name, str) else None
    broad = broad or (_AZURE_BROAD.get(ids[-1]) if ids else None)
    if broad:
        file.add(Detail("WILDCARD_ACTION", "error", f"Ruolo privilegiato {broad}: usa un ruolo "
                                                    "della funzione svolta"), where)
    if low.get("scope") is None:
        file.add(Detail("POLICY_NOT_CHECKED", "warning", "Ruolo assegnato senza un ambito "
                        "dichiarato: verifica dove vale"), where)
        return
    scope = _scope(low["scope"])
    if _WIDE_SCOPE.fullmatch(scope):
        file.add(Detail("WILDCARD_RESOURCE", "error", "Ruolo assegnato a tutto il tenant o a un "
                                                      "gruppo di gestione"), where)
    elif _SUBSCRIPTION.fullmatch(scope):
        file.add(Detail("WILDCARD_RESOURCE", "warning", "Ruolo assegnato all'intera "
                        "sottoscrizione: basta un gruppo di risorse?"), where)


def _scope(value) -> str:
    if not isinstance(value, str) or not _SCOPE.fullmatch(value.strip()):
        raise _Unrecognized("ambito non leggibile: serve un percorso come /subscriptions/... (una "
                            "funzione di un modello non si può valutare)")
    return value.strip()


def _azure(file: _File, data) -> None:
    for where, _, low in file.nodes(data):
        if low is None:
            continue
        inner = low.get("properties")
        if isinstance(inner, dict):  # in un modello l'ambito sta accanto a `properties`
            nested = _lower(inner, plain=True)
            if {"roledefinitionname", "roledefinitionid"} & set(nested):
                file.seen = True
                _azure_assignment(file, {"scope": low.get("scope"), **nested}, where)
                file.done.add(id(inner))
                file.used |= {"properties", "scope"}
        if "accesspolicies" in low and low["accesspolicies"]:
            file.add(Detail("POLICY_NOT_CHECKED", "warning", "Criteri di accesso di Key Vault: "
                            "questo controllo non li valuta; preferisci i ruoli"), where)
        if any(_ACTION.fullmatch(t) for key in _AZURE_TYPOS & set(low) for t in _flat(low[key])):
            raise _Unrecognized("chiave sconosciuta: servono Actions, NotActions, DataActions, "
                                "NotDataActions")
        if {"roledefinitionname", "roledefinitionid"} & set(low):
            file.seen = True
            _azure_assignment(file, low, where)
            file.used |= {"roledefinitionname", "roledefinitionid", "scope"}
        # `actions` di un avviso o di Logic Apps contiene mappe, con altro significato
        found = {key for key in (_AZURE_LISTS & set(low)) - file.used
                 if "assignablescopes" in low or not isinstance(low[key], (dict, list))
                 or not isinstance(low[key], dict) and not (
                     low[key] and all(isinstance(v, dict) for v in low[key]))}
        lists = {key: _texts(low[key], key) for key in found if low[key] not in (None, [])}
        if any(t.startswith("[") for texts in lists.values() for t in texts):
            raise _Unrecognized("azione calcolata da una funzione del modello")
        if found:
            file.seen = True
            file.used |= found
        for key in sorted(_AZURE_ACTIONS & set(lists)):
            for action in lists[key]:
                file.count += 1
                if _wild(action):
                    file.add(Detail("WILDCARD_ACTION", "error", f"Azione con carattere jolly in "
                                    f"{key}: {clip(action)}"), where)
                elif action.casefold() in _AZURE_ESCALATION:
                    file.add(_escalation(action), where)
        if low.get("assignablescopes") is not None:
            if not (_AZURE_ACTIONS | {"permissions"}) & set(low):
                raise _Unrecognized("ruolo senza Actions né permissions")
            scopes = [_scope(s) for s in _texts(low["assignablescopes"], "AssignableScopes")]
            if "/" in scopes:
                file.add(Detail("WILDCARD_RESOURCE", "error", "AssignableScopes \"/\": il ruolo si "
                                                              "può assegnare ovunque"), where)
            elif any(map(_WIDE_SCOPE.fullmatch, scopes)):
                file.add(Detail("WILDCARD_RESOURCE", "warning", "AssignableScopes comprende un "
                                "gruppo di gestione: il ruolo si può assegnare in ogni sua "
                                "sottoscrizione"), where)


_READERS = {"aws": _aws, "gcp": _gcp, "azure": _azure}


# ---------------------------------------------------------------- controllo

def check(root: Path, policies_arg: str, provider: str) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi) sui file della cartella (o sul file) `policies_arg`. Un file saltato
    toglie il `pass`: non si sa che cosa permette."""
    root, base = inputs.resolve(root, policies_arg, kind="any", label="--policies",
                                missing_code="PATH_NOT_FOUND")
    details = CappedDetails()
    if base.is_dir():
        found, truncated = bounded_walk(
            root, base, max_entries=MAX_WALK_ENTRIES, skipped=details,
            accept=lambda n: n.lower() not in _IGNORED and not n.lower().endswith(".md"),
            skip_dir=lambda n: n in _SKIP_DIRS)
        if truncated or sum(info.st_size for _, info in found) > MAX_TOTAL_BYTES:
            raise AvtError("INPUT_TOO_LARGE", f"--policies: oltre {MAX_WALK_ENTRIES} voci o "
                           f"{MAX_TOTAL_BYTES} byte: indica una cartella più precisa",
                           status="fail")
        paths = [path for path, _ in found]
    else:
        paths = [base]
    statements, empty = 0, False
    for path in paths:
        rel = rel_posix(root, path)
        file = _File(rel, details, provider)
        try:
            if path.suffix.lower() not in (".json", ".yaml", ".yml"):
                raise _Unrecognized("formato non gestito: esporta la politica in JSON o YAML")
            _, text = inputs.read_text(root, str(path), label="politica", errors="strict",
                                       missing_code="INPUT_NOT_FOUND")
            _READERS[provider](file, _parse(path.name, text))
            if file.roles:
                file.seen = True
                file.add(Detail("POLICY_NOT_CHECKED", "warning", f"Riferimenti a ruoli: {file.roles}. "
                                "I permessi di quei ruoli valgono solo se la loro politica è tra i "
                                "file controllati"), "")
            if file.unread:
                raise _Unrecognized(file.unread)
            if not file.seen:
                raise _Unrecognized("nessuna politica riconosciuta")
        except (_Unrecognized, AvtError) as exc:
            reason = exc.message if isinstance(exc, AvtError) else str(exc)
            details.add(Detail("POLICY_UNRECOGNIZED", "error", f"Non è una politica {provider} "
                               f"leggibile: {clip(reason)}", clip(rel)))
            continue
        statements += file.count
        if not file.count:
            empty = True
            details.add(Detail("POLICY_EMPTY", "warning", "Nessun permesso da controllare",
                               clip(rel)))
    extra = {"provider": provider, "files": len(paths), "statements": statements}
    skipped = any(d.code == "FILE_SKIPPED" for d in details.others)
    if not paths and not skipped:
        details.add(Detail("NO_FILES", "warning", "Nessun file da controllare",
                           clip(rel_posix(root, base))))
    if details.error_total:
        status = "fail"
    else:
        status = "not_run" if not paths or skipped or empty else "pass"
    return status, extra, details.result()
