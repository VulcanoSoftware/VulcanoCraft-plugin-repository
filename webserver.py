"""Flask-webserver voor de VulcanoCraft plugin-repository."""
import os
import math
import json
import json as json_module
import subprocess
import sys
import secrets
import threading
import time
import shutil
import re
from urllib.parse import urlparse

from flask import Flask, jsonify, request, send_file, send_from_directory, session
import requests
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError
from bson.json_util import dumps as bson_dumps, loads as bson_loads
from bson import Decimal128, ObjectId, Int64
from bson.json_util import CANONICAL_JSON_OPTIONS

app = Flask(__name__)

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://"
)

_COMMIT_SHA_RE = re.compile(r'^[0-9a-fA-F]{6,64}$')
_WEBHOOK_PATH_RE = re.compile(r'^/api/webhooks/(\d{5,25})/([A-Za-z0-9_-]{20,150})/?$')


def _is_safe_commit_sha(value):
    """Laat alleen echte hexadecimale commit SHA's door naar git-commando's."""
    return bool(value) and bool(_COMMIT_SHA_RE.fullmatch(value))


def _log_exception(context, exc):
    """Log de volledige fout server-side; stuur nooit foutdetails mee naar de client."""
    print(f"[webserver] {context}: {exc}", file=sys.stderr)

@app.errorhandler(429)
def ratelimit_handler(e):
    return jsonify({'error': 'Te veel verzoeken. Probeer het later opnieuw.'}), 429

class AccountUnavailable(Exception):
    """De database gaf geen antwoord: onbekend of de sessie nog geldig is."""

@app.errorhandler(AccountUnavailable)
def account_unavailable_handler(e):
    # Not 401: the login may be fine, so the browser must not act as logged out.
    return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 503

env_name = os.getenv("FLASK_ENV", "development")
secret_key = os.getenv("FLASK_SECRET_KEY")
if env_name == "production" and not secret_key:
    raise RuntimeError("FLASK_SECRET_KEY must be set in production")
app.secret_key = secret_key or secrets.token_hex(32)

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "vulcanocraft")
mongo_client = MongoClient(MONGO_URI)
db = mongo_client[MONGO_DB_NAME]
db.users.create_index("username", unique=True)

def run_migrations():
    """Voer eventuele databasemigraties uit bij de opstart."""
    try:
        server_cats = load_server_categories()
        valid_cat_names = {sc.get('name') for sc in server_cats if isinstance(sc, dict) and sc.get('name')}

        plugins = list(db.plugins.find({}))
        for plugin in plugins:
            updated = False
            set_fields = {}

            if "category" in plugin and "categories" not in plugin:
                cat = plugin["category"]
                set_fields["categories"] = [cat] if cat else []
                updated = True
            elif "categories" in plugin and "category" not in plugin:
                cats = plugin["categories"]
                set_fields["category"] = cats[0] if cats and isinstance(cats, list) else None
                updated = True

            current_cats = set_fields.get("categories", plugin.get("categories"))
            current_primary = set_fields.get("category", plugin.get("category"))

            if valid_cat_names:
                if isinstance(current_cats, list):
                    filtered_cats = [c for c in current_cats if c in valid_cat_names]
                    if filtered_cats != current_cats:
                        set_fields["categories"] = filtered_cats
                        updated = True
                else:
                    filtered_cats = []

                if current_primary and current_primary not in valid_cat_names:
                    set_fields["category"] = filtered_cats[0] if filtered_cats else None
                    updated = True

            if updated and set_fields:
                db.plugins.update_one({"_id": plugin["_id"]}, {"$set": set_fields})
    except Exception as e:
        print(f"Fout bij uitvoeren van migraties: {e}")

def load_plugins():
    """Laad de plugins data"""
    try:
        docs = list(db.plugins.find({}))
        plugins = []
        for doc in docs:
            obj_id = doc.pop("_id", None)
            if obj_id and hasattr(obj_id, "generation_time"):
                gen_iso = obj_id.generation_time.isoformat()
                doc.setdefault("created_at", gen_iso)
                doc.setdefault("added_at", gen_iso)
                doc.setdefault("updated_at", gen_iso)
                doc.setdefault("last_modified", gen_iso)
            plugins.append(doc)
        return plugins
    except Exception as e:
        print(f"Fout bij het laden van plugins: {e}")
        return []
    
def save_plugins(plugins):
    """Sla plugins op in de database"""
    try:
        if not isinstance(plugins, list):
            return False
        db.plugins.delete_many({})
        if plugins:
            db.plugins.insert_many(plugins)
        return True
    except Exception as e:
        print(f"Fout bij het opslaan van plugins: {e}")
        return False

def get_user_plugins(username):
    """Haal plugins van specifieke gebruiker op"""
    try:
        return list(db.plugins.find({"owner": username}, {"_id": 0}))
    except Exception as e:
        print(f"Fout bij het laden van plugins voor gebruiker: {e}")
        return []

def _apply_category_pin_for_import(plugin_data, existing_plugin, new_category, pinned_version):
    """Werk de categorie-specifieke pin bij bij een import in een categorie.

    Een pin uit een import geldt alleen voor de categorie waarvoor die is
    meegegeven. Zonder pin krijgt de categorie een expliciet lege entry, zodat
    een bestaande pin niet zomaar op de nieuwe categorie verschijnt.
    """
    if not new_category:
        return

    pinned_entries = _get_category_pin_entries(existing_plugin)
    has_any_pin = bool(pinned_version) or bool(pinned_entries) or bool(existing_plugin.get("pinned_version"))
    if pinned_version or has_any_pin:
        plugin_data["pinned_entries"] = _upsert_category_pin_entry(
            pinned_entries, new_category, pinned_version
        )


def _prepare_new_plugin_categories(plugin_data, new_category, pinned_version):
    """Koppel categorie en eventuele pin aan een nieuw plugin-document"""
    if not new_category:
        return

    plugin_data.setdefault("categories", [])
    if new_category not in plugin_data["categories"]:
        plugin_data["categories"].append(new_category)
    if pinned_version:
        plugin_data["pinned_entries"] = [{"category": new_category, "version": pinned_version}]


def add_user_plugin(username, plugin_data):
    """Voeg plugin toe voor specifieke gebruiker"""
    try:
        plugin_data = dict(plugin_data or {})
        plugin_data["owner"] = username

        url = plugin_data.get("url")
        if not url:
            return False

        new_category = plugin_data.get("category")
        pinned_version = plugin_data.get("pinned_version")
        if not isinstance(pinned_version, str) or not pinned_version.strip():
            pinned_version = None

        existing_plugin = db.plugins.find_one({"url": url, "owner": username})

        if existing_plugin:
            categories = existing_plugin.get("categories")
            if not isinstance(categories, list):
                categories = []

            existing_primary_category = existing_plugin.get("category")
            if existing_primary_category and existing_primary_category not in categories:
                categories.append(existing_primary_category)

            if new_category and new_category not in categories:
                categories.append(new_category)

            if categories:
                plugin_data["categories"] = categories
                plugin_data["category"] = new_category if new_category else categories[0]

            _apply_category_pin_for_import(plugin_data, existing_plugin, new_category, pinned_version)

            db.plugins.update_one({"_id": existing_plugin["_id"]}, {"$set": plugin_data})
        else:
            _prepare_new_plugin_categories(plugin_data, new_category, pinned_version)

            db.plugins.insert_one(plugin_data)

        return True
    except Exception as e:
        print(f"Fout bij het toevoegen van plugin: {e}")
        return False

def delete_user_plugin(username, url):
    """Verwijder plugin van specifieke gebruiker"""
    try:
        result = db.plugins.delete_many({"url": url, "owner": username})
        return result.deleted_count > 0
    except Exception as e:
        print(f"Fout bij verwijderen plugin voor gebruiker: {e}")
        return False

def _get_category_pin_entries(plugin):
    """Geef de genormaliseerde lijst categorie-pin-entries van een plugin"""
    entries = plugin.get("pinned_entries")
    if not isinstance(entries, list):
        return []
    return [e for e in entries if isinstance(e, dict)]


def _upsert_category_pin_entry(entries, category, version):
    """Vervang de pin-entry van een categorie, of voeg die toe"""
    rest = [e for e in entries if e.get("category") != category]
    return rest + [{"category": category, "version": version or ""}]


def _find_category_pin_entry(plugin, category):
    """Zoek de categorie-specifieke pin-entry van een plugin"""
    for entry in _get_category_pin_entries(plugin):
        if entry.get("category") == category:
            return entry
    return None


def get_effective_pinned_version(plugin, category=None):
    """Effectieve gepinde versie voor een specifieke categorie-entry.

    Een expliciete categorie-entry gaat altijd voor: een lege versie betekent
    bewust niet-gepind voor die categorie. Zonder categorie (of zonder entry
    voor die categorie) geldt de globale 'pinned_version'.
    """
    if category:
        entry = _find_category_pin_entry(plugin, category)
        if entry is not None:
            version = entry.get("version")
            return version if version else None
    return plugin.get("pinned_version") or None


def _filter_category_pin_entries(plugin, category):
    """Geef de pin-entries terug zonder de entry van de gegeven categorie"""
    entries = plugin.get("pinned_entries")
    if not isinstance(entries, list):
        return None
    return [e for e in _get_category_pin_entries(plugin) if e.get("category") != category]


def remove_user_plugin_category(username, url, category):
    """Verwijder een categorie-koppeling van een plugin voor een specifieke gebruiker"""
    try:
        plugin = db.plugins.find_one({"url": url, "owner": username})
        if not plugin:
            return False

        categories = plugin.get("categories")
        if isinstance(categories, list):
            categories = [c for c in categories if c != category]
        else:
            categories = []

        primary_category = plugin.get("category")
        if primary_category == category and categories:
            primary_category = categories[0]
        elif primary_category == category and not categories:
            primary_category = None

        if not categories and not primary_category:
            result = db.plugins.delete_one({"_id": plugin["_id"]})
            return result.deleted_count > 0

        update_data = {
            "categories": categories,
            "category": primary_category
        }

        filtered_entries = _filter_category_pin_entries(plugin, category)
        if filtered_entries is not None:
            update_data["pinned_entries"] = filtered_entries

        result = db.plugins.update_one({"_id": plugin["_id"]}, {"$set": update_data})
        return result.modified_count > 0
    except Exception as e:
        print(f"Fout bij verwijderen categorie voor plugin: {e}")
        return False

def _owned_plugin_filter(url, owner):
    """Filter voor de plugin van één eigenaar; anderen kunnen dezelfde URL hebben.

    Een lege eigenaar staat voor plugins zonder (bruikbare) eigenaar, zoals de
    adminlijst ze toont."""
    # MongoDB also looks inside lists (possible after restoring a backup).
    if owner:
        return {"url": url, "owner": {"$eq": owner, "$not": {"$type": "array"}}}
    return {"url": url, "$or": [{"owner": ""}, {"owner": {"$type": "array"}},
                                {"owner": {"$not": {"$type": "string"}}}]}

def delete_any_plugin(url, owner):
    """Verwijder plugin (admin functie)"""
    try:
        result = db.plugins.delete_many(_owned_plugin_filter(url, owner))
        return result.deleted_count > 0
    except Exception as e:
        print(f"Fout bij verwijderen plugin: {e}")
        return False

def sanitize_str(val):
    """Ensure value is strictly a string to prevent NoSQL injection."""
    if not isinstance(val, str):
        return ""
    return val.strip()

def sanitize_int(val, default=0):
    """Ensure value is safely converted to an integer or return default."""
    try:
        return int(val)
    except (ValueError, TypeError):
        return default

def sanitize_nosql(val):
    """Recursively strip dicts containing MongoDB query operators ($) or dot notation to prevent NoSQL injection."""
    if isinstance(val, dict):
        return {str(k): sanitize_nosql(v) for k, v in val.items() if not str(k).startswith('$') and '.' not in str(k)}
    elif isinstance(val, list):
        return [sanitize_nosql(v) for v in val]
    return val

ph = PasswordHasher()

def hash_password(password):
    """Hash wachtwoord met Argon2"""
    return ph.hash(password)

