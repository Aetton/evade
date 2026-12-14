import os
import re
import secrets
import ssl
import time
from collections import defaultdict, deque
from threading import Lock

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import HTTPException
from pydantic import BaseModel, SecretStr
from sqlalchemy.exc import IntegrityError

from .models import Account, User

hasher = PasswordHasher()
dummy = hasher.hash(secrets.token_hex(32))
attempts = defaultdict(deque)
lock = Lock()


class Credentials(BaseModel):
    login: str
    password: SecretStr

    def unpack(self):
        login = self.login.strip().lower()
        password = self.password.get_secret_value()
        if not re.fullmatch(r"[a-z0-9_][a-z0-9_.-]{0,63}", login):
            raise HTTPException(422, "Логин без домена, латиницей, до 64 символов")
        if not password or len(password) > 256 or "\0" in password:
            raise HTTPException(422, "Некорректная длина пароля")
        return login, password


def domain():
    if all(os.getenv("EVADE_AD_" + key) for key in ("HOST", "DOMAIN", "BASE")):
        return os.environ["EVADE_AD_DOMAIN"]
    return None


def denied():
    return HTTPException(401, "Неверный логин или пароль")


def directory(login, password):
    from ldap3 import Server, Connection, Tls, NONE
    from ldap3.core.exceptions import LDAPException
    from ldap3.utils.conv import escape_filter_chars
    if not domain():
        raise HTTPException(503, "Доменный вход не настроен")
    upn = f"{login}@{domain()}"
    try:
        tls = Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=os.getenv("EVADE_AD_CA") or None)
        server = Server(os.environ["EVADE_AD_HOST"], port=636, use_ssl=True,
                        tls=tls, connect_timeout=5, get_info=NONE)
        conn = Connection(server, user=upn, password=password, auto_referrals=False,
                          receive_timeout=6, read_only=True)
        try:
            if not conn.bind():
                raise denied()
            query = f"(&(objectCategory=person)(objectClass=user)(userPrincipalName={escape_filter_chars(upn)}))"
            conn.search(os.environ["EVADE_AD_BASE"], query, attributes=["objectGUID"], size_limit=2)
            if len(conn.entries) != 1:
                raise denied()
            guid = conn.entries[0]["objectGUID"].raw_values[0]
            if len(guid) != 16:
                raise denied()
            return "ad:" + guid.hex()
        finally:
            conn.unbind()
    except (LDAPException, OSError, IndexError, KeyError) as exc:
        raise HTTPException(503, "Не удалось проверить учётку в AD") from exc


def provision(db, principal, login, digest=None, user=None):
    if user is None:
        user = User(name=login, token_hash=secrets.token_hex(32), is_admin=False)
        db.add(user)
        db.flush()
    db.add(Account(principal=principal, password_hash=digest, user_id=user.id))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Логин или учётка уже заняты")
    return user


def create_local(db, payload, user=None):
    login, password = payload.unpack()
    if len(password) < 12:
        raise HTTPException(422, "Нужно хотя бы 12 символов")
    return provision(db, "local:" + login, login, hasher.hash(password), user)


def authenticate(db, payload, provider):
    login, password = payload.unpack()
    key = (provider, login)
    now = time.monotonic()
    with lock:
        for name in list(attempts):
            if attempts[name][-1] <= now - 60:
                del attempts[name]
        if len(attempts) >= 500 or len(attempts[key]) >= 5:
            raise HTTPException(429, "Повтори вход через минуту")
        attempts[key].append(now)
    if provider == "ad":
        principal = directory(login, password)
        row = db.get(Account, principal)
        user = db.get(User, row.user_id) if row else provision(db, principal, login)
    else:
        row = db.get(Account, "local:" + login)
        try:
            hasher.verify(row.password_hash if row else dummy, password)
        except VerifyMismatchError:
            raise denied()
        if not row:
            raise denied()
        user = db.get(User, row.user_id)
    with lock:
        attempts.pop(key, None)
    return user
