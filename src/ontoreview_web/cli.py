"""Explicit service operations. Starting the API never changes the database schema."""

import argparse

import uvicorn

from .database import Database
from .external_inputs import SERVICES
from .settings import Settings


def main():
    parser = argparse.ArgumentParser(prog="ontoreview-web")
    parser.add_argument("--env-file", help="Private environment file, outside the source checkout")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="Apply versioned PostgreSQL migrations")
    commands.add_parser("recover", help="Mark abandoned work failed and expire sessions")
    switch = commands.add_parser("external", help="Release or pause one optional external check")
    switch.add_argument("service", choices=SERVICES)
    switch.add_argument("action", choices=("enable", "disable"))
    server = commands.add_parser("serve", help="Start the API and interface")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=4199)
    args = parser.parse_args()
    settings = Settings(_env_file=args.env_file)
    if args.command == "serve":
        from .app import create_app

        uvicorn.run(create_app(settings), host=args.host, port=args.port, proxy_headers=False)
    else:
        db = Database(settings.database_url.get_secret_value())
        db.open()
        try:
            if args.command == "migrate":
                db.migrate()
            elif args.command == "external":
                with db.pool.connection() as conn:
                    conn.execute(
                        "UPDATE external_services SET enabled=%s, changed_at=now() WHERE service=%s",
                        (args.action == "enable", args.service),
                    )
            else:
                db.recover_expired()
        finally:
            db.close()
