"""`iac-structure-check.py`: versioni, stato remoto, ambienti, etichette, segreti nei file HCL."""
import shutil
import time

import pytest

from avt import iacstructure
from conftest import PLUGIN_ROOT

SCRIPT = "skills/iac-architecture/scripts/iac-structure-check.py"
EXAMPLE = PLUGIN_ROOT / "skills/iac-architecture/references/esempio-iac"
DEV, PROD, MOD = "ambienti/sviluppo/main.tf", "ambienti/produzione/main.tf", "moduli/archivio/main.tf"


@pytest.fixture
def iac(project_root):
    shutil.copytree(EXAMPLE, project_root / "iac")
    return project_root / "iac"


def _change(iac, rel, old, new):
    path = iac / rel
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def _add(iac, rel, text):
    path = iac / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\n" + text + "\n")


def _check(iac, **kw):
    return iacstructure.check(iac.parent, "iac", **kw)


def _codes(result, severity="error"):
    return sorted({d.code for d in result[2] if d.severity == severity})


def _line(iac, rel, needle):
    text = (iac / rel).read_text(encoding="utf-8")
    return f"iac/{rel}:" + str(next(n for n, line in enumerate(text.split("\n"), 1) if needle in line))


def test_the_example_of_the_skill_passes(iac):
    status, extra, details = _check(iac)
    assert (status, details) == ("pass", [])
    assert extra == {"files": 5, "environments": ["produzione", "sviluppo"], "modules": ["moduli/archivio"]}


@pytest.mark.parametrize("rel,old,new,code,at", [
    (DEV, '      version = "~> 5.80"\n', "", "PROVIDER_NOT_PINNED", "aws = {"),
    (DEV, '"~> 5.80"', '">= 5.80"', "PROVIDER_NOT_PINNED", "aws = {"),
    (DEV, '"~> 5.80"', '"!= 5.80"', "PROVIDER_NOT_PINNED", "aws = {"),
    (MOD, '      version = ">= 5.80"\n', "", "PROVIDER_NOT_PINNED", "aws = {"),
    (MOD, "terraform {", 'resource "google_storage_bucket" "x" {\n}\nterraform {', "PROVIDER_NOT_PINNED", "google_"),
    (DEV, '"../../moduli/archivio"', '"terraform-aws-modules/vpc/aws"', "MODULE_NOT_PINNED", "module "),
    (DEV, '"../../moduli/archivio"', '"git::https://example.test/m.git"', "MODULE_NOT_PINNED", "module "),
    (DEV, '"../../moduli/archivio"', '"git::https://example.test/m.git?ref=main"', "MODULE_NOT_PINNED", "module "),
    (DEV, '"../../moduli/archivio"', '"https://example.test/m.zip"', "MODULE_NOT_PINNED", "module "),
    (DEV, '"../../moduli/archivio"', '"../../moduli/assente"', "MODULE_STRUCTURE", "module "),
    (DEV, '"../../moduli/archivio"', '"../produzione"', "ENVIRONMENTS_NOT_SEPARATED", "module "),
    (DEV, "encrypt      = true", "encrypt      = false", "STATE_NOT_PROTECTED", 'backend "s3"'),
    (DEV, "    encrypt      = true\n", "", "STATE_NOT_PROTECTED", 'backend "s3"'),
    (DEV, "    use_lockfile = true\n", "", "STATE_NOT_PROTECTED", 'backend "s3"'),
    (DEV, 'backend "s3"', 'backend "local"', "STATE_NOT_PROTECTED", 'backend "local"'),
    (DEV, '"cc-1200"\n', '"cc-1200"\n    # "managed-by"\n', None, None),
    (DEV, '    owner         = "gruppo-ordini"\n', "", "TAGS_MISSING", 'provider "aws"'),
    (DEV, "    tags = local.etichette\n", "", "TAGS_MISSING", 'provider "aws"'),
    (DEV, 'region = "eu-south-1"\n\n  default', 'secret_key = "abc"\n\n  default', "SECRET_LITERAL", "secret_key"),
    (DEV, '"../../moduli/archivio"', '"git::https://example.test/m.git?ref=release/1.2"', "MODULE_NOT_PINNED", "module "),
    (DEV, '"../../moduli/archivio"', '"git::https://example.test/m.git?ref=v1.2"', "MODULE_NOT_PINNED", "module "),
    (DEV, '"../../moduli/archivio"', '"git::https://example.test/m.git?ref=feature-2.0.1"', "MODULE_NOT_PINNED", "module "),
    (MOD, '">= 5.80"', '"< 6"', "PROVIDER_NOT_PINNED", "aws = {"),
    (MOD, '">= 5.80"', '"!= 5.3"', "PROVIDER_NOT_PINNED", "aws = {"),
    (MOD, "terraform {", 'provider "aws" {\n  region = "eu-south-1"\n}\nterraform {', "MODULE_STRUCTURE", 'provider "aws"'),
    (DEV, 'owner         = "gruppo-ordini"', 'owner         = ""', "TAGS_MISSING", 'provider "aws"'),
    ("moduli/archivio/variables.tf", '  type        = string\n', "", "MODULE_STRUCTURE", 'variable "nome"'),
    ("moduli/archivio/outputs.tf", "  description", "  # ", "MODULE_STRUCTURE", 'output "arn"'),
    (MOD, "  required_providers {", '  backend "s3" {}\n  required_providers {', "MODULE_STRUCTURE", 'backend "s3"'),
])
def test_rules(iac, rel, old, new, code, at):
    _change(iac, rel, old, new)
    result = _check(iac)
    if code is None:
        assert result[0] == "pass"
        return
    assert result[0] == "fail"
    assert (code, _line(iac, rel, at)) in [(d.code, d.where) for d in result[2]]


