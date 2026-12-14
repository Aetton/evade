import socket
import ssl
import subprocess
from threading import Thread

import pytest
from ldap3 import Server, Connection, NONE
from ldap3.core.exceptions import LDAPException

from app.ad_tls import ad_tls


@pytest.mark.parametrize("case", ["match", "replacement", "wrong-host"])
def test_ldaps_bind(tmp_path, monkeypatch, case):
    def issue(name, ip):
        cert = tmp_path / (name + ".pem")
        key = tmp_path / (name + ".key")
        subprocess.run(["openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes",
                        "-subj", "/CN=test", "-addext", "subjectAltName=IP:" + ip,
                        "-x509", "-days", "1", "-out", cert, "-keyout", key], check=True)
        return cert, key

    cert, key = issue("server", "127.0.0.2" if case == "wrong-host" else "127.0.0.1")
    pin = issue("other", "127.0.0.1")[0] if case == "replacement" else cert
    monkeypatch.setenv("EVADE_AD_CERT", str(pin))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    received = []
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(4)

        def serve():
            raw, _ = listener.accept()
            with raw:
                try:
                    with context.wrap_socket(raw, server_side=True) as peer:
                        received.append(peer.recv(4096))
                        peer.sendall(b"\x30\x0c" + received[0][2:5] + bytes.fromhex("61070a010004000400"))
                except ssl.SSLError:
                    received.append(b"")

        worker = Thread(target=serve)
        worker.start()
        server = Server("127.0.0.1", port=listener.getsockname()[1], use_ssl=True,
                        tls=ad_tls(), get_info=NONE, connect_timeout=3)
        client = Connection(server, user="example", password="dummy-password", receive_timeout=3)
        if case == "match":
            assert client.bind()
        else:
            with pytest.raises((LDAPException, OSError)):
                client.bind()
        worker.join(5)
        assert len(received) == 1
        assert (b"dummy-password" in received[0]) == (case == "match")
