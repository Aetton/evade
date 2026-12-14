"""Create an EvaDE user and print a one-time personal API token.

Usage: cd backend && python create_user.py "Alice" [--admin]
"""
import hashlib
import secrets
import sys
from app.database import Base, SessionLocal, engine
from app.models import User

if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit('Usage: python create_user.py "User Name" [--admin]')
    Base.metadata.create_all(bind=engine)
    if sys.argv[1] == "--link-login":
        from getpass import getpass
        from app.accounts import Credentials, create_local
        if len(sys.argv) != 4:
            raise SystemExit("Usage: python create_user.py --link-login USER_UUID LOGIN")
        with SessionLocal() as db:
            user = db.get(User, sys.argv[2])
            if not user:
                raise SystemExit("Unknown user")
            password = getpass("New EvaDE password: ")
            if password != getpass("Repeat password: "):
                raise SystemExit("Passwords differ")
            create_local(db, Credentials(login=sys.argv[3], password=password), user)
            print("Linked", user.id)
        raise SystemExit(0)
    token = secrets.token_urlsafe(36)
    with SessionLocal() as db:
        user = User(name=sys.argv[1], token_hash=hashlib.sha256(token.encode()).hexdigest(), is_admin="--admin" in sys.argv)
        db.add(user)
        db.commit()
        print(f"User: {user.name} ({user.id})")
        print(f"Personal API token (shown once): {token}")