def test_pinned_sources(iac):
    for source in ('"terraform-aws-modules/vpc/aws"\n  version = "5.1.2"',
                   '"git::https://example.test/m.git?ref=v1.2.0"',
                   '"git::ssh://git@example.test/m.git//sotto?ref=' + "a" * 40 + '"'):
        _add(iac, DEV, f'module "m{abs(hash(source))}" {{\n  source = {source}\n}}')
    assert _check(iac)[0] == "pass"


def test_environment_pins_the_providers_of_its_modules(iac):
    _add(iac, "moduli/dns/main.tf", 'terraform {\n  required_providers {\n    cloudflare = {\n      version = ">= 4.0"\n'
         '    }\n  }\n}')
    _add(iac, "moduli/rete/main.tf", 'module "dns" {\n  source = "../dns"\n}')
    _add(iac, DEV, 'module "rete" {\n  source = "../../moduli/rete"\n}')
    result = _check(iac)
    assert [(d.code, d.where) for d in result[2]] == [("PROVIDER_NOT_PINNED", f"iac/{DEV}:1")]
    assert "cloudflare" in result[2][0].message


@pytest.mark.parametrize("ref,ok", [("rete-v1.2.0", True), ("v1.2.0-rc.1", True), ("rete-1.2.0", False),
                                    ("x" * 60 + "-v1.2.0", False), ("rete/v1.2.0", False)])
def test_tag_with_a_short_prefix(iac, ref, ok):
    _add(iac, DEV, f'module "m" {{\n  source = "git::https://e.test/m.git//rete?ref={ref}"\n}}')
    assert _codes(_check(iac)) == ([] if ok else ["MODULE_NOT_PINNED"])


@pytest.mark.parametrize("folder,ok", [("archivio/esempi/base", True), ("archivio/tests", True), ("test", False),
                                       ("archivio/interno", False)])
def test_examples_of_a_module_configure_the_provider(iac, folder, ok):
    _add(iac, f"moduli/{folder}/main.tf", 'terraform {\n  required_providers {\n    aws = {\n      version = ">= 5.80"\n'
         '    }\n  }\n}\nprovider "aws" {\n  region = "x"\n}')
    assert _codes(_check(iac)) == ([] if ok else ["MODULE_STRUCTURE"])


