"""Verifica della firma di un artefatto con cosign (piano 2D, P10). Qui non si firma nulla.

Una firma valida dice solo che qualcuno ha firmato: conta chi. Identità ed emittente sono obbligatori
e si confrontano per intero, mai con un'espressione regolare. L'attendibilità non si può cambiare
dall'ambiente: le variabili `COSIGN_*`, `SIGSTORE_*` e `TUF_*` si tolgono, quindi un'istanza privata
di Sigstore non è gestita. cosign non è stato provato dal vivo: un'uscita diversa da 0 che non si
riconosce vale come firma non valida."""

import os
import re
from pathlib import Path

from avt import checks_target, config, inputs, pkgtools, releases, sbom, tools
from avt.errors import AvtError
from avt.result import Detail, Status
from avt.text import clip

TIMEOUT_S = 300.0
_IDENTITY = re.compile(r"[^\s*\\^$|()\[\]{}]{3,500}")
_REFUSED = re.compile(r"none of the expected identities|invalid signature|no (?:matching )?signatures"
                      r"|failed to verify|certificate identity|oidc issuer", re.I)
_USAGE = re.compile(r"unknown (?:flag|command|shorthand)|required flag|accepts \d+ arg", re.I)


def _check_signer(identity: str, issuer: str) -> None:
    if not _IDENTITY.fullmatch(identity) or not identity.isprintable() or (
            "@" not in identity and "://" not in identity):
        raise AvtError("ARGS_INVALID", "--identity: serve l'identità intera del firmatario (l'indirizzo "
                                       "del workflow o un'email), senza caratteri jolly")
    if checks_target.read_endpoint(issuer)[0] is None or not issuer.startswith("https://"):
        raise AvtError("ARGS_INVALID", "--issuer: serve l'indirizzo https dell'emittente")


def verify(root: Path, artifact: str, bundle: str | None, identity: str, issuer: str,
           version: str | None = None) -> sbom.Answer:
    """`signature.py verify`. Con `version` registra l'esito `signature` per la checklist, e solo per il
    firmatario dichiarato dal progetto: chi lancia il comando non sceglie di chi fidarsi."""
    root = Path(root)
    ref, given = sbom.artifact_of(root, artifact), {"identity": identity, "issuer": issuer}
    if version is not None:
        releases.check_version(version)
        declared = releases.signer(config.load_project(root), version)
        if declared is None:
            raise AvtError("SIGNER_NOT_DECLARED", releases.SIGNER_HELP, status="fail")
        if given != declared:
            raise AvtError("SIGNER_MISMATCH", "identità o emittente non sono quelli di release.signer in project.yaml "
                                              f"({clip(declared['identity'])}, {clip(declared['issuer'])}): esito non "
                                              "registrato", status="fail")
    return sbom.recorded(root, "signature", "cosign", version, ref,
                         lambda: _verify(root, ref, bundle, identity, issuer), signer=given)


def _verify(root: Path, artifact: sbom.Artifact, bundle: str | None, identity: str,
            issuer: str) -> sbom.Answer:
    _check_signer(identity, issuer)
    if (bundle is None) != (artifact.path is None):
        raise AvtError("ARGS_INVALID", "--bundle serve per un file e non si usa per un'immagine, che ha "
                                       "la firma nel registro")
    command = tools.plain_command("cosign", config.load_project(root), root)
    argv = [*command, "verify" if bundle is None else "verify-blob",
            f"--certificate-identity={identity}", f"--certificate-oidc-issuer={issuer}"]
    if bundle is not None:
        signed = inputs.resolve(root, bundle, kind="file", label="--bundle",
                                missing_code="INPUT_NOT_FOUND")[1]
        argv.append(f"--bundle={signed}")
    argv.append(str(artifact.path or artifact.ref))
    env = {name: None for name in os.environ if name.upper().startswith(("COSIGN_", "SIGSTORE_", "TUF_"))}
    run = tools.run(argv, root, TIMEOUT_S, env)
    extra = {"artifact": clip(artifact.ref, 500), "sha256": artifact.digest, "identity": identity,
             "issuer": issuer}
    detail = _judge(run)
    details = [detail] if detail else []
    return sbom.verdict(details), details, extra


def _judge(run: tools.ToolRun) -> Detail | None:
    if run.returncode == 0:
        return None
    said = pkgtools.text_of(run)
    refused = bool(run.returncode and run.returncode > 0 and _REFUSED.search(said))
    detail = None if refused else sbom.fault(run, "cosign", TIMEOUT_S)
    if detail is not None:
        return detail
    if not refused and _USAGE.search(said):
        return Detail("TOOL_ERROR", "error", f"cosign non ha accettato il comando: {pkgtools.tail(run)}")
    return Detail("SIGNATURE_INVALID", "error", "firma assente, non valida o di un'altra identità: "
                  f"{pkgtools.tail(run) or 'nessun messaggio'}")
