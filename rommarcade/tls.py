"""One CA-verified TLS context for every HTTPS request the service makes.

The frozen payload ships its own OpenSSL but no CA trust store, and OpenSSL's
compiled-in default path does not exist on every distribution (Arch keeps its
bundle elsewhere).  Every `urlopen` in a frozen build therefore failed with
``CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate`` (#505).
`certifi` is a declared dependency whose ``cacert.pem`` is staged into both
payloads; building the context from `certifi.where()` trusts the same bundle in
a checkout and in the frozen runtime.
"""

from __future__ import annotations

import ssl

import certifi


def verified_context() -> ssl.SSLContext:
    """A default TLS context that trusts certifi's CA bundle."""
    return ssl.create_default_context(cafile=certifi.where())
