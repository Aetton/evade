from unittest.mock import patch, MagicMock
import pytest
from fastapi import HTTPException
from app import accounts


@pytest.mark.parametrize("login", ["Alice@other.example", r"RED\Alice", "Alice"])
def test_explicit_bind(monkeypatch, login):
    monkeypatch.setenv("EVADE_AD_HOST", "dc.example.org")
    monkeypatch.setenv("EVADE_AD_BASE", "DC=example,DC=org")
    monkeypatch.setenv("EVADE_AD_DOMAIN", "old.example")
    payload = accounts.Credentials(login=login, password="dummy")
    with patch("ldap3.Connection") as factory:
        conn = factory.return_value
        conn.extend.standard.who_am_i.return_value = r"u:RED\Alice"
        entry = MagicMock()
        entry["objectGUID"].raw_values = [bytes(16)]
        conn.entries = [entry]
        assert accounts.directory(*payload.unpack(ad=True)) == "ad:" + "00"*16
        assert factory.call_args.kwargs["user"] == login
        conn.bind.assert_called_once()
        if "@" in login:
            assert "userPrincipalName=" + login in conn.search.call_args.args[1]
        else:
            assert "sAMAccountName=Alice" in conn.search.call_args.args[1]
            conn.extend.standard.who_am_i.return_value = r"u:RED\Bob"
            with pytest.raises(HTTPException):
                accounts.directory(*payload.unpack(ad=True))