def test_modules_in_a_circle(iac):
    _add(iac, "moduli/a/main.tf", 'module "b" {\n  source = "../b"\n}')
    _add(iac, "moduli/b/main.tf", 'module "a" {\n  source = "../a"\n}')
    _add(iac, DEV, 'module "a" {\n  source = "../../moduli/a"\n}')
    assert _codes(_check(iac)) == ["MODULE_STRUCTURE"]


@pytest.mark.parametrize("value", ["[" * 100_000 + "]" * 100_000, "{ password = " * 5_000 + '""' + "}" * 5_000],
                         ids=["elenchi", "oggetti"])
def test_deep_nesting_is_declared(iac, value):
    _add(iac, DEV, f"locals {{\n  a = {value}\n}}")
    result = _check(iac)
    assert (result[0], _codes(result, "warning")) == ("not_run", ["IAC_NOT_EVALUATED"])


def test_module_inside_an_environment_is_reported_once(iac):
    _add(iac, "ambienti/sviluppo/m/main.tf", 'resource "aws_sns_topic" "x" {}')
    _add(iac, DEV, 'module "m" {\n  source = "./m"\n}')
    assert [d.code for d in _check(iac)[2]] == ["ENVIRONMENTS_NOT_SEPARATED"]


@pytest.mark.parametrize("text", ['locals {\n  p = terraform.workspace == "x"\n}',
                                  'locals {\n  p = "a-${terraform.workspace}"\n}'])
def test_workspaces_are_declared(iac, text):
    _add(iac, DEV, text)
    result = _check(iac)
    assert (result[0], _codes(result, "warning")) == ("not_run", ["IAC_NOT_EVALUATED"])


@pytest.mark.parametrize("lock", ["use_lockfile = true", 'dynamodb_table = "blocchi"'])
def test_both_s3_locks_are_accepted(iac, lock):
    _change(iac, DEV, "use_lockfile = true", lock)
    assert _check(iac)[0] == "pass"


def test_missing_backend_and_same_state(iac):
    _change(iac, DEV, "acme-stato-sviluppo", "acme-stato-produzione")
    assert _codes(_check(iac)) == ["ENVIRONMENTS_NOT_SEPARATED"]
    text = (iac / DEV).read_text(encoding="utf-8")
    start, end = text.index('  backend "s3"'), text.index("locals {")
    (iac / DEV).write_text(text[:start] + "}\n\n" + text[end:], encoding="utf-8")
    assert _codes(_check(iac)) == ["STATE_NOT_PROTECTED"]


def test_no_environment_folder(iac):
    shutil.move(iac / "ambienti", iac / "altro")
    assert "ENVIRONMENTS_NOT_SEPARATED" in _codes(_check(iac))
    assert _check(iac, env_dir="altro")[0] == "pass"


@pytest.mark.parametrize("backend,status", [
    ('backend "gcs" {{\n    bucket = "{e}"\n  }}', "pass"),
    ('backend "azurerm" {{\n    container_name = "{e}"\n    key = "k"\n  }}', "pass"),
    ('cloud {{\n    organization = "acme"\n    workspaces {{\n      name = "{e}"\n    }}\n  }}', "pass"),
    ('backend "consul" {{\n    path = "{e}"\n  }}', "not_run"),
    ('backend "s3" {{\n  }}', "not_run"),
])
def test_other_backends(iac, backend, status):
    for env, rel in (("sviluppo", DEV), ("produzione", PROD)):
        text = (iac / rel).read_text(encoding="utf-8")
        start, end = text.index('  backend "s3"'), text.index("locals {")
        (iac / rel).write_text(text[:start] + "  " + backend.format(e=env) + "\n}\n\n" + text[end:], encoding="utf-8")
    result = _check(iac)
    assert result[0] == status, result[2]
    assert _codes(result, "warning") == ([] if status == "pass" else ["IAC_NOT_EVALUATED"])


