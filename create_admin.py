"""Create the admin account, or reset its password with --reset.

Run inside the container:

    docker compose exec app python create_admin.py           # create
    docker compose exec app python create_admin.py --reset   # new password

With a terminal attached (the default for `docker compose exec`) you choose
the password yourself. Leave it empty to use ADMIN_DEFAULT_PASSWORD from the
.env file instead. If neither is given, nothing is changed: there is no
built-in fallback password. The password itself is never printed; the output
only says where it comes from, so you always know what to log in with.
"""
import argparse
import getpass
import os
import sys

from argon2 import PasswordHasher
from pymongo import MongoClient

ADMIN_USERNAME = "admin"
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


# Fixed messages, so nothing derived from a password value is ever printed.
SOURCE_MESSAGES = {
    "typed": "het wachtwoord dat je net hebt ingetypt",
    "env": "de waarde van ADMIN_DEFAULT_PASSWORD in je .env-bestand (in de map met docker-compose.yml)",
}


def _env_secret():
    """ADMIN_DEFAULT_PASSWORD exactly as configured, or "" when blank."""
    value = os.getenv("ADMIN_DEFAULT_PASSWORD", "")
    return value if value.strip() else ""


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

    typed = _prompt_password() if interactive else None
    if typed:
        source = "typed"
    elif _env_secret():
        source = "env"
    else:
        # No built-in fallback: a well-known default would let anyone log in.
        print("Geen wachtwoord opgegeven en ADMIN_DEFAULT_PASSWORD is leeg; er is niets gewijzigd.")
        print("Voer het script uit in een terminal om een wachtwoord te kiezen,")
        print("of zet ADMIN_DEFAULT_PASSWORD in je .env-bestand.")
        return False
    hashed = hash_password(typed or _env_secret())

    if existing_admin:
        # Match on the username, not the _id read before the prompt: the
        # webserver rewrites the users collection, which gives new _ids.
        result = users_collection.update_one({"username": ADMIN_USERNAME}, {"$set": {"password": hashed}})
        if result.matched_count != 1:
            print("Het admin-account is niet meer gevonden; er is niets gewijzigd. Probeer het opnieuw.")
            return False
        role = users_collection.find_one({"username": ADMIN_USERNAME}).get("role", "onbekend")
        print("Admin password reset!")
    else:
        users_collection.insert_one({"username": ADMIN_USERNAME, "password": hashed, "role": "admin"})
        role = "admin"
        print("Admin user created!")
    print(f"Username: {ADMIN_USERNAME}")
    print("Password: " + SOURCE_MESSAGES[source])
    print(f"Role: {role}")
    if role != "admin":
        print("Let op: dit account heeft niet de rol 'admin' en krijgt dus geen toegang tot het adminpaneel.")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description="Maak het admin-account aan of reset het wachtwoord.")
    parser.add_argument("--reset", action="store_true",
                        help="stel een nieuw wachtwoord in voor het bestaande admin-account")
    args = parser.parse_args(argv)
    create_admin(reset=args.reset)


if __name__ == '__main__':
    main()
