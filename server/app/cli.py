"""Server chores: python -m app.cli generate-key | password-link EMAIL"""

import argparse
import sys

from cryptography.fernet import Fernet


def main():
    p = argparse.ArgumentParser(prog="app.cli", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("generate-key", help="Print a new PEHRIO_SECRET_KEY")
    link = sub.add_parser("password-link", help="Print a one-time link to choose a new password")
    link.add_argument("email")
    a = p.parse_args()
    if a.cmd == "generate-key":
        print(Fernet.generate_key().decode())
        return
    from sqlalchemy import select

    from .api.auth import make_password_link
    from .core.db import SessionLocal
    from .models import User

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == a.email.lower()))
        if not user:
            sys.exit("No account has that email")
        print(make_password_link(db, user, hours=1))
        db.commit()


if __name__ == "__main__":
    main()