def verify_password(stored_hash, password):
    """Verifieer wachtwoord tegen een Argon2-hash.

    Legacy (ongezouten) SHA-256-hashes worden niet meer geaccepteerd: die zijn
    onveilig voor wachtwoorden. Accounts met zo'n hash moeten een nieuw
    wachtwoord krijgen (bijv. via create_admin.py voor het admin-account).

    Returns: (is_valid: bool, needs_rehash: bool)
    """
    if not stored_hash or not password:
        return False, False

    if not isinstance(stored_hash, str) or not stored_hash.startswith("$argon2"):
        print("[webserver] Login geweigerd: account heeft een verouderde (niet-Argon2) "
              "wachtwoordhash en moet een nieuw wachtwoord krijgen.", file=sys.stderr)
        return False, False

    try:
        ph.verify(stored_hash, password)
        needs_rehash = ph.check_needs_rehash(stored_hash)
        return True, needs_rehash
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False, False

def require_login(f):
    """Decorator voor login vereiste"""
    def wrapper(*args, **kwargs):
        if not get_current_user():
            return jsonify({'error': 'Login vereist'}), 401
        return f(*args, **kwargs)
    wrapper.__name__ = f.__name__
    return wrapper

def require_admin(f):
    """Decorator voor admin vereiste"""
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user or user.get('role') != 'admin':
            return jsonify({'error': 'Admin rechten vereist'}), 403
        return f(*args, **kwargs)
    wrapper.__name__ = f.__name__
    return wrapper

def require_co_admin(f):
    """Decorator voor co-admin of admin vereiste"""
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user or user.get('role') not in ['admin', 'co-admin']:
            return jsonify({'error': 'Co-Admin rechten vereist'}), 403
        return f(*args, **kwargs)
    wrapper.__name__ = f.__name__
    return wrapper

def get_current_user():
    """Haal huidige gebruiker op.

    Een sessie hoort bij één account, niet bij een naam: na het verwijderen van
    een account mag een oude sessie niet werken voor wie de naam later registreert.
    """
    if 'user' not in session:
        return None
    try:
        user = db.users.find_one({'username': session['user']})
    except Exception as e:
        _log_exception('laden van gebruiker', e)
        raise AccountUnavailable() from e
    if not user or session.get('uid') != account_id(user):
        # Also sessions from before 'uid' existed: those log in once more.
        end_session()
        return None
    user.pop('_id')
    return user

def account_id(user):
    """Id van een account als tekst, met het BSON-type erbij (42 is niet "42")."""
    return bson_dumps(user['_id'], json_options=CANONICAL_JSON_OPTIONS)

def start_session(user):
    """Log een gebruiker in; 'user' is het document uit de database, met _id."""
    session['user'] = user['username']
    session['uid'] = account_id(user)

def session_user_filter():
    """Filter voor precies het account van deze sessie, voor schrijfacties: de naam
    kan sinds de controle verwijderd en opnieuw geregistreerd zijn."""
    value = bson_loads(session['uid'], json_options=CANONICAL_JSON_OPTIONS)
    query = {'$eq': value}
    id_type = _bson_id_type(value)
    if id_type:  # 42 and 42.0 are equal to MongoDB
        query['$type'] = id_type
    return {'username': session['user'], '_id': query}

def end_session():
    session.pop('user', None)
    session.pop('uid', None)

def load_settings():
    """Laad instellingen"""
    try:
        doc = db.settings.find_one({"_id": "app_settings"})
        if doc:
            doc.pop("_id", None)
            doc.setdefault('registration_enabled', True)
            doc.setdefault('retention_days', 30)
            doc.setdefault('beta_tester_enabled', False)
            return doc
        return {'registration_enabled': True, 'retention_days': 30, 'beta_tester_enabled': False}
    except Exception:
        return {'registration_enabled': True, 'retention_days': 30, 'beta_tester_enabled': False}
    
def save_settings(settings):
    """Sla instellingen op"""
    try:
        if not isinstance(settings, dict):
            return False
        db.settings.update_one({"_id": "app_settings"}, {"$set": settings}, upsert=True)
        return True
    except Exception:
        return False

def load_server_categories():
    """Laad server categorieën"""
    try:
        categories = list(db.server_categories.find({}, {"_id": 0}))
        return categories
    except Exception:
        return []

run_migrations()
    
def save_server_categories(categories):
    """Sla server categorieën op"""
    try:
        if not isinstance(categories, list):
            return False
        db.server_categories.delete_many({})
        if categories:
            db.server_categories.insert_many(categories)
        return True
    except Exception:
        return False

@app.route('/')
def index():
    """Serveer de index.html pagina"""
    return send_file('index.html')

@app.route('/login-page')
def login_page():
    """Serveer de login.html pagina"""
    return send_file('components/user/login.html')

@app.route('/change_password', methods=['GET', 'POST'])
def change_password_page():
    return send_file('components/user/change_password.html')

@app.route('/changes')
def changes_page():
    """Serveer de changes.html pagina"""
    return send_file('components/changes/changes.html')

@app.route('/notifications')
def notifications_page():
    """Serveer de notifications.html pagina"""
    return send_file('components/notifications/notifications.html')