def test_tags_from_merge_and_unknown_expressions(iac):
    _change(iac, DEV, "tags = local.etichette", 'tags = merge(local.etichette, { squadra = "a" })')
    assert _check(iac)[0] == "pass"
    _change(iac, DEV, 'owner         = "gruppo-ordini"', "")
    _change(iac, DEV, "merge(local.etichette", "merge(var.altre, local.etichette")
    result = _check(iac)
    assert (result[0], _codes(result, "warning")) == ("not_run", ["IAC_NOT_EVALUATED"])


def test_custom_tags(iac):
    assert _codes(_check(iac, tags="app,progetto")) == ["TAGS_MISSING"]
    assert _check(iac, tags="app")[0] == "pass"


def test_azure_tags_are_declared_not_evaluated(iac):
    _change(iac, DEV, "    aws = {", '    azurerm = {\n      source = "hashicorp/azurerm"\n      version = "~> 4.0"\n    }\n    aws = {')
    result = _check(iac)
    assert (result[0], _codes(result, "warning")) == ("not_run", ["IAC_NOT_EVALUATED"])


@pytest.mark.parametrize("text", [
    'resource "aws_db_instance" "x" {\n  password = "Segreta1"\n}',
    'variable "db_password" {\n  type    = string\n  default = "Segreta1"\n}',
    'locals {\n  ambiente = { DB_PASSWORD = "Segreta1", b = 1 }\n}',
    'locals {\n  ambiente = {\n    "API_KEY" : "Segreta1"\n  }\n}',
    'locals {\n  url = "postgres://utente:Segreta1@host/db"\n}',
    '# AKIAABCDEFGHIJKLMNOP\n',
    'locals {\n  k = <<EOT\n-----BEGIN RSA PRIVATE KEY-----\nabc\nEOT\n}',
    'resource "aws_secretsmanager_secret_version" "x" {\n  secret_id = "a"\n  secret_string = "Segreta1"\n}',
    'resource "aws_db_instance" "x" {\n  password_wo = "Segreta1"\n}',
    'resource "aws_db_instance" "x" {\n  password = var.p != "" ? var.p : "Segreta1"\n}',
    'resource "aws_db_instance" "x" {\n  password = coalesce(var.p, "Segreta1")\n}',
    'resource "aws_db_instance" "x" {\n  password = ("Segreta1")\n}',
    'resource "aws_db_instance" "x" {\n  adminPassword = "Segreta1"\n}',
    'locals {\n  env = [{ name = "DB_PASSWORD", value = "Segreta1" }]\n}',
    'resource "aws_x" "x" {\n  set {\n    name  = "auth.password"\n    value = "Segreta1"\n  }\n}',
    'locals {\n  db_passwords = ["Segreta1"]\n}',
    'locals {\n  passwords = { db = "Segreta1" }\n}',
    'locals {\n  passwords = {\n    "db" = "Segreta1"\n  }\n}',
    'variable "db_password" {\n  default = sensitive("Segreta1")\n}',
    'locals {\n  secret_string = jsonencode({ username = "app", password = "Segreta1" })\n}',
    'locals {\n  secrets = [{ name = "DB_PASSWORD", value = "Segreta1" }]\n}',
    'locals {\n  password = lookup(var.m, "db", "Segreta1")\n}',
    'locals {\n  passwords = { for k in var.x : k => "Segreta1" }\n}',
    'output "db_password" {\n  value = "Segreta1"\n}',
    'locals {\n  token = <<-EOT\n    Segreta1\n    EOT\n}',
])
def test_literal_secrets(iac, text):
    _add(iac, DEV, text)
    result = _check(iac)
    assert _codes(result) == ["SECRET_LITERAL"]
    assert not any("Segreta1" in d.message or "AKIA" in d.message for d in result[2])


