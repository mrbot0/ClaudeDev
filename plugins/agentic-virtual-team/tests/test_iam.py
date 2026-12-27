"""`iam-lint.py`: permessi troppo ampi nelle politiche AWS, GCP e Azure."""
import json
import os
import urllib.parse

import pytest

from avt import iam
from avt.errors import AvtError

SCRIPT = "skills/cloud-platform/scripts/iam-lint.py"
ARN = "arn:aws:s3:::ordini-prod"


def _write(root, rel, data):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def _run(root, data, provider="aws", name="iam/p.json"):
    _write(root, name, data)
    return iam.check(root, "iam", provider)


def _st(**kw):
    return {"Version": "2012-10-17", "Statement": {
        "Effect": "Allow", "Action": "s3:GetObject", "Resource": ARN + "/a.txt", **kw}}


def _codes(result, severity="error"):
    return [d.code for d in result[2] if d.severity == severity]


def test_least_privilege_passes(project_root):
    result = _run(project_root, _st())
    assert (result[0], result[2]) == ("pass", [])
    assert result[1]["statements"] == 1


@pytest.mark.parametrize("change,code", [
    ({"Action": "*"}, "WILDCARD_ACTION"), ({"Action": "s3:*"}, "WILDCARD_ACTION"),
    ({"Action": ["s3:GetObject", "iam:Pass*"]}, "WILDCARD_ACTION"),
    ({"Action": "s3:Get?bject"}, "WILDCARD_ACTION"),
    ({"Effect": "allow", "Action": "s3:*"}, "WILDCARD_ACTION"),
    ({"Resource": "*"}, "WILDCARD_RESOURCE"), ({"Resource": [ARN, "*"]}, "WILDCARD_RESOURCE"),
    ({"Resource": "arn:aws:s3:::*"}, "WILDCARD_RESOURCE"),
    ({"Resource": "arn:aws:s3:::*/*"}, "WILDCARD_RESOURCE"),
    ({"Resource": "arn:aws:dynamodb:eu-west-1:123456789012:table/*"}, "WILDCARD_RESOURCE"),
    ({"Resource": "arn:aws:dynamodb:eu-west-1:*:table/ordini"}, "WILDCARD_RESOURCE"),
    ({"Resource": "arn:aws:sqs"}, "WILDCARD_RESOURCE"),
    ({"Principal": "*"}, "PUBLIC_ACCESS"), ({"Principal": {"AWS": "*"}}, "PUBLIC_ACCESS"),
    ({"Principal": {"AWS": ["123456789012", "*"]}}, "PUBLIC_ACCESS"),
    ({"Principal": "*", "Condition": {"Bool": {"aws:SecureTransport": "true"}}}, "PUBLIC_ACCESS"),
])
def test_aws_errors(project_root, change, code):
    result = _run(project_root, _st(**change))
    assert result[0] == "fail" and _codes(result) == [code]


@pytest.mark.parametrize("drop,add,code", [
    ("Action", {"NotAction": "iam:*"}, "WILDCARD_ACTION"),
    ("Resource", {"NotResource": ARN}, "WILDCARD_RESOURCE"),
    (None, {"NotPrincipal": {"AWS": "123456789012"}}, "PUBLIC_ACCESS")])
def test_aws_inverted_elements(project_root, drop, add, code):
    data = _st(**add)
    data["Statement"].pop(drop, None)
    assert _codes(_run(project_root, data)) == [code]


@pytest.mark.parametrize("resource", [
    ARN + "/*", "arn:aws:sqs:eu-west-1:123456789012:ordini-*",
    "arn:aws:logs:*:123456789012:log-group:/aws/lambda/ordini:*"])
def test_partial_resource_is_a_warning(project_root, resource):
    result = _run(project_root, _st(Resource=resource))
    assert result[0] == "pass" and _codes(result, "warning") == ["WILDCARD_RESOURCE"]


def test_deny_and_literal_star(project_root):
    assert _run(project_root, _st(Effect="Deny", Action="*", Resource="*", Principal="*"))[2] == []
    assert _run(project_root, _st(Resource=ARN + "/${*}"))[2] == []


