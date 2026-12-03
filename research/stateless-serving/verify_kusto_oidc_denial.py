"""One negative control for the project's own Preview-only Entra trust.
No data-plane query, credential output, role change, or retries.
Run with the project's official Vercel CLI development environment.
"""
import base64
import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import uuid

from runtime_kusto import RESOURCE
from verify_kusto_viewer import AZ, GROUP, IDENTITY

ISSUER = "https://oidc.vercel.com/semyon-s-nakama"
AUDIENCE = "https://vercel.com/semyon-s-nakama"
SUBJECT = "owner:semyon-s-nakama:project:theseus-repo-search-preview:environment:"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def main():
    assertion = os.environ["VERCEL_OIDC_TOKEN"]
    part = assertion.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    if (claims.get("iss"), claims.get("aud"), claims.get("sub")) != (
        ISSUER, AUDIENCE, SUBJECT + "development"
    ):
        raise SystemExit("NEGATIVE_FIXTURE_NOT_QUALIFIED")
    # These unverified local claims select the negative fixture only;
    # Microsoft Entra is the authority for token validation.
    identity = json.loads(subprocess.check_output(
        [AZ, "identity", "show", "-g", GROUP, "-n", IDENTITY,
         "-o", "json", "--only-show-errors"], text=True, timeout=45))
    tenant = str(uuid.UUID(identity["tenantId"]))
    client = str(uuid.UUID(identity["clientId"]))
    body = urllib.parse.urlencode({
        "client_id": client, "grant_type": "client_credentials",
        "scope": RESOURCE + "/.default",
        "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
        "client_assertion": assertion,
    }).encode()
    request = urllib.request.Request(
        f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
        data=body, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=8):
            raise SystemExit("UNEXPECTED_EXCHANGE_SUCCESS")
    except urllib.error.HTTPError as error:
        with error:
            status = error.code
            payload = json.loads(error.read(65537))
        codes = payload.get("error_codes")
        if status not in (400, 401) or not isinstance(codes, list) or not (
            set(codes) & {70021, 700213}
        ):
            raise SystemExit("DENIAL_CAUSE_NOT_QUALIFIED") from None
        print(json.dumps({"status": "VERIFIED_DENIED", "environment": "development",
                          "http": status, "subject_mismatch": True,
                          "error_codes": [c for c in codes if c in (70021, 700213)]}))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError):
        raise SystemExit("NEGATIVE_CONTROL_UNAVAILABLE") from None