@pytest.mark.parametrize("text", [
    'resource "aws_db_instance" "x" {\n  password = var.db_password\n  username = "app"\n}',
    'variable "db_password" {\n  type      = string\n  sensitive = true\n}',
    'locals {\n  secret_name = "ordini/db"\n  token_ttl = "15m"\n  token = "${var.t}"\n  password = ""\n}',
    'locals {\n  password = data.x.y["db_password"].valore\n  t = { secret_arn = "arn:x", secretName = "ordini/db" }\n}',
    'locals {\n  password = var.a == "x" ? var.b : null\n  env = [{ name = "DB_PASSWORD", valueFrom = "arn:x" }]\n}',
    'locals {\n  secrets = { "db" = var.db, api = var.api }\n  env = [{ name = "DB_HOST", value = "h" }]\n}',
    'locals {\n  secret_string = jsonencode({\n    username = "app"\n    password = var.p\n  })\n}',
    'locals {\n  password = lookup(var.m, "db", null)\n  token_endpoint = "https://a.test/t"\n}',
    'locals {\n  token_url = "https://a.test"\n  token_expiration = "15m"\n  token_audience = "sts"\n}',
    'resource "aws_x" "c" {\n  token_validity_units {\n    access_token = "minutes"\n  }\n}',
    'resource "aws_instance" "w" {\n  metadata_options {\n    http_tokens = "required"\n  }\n}',
    'locals {\n  url = "postgres://utente:${var.p}@host/db"\n}',
    'locals {\n  x = var.a == "b" ? var.password : "nessuna"\n}',
])
def test_references_are_not_secrets(iac, text):
    _add(iac, DEV, text)
    assert _check(iac)[2] == []


@pytest.mark.parametrize("value", ['"Segreta1-${var.env}"', '"${var.a}-${var.b}"', '"${lower("Segreta1")}"'])
def test_computed_secret_is_declared(iac, value):
    _add(iac, DEV, f'locals {{\n  password = {value}\n}}')
    result = _check(iac)
    assert (result[0], _codes(result, "warning")) == ("not_run", ["IAC_NOT_EVALUATED"])
    assert not any("Segreta1" in d.message for d in result[2])


@pytest.mark.parametrize("text", [
    'locals {\n  secrets = { db = "Segreta1" }\n}', 'locals {\n  api_keys = {\n    "mail" = "Segreta1"\n  }\n}',
    'locals {\n  db_credentials = { user = "app", pin = "Segreta1" }\n}', 'locals {\n  credentials = ["Segreta1"]\n}',
    'variable "tokens" {\n  default = { ci = { a = "Segreta1" } }\n}',
    'locals {\n  secrets = [{ name = "X", value = "Segreta1" }]\n}'])
def test_written_values_in_a_map_of_secrets_are_declared(iac, text):
    _add(iac, DEV, text)
    result = _check(iac)
    assert (result[0], _codes(result, "warning")) == ("not_run", ["IAC_NOT_EVALUATED"])
    assert not any("Segreta1" in d.message for d in result[2])


@pytest.mark.parametrize("text", [
    'locals {\n  secrets = { db = var.db, name = "ordini/db", mail_arn = "arn:x" }\n}',
    'locals {\n  secrets = [{ name = "DB_PASSWORD", valueFrom = "arn:x" }]\n  credentials = file("chiave.json")\n}'])
def test_references_in_a_map_of_secrets(iac, text):
    _add(iac, DEV, text)
    assert _check(iac)[2] == []


def test_password_in_a_map_of_secrets_is_an_error(iac):
    _add(iac, DEV, 'locals {\n  secrets = { db_password = "Segreta1" }\n}')
    assert _codes(_check(iac)) == ["SECRET_LITERAL"]


def test_tfvars_are_searched_for_secrets(iac):
    _add(iac, "ambienti/sviluppo/dev.tfvars", 'regione = "eu"\ndb_password = "Segreta1"')
    result = _check(iac)
    assert _codes(result) == ["SECRET_LITERAL"] and result[2][0].where == "iac/ambienti/sviluppo/dev.tfvars:3"