@pytest.mark.parametrize("data", [
    {}, [], "", "{", "[1", "null", '"x"', {"Statement": []}, {"Statement": "x"},
    {"Statement": [{"Effect": "Allow"}]}, _st(Effect="Boh"), _st(Actions="*"), _st(Action=[]),
    _st(Action={"Ref": "X"}), _st(Action=[1]), _st(Principal={}), _st(Principal="123"),
    '{"Statement":{"Effect":"Allow","Action":"*","Action":"s3:GetObject","Resource":"a"}}',
    '{"Statement":{"Effect":"Allow","Action":"*","action":"s3:GetObject","Resource":"a"}}',
    {"PolicyDocument": "non json"}, {"bindings": []},
    pytest.param("[" * 100_000, id="annidato")])
def test_unrecognized_never_passes(project_root, data):
    status, _, details = _run(project_root, data)
    assert status == "fail" and {d.code for d in details} == {"POLICY_UNRECOGNIZED"}


def test_statement_without_resource_needs_a_principal(project_root):
    data = _st()
    del data["Statement"]["Resource"]
    assert _codes(_run(project_root, data)) == ["POLICY_UNRECOGNIZED"]
    data["Statement"]["Principal"] = {"Service": "lambda.amazonaws.com"}
    assert _run(project_root, data)[0] == "pass"


@pytest.mark.parametrize("wrap", [
    lambda p: {"PolicyVersion": {"Document": p}}, lambda p: {"Policy": json.dumps(p)},
    lambda p: {"Role": {"AssumeRolePolicyDocument": urllib.parse.quote(json.dumps(p))}},
    lambda p: [p, p]])
def test_aws_wrappers(project_root, wrap):
    result = _run(project_root, wrap(_st(Action="s3:*")))
    assert set(_codes(result)) == {"WILDCARD_ACTION"}


def test_yaml_and_duplicate_keys(project_root):
    text = "Statement:\n  - Effect: Allow\n    Action: 's3:*'\n    Resource: x\n"
    assert "WILDCARD_ACTION" in _codes(_run(project_root, text, name="iam/p.yaml"))
    result = _run(project_root, text + "    Action: s3:GetObject\n", name="iam/p.yaml")
    assert _codes(result) == ["POLICY_UNRECOGNIZED"]


# ---------------------------------------------------------------- GCP e Azure

def _gcp(role="roles/storage.objectViewer", members=("user:a@example.com",), **kw):
    return {"bindings": [{"role": role, "members": members if isinstance(members, str)
                          else list(members)}], "version": 3, **kw}


@pytest.mark.parametrize("data,code", [
    (_gcp("roles/owner"), "WILDCARD_ACTION"), (_gcp("roles/editor"), "WILDCARD_ACTION"),
    (_gcp("roles/writer"), "WILDCARD_ACTION"),
    (_gcp("roles/editor_withcond_ab12"), "WILDCARD_ACTION"),
    (_gcp(members=["user:a@example.com", "allUsers"]), "PUBLIC_ACCESS"),
    (_gcp(members="allAuthenticatedUsers"), "PUBLIC_ACCESS"),
    ({"includedPermissions": ["storage.*"]}, "WILDCARD_ACTION"),
    ([{"policy": _gcp("roles/owner")}], "WILDCARD_ACTION")])
def test_gcp_errors(project_root, data, code):
    result = _run(project_root, data, "gcp")
    assert result[0] == "fail" and _codes(result) == [code]


def test_gcp_accepted(project_root):
    assert _run(project_root, _gcp(), "gcp")[0] == "pass"
    assert _run(project_root, {"includedPermissions": ["storage.objects.get"]}, "gcp")[0] == "pass"
    result = _run(project_root, _gcp("roles/viewer"), "gcp")
    assert result[0] == "pass" and _codes(result, "warning") == ["WILDCARD_ACTION"]


@pytest.mark.parametrize("data", [_st(), {"etag": "x"}, {"bindings": [{"role": "roles/x"}]},
                                  {"bindings": [{"members": ["allUsers"]}]}, {"bindings": {}},
                                  _gcp("OWNER"), _gcp("${var.ruolo}")])
def test_gcp_unrecognized(project_root, data):
    assert _codes(_run(project_root, data, "gcp")) == ["POLICY_UNRECOGNIZED"]


def test_empty_policy_is_not_a_success(project_root):
    status, _, details = _run(project_root, {"bindings": [], "etag": "x"}, "gcp")
    assert (status, [d.code for d in details]) == ("not_run", ["POLICY_EMPTY"])


