"""Create the admin account, or reset its password with --reset.

Run inside the container:

    docker compose exec app python create_admin.py           # create
    docker compose exec app python create_admin.py --reset   # new password

With a terminal attached (the default for `docker compose exec`) you choose
the password yourself. Leave it empty to use ADMIN_DEFAULT_PASSWORD from the
.env file instead. The password itself is never printed; the output only says
where it comes from, so you always know what to log in with.
"""
import argparse
import getpass
import os
import sys

from argon2 import PasswordHasher
from pymongo import MongoClient

ADMIN_USERNAME = "admin"
FALLBACK_PASSWORD = "admin123"
MIN_LENGTH = 6

ph = PasswordHasher()


def hash_password(password):
    return ph.hash(password)


def _prompt_password():
    """Ask for a password twice. Returns None when left empty."""
    print(f"Kies een wachtwoord voor '{ADMIN_USERNAME}' "
          "(leeg laten = ADMIN_DEFAULT_PASSWORD uit .env gebruiken).")
    while True:
        first = getpass.getpass("Wachtwoord: ")
        if not first:
            return None
        if len(first) < MIN_LENGTH:
            print(f"Te kort: gebruik minstens {MIN_LENGTH} tekens.")
            continue
        if getpass.getpass("Herhaal wachtwoord: ") != first:
            print("De wachtwoorden komen niet overeen, probeer opnieuw.")
            continue
        return first


def choose_password(interactive):
    """Return (password, description of where it comes from)."""
    if interactive:
        typed = _prompt_password()
        if typed is not None:
            return typed, "het wachtwoord dat je net hebt ingetypt"
    from_env = os.getenv("ADMIN_DEFAULT_PASSWORD", "").strip()
    if from_env:
        return from_env, ("de waarde van ADMIN_DEFAULT_PASSWORD in je .env-bestand "
                          "(in de map met docker-compose.yml)")
    return FALLBACK_PASSWORD, f"{FALLBACK_PASSWORD} (standaard, ADMIN_DEFAULT_PASSWORD is niet ingesteld)"


def create_admin(reset=False, interactive=None):
    if interactive is None:
        interactive = sys.stdin.isatty()
    mongo_uri = os.getenv("MONGO_URI", "mongodb://localhost:27017")
    mongo_db_name = os.getenv("MONGO_DB_NAME", "vulcanocraft")
    db = MongoClient(mongo_uri)[mongo_db_name]
    users_collection = db.users

    existing_admin = users_collection.find_one({"username": ADMIN_USERNAME})
    if existing_admin and not reset:
        print("Admin user already exists!")
        print("Wachtwoord vergeten? Stel een nieuw in met:")
        print("  docker compose exec app python create_admin.py --reset")
        return False

    password, source = choose_password(interactive)
    if existing_admin:
        users_collection.update_one(
            {"_id": existing_admin["_id"]},
            {"$set": {"password": hash_password(password)}},
        )
        print("Admin password reset!")
    else:
        users_collection.insert_one({
            "username": ADMIN_USERNAME,
            "password": hash_password(password),
            "role": "admin",
        })
        print("Admin user created!")
    print(f"Username: {ADMIN_USERNAME}")
    print(f"Password: {source}")
    print("Role: admin")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description="Maak het admin-account aan of reset het wachtwoord.")
    parser.add_argument("--reset", action="store_true",
                        help="stel een nieuw wachtwoord in voor het bestaande admin-account")
    args = parser.parse_args(argv)
    create_admin(reset=args.reset)


if __name__ == '__main__':
    main()