@app.route('/api/cron_status')
def api_cron_status():
    """API endpoint die de laatste cron fetch timestamp retourneert"""
    try:
        doc = db.settings.find_one({"_id": "cron_status"}, {"_id": 0}) or {}
        return jsonify({'last_fetched': doc.get('last_fetched')})
    except Exception as e:
        _log_exception('API-actie', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

@app.route('/api/notifications', methods=['GET'])
def api_get_notifications():
    """API endpoint voor het ophalen van recente notificaties"""
    try:
        notifications = list(db.notifications.find({}, {"_id": 0}).sort("timestamp", -1).limit(50))
        unread_count = db.notifications.count_documents({"read": {"$ne": True}})
        return jsonify({
            'notifications': notifications,
            'unread_count': unread_count
        })
    except Exception as e:
        _log_exception('API-actie', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

@app.route('/api/notifications/clear', methods=['POST'])
@require_login
def api_clear_notifications():
    """API endpoint om alle notificaties te wisssen"""
    try:
        db.notifications.delete_many({})
        return jsonify({'success': True})
    except Exception as e:
        _log_exception('API-actie', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

def _load_plugins_by_url(urls):
    """Laad plugins voor de gegeven urls, gegroepeerd per url.

    Dezelfde plugin-url kan bij meerdere eigenaren (servers) bestaan; daarom
    een lijst per url, waaruit later de juiste eigenaar gekozen wordt.
    """
    if not urls:
        return {}
    projection = {
        "_id": 0, "url": 1, "owner": 1, "icon": 1, "author": 1,
        "description": 1, "category": 1, "categories": 1, "tags": 1,
        "loaders": 1, "pinned_version": 1, "pinned_entries": 1,
    }
    grouped = {}
    for plugin in db.plugins.find({"url": {"$in": list(urls)}}, projection):
        grouped.setdefault(plugin.get("url") or "", []).append(plugin)
    return grouped


def _pick_plugin_for_change(change, candidates):
    """Kies de plugin-entry die bij de eigenaar van de wijziging hoort"""
    owner = change.get("owner")
    for candidate in candidates:
        if candidate.get("owner") == owner:
            return candidate
    return candidates[0] if candidates else None


def _enrich_change_with_plugin(change, plugin_map):
    """Vul een wijziging aan met plugin-details voor de kaarten en detailweergave"""
    candidates = plugin_map.get(change.get("url") or "", [])
    plugin = _pick_plugin_for_change(change, candidates)
    if not plugin:
        return
    change["plugin_icon"] = plugin.get("icon") or ""
    change["plugin_author"] = plugin.get("author") or ""
    change["plugin_description"] = plugin.get("description") or ""
    change["plugin_categories"] = sorted(extract_plugin_categories(plugin))
    change["plugin_loaders"] = plugin.get("loaders") or []
    change["plugin_pinned_version"] = get_effective_pinned_version(
        plugin, change.get("category") or None
    ) or ""


@app.route('/api/changes', methods=['GET'])
def api_get_changes():
    """API endpoint om wijzigingen tussen 2 datums op te halen"""
    try:
        start_date = sanitize_str(request.args.get('start_date', ''))
        end_date = sanitize_str(request.args.get('end_date', ''))

        query = {}
        if start_date and end_date:
            query['date'] = {'$gte': start_date, '$lte': end_date}
        elif start_date:
            query['date'] = {'$gte': start_date}
        elif end_date:
            query['date'] = {'$lte': end_date}

        changes = list(db.plugin_changes.find(query, {"_id": 0}).sort("timestamp", -1).limit(200))
        plugin_map = _load_plugins_by_url({c.get("url") for c in changes if c.get("url")})
        for change in changes:
            _enrich_change_with_plugin(change, plugin_map)
        return jsonify({'changes': changes})
    except Exception as e:
        _log_exception('API-actie', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

@app.route('/api/user/discord_webhook', methods=['GET', 'POST'])
@require_login
def api_user_discord_webhook():
    """API endpoint voor instellen en ophalen van de Discord Webhook van een ingelogde gebruiker"""
    username = session['user']
    if request.method == 'GET':
        user = get_current_user()
        if not user:
            return jsonify({'error': 'Gebruiker niet gevonden'}), 404
        return jsonify({
            'webhook_url': user.get('discord_webhook_url', ''),
            'enabled': bool(user.get('discord_notifications_enabled', False))
        })

    data = request.get_json() or {}
    webhook_url = sanitize_str(data.get('webhook_url', ''))
    enabled = bool(data.get('enabled', False))

    result = db.users.update_one(
        session_user_filter(),
        {"$set": {
            "discord_webhook_url": webhook_url,
            "discord_notifications_enabled": enabled
        }}
    )
    if result.matched_count == 0:
        return jsonify({'error': 'Gebruiker niet gevonden'}), 404
    return jsonify({'success': True, 'webhook_url': webhook_url, 'enabled': enabled})

@app.route('/api/user/discord_webhook/test', methods=['POST'])
@require_login
def api_user_discord_webhook_test():
    """API endpoint voor het testen van de Discord webhook van de ingelogde gebruiker"""
    data = request.get_json(silent=True) or {}
    user = get_current_user()
    webhook_url = sanitize_str(data.get('webhook_url', '')) or user.get('discord_webhook_url', '')

    if not webhook_url:
        return jsonify({'error': 'Geen Discord Webhook URL opgegeven'}), 400

    parsed_webhook = urlparse(webhook_url)
    allowed_webhook_hosts = {
        'discord.com', 'discordapp.com', 'ptb.discord.com', 'canary.discord.com',
    }
    webhook_path_match = _WEBHOOK_PATH_RE.fullmatch(parsed_webhook.path or '')
    is_valid_webhook = (
        parsed_webhook.scheme == 'https'
        and parsed_webhook.hostname in allowed_webhook_hosts
        and webhook_path_match is not None
    )
    if not is_valid_webhook:
        return jsonify({'error': 'Ongeldige Discord webhook URL'}), 400

    webhook_id, webhook_token = webhook_path_match.group(1), webhook_path_match.group(2)
    safe_webhook_url = f"https://discord.com/api/webhooks/{webhook_id}/{webhook_token}"

    try:
        from datetime import datetime
        embed = {
            "title": "🧪 VulcanoCraft Webhook Test",
            "description": (
                f"Testbericht succesvol ontvangen voor gebruiker **{session['user']}**! "
                "Notificaties via Discord werken naar behoren."
            ),
            "color": 3066993,
            "timestamp": datetime.now().isoformat()
        }
        res = requests.post(
            safe_webhook_url,
            json={"content": "VulcanoCraft Discord Webhook Test", "embeds": [embed]},
            timeout=5,
        )
        if res.status_code in [200, 204]:
            return jsonify({'success': True, 'message': 'Testbericht succesvol verzonden naar Discord!'})
        else:
            return jsonify({'error': f'Discord retourneerde status code {res.status_code}'}), 400
    except Exception as e:
        _log_exception('verbinden met Discord webhook', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500


@app.route('/style.css')
def serve_css():
    """Serveer de CSS file"""
    return send_file('style.css', mimetype='text/css')

@app.route('/script.js')
def serve_js():
    """Serveer de JS file"""
    return send_file('script.js', mimetype='application/javascript')

@app.route('/js/<path:filename>')
def serve_js_from_folder(filename):
    """Serveer JS bestanden uit de js map"""
    try:
        return send_from_directory('js', filename, mimetype='application/javascript')
    except FileNotFoundError:
        return "JavaScript file not found", 404

@app.route('/lang/<path:filename>')
def serve_lang(filename):
    """Serveer taalbestanden uit de lang map"""
    try:
        return send_from_directory('lang', filename, mimetype='application/json')
    except FileNotFoundError:
        return "Language file not found", 404
    
@app.route('/css/<path:filename>')
def serve_css_from_folder(filename):
    """Serveer CSS bestanden uit de css map"""
    try:
        return send_from_directory('css', filename, mimetype='text/css')
    except FileNotFoundError:
        return "CSS file not found", 404

@app.route('/images/<path:filename>')
def serve_image(filename):
    """Serveer afbeeldingen uit de images map"""
    try:
        return send_from_directory('images', filename)
    except FileNotFoundError:
        return "Image not found", 404

@app.route('/api/plugins')
@require_login
def api_plugins():
    """API endpoint voor plugins data van ingelogde gebruiker met optionele server-side paginering"""
    username = session['user']
    page = sanitize_int(request.args.get('page', 1), default=1)
    per_page = sanitize_int(request.args.get('per_page', 0), default=0)

    query = {"owner": username}
    total = db.plugins.count_documents(query)

    if per_page <= 0:
        plugins = list(db.plugins.find(query, {"_id": 0}))
        return jsonify(plugins)

    total_pages = math.ceil(total / per_page) if per_page > 0 else 1
    skip = (page - 1) * per_page

    plugins = list(db.plugins.find(query, {"_id": 0}).skip(skip).limit(per_page))

    return jsonify({
        'plugins': plugins,
        'total': total,
        'page': page,
        'per_page': per_page,
        'total_pages': total_pages
    })

def get_platform_from_url(url):
    """Bepaal de platformnaam voor een plugin-URL aan de hand van de host."""
    if not url:
        return 'unknown'
    try:
        host = urlparse(url).netloc.lower()
    except ValueError:
        return 'unknown'
    platform_domains = {
        'hangar.papermc.io': 'hangar',
        'spigotmc.org': 'spigot',
        'modrinth.com': 'modrinth',
        'dev.bukkit.org': 'bukkitdev',
        'github.com': 'github',
        'curseforge.com': 'curseforge',
        'planetminecraft.com': 'planetminecraft',
    }
    for domain, platform in platform_domains.items():
        if host == domain or host.endswith('.' + domain):
            return platform
    return 'unknown'

def extract_plugin_categories(plugin):
    cats = plugin.get('categories') or ([plugin.get('category')] if plugin.get('category') else []) or plugin.get('tags') or []
    return set(c for c in cats if c)

def compute_plugin_metadata(all_plugins):
    version_set = set()
    loader_set = set()
    category_counts = {}

    server_cats = load_server_categories()
    if isinstance(server_cats, list):
        for sc in server_cats:
            sc_name = sc.get('name') if isinstance(sc, dict) else sc
            if sc_name:
                category_counts[sc_name] = 0

    for plugin in all_plugins:
        v_str = plugin.get('versions', '') or ''
        for ver in v_str.split():
            if ver:
                version_set.add(ver)

        for loader in plugin.get('loaders', []) or []:
            if loader:
                loader_set.add(loader)

        for cat in extract_plugin_categories(plugin):
            category_counts[cat] = category_counts.get(cat, 0) + 1

    return list(version_set), list(loader_set), category_counts

def matches_plugin_criteria(plugin, search_term, selected_version, selected_platforms, selected_loaders, selected_category):
    """Legacy helper function maintained for backwards compatibility."""
    return is_plugin_included(plugin, search_term, selected_version, selected_platforms, selected_loaders, selected_category, include=True, category_include=True)

def _check_category_filter(plugin, selected_category, category_include):
    if not selected_category:
        return True
    plugin_cats = extract_plugin_categories(plugin)
    if category_include:
        return selected_category in plugin_cats
    else:
        if not plugin_cats:
            return True
        return any(c != selected_category for c in plugin_cats)

def _check_include_general_filters(plugin, search_term, selected_version, selected_platforms, selected_loaders, platforms_provided, loaders_provided):
    if search_term:
        title = (plugin.get('title') or '').lower()
        description = (plugin.get('description') or '').lower()
        author = (plugin.get('author') or '').lower()
        if search_term not in title and search_term not in description and search_term not in author:
            return False

    if selected_version:
        v_str = plugin.get('versions') or ''
        if selected_version not in v_str.split():
            return False

    if platforms_provided:
        plugin_platform = get_platform_from_url(plugin.get('url', ''))
        if not selected_platforms or plugin_platform not in selected_platforms:
            return False

    if loaders_provided:
        plugin_loaders = plugin.get('loaders') or []
        if not selected_loaders or not any(loader in selected_loaders for loader in plugin_loaders):
            return False

    return True

def _check_exclude_general_filters(plugin, search_term, selected_version, selected_platforms, selected_loaders, platforms_provided, loaders_provided):
    if search_term:
        title = (plugin.get('title') or '').lower()
        description = (plugin.get('description') or '').lower()
        author = (plugin.get('author') or '').lower()
        if search_term in title or search_term in description or search_term in author:
            return False

    if selected_version:
        v_str = plugin.get('versions') or ''
        if selected_version in v_str.split():
            return False

    if platforms_provided and selected_platforms:
        plugin_platform = get_platform_from_url(plugin.get('url', ''))
        if plugin_platform in selected_platforms:
            return False

    if loaders_provided and selected_loaders:
        plugin_loaders = plugin.get('loaders') or []
        if any(loader in selected_loaders for loader in plugin_loaders):
            return False

    return True

def is_plugin_included(plugin, search_term, selected_version, selected_platforms, selected_loaders, selected_category, include, all_platforms=None, all_loaders=None, platforms_provided=None, loaders_provided=None, category_include=True):
    if not _check_category_filter(plugin, selected_category, category_include):
        return False

    p_provided = selected_platforms is not None if platforms_provided is None else platforms_provided
    l_provided = selected_loaders is not None if loaders_provided is None else loaders_provided

    sel_platforms = selected_platforms or []
    sel_loaders = selected_loaders or []

    if include:
        # Zijn alle bekende platformen/loaders aangevinkt, dan is er feitelijk niet
        # gefilterd. Plugins waarvan het platform onbekend is of waarvan de loaders
        # (nog) niet zijn opgehaald horen dan gewoon zichtbaar te blijven; anders
        # verdwijnen ze stilletjes uit de lijst terwijl de filters op "alles" staan.
        if p_provided and all_platforms and set(all_platforms).issubset(sel_platforms):
            p_provided = False
        if l_provided and all_loaders and set(all_loaders).issubset(sel_loaders):
            l_provided = False
        return _check_include_general_filters(plugin, search_term, selected_version, sel_platforms, sel_loaders, p_provided, l_provided)
    return _check_exclude_general_filters(plugin, search_term, selected_version, sel_platforms, sel_loaders, p_provided, l_provided)

def _plugin_text_sort_key(field):
    """Sorteer op een tekstveld en daarna op titel, zonder onderscheid in hoofdletters."""
    return lambda p: (str(p.get(field) or '').lower(), str(p.get('title') or '').lower())


def sort_plugins(plugins, sort_by):
    field, _, direction = str(sort_by or '').rpartition('_')
    if field in ('author', 'owner', 'category') and direction in ('asc', 'desc'):
        # Plugins without a value always go last, in both directions.
        filled = [p for p in plugins if p.get(field)]
        empty = [p for p in plugins if not p.get(field)]
        filled.sort(key=_plugin_text_sort_key(field), reverse=direction == 'desc')
        return filled + sorted(empty, key=_plugin_text_sort_key('title'))
    if sort_by == 'name_asc':
        return sorted(plugins, key=lambda p: (p.get('title') or '').lower())
    elif sort_by == 'name_desc':
        return sorted(plugins, key=lambda p: (p.get('title') or '').lower(), reverse=True)
    elif sort_by == 'platform_asc':
        return sorted(plugins, key=lambda p: (get_platform_from_url(p.get('url', '')), (p.get('title') or '').lower()))
    elif sort_by == 'platform_desc':
        return sorted(plugins, key=lambda p: (get_platform_from_url(p.get('url', '')), (p.get('title') or '').lower()), reverse=True)
    elif sort_by == 'updated_asc':
        return sorted(plugins, key=lambda p: (str(p.get('last_modified') or p.get('updated_at') or p.get('created_at') or ''), (p.get('title') or '').lower()))
    elif sort_by == 'updated_desc':
        return sorted(plugins, key=lambda p: (str(p.get('last_modified') or p.get('updated_at') or p.get('created_at') or ''), (p.get('title') or '').lower()), reverse=True)
    elif sort_by == 'added_asc':
        return sorted(plugins, key=lambda p: (str(p.get('created_at') or p.get('added_at') or ''), (p.get('title') or '').lower()))
    elif sort_by == 'added_desc':
        return sorted(plugins, key=lambda p: (str(p.get('created_at') or p.get('added_at') or ''), (p.get('title') or '').lower()), reverse=True)
    return plugins

def expand_plugin_categories(per_plugin_filtered, selected_category, category_include=True):
    filtered_expanded = []
    if not selected_category or not category_include:
        for plugin in per_plugin_filtered:
            plugin_cats = [c for c in extract_plugin_categories(plugin) if c != selected_category]
            if not plugin_cats:
                p_copy = dict(plugin)
                p_copy['_categoryContext'] = ''
                filtered_expanded.append(p_copy)
            else:
                for cat in plugin_cats:
                    p_copy = dict(plugin)
                    p_copy['_categoryContext'] = cat
                    p_copy['pinned_version'] = get_effective_pinned_version(plugin, cat)
                    filtered_expanded.append(p_copy)
    else:
        for plugin in per_plugin_filtered:
            p_copy = dict(plugin)
            p_copy['_categoryContext'] = selected_category
            p_copy['pinned_version'] = get_effective_pinned_version(plugin, selected_category)
            filtered_expanded.append(p_copy)

    return filtered_expanded

def paginate_items(items, page, per_page):
    total_items = len(items)
    if per_page <= 0:
        return items, total_items, 1, 1

    total_pages = max(1, (total_items + per_page - 1) // per_page)
    current_page = max(1, min(page, total_pages)) if total_pages > 0 else 1
    start_idx = (current_page - 1) * per_page
    end_idx = start_idx + per_page

    return items[start_idx:end_idx], total_items, current_page, total_pages

def parse_public_api_params(req):
    """Helper om de query parameters van de public API request te parsen."""
    platforms_provided = 'platforms' in req.args
    loaders_provided = 'loaders' in req.args

    platforms_raw = req.args.get('platforms', '')
    loaders_raw = req.args.get('loaders', '')
    return {
        'page': req.args.get('page', 1, type=int),
        'per_page': req.args.get('per_page', 20, type=int),
        'search_term': req.args.get('search', '').lower().strip(),
        'selected_version': req.args.get('version', ''),
        'selected_platforms': [p.strip() for p in platforms_raw.split(',') if p.strip()] if platforms_raw else [],
        'platforms_provided': platforms_provided,
        'selected_loaders': [loader.strip() for loader in loaders_raw.split(',') if loader.strip()] if loaders_raw else [],
        'loaders_provided': loaders_provided,
        'selected_category': req.args.get('category', ''),
        'include': req.args.get('include', 'true').lower() != 'false',
        'category_include': req.args.get('category_include', 'true').lower() != 'false',
        'sort_by': req.args.get('sort', 'name_asc')
    }

@app.route('/api/plugins/public')
def api_plugins_public():
    """API endpoint voor alle plugins data met filtering en paginering"""
    all_plugins = load_plugins()
    params = parse_public_api_params(request)

    all_versions, all_loaders, category_counts = compute_plugin_metadata(all_plugins)
    ALL_PLATFORMS = ['hangar', 'spigot', 'modrinth', 'curseforge', 'bukkitdev', 'github', 'planetminecraft']

    per_plugin_filtered = [
        plugin for plugin in all_plugins
        if is_plugin_included(
            plugin,
            params['search_term'],
            params['selected_version'],
            params['selected_platforms'],
            params['selected_loaders'],
            params['selected_category'],
            params['include'],
            ALL_PLATFORMS,
            all_loaders,
            params['platforms_provided'],
            params['loaders_provided'],
            params['category_include']
        )
    ]

    per_plugin_filtered = sort_plugins(per_plugin_filtered, params['sort_by'])
    filtered_expanded = expand_plugin_categories(per_plugin_filtered, params['selected_category'], params['category_include'])
    paginated_plugins, total_items, current_page, total_pages = paginate_items(
        filtered_expanded, params['page'], params['per_page']
    )

    total_all_expanded = sum(category_counts.values()) if category_counts else len(all_plugins)

    return jsonify({
        'plugins': paginated_plugins,
        'total': total_items,
        'total_all': total_all_expanded,
        'page': current_page,
        'per_page': params['per_page'],
        'total_pages': total_pages,
        'all_versions': all_versions,
        'all_loaders': all_loaders,
        'category_counts': category_counts
    })


@app.route('/api/server_categories')
def api_server_categories():
    """API endpoint returning a list of server categories."""
    categories = load_server_categories()
    return jsonify(categories)

@app.route('/api/server_categories/ensure', methods=['POST'])
@require_login
def ensure_server_categories():
    """Ensure specified categories exist in server_categories."""
    data = request.get_json() or {}
    category_names = data.get('categories', [])
    if isinstance(category_names, str):
        category_names = [category_names]
    if not isinstance(category_names, list):
        return jsonify({'error': 'Ongeldige categorieën indeling'}), 400

    categories = load_server_categories()
    existing_names = {c.get('name') for c in categories if isinstance(c, dict)}
    added = []

    for name in category_names:
        if isinstance(name, str):
            clean_name = sanitize_str(name.strip())
            if clean_name and clean_name not in existing_names:
                new_cat = {
                    'name': clean_name,
                    'image_url': '',
                    'show_image': False,
                    'software': '',
                    'version': ''
                }
                categories.append(new_cat)
                existing_names.add(clean_name)
                added.append(clean_name)

    if added:
        save_server_categories(categories)

    return jsonify({'success': True, 'added': added, 'categories': load_server_categories()})

@app.route('/api/server_info')
def api_server_info():
    """API endpoint for server software and version info for categories."""
    categories = load_server_categories()
    server_info = {}
    for category in categories:
        if 'name' in category:
            server_info[category['name']] = {
                'software': category.get('software', ''),
                'version': category.get('version', '')
            }
    return jsonify(server_info)

@app.route('/api/loaders')
def api_loaders():
    """API endpoint for loaders data"""
    try:
        loaders = list(db.loaders.find({}, {"_id": 0}))
        return jsonify(loaders)
    except Exception as e:
        print(f"Fout bij het laden van loaders: {e}")
        return jsonify({'error': 'Fout bij het laden van loaders'}), 500

@app.route('/register', methods=['POST'])
@limiter.limit("10 per minute")
def register():
    """Registreer nieuwe gebruiker"""
    try:
        settings = load_settings()
        if not settings.get('registration_enabled', True):
            return jsonify({'error': 'Registratie is uitgeschakeld'}), 403
            
        data = request.get_json() or {}
        username = sanitize_str(data.get('username', ''))
        raw_password = data.get('password', '')
        password = raw_password if isinstance(raw_password, str) else ''
        
        if not username or not password:
            return jsonify({'error': 'Gebruikersnaam en wachtwoord zijn vereist'}), 400
        
        # Check of gebruiker al bestaat
        if db.users.find_one({'username': username}, {'_id': 1}):
            return jsonify({'error': 'Gebruikersnaam bestaat al'}), 400

        # Voeg alleen de nieuwe gebruiker toe; de rest van de lijst blijft
        # onaangeroerd (de unieke index vangt een gelijktijdige dubbele naam).
        try:
            db.users.insert_one({
                'username': username,
                'password': hash_password(password),
                'role': 'user'
            })
        except DuplicateKeyError:
            return jsonify({'error': 'Gebruikersnaam bestaat al'}), 400
        return jsonify({'success': True})
            
    except Exception as e:
        _log_exception('API-actie', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

@app.route('/login', methods=['POST'])
@limiter.limit("10 per minute")
def login():
    """Login gebruiker"""
    try:
        data = request.get_json() or {}
        username = sanitize_str(data.get('username', ''))
        raw_password = data.get('password', '')
        password = raw_password if isinstance(raw_password, str) else ''
        
        if not username or not password:
            return jsonify({'error': 'Gebruikersnaam en wachtwoord vereist'}), 400
        
        user = db.users.find_one({'username': username})
        
        if user:
            is_valid, needs_rehash = verify_password(user.get('password', ''), password)
            if is_valid:
                if needs_rehash:
                    new_hash = hash_password(password)
                    # Only replace the hash that was just verified, so a
                    # password changed in the meantime is never overwritten.
                    db.users.update_one({"username": username, "password": user.get('password')},
                                        {"$set": {"password": new_hash}})
                start_session(user)
                return jsonify({'success': True, 'language': user.get('language', 'nl')})

        return jsonify({'error': 'Ongeldige inloggegevens'}), 401
            
    except Exception as e:
        _log_exception('API-actie', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

@app.route('/logout', methods=['POST'])
def logout():
    """Logout gebruiker"""
    end_session()
    return jsonify({'success': True})

@app.route('/api/change-password', methods=['POST'])
@limiter.limit("10 per minute")
@require_login
def change_password():
    """Wijzig het wachtwoord van de ingelogde gebruiker"""
    try:
        data = request.get_json() or {}
        raw_old = data.get('old_password', '')
        raw_new = data.get('new_password', '')
        old_password = raw_old if isinstance(raw_old, str) else ''
        new_password = raw_new if isinstance(raw_new, str) else ''

        if not old_password or not new_password:
            return jsonify({'error': 'Oud en nieuw wachtwoord zijn vereist'}), 400

        user = get_current_user()
        if not user:
            return jsonify({'error': 'Gebruiker niet ingelogd'}), 401

        # Controleer of het oude wachtwoord correct is
        is_valid, _ = verify_password(user.get('password', ''), old_password)
        if not is_valid:
            return jsonify({'error': 'Oud wachtwoord is onjuist'}), 401

        # Update het wachtwoord met nieuw Argon2 hash
        new_hash = hash_password(new_password)
        # Match the hash the old password was checked against: if the
        # password changed in the meantime, nothing is overwritten.
        result = db.users.update_one({"username": user['username'], "password": user.get('password')},
                                     {"$set": {"password": new_hash}})
        if result.matched_count == 0:
            return jsonify({'error': 'Je wachtwoord is intussen gewijzigd. Probeer het opnieuw.'}), 409
        if result.modified_count > 0 or result.matched_count > 0:
            return jsonify({'success': True, 'message': 'Wachtwoord succesvol gewijzigd'})
        else:
            return jsonify({'error': 'Fout bij opslaan van nieuw wachtwoord'}), 500

    except Exception as e:
        _log_exception('API-actie', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

def sync_files_to_host(source_dir=".", host_dir="/host"):
    """
    Synchroniseer bijgewerkte bestanden van de container naar de host via de bind mount.

    Veiligheidsregels:
    1. Alleen bestanden die AL BESTAAN op de host worden geüpdatet (geen nieuwe bestanden worden toegevoegd).
    2. Gevoelige of dynamische bestanden en mappen zoals .env, .env.*, MongoDB-data (mongo-live-data),
       backups, .git, .venv en __pycache__ worden strikt genegeerd en ongewijzigd gelaten.
    """
    if not os.path.exists(host_dir):
        print(f"Host directory {host_dir} bestaat niet of is niet gemount. Synchronisatie overgeslagen.")
        return False

    ignored_dirs = {'.git', '.venv', '__pycache__', 'mongo-live-data', 'backups'}

    try:
        for root, dirs, files in os.walk(source_dir):
            # Filter mappen zodat genegeerde mappen niet worden doorzocht
            dirs[:] = [d for d in dirs if d not in ignored_dirs]

            rel_root = os.path.relpath(root, source_dir)
            if rel_root == '.':
                rel_root = ''

            for file_name in files:
                # Bescherm .env en .env.* bestanden tegen overschrijven
                if file_name == '.env' or file_name.startswith('.env.'):
                    continue

                rel_path = os.path.join(rel_root, file_name) if rel_root else file_name
                source_file = os.path.join(root, file_name)
                host_file = os.path.join(host_dir, rel_path)

                # Veiligheidscontrole: update alleen als het bestand al op de host bestaat
                if os.path.isfile(host_file):
                    shutil.copy2(source_file, host_file)
                    print(f"Bestand gesynchroniseerd naar host: {rel_path}")

        return True
    except Exception as e:
        print(f"Fout bij synchroniseren naar host: {e}")
        return False


def _check_github_update(local_sha, headers):
    """Helper function to fetch remote commit info and check update availability."""
    try:
        response = requests.get(
            'https://api.github.com/repos/VulcanoSoftware/VulcanoCraft-plugin-repository/commits/main',
            headers=headers,
            timeout=10
        )
        if response.status_code in (403, 429):
            return None, 'GitHub API limiet bereikt (Rate Limit). Probeer het later opnieuw.'
        if response.status_code != 200:
            return None, f'Kon GitHub API niet bereiken (Status {response.status_code})'

        remote_data = response.json()
        remote_sha = remote_data.get('sha', '')
        commit_info = remote_data.get('commit', {})
        commit_message = commit_info.get('message', '')
        commit_date = commit_info.get('committer', {}).get('date', '')

        update_available = False
        if remote_sha and local_sha != remote_sha:
            try:
                compare_url = f'https://api.github.com/repos/VulcanoSoftware/VulcanoCraft-plugin-repository/compare/{local_sha}...{remote_sha}'
                comp_resp = requests.get(compare_url, headers=headers, timeout=10)
                if comp_resp.status_code == 200:
                    comp_data = comp_resp.json()
                    ahead_by = comp_data.get('ahead_by', 0)
                    status = comp_data.get('status', '')
                    update_available = (ahead_by > 0) or (status in ['ahead', 'diverged'])
                else:
                    update_available = True
            except Exception:
                update_available = True

        return {
            'remote_sha': remote_sha,
            'commit_message': commit_message,
            'commit_date': commit_date,
            'update_available': update_available
        }, None
    except requests.exceptions.RequestException as req_err:
        _log_exception('Netwerkfout bij verbinden met GitHub API', req_err)
        return None, 'Netwerkfout bij verbinden met GitHub API'
    except Exception as e:
        _log_exception('verwerken van GitHub API response', e)
        return None, 'verwerken van GitHub API response'

def _get_git_history(local_sha, count=15):
    """Helper function to fetch local git commit history."""
    history = []
    try:
        log_output = subprocess.check_output(
            ['git', 'log', '-n', str(count), '--format=%H|%h|%an|%ad|%s', '--date=iso'],
            text=True
        )
        for line in log_output.strip().split('\n'):
            if not line:
                continue
            parts = line.split('|', 4)
            if len(parts) == 5:
                c_sha, c_short, c_author, c_date, c_msg = parts
                history.append({
                    'sha': c_sha,
                    'short_sha': c_short,
                    'author': c_author,
                    'date': c_date,
                    'message': c_msg,
                    'is_current': (c_sha == local_sha)
                })
    except Exception as log_err:
        print(f"Fout bij ophalen commit geschiedenis: {log_err}")
    return history

def _get_previous_commit(local_sha, history):
    """Helper function to locate the previous commit SHA."""
    previous_sha = ""
    for ref in ['ORIG_HEAD', 'HEAD~1']:
        res = subprocess.run(['git', 'rev-parse', ref], capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip():
            candidate = res.stdout.strip()
            if candidate != local_sha:
                previous_sha = candidate
                break

    if not previous_sha and len(history) > 1:
        for item in history:
            if item['sha'] != local_sha:
                previous_sha = item['sha']
                break
    return previous_sha

@app.route('/admin/update/check', methods=['GET'])
@require_admin
def admin_check_update():
    """Controleer of er een update beschikbaar is op GitHub main branch en haal commit historie op."""
    try:
        try:
            local_sha = subprocess.check_output(
                ['git', 'rev-parse', 'HEAD'],
                text=True
            ).strip()
        except (FileNotFoundError, subprocess.CalledProcessError):
            return jsonify({'error': 'Geen git repository of git executable gevonden op de server.'}), 500

        headers = {'User-Agent': 'VulcanoCraft-Repository-App'}
        github_token = os.getenv('GITHUB_TOKEN') or os.getenv('GH_TOKEN')
        if github_token:
            headers['Authorization'] = f'Bearer {github_token}'

        history = _get_git_history(local_sha, count=15)
        previous_sha = _get_previous_commit(local_sha, history)

        remote_info, err = _check_github_update(local_sha, headers)

        if err or not remote_info:
            return jsonify({
                'update_available': False,
                'github_error': err or 'Kon GitHub API niet bereiken.',
                'rollback_available': bool(previous_sha or len(history) > 1),
                'previous_commit': previous_sha[:7] if previous_sha else '',
                'full_previous_commit': previous_sha,
                'current_commit': local_sha[:7],
                'latest_commit': '',
                'full_current_commit': local_sha,
                'full_latest_commit': '',
                'commit_message': '',
                'commit_date': '',
                'history': history
            }), 200

        remote_sha = remote_info['remote_sha']
        return jsonify({
            'update_available': remote_info['update_available'],
            'github_error': None,
            'rollback_available': bool(previous_sha or len(history) > 1),
            'previous_commit': previous_sha[:7] if previous_sha else '',
            'full_previous_commit': previous_sha,
            'current_commit': local_sha[:7],
            'latest_commit': remote_sha[:7] if remote_sha else '',
            'full_current_commit': local_sha,
            'full_latest_commit': remote_sha,
            'commit_message': remote_info['commit_message'],
            'commit_date': remote_info['commit_date'],
            'history': history
        }), 200
    except Exception as e:
        _log_exception('controleren van updates', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

def _git_failure(label, result):
    """Bouw een foutmelding voor een mislukt git-commando."""
    return f'Git update mislukt bij {label}: {result.stderr or result.stdout}'


def _verified_beta_commit(beta_commit):
    """Verifieer een beta commit SHA via git rev-parse; geeft None bij een ongeldige SHA.

    De teruggegeven SHA komt uit de output van git zelf, niet uit de request.
    """
    if not _is_safe_commit_sha(beta_commit):
        return None
    valid_res = subprocess.run(
        ['git', 'rev-parse', '--verify', f'{beta_commit}^{{commit}}'],
        capture_output=True, text=True,
    )
    if valid_res.returncode != 0:
        return None
    resolved = valid_res.stdout.strip()
    return resolved if _is_safe_commit_sha(resolved) else None


def _run_git_update(beta_commit=None, beta_pr=None):
    """Voer de git stappen uit voor een update of beta-install; geeft (foutmelding, output) terug.

    Elk git-commando wordt als vaste lijst-literal opgebouwd met 'git' als
    programma; gebruikersinvoer komt alleen als gevalideerd argument mee en
    nooit via een shell of als uitvoerbaar programma.
    """
    if beta_commit and not _is_safe_commit_sha(beta_commit):
        return 'Ongeldige beta commit SHA', ""
    if beta_pr is not None and not (isinstance(beta_pr, int) and 0 < beta_pr < 10**9):
        beta_pr = None

    result = subprocess.run(['git', 'stash'], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        return _git_failure('git stash', result), ""

    result = subprocess.run(['git', 'fetch', 'origin', 'main'], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        # Een commit is mogelijk niet bereikbaar via main; probeer direct op SHA te fetchen.
        direct_ok = False
        if beta_commit:
            direct = subprocess.run(['git', 'fetch', 'origin', beta_commit],
                                    capture_output=True, text=True, timeout=60)
            direct_ok = direct.returncode == 0
        if not direct_ok:
            return _git_failure('git fetch origin main', result), ""

    if beta_pr:
        pr_ref = f'pull/{int(beta_pr)}/head'
        result = subprocess.run(['git', 'fetch', 'origin', pr_ref], capture_output=True, text=True, timeout=60)
        if result.returncode != 0:
            return _git_failure(f'git fetch origin {pr_ref}', result), ""

    if beta_commit:
        target = _verified_beta_commit(beta_commit)
        if target is None:
            return f'Ongeldige beta commit SHA: {beta_commit}', ""
    else:
        target = 'origin/main'

    result = subprocess.run(['git', 'checkout', '-B', 'main', target], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        return _git_failure(f'git checkout -B main {target}', result), ""

    result = subprocess.run(['git', 'reset', '--hard', target], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        return _git_failure(f'git reset --hard {target}', result), ""
    return None, result.stdout


def _pip_install_requirements(context=''):
    """Installeer of update Python dependencies in requirements.txt."""
    try:
        pip_res = subprocess.run(
            [sys.executable, '-m', 'pip', 'install', '-r', 'requirements.txt'],
            capture_output=True,
            text=True,
            timeout=120
        )
        if pip_res.returncode != 0:
            print(f"Waarschuwing bij pip install{context}: {pip_res.stderr or pip_res.stdout}")
    except Exception as e:
        print(f"Fout bij installeren van dependencies{context}: {e}")


def _restart_server_soon():
    """Herstart de server na korte vertraging zodat het antwoord nog verstuurd wordt."""
    def restart_server():
        time.sleep(1)
        os._exit(0)

    threading.Thread(target=restart_server, daemon=True).start()


@app.route('/admin/update/apply', methods=['POST'])
@require_admin
def admin_apply_update():
    """Download en pas de nieuwste update van GitHub main branch toe, of een specifieke beta-commit uit een PR."""
    try:
        req_data = request.get_json(silent=True) or {}
        beta_commit = str(req_data.get('commit', '') or '').strip()
        if beta_commit and not _is_safe_commit_sha(beta_commit):
            return jsonify({'error': 'Ongeldige commit SHA'}), 400
        beta_pr_raw = req_data.get('pr', '')
        try:
            beta_pr = int(beta_pr_raw)
        except (TypeError, ValueError):
            beta_pr = None

        try:
            error, last_output = _run_git_update(beta_commit=beta_commit, beta_pr=beta_pr)
        except FileNotFoundError:
            return jsonify({
                'error': 'Git is niet geïnstalleerd op de server of container.'
            }), 500

        if error:
            status = 400 if error.startswith('Ongeldige') else 500
            return jsonify({'error': error}), status

        _pip_install_requirements()
        run_migrations()

        # Controleer de optionele vlag ?sync_to_host=true (via query arg of JSON body)
        sync_to_host_arg = request.args.get('sync_to_host', '').lower()
        sync_to_host_body = str(req_data.get('sync_to_host', '')).lower()
        sync_to_host = (sync_to_host_arg in ['true', '1']) or (sync_to_host_body in ['true', '1'])

        synced_to_host = False
        if sync_to_host:
            synced_to_host = sync_files_to_host()

        _restart_server_soon()

        return jsonify({
            'success': True,
            'message': 'Update succesvol toegepast! Server herstart nu...',
            'synced_to_host': synced_to_host,
            'output': last_output
        })
    except Exception as e:
        _log_exception('toepassen van update', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

def _resolve_rollback_commit(target_commit):
    """Geeft (full_commit_sha, None) bij succes, of (None, foutmelding) bij mislukking."""
    if target_commit and not _is_safe_commit_sha(target_commit):
        return None, 'Ongeldige commit SHA'
    if not target_commit:
        for ref in ['ORIG_HEAD', 'HEAD~1']:
            res = subprocess.run(
                ['git', 'rev-parse', ref],
                capture_output=True, text=True, check=False,
            )
            if not res.returncode and res.stdout.strip():
                target_commit = res.stdout.strip()
                break
        else:
            return None, 'Geen geldige commit gevonden om naar terug te rollen.'
    # codeql[py/command-line-injection]
    valid_res = subprocess.run(
        ['git', 'rev-parse', '--verify', f'{target_commit}^{{commit}}'],
        capture_output=True,
        text=True,
        check=False,
    )
    if valid_res.returncode:
        return None, f'Ongeldige commit SHA: {target_commit}'
    return valid_res.stdout.strip(), None


def _run_git_reset(full_commit_sha):
    """Voer git reset --hard uit; geeft (result, (foutmelding, status)) terug."""
    try:
        # codeql[py/command-line-injection]
        result = subprocess.run(
            ['git', 'reset', '--hard', full_commit_sha],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except FileNotFoundError:
        return None, ('Git is niet geïnstalleerd op de server of container.', 500)
    if result.returncode:
        return None, (f'Git reset mislukt: {result.stderr or result.stdout}', 500)
    return result, None


@app.route('/admin/update/rollback', methods=['POST'])
@require_admin
def admin_rollback_update():
    """Rol de applicatie terug naar een opgegeven git commit SHA of naar de vorige versie."""
    try:
        req_data = request.get_json(silent=True) or {}
        target_commit = (
            sanitize_str(req_data.get('commit', '')) or request.args.get('commit', '').strip()
        )

        full_commit_sha, error = _resolve_rollback_commit(target_commit)
        if error:
            return jsonify({'error': error}), 400

        result, error = _run_git_reset(full_commit_sha)
        if error:
            return jsonify({'error': error[0]}), error[1]

        _pip_install_requirements(' tijdens rollback')

        run_migrations()

        sync_to_host_arg = request.args.get('sync_to_host', '').lower()
        sync_to_host_body = str(req_data.get('sync_to_host', '')).lower()
        sync_to_host = (sync_to_host_arg in ['true', '1']) or (sync_to_host_body in ['true', '1'])

        synced_to_host = False
        if sync_to_host:
            synced_to_host = sync_files_to_host()

        _restart_server_soon()

        return jsonify({
            'success': True,
            'message': f'Succesvol teruggerold naar commit {full_commit_sha[:7]}! Server herstart nu...',
            'synced_to_host': synced_to_host,
            'output': result.stdout
        })
    except Exception as e:
        _log_exception('terugrollen van update', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500


def _github_api_headers():
    """Headers voor GitHub API verzoeken, met optionele token."""
    headers = {'User-Agent': 'VulcanoCraft-Repository-App'}
    github_token = os.getenv('GITHUB_TOKEN') or os.getenv('GH_TOKEN')
    if github_token:
        headers['Authorization'] = f'Bearer {github_token}'
    return headers


GITHUB_REPO_URL = 'https://api.github.com/repos/VulcanoSoftware/VulcanoCraft-plugin-repository'


@app.route('/admin/beta/prs', methods=['GET'])
@require_admin
def admin_beta_prs():
    """Haal openstaande pull requests op van GitHub voor beta updates."""
    try:
        resp = requests.get(
            f'{GITHUB_REPO_URL}/pulls',
            params={'state': 'open', 'per_page': 50},
            headers=_github_api_headers(),
            timeout=10
        )
        if resp.status_code in (403, 429):
            return jsonify({'error': 'GitHub API limiet bereikt (Rate Limit). Probeer het later opnieuw.'}), 502
        if resp.status_code != 200:
            return jsonify({'error': f'Kon GitHub API niet bereiken (Status {resp.status_code})'}), 502

        prs = []
        for pr in resp.json():
            head = pr.get('head', {}) or {}
            prs.append({
                'number': pr.get('number'),
                'title': pr.get('title', ''),
                'user': (pr.get('user') or {}).get('login', ''),
                'head_label': head.get('label', ''),
                'head_sha': head.get('sha', ''),
                'updated_at': pr.get('updated_at', '')
            })
        return jsonify({'prs': prs})
    except requests.exceptions.RequestException as req_err:
        _log_exception('Netwerkfout bij verbinden met GitHub API', req_err)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 502
    except Exception as e:
        _log_exception('verwerken van GitHub API response', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500


@app.route('/admin/beta/prs/<int:pr_number>/commits', methods=['GET'])
@require_admin
def admin_beta_pr_commits(pr_number):
    """Haal de commits van een specifieke pull request op (nieuwste eerst)."""
    try:
        resp = requests.get(
            f'{GITHUB_REPO_URL}/pulls/{pr_number}/commits',
            params={'per_page': 100},
            headers=_github_api_headers(),
            timeout=10
        )
        if resp.status_code in (403, 429):
            return jsonify({'error': 'GitHub API limiet bereikt (Rate Limit). Probeer het later opnieuw.'}), 502
        if resp.status_code != 200:
            return jsonify({'error': f'Kon GitHub API niet bereiken (Status {resp.status_code})'}), 502

        commits = []
        for c in resp.json():
            info = c.get('commit', {}) or {}
            author = info.get('author') or {}
            committer = info.get('committer') or {}
            commits.append({
                'sha': c.get('sha', ''),
                'message': (info.get('message', '') or '').split('\n')[0],
                'author': author.get('name', ''),
                'date': committer.get('date', '') or author.get('date', '')
            })
        return jsonify({'commits': commits})
    except requests.exceptions.RequestException as req_err:
        _log_exception('Netwerkfout bij verbinden met GitHub API', req_err)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 502
    except Exception as e:
        _log_exception('verwerken van GitHub API response', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500


def _get_current_commit_info():
    """Haal de huidige git commit informatie op voor de back-up metadata."""
    info = {'commit': '', 'short': '', 'message': '', 'date': ''}
    try:
        sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
        info['commit'] = sha
        info['short'] = sha[:7]
        detail = subprocess.check_output(
            ['git', 'log', '-1', '--format=%an|%ad|%s', '--date=iso'],
            text=True
        ).strip()
        parts = detail.split('|', 2)
        if len(parts) == 3:
            info['message'] = parts[2]
            info['date'] = parts[1]
    except (FileNotFoundError, subprocess.CalledProcessError):
        pass
    return info


@app.route('/admin/backup/download', methods=['GET'])
@require_admin
def admin_backup_download():
    """Exporteer de volledige database als JSON back-up, inclusief de huidige software-versie."""
    try:
        collections = {}
        for name in db.list_collection_names():
            if name.startswith('system.'):
                continue
            collections[name] = list(db[name].find({}))

        payload = {
            'type': 'vulcanocraft_backup',
            'format_version': 1,
            'exported_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            'database': MONGO_DB_NAME,
            'software_version': _get_current_commit_info(),
            'collections': collections
        }

        filename = f"vulcanocraft-backup-{time.strftime('%Y%m%d-%H%M%S')}.json"
        content = bson_dumps(payload)
        return app.response_class(
            content,
            mimetype='application/json',
            headers={'Content-Disposition': f'attachment; filename="{filename}"'}
        )
    except Exception as e:
        _log_exception('maken van back-up', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500


def _restore_backup_collections(collections):
    """Herstel alle collecties uit een back-up; geeft een dict met aantallen terug."""
    restored = {}
    for name, docs in collections.items():
        if not isinstance(name, str) or not re.match(r'^[A-Za-z0-9_]+$', name):
            continue
        if not isinstance(docs, list):
            continue
        db[name].delete_many({})
        if docs:
            db[name].insert_many(docs)
        restored[name] = len(docs)
    return restored


def _restore_backup_version(backup_commit):
    """Herstel de software-versie naar de commit uit een back-up; geeft (gelukt, commit) terug."""
    try:
        fetch_res = subprocess.run(['git', 'fetch', 'origin', backup_commit], capture_output=True, text=True, timeout=60)
        if fetch_res.returncode != 0:
            subprocess.run(['git', 'fetch', 'origin', 'main'], capture_output=True, text=True, timeout=60)

        valid_res = subprocess.run(['git', 'rev-parse', '--verify', f'{backup_commit}^{{commit}}'], capture_output=True, text=True)
        if valid_res.returncode != 0:
            return False, backup_commit

        full_commit_sha = valid_res.stdout.strip()
        checkout_res = subprocess.run(['git', 'checkout', '-B', 'main', full_commit_sha], capture_output=True, text=True, timeout=60)
        reset_res = subprocess.run(['git', 'reset', '--hard', full_commit_sha], capture_output=True, text=True, timeout=60)
        if checkout_res.returncode != 0 or reset_res.returncode != 0:
            return False, backup_commit

        _pip_install_requirements(' tijdens backup herstel')
        run_migrations()
        return True, full_commit_sha
    except FileNotFoundError:
        return False, backup_commit


def _parse_backup_payload(file):
    """Valideer en parse een geüpload back-upbestand; geeft (payload, foutmelding) terug."""
    if file is None:
        return None, 'Geen back-upbestand ontvangen.'
    try:
        payload = bson_loads(file.read())
    except Exception:
        return None, 'Ongeldig back-upbestand (kon niet worden gelezen).'
    if not isinstance(payload, dict) or payload.get('type') != 'vulcanocraft_backup':
        return None, 'Ongeldig back-upbestand (geen VulcanoCraft back-up).'
    if not isinstance(payload.get('collections'), dict):
        return None, 'Ongeldig back-upbestand (geen collecties gevonden).'
    return payload, None


@app.route('/admin/backup/upload', methods=['POST'])
@require_admin
def admin_backup_upload():
    """Laad een geüploade back-up: herstel alle collecties en optioneel de software-versie."""
    try:
        payload, parse_error = _parse_backup_payload(request.files.get('backup_file'))
        if parse_error:
            return jsonify({'error': parse_error}), 400

        try:
            restored = _restore_backup_collections(payload['collections'])
        except Exception as e:
            _log_exception('herstellen van de database', e)
            return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

        run_migrations()

        restore_version_arg = request.form.get('restore_version', request.args.get('restore_version', '')).lower()
        restore_version = restore_version_arg in ['true', '1']

        version_restored = False
        backup_commit = ''
        if restore_version:
            backup_version = payload.get('software_version') or {}
            backup_commit = str(backup_version.get('commit', '') or '').strip()
            if backup_commit:
                version_restored, backup_commit = _restore_backup_version(backup_commit)

        if version_restored:
            _restart_server_soon()

        return jsonify({
            'success': True,
            'restored_collections': restored,
            'version_restored': version_restored,
            'restored_commit': backup_commit[:7] if backup_commit else ''
        })
    except Exception as e:
        _log_exception('laden van back-up', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

@app.route('/auth-status')
def auth_status():
    """Check login status"""
    user = get_current_user()
    return jsonify({
        'logged_in': bool(user),
        'username': user['username'] if user else None,
        'account_id': session['uid'] if user else None,
        'role': user.get('role', 'user') if user else 'user',
        'language': user.get('language', 'nl') if user else 'nl',
        # None: this account never saved preferences.
        'preferences': clean_preferences(user.get('preferences')) if user and 'preferences' in user else None
    })

@app.route('/api/user/language', methods=['POST'])
@require_login
def update_user_language():
    """Update user language preference"""
    data = request.get_json() or {}
    lang = data.get('language', 'nl')
    if lang not in ['nl', 'en', 'de', 'fr', 'el', 'es', 'it', 'pt', 'pl', 'tr']:
        return jsonify({'error': 'Ongeldige taal'}), 400

    try:
        result = db.users.update_one(session_user_filter(), {'$set': {'language': lang}})
        if result.matched_count == 0:
            return jsonify({'error': 'Gebruiker niet gevonden'}), 404
        return jsonify({'success': True, 'language': lang})
    except Exception as e:
        _log_exception('API-actie', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

# Allowed values per preference; the first one is the default. The ids match
# js/appearance-init.js, js/app/appearance.js and css/appearance.css.
PREFERENCE_CHOICES = {
    'theme': ('vulcano', 'light', 'ocean', 'forest', 'midnight', 'nether', 'end', 'contrast'),
    'accent': ('theme', 'blue', 'purple', 'pink', 'red', 'orange', 'green', 'teal'),
    'font': ('default', 'inter', 'poppins', 'nunito', 'roboto-slab', 'atkinson',
             'opendyslexic', 'jetbrains-mono', 'pixelify'),
    'font_size': (100, 80, 85, 90, 95, 105, 110, 115, 120, 125, 130, 135, 140),
    'density': ('comfortable', 'compact'),
    'corners': ('round', 'square'),
    'animations': (True, False),
    'admin_plugins_sort': ('name_asc', 'name_desc', 'author_asc', 'author_desc', 'owner_asc', 'owner_desc',
                           'category_asc', 'category_desc', 'platform_asc', 'platform_desc',
                           'updated_desc', 'updated_asc', 'added_desc', 'added_asc'),
    'admin_plugins_per_page': (20, 40, 100, 0),
}


def _is_valid_preference(key, value):
    # The type check keeps 1/True and 100/100.0 apart, and unhashable or
    # nested values out.
    return any(type(value) is type(choice) and value == choice for choice in PREFERENCE_CHOICES[key])


def clean_preferences(stored):
    """Volledige set voorkeuren; ontbrekende of ongeldige waarden worden de standaard."""
    stored = stored if isinstance(stored, dict) else {}
    return {
        key: stored[key] if key in stored and _is_valid_preference(key, stored[key]) else choices[0]
        for key, choices in PREFERENCE_CHOICES.items()
    }


@app.route('/api/user/preferences', methods=['POST'])
@require_login
def update_user_preferences():
    """Bewaar weergavevoorkeuren op het account; alleen de meegestuurde velden wijzigen.

    'account_id' is het account waarvoor de keuze gemaakt is: een ander tabblad
    kan intussen met een ander account zijn ingelogd. Met 'only_if_empty' wordt niets
    overschreven als het account al voorkeuren heeft. Beide geven anders een 409.
    """
    data = request.get_json(silent=True)
    preferences = data.get('preferences') if isinstance(data, dict) else None
    if not isinstance(preferences, dict) or not preferences:
        return jsonify({'error': 'Ongeldige voorkeuren'}), 400
    for key, value in preferences.items():
        if key not in PREFERENCE_CHOICES or not _is_valid_preference(key, value):
            return jsonify({'error': 'Ongeldige voorkeuren'}), 400

    if data.get('account_id') != session['uid']:
        return jsonify({'error': 'Er is een ander account ingelogd'}), 409

    try:
        query = session_user_filter()
        if data.get('only_if_empty'):
            query['preferences'] = {'$exists': False}
        result = db.users.update_one(
            query, {'$set': {f'preferences.{key}': value for key, value in preferences.items()}}
        )
        if result.matched_count == 0:
            if db.users.find_one(session_user_filter(), {'_id': 1}):
                return jsonify({'error': 'Dit account heeft al voorkeuren'}), 409
            return jsonify({'error': 'Gebruiker niet gevonden'}), 404
        return jsonify({'success': True})
    except Exception as e:
        _log_exception('opslaan van voorkeuren', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

@app.route('/registration-status')
def registration_status():
    """Check if registration is enabled"""
    settings = load_settings()
    return jsonify({'enabled': settings.get('registration_enabled', True)})



@app.route('/admin')
def admin_panel():
    """Admin panel pagina"""
    return send_file('components/admin/admin.html')

@app.route('/admin/login', methods=['POST'])
@limiter.limit("10 per minute")
def admin_login():
    """Admin login"""
    data = request.get_json() or {}
    username = sanitize_str(data.get('username', ''))
    raw_password = data.get('password', '')
    password = raw_password if isinstance(raw_password, str) else ''

    if not username or not password:
        return jsonify({'error': 'Gebruikersnaam en wachtwoord vereist'}), 400

    user = db.users.find_one({'username': username})

    if user:
        is_valid, needs_rehash = verify_password(user.get('password', ''), password)
        if is_valid:
            if user.get('role') not in ['admin', 'co-admin']:
                return jsonify({'error': 'Dit account heeft geen beheerdersrechten (admin/co-admin)'}), 403
            if needs_rehash:
                new_hash = hash_password(password)
                # Only replace the hash that was just verified.
                db.users.update_one({"username": username, "password": user.get('password')},
                                    {"$set": {"password": new_hash}})
            start_session(user)
            return jsonify({'success': True, 'role': user.get('role')})

    return jsonify({'error': 'Ongeldige inloggegevens'}), 401

@app.route('/admin/logout', methods=['POST'])
def admin_logout():
    """Admin logout"""
    end_session()
    return jsonify({'success': True})

@app.route('/admin/check-session')
def admin_check_session():
    """Check admin session status"""
    user = get_current_user()
    if user:
        if user.get('role') in ['admin', 'co-admin']:
            return jsonify({'logged_in': True, 'authorized': True, 'role': user.get('role'), 'username': user.get('username')})
        return jsonify({'logged_in': True, 'authorized': False, 'role': user.get('role', 'user'), 'username': user.get('username')})
    return jsonify({'logged_in': False, 'authorized': False})

@app.route('/admin/users', methods=['GET'])
@require_co_admin
def admin_get_users():
    """Haal alle gebruikers op met optionele paginering en zoekfunctie"""
    # Read each account with its id in one query (never the password): the
    # id lets role changes and deletes target the exact account shown here,
    # not a later account that reuses the username.
    users = list(db.users.find({}, {'password': 0}))
    plugins = load_plugins()

    search = request.args.get('search', '').strip().lower()

    user_data = []
    for u in users:
        uname = u['username']
        if search and search not in uname.lower():
            continue
        plugin_count = len([p for p in plugins if p.get('owner') == uname])
        user_data.append({
            'username': uname,
            # Canonical Extended JSON keeps the exact BSON type of the id
            # (ObjectId, or the string/int/long/double id of an account
            # restored from an older backup).
            'id': account_id(u),
            'role': u.get('role', 'user'),
            'plugin_count': plugin_count,
            'discord_webhook_url': u.get('discord_webhook_url', ''),
            'discord_notifications_enabled': bool(u.get('discord_notifications_enabled', False))
        })
    
    if 'page' in request.args or 'per_page' in request.args or 'search' in request.args:
        try:
            page = int(request.args.get('page', 1))
        except ValueError:
            page = 1
        try:
            per_page = int(request.args.get('per_page', 20))
        except ValueError:
            per_page = 20

        total = len(user_data)
        if per_page > 0:
            total_pages = math.ceil(total / per_page) if total > 0 else 1
            page = max(1, min(page, total_pages))
            start = (page - 1) * per_page
            paginated_users = user_data[start:start + per_page]
        else:
            total_pages = 1
            page = 1
            paginated_users = user_data

        return jsonify({
            'users': paginated_users,
            'total': total,
            'page': page,
            'per_page': per_page,
            'total_pages': total_pages
        })

    return jsonify(user_data)

@app.route('/admin/categories', methods=['GET'])
@require_co_admin
def admin_get_categories():
    """Haal alle categorieën op"""
    return jsonify(load_server_categories())

@app.route('/admin/categories', methods=['POST'])
@require_co_admin
def admin_add_category():
    """Voeg categorie toe"""
    data = request.get_json()
    name = data.get('name')
    if not name:
        return jsonify({'error': 'Naam is vereist'}), 400

    categories = load_server_categories()
    if any(c.get('name') == name for c in categories):
        return jsonify({'error': 'Categorie bestaat al'}), 400

    categories.append({
        'name': name,
        'image_url': '',
        'show_image': False,
        'software': '',
        'version': ''
    })
    if save_server_categories(categories):
        return jsonify({'success': True})
    return jsonify({'error': 'Fout bij opslaan'}), 500

def _rename_category_in_plugins(old_name, new_name):
    """Helper om de naam van een categorie in alle plugin documenten te updaten."""
    plugins = list(db.plugins.find({}))
    for plugin in plugins:
        p_updated = False
        raw_cats = plugin.get("categories")
        if isinstance(raw_cats, list) and old_name in raw_cats:
            new_cats = [new_name if c == old_name else c for c in raw_cats]
            p_updated = True
        else:
            new_cats = raw_cats

        primary = plugin.get("category")
        new_primary = new_name if primary == old_name else primary
        if primary == old_name:
            p_updated = True

        if p_updated:
            db.plugins.update_one({"_id": plugin["_id"]}, {"$set": {"categories": new_cats, "category": new_primary}})


def _update_category_fields(category_obj, data):
    """Helper om categorie instellingen bij te werken."""
    for key in ['image_url', 'show_image', 'software', 'version']:
        if key in data and data[key] is not None:
            category_obj[key] = data[key]


@app.route('/admin/categories/<name>', methods=['PUT'])
@require_co_admin
def admin_update_category(name):
    """Hernoem/bewerk categorie"""
    data = request.get_json() or {}
    new_name = data.get('new_name')

    categories = load_server_categories()
    category_to_update = next((c for c in categories if c.get('name') == name), None)
    if not category_to_update:
        return jsonify({'error': 'Categorie niet gevonden'}), 404

    if new_name and new_name != name:
        if any(c.get('name') == new_name for c in categories):
            return jsonify({'error': 'Categorie naam bestaat al'}), 400
        category_to_update['name'] = new_name

    _update_category_fields(category_to_update, data)

    if save_server_categories(categories):
        if new_name and new_name != name:
            _rename_category_in_plugins(name, new_name)
        return jsonify({'success': True})
    return jsonify({'error': 'Fout bij opslaan'}), 500

@app.route('/admin/categories/<name>', methods=['DELETE'])
@require_co_admin
def admin_delete_category(name):
    """Verwijder categorie inclusief alle bijbehorende plugins/inhoud"""
    categories = load_server_categories()

    original_count = len(categories)
    categories = [c for c in categories if c.get('name') != name]

    if len(categories) == original_count:
        return jsonify({'error': 'Categorie niet gevonden'}), 404

    if save_server_categories(categories):
        # Verwijder alle plugins die tot deze categorie behoren
        result = db.plugins.delete_many({
            "$or": [
                {"category": name},
                {"categories": name},
                {"tags": name}
            ]
        })
        return jsonify({'success': True, 'deleted_plugins_count': result.deleted_count})
    return jsonify({'error': 'Fout bij opslaan'}), 500

def _bson_id_type(value):
    """The BSON type alias of a plain id value, or None for anything else
    (query operators, regexes, lists, booleans, null)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, ObjectId):
        return 'objectId'
    if isinstance(value, str):
        return 'string'
    if isinstance(value, int) and not -2**63 <= value < 2**63:
        return None  # outside the BSON integer range
    if isinstance(value, Int64):
        return 'long'
    if isinstance(value, int):
        # PyMongo stores a Python int as int32 when it fits, else as int64.
        return 'int' if -2**31 <= value < 2**31 else 'long'
    if isinstance(value, float):
        return 'double'
    if isinstance(value, Decimal128):
        return 'decimal'
    return None


def _selected_user_filter(username, user_id):
    """Filter for the account the admin selected: its name and its id.

    user_id is the canonical Extended JSON id from /admin/users, so the id
    keeps its exact BSON type: {"$oid": ...} for an ObjectId, a string, or
    {"$numberInt"/"$numberLong"/"$numberDouble"/"$numberDecimal": ...} for an account
    restored from an older backup. The filter checks that type too, because
    MongoDB compares numbers by value (42 would also match 42.0). Returns
    None for a missing or malformed id. With the id in the filter a stale
    selection (the account was deleted and the name registered again)
    matches nothing instead of hitting the new account."""
    if not isinstance(user_id, str) or not user_id:
        return None
    try:
        value = bson_loads(user_id, json_options=CANONICAL_JSON_OPTIONS)
    except Exception:  # malformed JSON or Extended JSON
        return None
    id_type = _bson_id_type(value)
    if id_type is None:
        return None
    return {'username': username, '_id': {'$eq': value, '$type': id_type}}

@app.route('/admin/users/<username>', methods=['DELETE'])
@require_admin
def admin_delete_user(username):
    """Verwijder gebruiker"""
    if username == 'admin':
        return jsonify({'error': 'Admin kan niet verwijderd worden'}), 400

    selected = _selected_user_filter(username, request.args.get('id'))
    if selected is None:
        return jsonify({'error': 'Ongeldige gebruiker'}), 400
    try:
        result = db.users.delete_one(selected)
    except Exception:
        return jsonify({'error': 'Fout bij verwijderen'}), 500
    if result.deleted_count == 0:
        return jsonify({'error': 'Gebruiker niet gevonden of intussen gewijzigd; laad de lijst opnieuw'}), 409
    return jsonify({'success': True})

@app.route('/admin/settings', methods=['GET'])
@require_admin
def admin_get_settings():
    """Haal instellingen op"""
    return jsonify(load_settings())

@app.route('/admin/settings', methods=['POST'])
@require_co_admin
def admin_update_settings():
    """Update instellingen"""
    data = request.get_json()
    if save_settings(data):
        return jsonify({'success': True})
    return jsonify({'error': 'Fout bij opslaan'}), 500

@app.route('/admin/users/<username>/role', methods=['POST'])
@require_admin
def admin_change_role(username):
    """Wijzig gebruikersrol"""
    data = request.get_json() or {}
    new_role = data.get('role')

    if new_role not in ['user', 'co-admin', 'admin']:
        return jsonify({'error': 'Ongeldige rol'}), 400

    selected = _selected_user_filter(username, data.get('id'))
    if selected is None:
        return jsonify({'error': 'Ongeldige gebruiker'}), 400
    try:
        result = db.users.update_one(selected, {'$set': {'role': new_role}})
    except Exception:
        return jsonify({'error': 'Fout bij opslaan'}), 500
    if result.matched_count == 0:
        return jsonify({'error': 'Gebruiker niet gevonden of intussen gewijzigd; laad de lijst opnieuw'}), 409
    return jsonify({'success': True})

def _text_list(value):
    """Alleen de niet-lege teksten uit een lijst; al het andere valt weg."""
    return [v for v in value if isinstance(v, str) and v] if isinstance(value, list) else []


def _with_clean_metadata(plugin):
    """Kopie met bruikbare types, zodat één kapot document de adminlijst niet blokkeert."""
    clean = dict(plugin)
    for field in ('title', 'author', 'owner', 'url', 'description', 'category', 'versions'):
        if not isinstance(clean.get(field), str):
            clean[field] = ''
    for field in ('categories', 'tags', 'loaders'):
        clean[field] = _text_list(clean.get(field))
    return clean


def _all_plugin_categories(plugin):
    """Alle categorieën van een plugin, ook als 'category' niet in 'categories' staat."""
    cats = extract_plugin_categories(plugin)
    if plugin.get('category'):
        cats.add(plugin['category'])
    return cats


def _plugin_pins(plugin):
    """Alle pins die ergens gelden: per categorie, of globaal zonder categorie."""
    pins = [get_effective_pinned_version(plugin, cat) for cat in _all_plugin_categories(plugin) or [None]]
    return {pin for pin in pins if isinstance(pin, str) and pin}


def _version_key(version):
    # Capped: int() refuses thousands of digits, and any user can store them.
    parts = [int(n[:18]) for n in re.findall(r'[0-9]+', version)]
    while parts and parts[-1] == 0:
        parts.pop()
    return parts


def _has_pin_update(plugin):
    """Is er een nieuwere Minecraft-versie dan die van een pin, zoals "1.0.0 (1.21)"?

    Zelfde regel als _isUpdateAvailable in js/app/ui.js.
    """
    supported = [_version_key(v) for v in str(plugin.get('versions') or '').split()]
    if not supported:
        return False
    pinned_games = [re.search(r'\(([^()]+)\)$', str(pin).strip()) for pin in _plugin_pins(plugin)]
    return any(max(supported) > _version_key(m.group(1)) for m in pinned_games if m)


ADMIN_PLUGIN_STATUSES = {
    'pinned': lambda p: bool(_plugin_pins(p)),
    'unpinned': lambda p: not _plugin_pins(p),
    'update': _has_pin_update,
}


def _matches_choice(selected, values):
    """Vergelijk een filterkeuze met de waarden van een plugin."""
    return not selected or selected in values


def _matches_admin_filters(plugin, filters):
    if not (_matches_choice(filters['category'], _all_plugin_categories(plugin))
            and _matches_choice(filters['owner'], [plugin.get('owner')])
            and _matches_choice(filters['platform'], [get_platform_from_url(plugin.get('url', ''))])
            and _matches_choice(filters['loader'], plugin.get('loaders') or [])
            and _matches_choice(filters['version'], str(plugin.get('versions') or '').split())):
        return False
    # Separate flags, because any text can be the name of a category.
    if filters['no_category'] and _all_plugin_categories(plugin):
        return False
    if filters['no_loader'] and plugin.get('loaders'):
        return False
    status = ADMIN_PLUGIN_STATUSES.get(filters['status'])
    if status and not status(plugin):
        return False
    # Every word must occur somewhere, in any field and order.
    haystack = ' '.join(str(plugin.get(f) or '') for f in ('title', 'author', 'owner', 'url', 'description')).lower()
    return all(word in haystack for word in filters['search'].lower().split())


def _admin_plugin_facets(plugins):
    """Aantallen per filterkeuze, over alle plugins."""
    facets = {'categories': {}, 'owners': {}, 'platforms': {}, 'loaders': {}, 'versions': {},
              'no_category': 0, 'no_loader': 0}

    def count(facet, values):
        for value in values:
            if value:
                facets[facet][value] = facets[facet].get(value, 0) + 1

    for p in plugins:
        count('categories', _all_plugin_categories(p))
        facets['no_category'] += not _all_plugin_categories(p)
        count('owners', [p.get('owner')])
        count('platforms', [get_platform_from_url(p.get('url', ''))])
        count('loaders', set(p.get('loaders') or []))
        facets['no_loader'] += not p.get('loaders')
        count('versions', set(str(p.get('versions') or '').split()))
    return facets


@app.route('/admin/plugins', methods=['GET'])
@require_co_admin
def admin_get_plugins():
    """Haal alle plugins op met optionele filters, sortering en paginering"""
    all_plugins = [_with_clean_metadata(p) for p in load_plugins()]

    filter_names = ('search', 'category', 'no_category', 'owner', 'platform', 'loader', 'no_loader',
                    'version', 'status')
    filters = {name: request.args.get(name, '').strip() for name in filter_names}
    filtered_plugins = [p for p in all_plugins if _matches_admin_filters(p, filters)]
    filtered_plugins = sort_plugins(filtered_plugins, request.args.get('sort', ''))

    if request.args:
        try:
            page = int(request.args.get('page', 1))
        except ValueError:
            page = 1
        try:
            per_page = int(request.args.get('per_page', 20))
        except ValueError:
            per_page = 20

        total = len(filtered_plugins)
        if per_page > 0:
            total_pages = math.ceil(total / per_page) if total > 0 else 1
            page = max(1, min(page, total_pages))
            start = (page - 1) * per_page
            paginated_plugins = filtered_plugins[start:start + per_page]
        else:
            total_pages = 1
            page = 1
            paginated_plugins = filtered_plugins

        return jsonify({
            'plugins': [{**p, 'update_available': _has_pin_update(p), 'pins': sorted(_plugin_pins(p)),
                         'platform': get_platform_from_url(p.get('url', ''))} for p in paginated_plugins],
            'facets': _admin_plugin_facets(all_plugins),
            'total_all': len(all_plugins),
            'total': total,
            'page': page,
            'per_page': per_page,
            'total_pages': total_pages
        })

    return jsonify(filtered_plugins)

@app.route('/admin/plugins/<path:url>', methods=['DELETE'])
@require_co_admin
def admin_delete_plugin(url):
    """Verwijder plugin (admin)"""
    owner = request.args.get('owner')
    if owner is None:
        return jsonify({'error': 'Geen eigenaar opgegeven'}), 400
    if delete_any_plugin(url, owner):
        return jsonify({'success': True})
    return jsonify({'error': 'Plugin niet gevonden'}), 404

@app.route('/admin/plugins/<path:url>/details', methods=['POST'])
@require_co_admin
def admin_update_plugin_details(url):
    """Update plugin details (title, author, category)"""
    try:
        data = request.get_json()
        new_title = data.get('title')
        new_author = data.get('author')
        new_category = data.get('category')

        owner = request.args.get('owner')

        if owner is None:
            return jsonify({'error': 'Geen eigenaar opgegeven'}), 400
        if not new_title or not new_author:
            return jsonify({'error': 'Titel en auteur zijn vereist'}), 400

        update_data = {
            "title": new_title,
            "author": new_author,
        }
        if new_category is not None:
            update_data["category"] = new_category

        result = db.plugins.update_many(
            _owned_plugin_filter(url, owner),
            {"$set": update_data},
        )

        if result.matched_count == 0:
            return jsonify({'error': 'Plugin niet gevonden'}), 404

        return jsonify({'success': True})

    except Exception as e:
        _log_exception('API-actie', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

@app.route('/api/plugin/pin_versions', methods=['POST'])
def fetch_pin_versions():
    """Haal gedetailleerde plugin + ingame versies op voor de pin version modal."""
    try:
        data = request.get_json() or {}
        url = data.get('url')
        if not url:
            return jsonify({'error': 'Geen URL opgegeven'}), 400

        venv_python = os.path.join('.venv', 'bin', 'python')
        python_executable = venv_python if os.path.exists(venv_python) else sys.executable

        result = subprocess.run(
            [python_executable, 'fetchers/versions.py', '--pin-versions', url],
            capture_output=True,
            text=True,
            check=True,
            env=os.environ.copy()
        )
        out = result.stdout.strip()
        try:
            versions = json_module.loads(out) if out else []
        except Exception:
            versions = out.splitlines() if out else []
        return jsonify({'versions': versions})
    except Exception as e:
        _log_exception('ophalen van versies', e)
        return jsonify({'versions': [], 'error': 'Interne serverfout. Probeer het later opnieuw.'})

@app.route('/fetch_plugin', methods=['POST'])
def fetch_plugin():
    """Haal plugin data op voor een gegeven URL"""
    try:
        data = request.get_json()
        url = data.get('url')
        
        if not url:
            return jsonify({'error': 'Geen URL opgegeven'}), 400
        
        # Voer launcher.py uit om plugin data op te halen
        result = subprocess.run(
            [sys.executable, 'launcher.py', url],
            capture_output=True,
            text=True,
            check=True
        )
        
        # Parse de JSON output
        plugin_data = json_module.loads(result.stdout)
        return jsonify(plugin_data)
        
    except subprocess.CalledProcessError as e:
        return jsonify({'error': f'Fout bij ophalen plugin data: {e.stderr}'}), 500
    except Exception as e:
        _log_exception('Onverwachte fout', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

@app.route('/add_plugin', methods=['POST'])
@require_login
def add_plugin():
    """Voeg een plugin toe aan de repository"""
    try:
        data = request.get_json()
        plugin_data = data.get('plugin_data')
        
        if not plugin_data:
            return jsonify({'error': 'Geen plugin data opgegeven'}), 400
        
        username = session['user']

        # Een gepinde versie (bv. uit een TXT-import) moet een gewone string zijn.
        # Leeg of ongeldig = niet meesturen, zodat een bestaande pin behouden blijft.
        if isinstance(plugin_data, dict) and 'pinned_version' in plugin_data:
            pinned_version = sanitize_str(plugin_data.get('pinned_version'))
            if pinned_version:
                plugin_data['pinned_version'] = pinned_version
            else:
                plugin_data.pop('pinned_version')
        # De lijsten op de site rekenen op een lijst met teksten.
        if isinstance(plugin_data, dict) and 'loaders' in plugin_data:
            plugin_data['loaders'] = _text_list(plugin_data['loaders'])

        if add_user_plugin(username, plugin_data):
            return jsonify({'success': True, 'message': 'Plugin succesvol toegevoegd'})
        return jsonify({'error': 'Fout bij opslaan plugin'}), 500
        
    except Exception as e:
        _log_exception('Onverwachte fout', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

def _clear_category_plugins(username, category, delete_all):
    """Helper to clear plugins for a specific category."""
    query = {} if delete_all else {"owner": username}
    plugins = list(db.plugins.find(query))
    deleted_count = 0
    for plugin in plugins:
        plugin_cats = extract_plugin_categories(plugin)
        if category in plugin_cats:
            if delete_all:
                raw_cats = plugin.get("categories")
                categories = [c for c in raw_cats if c != category] if isinstance(raw_cats, list) else []
                primary_cat = plugin.get("category")
                if primary_cat == category:
                    primary_cat = categories[0] if categories else None

                if not categories and not primary_cat:
                    db.plugins.delete_one({"_id": plugin["_id"]})
                else:
                    update_fields = {"categories": categories, "category": primary_cat}
                    filtered_entries = _filter_category_pin_entries(plugin, category)
                    if filtered_entries is not None:
                        update_fields["pinned_entries"] = filtered_entries
                    db.plugins.update_one({"_id": plugin["_id"]}, {"$set": update_fields})
                deleted_count += 1
            else:
                if remove_user_plugin_category(username, plugin.get("url"), category):
                    deleted_count += 1
    return deleted_count


@app.route('/api/plugins/clear', methods=['POST'])
@require_login
def clear_plugins():
    """Verwijder alle plugins van de ingelogde gebruiker (of alle plugins indien admin/co-admin en `all=True`).
    Indien `category` is opgegeven, worden enkel de plugins van die specifieke categorie verwijderd.
    """
    try:
        username = session['user']
        user = get_current_user()
        req_data = request.get_json(silent=True) or {}
        delete_all = req_data.get('all', False) and user.get('role') in ['admin', 'co-admin']
        category = req_data.get('category')

        if category:
            deleted_count = _clear_category_plugins(username, category, delete_all)
            return jsonify({'success': True, 'deleted_count': deleted_count})

        result = db.plugins.delete_many({}) if delete_all else db.plugins.delete_many({"owner": username})
        return jsonify({'success': True, 'deleted_count': result.deleted_count})
    except Exception as e:
        _log_exception('API-actie', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

@app.route('/api/plugin/pin_version', methods=['POST'])
@require_login
def pin_plugin_version():
    """Pin of unpin een specifieke versie van een plugin"""
    try:
        data = request.get_json(silent=True) or {}
        url = sanitize_str(data.get('url', ''))
        pinned_version = data.get('pinned_version')
        if pinned_version is not None:
            pinned_version = sanitize_str(pinned_version)
        category = sanitize_str(data.get('category', ''))

        if not url:
            return jsonify({'error': 'Geen URL opgegeven'}), 400

        user = get_current_user()
        username = session['user']
        user_role = user.get('role') if user else 'user'

        # Zoek plugin in database
        plugin = db.plugins.find_one({"url": url, "owner": username})
        if not plugin:
            if user_role in ['admin', 'co-admin']:
                plugin = db.plugins.find_one({"url": url})

        if not plugin:
            return jsonify({'error': 'Plugin niet gevonden'}), 404

        # Controleer rechten
        if plugin.get('owner') != username and user_role not in ['admin', 'co-admin']:
            return jsonify({'error': 'Geen rechten om deze plugin te bewerken'}), 403

        # Alleen het gevonden document bijwerken: dezelfde plugin kan ook bij
        # een andere eigenaar (andere server) of in een andere categorie staan,
        # en die entries mogen niet mee gepind worden.
        doc_filter = {"_id": plugin["_id"]}

        if category:
            updated_entries = _upsert_category_pin_entry(
                _get_category_pin_entries(plugin), category, pinned_version
            )
            db.plugins.update_one(
                doc_filter,
                {"$set": {"pinned_entries": updated_entries}},
            )
        elif pinned_version:
            db.plugins.update_one(doc_filter, {"$set": {"pinned_version": pinned_version}})
        else:
            db.plugins.update_one(doc_filter, {"$unset": {"pinned_version": ""}})

        updated_plugin = db.plugins.find_one(doc_filter)

        return jsonify({
            'success': True,
            'url': url,
            'category': category,
            'pinned_version': get_effective_pinned_version(updated_plugin, category)
        })
    except Exception as e:
        _log_exception('pinnen van versie', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

@app.route('/delete_plugin', methods=['POST'])
@require_login
def delete_plugin():
    try:
        data = request.get_json()
        url = data.get('url')
        category = data.get('category')
        username = session['user']

        if not url:
            return jsonify({'error': 'Geen URL opgegeven'}), 400

        if category:
            if remove_user_plugin_category(username, url, category):
                return jsonify({'success': True, 'message': 'Categorie succesvol verwijderd'})
        else:
            if delete_user_plugin(username, url):
                return jsonify({'success': True, 'message': 'Plugin succesvol verwijderd'})

        return jsonify({'error': 'Plugin niet gevonden of fout bij verwijderen'}), 404

    except Exception as e:
        _log_exception('Onverwachte fout', e)
        return jsonify({'error': 'Interne serverfout. Probeer het later opnieuw.'}), 500

if __name__ == '__main__':
    app.run(debug=False, host='0.0.0.0', port=5000, use_reloader=False)