SCOPE = "/subscriptions/00000000-0000-0000-0000-000000000000"


def _azure(actions, scopes=(SCOPE,), **kw):
    return {"Name": "Lettore ordini", "IsCustom": True, "Actions": actions, "NotActions": [],
            "AssignableScopes": list(scopes), **kw}


@pytest.mark.parametrize("data,code", [
    (_azure(["*"]), "WILDCARD_ACTION"), (_azure(["Microsoft.Compute/*"]), "WILDCARD_ACTION"),
    (_azure("*/read"), "WILDCARD_ACTION"),
    (_azure([], DataActions=["Microsoft.Storage/*/read"]), "WILDCARD_ACTION"),
    (_azure(["Microsoft.Compute/virtualMachines/read"], ["/"]), "WILDCARD_RESOURCE"),
    ({"properties": {"roleName": "x", "permissions": [{"actions": ["*"], "notActions": ["a/b"]}],
                     "assignableScopes": [SCOPE]}}, "WILDCARD_ACTION"),
    ([{"roleDefinitionName": "Owner", "scope": SCOPE + "/resourceGroups/a"}], "WILDCARD_ACTION"),
    ({"properties": {"roleDefinitionId": "[subscriptionResourceId('Microsoft.Authorization/role"
                     "Definitions', 'b24988ac-6180-42a0-ab88-20f7382dd24c')]"}}, "WILDCARD_ACTION"),
    ({"roleDefinitionName": "Reader",
      "scope": "/providers/Microsoft.Management/managementGroups/x"}, "WILDCARD_RESOURCE")])
def test_azure_errors(project_root, data, code):
    result = _run(project_root, data, "azure")
    assert result[0] == "fail" and _codes(result) == [code]


def test_azure_accepted(project_root):
    assert _run(project_root, _azure(["Microsoft.Compute/virtualMachines/read"]), "azure")[0] == "pass"
    result = _run(project_root, {"roleDefinitionName": "Reader", "scope": SCOPE}, "azure")
    assert result[0] == "pass" and _codes(result, "warning") == ["WILDCARD_RESOURCE"]


@pytest.mark.parametrize("data", [
    _st(), {"Name": "x", "Action": ["*"], "AssignableScopes": [SCOPE]}, _azure([{"a": 1}]),
    _azure(["a/b/read"], DataAction=["*"]), {"roleDefinitionId": "[parameters('ruolo')]"}])
def test_azure_unrecognized(project_root, data):
    assert "POLICY_UNRECOGNIZED" in _codes(_run(project_root, data, "azure"))


# ---------------------------------------------------------------- cartelle

def test_other_formats_never_pass(project_root):
    _write(project_root, "iam/ruoli.tf", 'actions = ["*"]')
    result = _run(project_root, _st())
    assert result[0] == "fail" and _codes(result) == ["POLICY_UNRECOGNIZED"]


def test_empty_folder(project_root):
    _write(project_root, "iam/README.md", "x")
    status, _, details = iam.check(project_root, "iam", "aws")
    assert (status, [d.code for d in details]) == ("not_run", ["NO_FILES"])


def test_huge_inputs(project_root):
    result = _run(project_root, " " * (5 * 1024 * 1024 + 1))
    assert result[0] == "fail"
    bomb = "a0: &a0 [x, x]\n" + "".join(
        f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 10)}]\n" for i in range(1, 12))
    (project_root / "iam/p.json").unlink()
    assert _run(project_root, bomb, name="iam/b.yaml")[0] == "fail"
    (project_root / "iam/b.yaml").unlink()
    result = _run(project_root, _st(Action=["s3:*"] * 5000))
    assert len(result[2]) == 1001


def test_bad_paths(project_root):
    for arg, code in (("assente", "PATH_NOT_FOUND"), ("..", "INPUT_OUTSIDE_ROOT")):
        with pytest.raises(AvtError) as exc:
            iam.check(project_root, arg, "aws")
        assert exc.value.code == code


def test_link_is_not_followed_and_not_a_success(project_root, tmp_path):
    _write(tmp_path, "fuori.json", _st(Action="*"))
    _write(project_root, "iam/p.json", _st())
    try:
        os.symlink(tmp_path / "fuori.json", project_root / "iam/link.json")
    except OSError:
        pytest.skip("collegamenti non disponibili")
    status, _, details = iam.check(project_root, "iam", "aws")
    assert (status, [d.code for d in details]) == ("not_run", ["FILE_SKIPPED"])


