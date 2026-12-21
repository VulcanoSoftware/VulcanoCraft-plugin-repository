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
from pymongo import MongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError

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
        if first.strip() in PLACEHOLDER_VALUES:
            print("Dat is een openbaar voorbeeldwachtwoord; kies een ander.")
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


# Example values shipped in .env.example, the README and the config
# generator. They are public, so they are never accepted as a password.
PLACEHOLDER_VALUES = frozenset({
    "admin123",
    "a-strong-admin-password",
    "change-me-strong-admin-password",
})


def _env_secret():
    """ADMIN_DEFAULT_PASSWORD exactly as configured, or "" when blank or a placeholder."""
    value = os.getenv("ADMIN_DEFAULT_PASSWORD", "")
    if not value.strip() or value.strip() in PLACEHOLDER_VALUES:
        return ""
    return value


def _env_is_placeholder():
    return os.getenv("ADMIN_DEFAULT_PASSWORD", "").strip() in PLACEHOLDER_VALUES


def create_admin(reset=False, interactive=None):
    """Returns True when the account was created or its password changed,
    None when the admin already exists and --reset was not given (nothing
    to do), and False when nothing could be changed."""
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
        return None
    if reset and not existing_admin:
        # --reset only recovers an existing account; creating one stays an
        # explicit step, so an empty lookup is never turned into a new admin.
        print("Er is nog geen admin-account om te resetten; er is niets gewijzigd.")
        print("Maak het aan met:")
        print("  docker compose exec app python create_admin.py")
        return False

    typed = _prompt_password() if interactive else None
    if typed:
        source = "typed"
    elif _env_secret():
        source = "env"
    else:
        # No built-in fallback: a well-known default would let anyone log in.
        if _env_is_placeholder():
            print("ADMIN_DEFAULT_PASSWORD staat nog op een voorbeeldwaarde; die wordt niet gebruikt.")
        print("Geen bruikbaar wachtwoord opgegeven; er is niets gewijzigd.")
        print("Voer het script uit in een terminal om een wachtwoord te kiezen,")
        print("of zet ADMIN_DEFAULT_PASSWORD in je .env-bestand.")
        return False
    hashed = hash_password(typed or _env_secret())

    if existing_admin:
        # Match on the username, not the _id read before the prompt: the
        # webserver rewrites the users collection, which gives new _ids.
        # One atomic write that also returns the updated account, so a
        # rewrite between the update and a separate read cannot break it.
        updated = users_collection.find_one_and_update(
            {"username": ADMIN_USERNAME},
            {"$set": {"password": hashed}},
            return_document=ReturnDocument.AFTER,
        )
        if updated is None:
            print("Het admin-account is niet meer gevonden; er is niets gewijzigd. Probeer het opnieuw.")
            return False
        role = updated.get("role", "onbekend")
        print("Admin password reset!")
    else:
        try:
            users_collection.insert_one({"username": ADMIN_USERNAME, "password": hashed, "role": "admin"})
        except DuplicateKeyError:
            print("Er is intussen al een admin-account aangemaakt; er is niets gewijzigd.")
            return False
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
    result = create_admin(reset=args.reset)
    # Exit 1 when nothing could be changed, so scripts can tell. An admin
    # that already exists (without --reset) is not an error: there is
    # nothing to provision.
    return 0 if result in (True, None) else 1


if __name__ == '__main__':
    sys.exit(main())
