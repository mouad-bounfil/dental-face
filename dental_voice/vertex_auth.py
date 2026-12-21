"""Load private Vertex credentials in memory without logging their contents."""

import base64
import json
from binascii import Error as Base64Error

from google.oauth2 import service_account

from dental_voice.settings import Settings


def vertex_credentials(settings: Settings) -> service_account.Credentials:
    encoded = settings.google_service_account_json_b64.get_secret_value().strip()
    if not encoded:
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON_B64 is required for Vertex AI")
    try:
        info = json.loads(base64.b64decode(encoded, validate=True).decode("utf-8"))
        if not isinstance(info, dict) or info.get("type") != "service_account":
            raise ValueError("Not a service account")
        return service_account.Credentials.from_service_account_info(
            info,
            scopes=["https://www.googleapis.com/auth/cloud-platform"],
        )
    except (Base64Error, UnicodeDecodeError, ValueError, KeyError, TypeError):
        # Parsing errors can contain fragments of the private credential material.
        raise RuntimeError("Invalid GOOGLE_SERVICE_ACCOUNT_JSON_B64 credentials") from None