def test_script(project_root, run_script):
    _write(project_root, "iam/p.json", _st())
    code, out = run_script(SCRIPT, "--policies", "iam", "--provider", "aws")
    assert (code, out["status"], out["files"]) == (0, "pass", 1)
    code, out = run_script(SCRIPT, "--policies", "iam", "--provider", "gcp")
    assert code == 1
    code, out = run_script(SCRIPT, "--policies", "iam", "--provider", "altro")
    assert (code, out["details"][0]["code"]) == (2, "ARGS_INVALID")


# ---------------------------------------------------------------- politiche nascoste

OK = _st()
OPEN = {"Statement": [{"Effect": "Allow", "Action": "sts:AssumeRole", "Principal": "*"}]}


@pytest.mark.parametrize("extra,code", [
    ({"values": {"assume_role_policy": json.dumps(OPEN)}}, "PUBLIC_ACCESS"),
    ({"PolicyText": json.dumps(_st(Action="*"))}, "WILDCARD_ACTION"),
    ({"lista": [json.dumps(_st(Action="*"))]}, "WILDCARD_ACTION"),
    ({"Type": "AWS::Lambda::Permission", "Properties": {
        "Action": "lambda:InvokeFunction", "FunctionName": "f", "Principal": "*"}}, "PUBLIC_ACCESS"),
    ({"Statements": [{"Effect": "Allow", "Action": "*", "Resource": ARN}]}, "WILDCARD_ACTION"),
    ({"statements": [{"effect": "Allow", "actions": ["*"], "resources": ["*"]}]},
     "POLICY_UNRECOGNIZED"),
    ({"x": {"Action": "*", "Resource": "*"}}, "POLICY_UNRECOGNIZED"),
    ({"testo": '{"Statement": [rotto'}, "POLICY_UNRECOGNIZED"),
    ({"ManagedPolicyArns": ["arn:aws:iam::aws:policy/AdministratorAccess"]}, "WILDCARD_ACTION")])
def test_aws_policy_next_to_a_good_one(project_root, extra, code):
    result = _run(project_root, {"a": OK, "b": extra})
    assert result[0] == "fail" and _codes(result) == [code]


@pytest.mark.parametrize("extra,code", [
    ({"ManagedPolicyArns": ["arn:aws:iam::aws:policy/ReadOnlyAccess"]}, "POLICY_NOT_CHECKED"),
    ({"policy_arn": "arn:aws:iam::123456789012:policy/a"}, "POLICY_NOT_CHECKED"),
    ({"Action": "lambda:InvokeFunction", "Principal": "s3.amazonaws.com"}, "PUBLIC_ACCESS")])
def test_aws_recognized_but_not_judged(project_root, extra, code):
    result = _run(project_root, {"a": OK, "b": extra})
    assert result[0] == "pass" and _codes(result, "warning") == [code]


@pytest.mark.parametrize("extra,code", [
    ({"Bindings": [{"role": "roles/owner", "members": ["user:a@example.com"]}]}, "WILDCARD_ACTION"),
    ({"role": "roles/editor", "member": "user:a@example.com"}, "WILDCARD_ACTION"),
    ({"acl": [{"entity": "allUsers", "role": "READER"}]}, "PUBLIC_ACCESS"),
    ({"access": [{"role": "READER", "iamMember": "allUsers"}]}, "PUBLIC_ACCESS"),
    ({"policy_data": json.dumps(_gcp("roles/owner"))}, "WILDCARD_ACTION")])
def test_gcp_policy_next_to_a_good_one(project_root, extra, code):
    result = _run(project_root, {"a": _gcp(), "b": extra}, "gcp")
    assert result[0] == "fail" and _codes(result) == [code]


# ---------------------------------------------------------------- fiducia OIDC

GITHUB = "token.actions.githubusercontent.com"
AUD = {f"{GITHUB}:aud": "sts.amazonaws.com"}


def _trust(condition=None, provider=GITHUB):
    st = {"Effect": "Allow", "Action": "sts:AssumeRoleWithWebIdentity",
          "Principal": {"Federated": f"arn:aws:iam::123456789012:oidc-provider/{provider}"}}
    return {"Statement": [{**st, **({"Condition": condition} if condition is not None else {})}]}


