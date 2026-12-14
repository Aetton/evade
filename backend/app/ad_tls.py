"""Optional explicit trust in one LDAPS server certificate."""
import os
import ssl
from pathlib import Path

from ldap3 import Tls


class PinnedServerTLS(Tls):
    def __init__(self, path):
        super().__init__(validate=ssl.CERT_REQUIRED)
        pem = Path(path).read_text(encoding="ascii").strip()
        self.expected = ssl.PEM_cert_to_DER_cert(pem)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.context.load_verify_locations(cadata=pem)
        self.context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN

    def wrap_socket(self, connection, do_handshake=False):
        # Always finish TLS and check the actual socket before ldap3 can bind.
        sock = self.context.wrap_socket(connection.socket, server_hostname=connection.server.host)
        if sock.getpeercert(binary_form=True) != self.expected:
            sock.close()
            raise ssl.SSLError("Unexpected AD server certificate")
        connection.socket = sock


def ad_tls():
    path = os.getenv("EVADE_AD_CERT")
    if path:
        return PinnedServerTLS(path)
    return Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=os.getenv("EVADE_AD_CA") or None)
