"""Operator commands.  Passwords are never accepted on the command line (shell history/ps leak);
they are read from a prompt or from an environment variable you name.

  python -m app.cli create-principal --email head@school.example [--password-env PRINCIPAL_PASSWORD]
  python -m app.cli set-password     --email head@school.example [--password-env NEW_PASSWORD]
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys

from .accounts import service
from .config import Settings
from .database import make_engine, make_session_factory


def _password(env_name: str | None) -> str:
    if env_name:
        pw = os.environ.get(env_name)
        if not pw:
            sys.exit(f"Environment variable {env_name} is empty or not set")
        return pw
    a, b = getpass.getpass("Password: "), getpass.getpass("Repeat password: ")
    if a != b:
        sys.exit("Passwords do not match")
    return a


async def _seed(args, settings, session) -> int:
    from . import demo_seed
    if settings.is_production:
        print("error: seed-demo creates demonstration data and refuses to run when ENVIRONMENT=production", file=sys.stderr)
        return 1
    rep = await demo_seed.seed_demo(session, principal_email=args.email or demo_seed.DEMO_PRINCIPAL_EMAIL,
                                    principal_password=os.environ.get(args.password_env) if args.password_env else None)
    print(f"{demo_seed.SCHOOL_NAME} demo data: created {rep.total_created} record(s) {rep.created or ''}; already present {rep.kept or '{}'}")
    for n in rep.notes:
        print("note:", n)
    if rep.principal_password:
        print(f"Demo principal: {args.email or demo_seed.DEMO_PRINCIPAL_EMAIL}")
        print(f"Generated password (shown once, not stored anywhere): {rep.principal_password}")
    return 0


async def _run(args) -> int:
    settings = Settings().require_valid()
    engine = make_engine(settings)
    try:
        async with make_session_factory(engine)() as session:
            if args.cmd == "seed-demo":
                return await _seed(args, settings, session)
            pw = _password(args.password_env)
            if args.cmd == "create-principal":
                user = await service.create_principal(session, args.email, pw)
                print(f"Created principal id={user.id} email={user.email}")
            else:
                await service.set_password(session, args.email, pw)
                print("Password updated; all existing tokens for this user are revoked.")
    except (service.AccountExists, service.WeakPassword, LookupError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    finally:
        await engine.dispose()
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("create-principal", "set-password", "seed-demo"):
        sp = sub.add_parser(name)
        sp.add_argument("--email", required=(name != "seed-demo"))
        sp.add_argument("--password-env", help="name of an environment variable holding the password")
    return asyncio.run(_run(ap.parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