@pytest.mark.parametrize("condition", [
    None, {}, {"StringEquals": AUD},
    {"StringEquals": AUD, "StringLike": {f"{GITHUB}:sub": "repo:*"}},
    {"StringLike": {f"{GITHUB}:sub": "*"}}, {"StringLike": {f"{GITHUB}:sub": "repo:acme*"}},
    {"StringLike": {f"{GITHUB}:sub": ["repo:acme/a:ref:refs/heads/main", "repo:*"]}},
    {"StringEqualsIfExists": {f"{GITHUB}:sub": "repo:acme/a:ref:refs/heads/main"}},
    {"StringNotEquals": {f"{GITHUB}:sub": "repo:acme/a:ref:refs/heads/main"}}])
def test_open_oidc_trust(project_root, condition):
    result = _run(project_root, _trust(condition))
    assert result[0] == "fail" and _codes(result) == ["PUBLIC_ACCESS"]


def test_limited_oidc_trust(project_root):
    exact = {"StringEquals": {**AUD, f"{GITHUB}:sub": "repo:acme/a:ref:refs/heads/main"}}
    assert _run(project_root, _trust(exact))[2] == []
    for condition in ({"StringLike": {f"{GITHUB}:sub": "repo:acme/*"}},
                      {"StringEquals": {**AUD, f"{GITHUB}:repository_id": "123"}}):
        result = _run(project_root, _trust(condition))
        assert result[0] == "pass" and _codes(result, "warning") == ["PUBLIC_ACCESS"]
    saml = _trust()
    saml["Statement"][0]["Principal"]["Federated"] = "arn:aws:iam::123456789012:saml-provider/x"
    saml["Statement"][0]["Action"] = "sts:AssumeRoleWithSAML"
    assert _run(project_root, saml)[2] == []


# ---------------------------------------------------------------- escalation e risorse

@pytest.mark.parametrize("data,provider", [
    (_st(Action="iam:CreatePolicyVersion"), "aws"), (_st(Action=["IAM:putuserpolicy"]), "aws"),
    (_st(Action="iam:AttachRolePolicy"), "aws"),
    (_gcp("roles/iam.serviceAccountTokenCreator"), "gcp"), (_gcp("roles/iam.securityAdmin"), "gcp"),
    (_gcp("roles/resourcemanager.projectIamAdmin"), "gcp"),
    ({"includedPermissions": ["iam.serviceAccounts.getAccessToken"]}, "gcp"),
    ({"includedPermissions": ["resourcemanager.projects.setIamPolicy"]}, "gcp"),
    (_azure(["Microsoft.Authorization/roleAssignments/write"]), "azure"),
    (_azure(["microsoft.authorization/elevateaccess/action"]), "azure")])
def test_privilege_escalation_is_a_warning(project_root, data, provider):
    result = _run(project_root, data, provider)
    assert result[0] == "pass" and _codes(result, "warning") == ["PRIVILEGE_ESCALATION"]


ROOT = {"AWS": "arn:aws:iam::123456789012:root"}


def test_kms_key_policy(project_root):
    key = {"Resource": "*", "Principal": {"AWS": "arn:aws:iam::123456789012:role/a"}}
    assert _run(project_root, _st(Action=["kms:Decrypt"], **key))[2] == []
    result = _run(project_root, _st(Action="kms:*", Resource="*", Principal=ROOT))
    assert result[0] == "pass" and _codes(result, "warning") == ["WILDCARD_ACTION"]
    assert _codes(_run(project_root, _st(Action="kms:*", **key))) == ["WILDCARD_ACTION"]
    assert _codes(_run(project_root, _st(Action="kms:Decrypt", Resource="*"))) == ["WILDCARD_RESOURCE"]
    assert _codes(_run(project_root, _st(Action=["kms:Decrypt", "s3:GetObject"], **key))) == [
        "WILDCARD_RESOURCE"]
    assert _codes(_run(project_root, _st(Action="kms:Decrypt", Resource="*", Principal="*"))) == [
        "PUBLIC_ACCESS"]


ACCOUNT = "eu-west-1:123456789012"