def test_heredoc_strings_and_comments_do_not_confuse_the_reader(iac):
    _add(iac, DEV, 'locals {\n  a = <<EOT\n}} "aperta { backend "local" {\nEOT\n'
         '  b = "}${join("}", [for x in ["{"] : "${x}\\"}"])}{"\n  /* } " */ c = 1 // }\n'
         '  d = <<-EOT\n    ${"}"} {\n    EOT\n  e = "$${ non aperta"\n  f = [\n    1, # }\n    2\n  ]\n}\n'
         'data "aws_region" "ora" {}')
    assert _check(iac)[0] == "pass", _check(iac)[2]


@pytest.mark.parametrize("text", ["locals {", "}", 'a = "senza fine', "a = <<EOT\nciao", "locals { a = [1 }",
                                  "???", "a = 1\na = 2", "x y", "/* mai chiuso"])
def test_unreadable_file_is_not_run(iac, text):
    _add(iac, "ambienti/sviluppo/rotto.tf", text)
    result = _check(iac)
    assert result[0] == "not_run" and _codes(result, "warning") == ["IAC_NOT_EVALUATED"]


@pytest.mark.parametrize("name", ["main.tf.json", "override.tf", "x_override.tf", "main.bicep", "Pulumi.yaml",
                                  "a.tfvars.json"])
def test_other_formats_are_declared(iac, name):
    _add(iac, f"ambienti/sviluppo/{name}", "{}")
    result = _check(iac)
    assert result[0] == "not_run" and _codes(result, "warning") == ["IAC_NOT_EVALUATED"]


def test_no_files(project_root):
    (project_root / "iac").mkdir()
    status, _, details = iacstructure.check(project_root, "iac")
    assert (status, details[0].code) == ("not_run", "NO_FILES")
    (project_root / "iac/Pulumi.yaml").write_text("name: x\n", encoding="utf-8")
    assert iacstructure.check(project_root, "iac")[0] == "not_run"


def test_huge_and_deep_files_are_linear(iac):
    start = time.perf_counter()
    _add(iac, DEV, "".join(f'locals {{\n  v{i} = "x${{var.a}}"\n}}\n' for i in range(20_000)))
    assert _check(iac)[0] == "pass"
    _add(iac, DEV, 'module "m" {\n  source = "git::https://e.test/m.git?ref=' + "1" * 1_000_000 + '"\n}')
    assert _codes(_check(iac)) == ["MODULE_NOT_PINNED"]
    _add(iac, "ambienti/sviluppo/b.tf", "a = <<X\n" * 50_000)
    _add(iac, "ambienti/sviluppo/c.tf", 'a = "' + "${" * 100_000)
    assert _check(iac)[0] == "not_run"
    _add(iac, "ambienti/sviluppo/d.tf", "# AKIAABCDEFGHIJKLMNOP\n" * 100_000)
    assert _check(iac)[0] == "fail"
    assert time.perf_counter() - start < 15


def test_many_environments_on_a_chain_of_modules(iac):
    n = 400
    for i in range(n):
        _add(iac, f"moduli/m{i}/main.tf", f'module "n" {{\n  source = "../m{i + 1}"\n}}' if i < n - 1 else "")
        _add(iac, f"ambienti/e{i}/main.tf", f'terraform {{\n  backend "gcs" {{\n    bucket = "b{i}"\n  }}\n}}\n'
             'module "n" {\n  source = "../../moduli/m0"\n}')
    start = time.perf_counter()
    assert _check(iac)[0] == "pass"
    assert time.perf_counter() - start < 10


def test_cli(iac, run_script):
    root = str(iac.parent)
    code, data = run_script(SCRIPT, "--root", root, "--path", "iac")
    assert (code, data["status"], data["files"]) == (0, "pass", 5)
    code, data = run_script(SCRIPT, "--root", root, "--path", "assente")
    assert (code, data["details"][0]["code"]) == (1, "PATH_NOT_FOUND")
    code, data = run_script(SCRIPT, "--root", root, "--path", "..")
    assert (code, data["details"][0]["code"]) == (1, "INPUT_OUTSIDE_ROOT")
