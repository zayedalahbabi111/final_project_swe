import hashlib
import hmac
import secrets
import time
from fastapi import HTTPException
import bleach

ITERATIONS = 600_000

def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt}${digest.hex()}"

def verify_password(password, encoded):
    try:
        algorithm, rounds, salt, expected = encoded.split("$")
        if algorithm != "pbkdf2_sha256" or int(rounds) != ITERATIONS:
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(rounds))
        return hmac.compare_digest(actual.hex(), expected)
    except (ValueError, TypeError):
        return False

def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()

def create_session(db, user_id):
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires_at <= ?", (int(time.time()),))
    db.execute("INSERT INTO sessions VALUES (?,?,?)", (token_hash(token), user_id, int(time.time())+8*3600))
    return token

def authenticate(db, token):
    row = db.execute("""SELECT u.id,u.university_id,u.display_name,u.role
        FROM sessions s JOIN users u ON u.id=s.user_id
        WHERE s.token_hash=? AND s.expires_at>?""", (token_hash(token), int(time.time()))).fetchone()
    if row is None:
        raise HTTPException(401, "Invalid or expired session", headers={"WWW-Authenticate":"Bearer"})
    return row

def clean_html(content):
    # Strict allowlist; no images, scripts, styles, event handlers or unsafe URL schemes.
    result = bleach.clean(content, tags={"p","br","strong","em","b","i","u","ul","ol","li","blockquote","code","pre","a","h2","h3"},
        attributes={"a":["href","title"]}, protocols={"http","https","mailto"}, strip=True)
    if not bleach.clean(result, tags=[], strip=True).strip():
        raise HTTPException(422, "Content must not be empty")
    return result