@pytest.mark.parametrize("resource,severity", [
    (f"arn:aws:execute-api:{ACCOUNT}:abc123/*", "warning"), ("execute-api:/*", "warning"),
    (f"arn:aws:execute-api:{ACCOUNT}:*/prod/GET/x", "error"),
    (f"arn:aws:s3:{ACCOUNT}:accesspoint/*", "error"),
    (f"arn:aws:s3:{ACCOUNT}:accesspoint/ordini/*", "warning"),
    (f"arn:aws:elasticloadbalancing:{ACCOUNT}:loadbalancer/app/*/*", "error"),
    (f"arn:aws:elasticloadbalancing:{ACCOUNT}:loadbalancer/app/web/*", "warning")])
def test_resource_types(project_root, resource, severity):
    result = _run(project_root, _st(Resource=resource))
    assert _codes(result, severity) == ["WILDCARD_RESOURCE"] and len(result[2]) == 1


@pytest.mark.parametrize("principal", [{"Fn::Sub": "x"}, {"Ref": "x"}])
def test_principal_function_is_not_readable(project_root, principal):
    assert _codes(_run(project_root, _st(Principal=principal))) == ["POLICY_UNRECOGNIZED"]


# ---------------------------------------------------------------- ambiti Azure

GROUP = "/providers/Microsoft.Management/managementGroups/x"
READER = "acdd72a7-3385-48ef-bd42-f606fba81ae7"


@pytest.mark.parametrize("data,severity,code", [
    ({"roleDefinitionName": "Reader", "scope": "[subscription().id]"}, "error", "POLICY_UNRECOGNIZED"),
    ({"roleDefinitionName": "Reader", "scope": {"a": 1}}, "error", "POLICY_UNRECOGNIZED"),
    ({"scope": "/", "properties": {"roleDefinitionId": READER}}, "error", "WILDCARD_RESOURCE"),
    ({"properties": {"roleDefinitionId": READER}}, "warning", "POLICY_NOT_CHECKED"),
    ({"role_definition_name": "Owner", "scope": SCOPE + "/resourceGroups/a"}, "error",
     "WILDCARD_ACTION"),
    (_azure(["a/b/read"], ["[subscription().id]"]), "error", "POLICY_UNRECOGNIZED"),
    (_azure(["a/b/read"], [GROUP]), "warning", "WILDCARD_RESOURCE"),
    ({"a": _azure(["a/b/read"]), "accessPolicies": [{"permissions": {"keys": ["all"]}}]},
     "warning", "POLICY_NOT_CHECKED")])
def test_azure_scopes(project_root, data, severity, code):
    result = _run(project_root, data, "azure")
    assert [(d.severity, d.code) for d in result[2]] == [(severity, code)]
    assert result[0] == ("fail" if severity == "error" else "pass")


# ---------------------------------------------------------------- indizi non letti

WIDE = {"Effect": "Allow", "Action": "*", "Resource": "*"}
ADMIN = "arn:aws:iam::aws:policy/AdministratorAccess"
_yaml = "Version: '2012-10-17'\nStatement:\n- Effect: Allow\n  Action: '*'\n  Resource: '*'\n"


@pytest.mark.parametrize("extra", [
    json.dumps([WIDE]), json.dumps(WIDE), json.dumps(json.dumps({"Statement": [WIDE]})),
    "\ufeff" + json.dumps({"Statement": [WIDE]}), json.dumps([[{"Statement": [WIDE]}]]),
    json.dumps({"Statement": [WIDE]}).replace("m", "\\u006d", 1), {"testo": _yaml},
    'statement {\n  effect = "Allow"\n  actions = ["*"]\n}',
    {"Policies": ["AdministratorAccess"]}, {"Policies": "AdministratorAccess"},
    {"Policies": [ADMIN]}, {"Policies": [{"Statement": WIDE}]}, {"altro": ADMIN},
    {"Action": "*"}, {"Actions": ["iam:PassRole"]}, {"permesso": "iam:PassRole"},
    {"Effect": "Allow"}, {"Principal": "*"}, {"NotAction": "s3:GetObject"},
    {"roles/owner": ["user:a@example.com"]}, {"nome": "AdministratorAccess"},
    {"role": "Owner", "scope": "/subscriptions/1"}])
def test_aws_clue_is_never_silent(project_root, extra):
    result = _run(project_root, {"a": OK, "b": extra})
    assert result[0] == "fail" and set(_codes(result)) <= {
        "POLICY_UNRECOGNIZED", "WILDCARD_ACTION", "WILDCARD_RESOURCE"}


def test_encoding_has_a_limit(project_root):
    text = json.dumps({"Statement": [WIDE]})
    for _ in range(8):
        text = json.dumps(text)
    assert _codes(_run(project_root, {"a": OK, "b": text})) == ["POLICY_UNRECOGNIZED"]


@pytest.mark.parametrize("extra", [
    json.dumps({"role": "roles/owner", "members": ["user:a@example.com"]}),
    json.dumps([{"role": "roles/owner", "members": ["user:a@example.com"]}]),
    {"roles/owner": ["user:a@example.com"]}, {"iam": {"ruolo": "roles/editor"}},
    {"permissions": ["iam.roles.update"]}, {"members": ["user:a@example.com"]}, _st(Action="*")])
def test_gcp_clue_is_never_silent(project_root, extra):
    result = _run(project_root, {"a": _gcp(), "b": extra}, "gcp")
    assert result[0] == "fail" and _codes(result)[0] in ("POLICY_UNRECOGNIZED", "WILDCARD_ACTION")


@pytest.mark.parametrize("extra", [
    json.dumps({"role_definition_name": "Owner", "scope": SCOPE}), {"role": "Owner", "scope": SCOPE},
    {"permesso": "Microsoft.Authorization/roleAssignments/write"},
    {"Actions": "[variables('azioni')]"}, _st(Action="*")])
def test_azure_clue_is_never_silent(project_root, extra):
    result = _run(project_root, {"a": _azure(["a/b/read"]), "b": extra}, "azure")
    assert result[0] == "fail" and _codes(result)[0] in ("POLICY_UNRECOGNIZED", "WILDCARD_ACTION")


CLOUDFORMATION = """
AWSTemplateFormatVersion: '2010-09-09'
Description: "Ordini. Effect: nessuno"
Resources:
  Ruolo:
    Type: AWS::IAM::Role
    Properties:
      AssumeRolePolicyDocument:
        Version: 2012-10-17
        Statement:
          - Effect: Allow
            Principal: {Service: lambda.amazonaws.com}
            Action: sts:AssumeRole
      Policies:
        - PolicyName: ordini
          PolicyDocument:
            Statement:
              - {Effect: Allow, Action: 'dynamodb:GetItem', Resource: !GetAtt Tabella.Arn}
              - {Effect: Allow, Action: 's3:GetObject', Resource: !Sub '${Deposito.Arn}/*'}
  Tabella: {Type: AWS::DynamoDB::Table}
  Deposito:
    Type: AWS::S3::Bucket
    Properties:
      NotificationConfiguration:
        LambdaConfigurations: [{Event: 's3:ObjectCreated:*', Function: !GetAtt Funzione.Arn}]
  Funzione:
    Type: AWS::Lambda::Function
    Properties:
      Role: !GetAtt Ruolo.Arn
      Code: {ZipFile: "action = 'x'"}
  Regola:
    Type: AWS::ElasticLoadBalancingV2::ListenerRule
    Properties: {Actions: [{Type: forward}]}
  Filtro:
    Type: AWS::WAFv2::WebACL
    Properties: {Scope: REGIONAL, DefaultAction: {Allow: {}}, Rules: [{Action: {Block: {}}}]}
  Nodi:
    Type: AWS::EKS::Nodegroup
    Properties: {Taints: [{Effect: NO_SCHEDULE}]}
"""


def test_common_cloudformation_template(project_root):
    result = _run(project_root, CLOUDFORMATION, name="iam/t.yaml")
    assert result[0] == "pass" and result[1]["statements"] == 3
    assert set(_codes(result, "warning")) == {"POLICY_NOT_CHECKED", "WILDCARD_RESOURCE"}
    bad = CLOUDFORMATION.replace("'dynamodb:GetItem'", "'dynamodb:*'")
    assert _codes(_run(project_root, bad, name="iam/t.yaml")) == ["WILDCARD_ACTION"]
    bad = CLOUDFORMATION.replace("${Deposito.Arn}/*", "*")
    assert _codes(_run(project_root, bad, name="iam/t.yaml")) == ["WILDCARD_RESOURCE"]


def _plan(policy, **values):
    role = {"address": "aws_iam_role.r", "values": {"name": "r", "managed_policy_arns": [],
                                                    "assume_role_policy": json.dumps(_st())}}
    document = {"type": "aws_iam_policy_document", "values": {
        "json": json.dumps(_st()), "minified_json": json.dumps(_st()),
        "statement": [{"effect": "Allow", "actions": ["s3:GetObject"], "resources": [ARN]}]}}
    return {"format_version": "1.2", "planned_values": {"root_module": {"resources": [
        role, {"values": {"policy": policy, **values}},
        {"type": "aws_lambda_function", "values": {"role": "arn:aws:iam::123456789012:role/r"}}]}},
        "prior_state": {"values": {"root_module": {"resources": [document]}}},
        "resource_changes": [{"change": {"actions": ["create"], "before": None,
                                         "after": {"policy": policy}, "after_unknown": {"role": True}}}],
        "configuration": {"root_module": {"resources": [{"expressions": {
            "role": {"references": ["aws_iam_role.r.arn"]},
            "statement": [{"actions": {"constant_value": ["s3:GetObject"]}}]}}]}}}


def test_common_terraform_plan(project_root):
    result = _run(project_root, _plan(json.dumps(_st())))
    assert result[0] == "pass" and _codes(result, "warning") == ["POLICY_NOT_CHECKED"]
    assert "WILDCARD_ACTION" in _codes(_run(project_root, _plan(json.dumps(_st(Action="*")))))
    hidden = _run(project_root, _plan(True))
    assert hidden[0] == "pass" and "POLICY_NOT_CHECKED" in _codes(hidden, "warning")


def test_reference_to_a_role_is_a_warning(project_root):
    for role in ("arn:aws:iam::123456789012:role/a", {"Fn::GetAtt": ["Ruolo", "Arn"]}, {"Ref": "R"}):
        result = _run(project_root, {"a": OK, "b": {"Role": role}})
        assert result[0] == "pass" and _codes(result, "warning") == ["POLICY_NOT_CHECKED"]


@pytest.mark.parametrize("claim,value,operator,severity", [
    ("actor", "mario", "StringEquals", "error"), ("ref", "refs/heads/main", "StringEquals", "error"),
    ("environment", "production", "StringEquals", "error"),
    ("event_name", "push", "StringEquals", "error"),
    ("repository_visibility", "public", "StringEquals", "error"),
    ("repository", "acme/a", "StringEquals", "warning"),
    ("repository", "acme/*", "StringLike", "warning"), ("repository", "ac*/a", "StringLike", "error"),
    ("repository", "acme*", "StringLike", "error"),
    ("repository_owner", "acme", "StringEquals", "warning"),
    ("repository_owner", "acm?", "StringLike", "error"),
    ("repository_owner_id", "12*", "StringLike", "error"),
    ("job_workflow_ref", "acme/a/.github/workflows/x.yml@refs/heads/main", "StringEquals", "warning")])
def test_github_claims(project_root, claim, value, operator, severity):
    result = _run(project_root, _trust({operator: {f"{GITHUB}:{claim}": value}}))
    assert [(d.code, d.severity) for d in result[2]] == [("PUBLIC_ACCESS", severity)]


@pytest.mark.parametrize("actions,principal", [
    (["kms:Encrypt", "kms:ReEncrypt*", "kms:GenerateDataKey*"],
     {"AWS": "arn:aws:iam::123456789012:role/a"}),
    (["kms:Create*", "kms:Describe*", "kms:Put*"], {"AWS": "arn:aws:iam::123456789012:role/a"}),
    (["kms:Encrypt*", "kms:Decrypt*"], {"Service": "logs.eu-west-1.amazonaws.com"})])
def test_kms_console_policy_is_a_warning(project_root, actions, principal):
    result = _run(project_root, _st(Action=actions, Resource="*", Principal=principal))
    assert result[0] == "pass" and set(_codes(result, "warning")) == {"WILDCARD_ACTION"}
    result = _run(project_root, _st(Action=actions, Resource="*", Principal="*"))
    assert "WILDCARD_ACTION" in _codes(result)
    result = _run(project_root, _st(Action="kms:*", Resource="*", Principal=principal))
    assert _codes(result) == ["WILDCARD_ACTION"]
