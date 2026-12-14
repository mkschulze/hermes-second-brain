"""Seeded fake credentials in real provider formats, for the secret-filter tests.

Nothing here is a literal key: every value is drawn from a fixed-seed generator at import time.
"""

import random
import uuid

from typedb_brain.core.secrets import REDACTED

rng = random.Random(20261214)

URLSAFE = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
ALNUM = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
DIGITS = "0123456789"
B32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
B64 = ALNUM + "/+"


def draw(alphabet: str, n: int) -> str:
    return "".join(rng.choice(alphabet) for _ in range(n))


def drawd(alphabet: str, n: int, digits: str = DIGITS) -> str:
    """Random body with a digit at every 10th position, so every piece of 10+ chars has one (D-04)."""
    chars = [rng.choice(alphabet) for _ in range(n)]
    for i in range(5, n, 10):
        chars[i] = rng.choice(digits)
    return "".join(chars)


def pw() -> str:
    """A prose password: 8+ characters with a digit and a symbol, not ending in punctuation."""
    return draw(LETTERS, 4) + "7!" + draw(LETTERS, 4) + "2k"


def leaked(out: str, secret: str, text: str = "") -> bool:
    """True when any part of the secret survives in out (IN-04).

    That is the whole secret, any substring of 4+ characters that the surrounding non-secret text
    (text without the secret) does not contain too, or a run of characters stuck to a [REDACTED]
    marker that is part of the secret ("[REDACTED]!!"). With text="" the surrounding text is unknown
    and any 4-gram counts, which suits the split cases (their filler words never repeat a key).
    """
    if secret in out:
        return True
    around = text.replace(secret, "")
    if any(
        out.count(g) > around.count(g)
        for g in {secret[i : i + 4] for i in range(len(secret) - 3)}
    ):
        return True
    pieces = out.split(REDACTED)
    stuck = [p.split()[0] for p in pieces[1:] if p[:1].strip()]
    stuck += [p.split()[-1] for p in pieces[:-1] if p[-1:].strip()]
    return any(run in secret for run in stuck)


ANT = "sk-ant-api03-" + drawd(URLSAFE, 93) + "AA"
ANT_ADMIN = "sk-ant-admin01-" + drawd(URLSAFE, 93) + "AA"
ANT_OAT = "sk-ant-oat01-" + drawd(URLSAFE, 93) + "AA"
OPENAI_PROJ = "sk-proj-" + drawd(URLSAFE, 60) + "T3BlbkFJ" + drawd(URLSAFE, 60)
OPENAI_LEGACY = "sk-" + drawd(ALNUM, 48)
VOYAGE = "pa-" + drawd(URLSAFE, 43)
ATLAS = "al-" + drawd(URLSAFE, 43)
AWS_ID = "AKIA" + drawd(B32, 16, "234567")
AWS_SECRET = drawd(B64, 40)
GHP = "ghp_" + drawd(ALNUM, 36)
GH_PAT = "github_pat_" + drawd(ALNUM, 22) + "_" + drawd(ALNUM, 59)
SLACK = "xoxb-" + draw(DIGITS, 12) + "-" + draw(DIGITS, 13) + "-" + drawd(ALNUM, 24)
GOOGLE = "AIza" + drawd(URLSAFE, 35)
STRIPE_SK = "sk_live_" + drawd(ALNUM, 99)
STRIPE_RK = "rk_live_" + drawd(ALNUM, 99)
HF = "hf_" + drawd(ALNUM, 34)
NPM = "npm_" + drawd(ALNUM, 36)
GITLAB = "glpat-" + drawd(URLSAFE, 20)
JWT = "eyJ" + draw(URLSAFE, 30) + ".eyJ" + draw(URLSAFE, 40) + "." + draw(URLSAFE, 43)
PEM_BODY = [draw(B64, 64) for _ in range(4)]
PEM = (
    "-----BEGIN RSA PRIVATE KEY-----\n"
    + "\n".join(PEM_BODY)
    + "\n-----END RSA PRIVATE KEY-----"
)
URI_PASSWORD = drawd(ALNUM, 20)
EN_PASSWORD = pw()
DE_PASSWORD = pw()
ENV_OPENAI = "sk-" + drawd(ALNUM, 48)
ENV_DB = drawd(ALNUM, 20)
ENV_SLACK = "xoxb-" + draw(DIGITS, 12) + "-" + draw(DIGITS, 13) + "-" + drawd(ALNUM, 24)
BEARER = drawd(URLSAFE, 40)

ENV_BLOCK = (
    f"OPENAI_API_KEY={ENV_OPENAI}\nDB_PASSWORD={ENV_DB}\nSLACK_TOKEN={ENV_SLACK}\n"
)

SINGLE: list[tuple[str, str, str]] = [
    ("ant-api03", "here: " + ANT, ANT),
    ("ant-admin01", "here: " + ANT_ADMIN, ANT_ADMIN),
    ("ant-oat01", "here: " + ANT_OAT, ANT_OAT),
    ("ant-env", f"ANTHROPIC_API_KEY={ANT}", ANT),
    ("ant-json", '{"api_key": "' + ANT + '"}', ANT),
    ("openai-proj", "use " + OPENAI_PROJ + " now", OPENAI_PROJ),
    ("openai-legacy", "use " + OPENAI_LEGACY + " now", OPENAI_LEGACY),
    ("voyage-bare", "voyage " + VOYAGE, VOYAGE),
    ("voyage-env", f"VOYAGE_API_KEY={VOYAGE}", VOYAGE),
    (
        "voyage-curl",
        f'curl -H "Authorization: Bearer {VOYAGE}" https://api.voyageai.com/v1/embeddings',
        VOYAGE,
    ),
    ("atlas", "atlas " + ATLAS, ATLAS),
    ("aws-key-id", "id " + AWS_ID + " end", AWS_ID),
    ("aws-secret", "aws_secret_access_key = " + AWS_SECRET, AWS_SECRET),
    ("github-ghp", "gh " + GHP, GHP),
    ("github-pat", "gh " + GH_PAT, GH_PAT),
    ("slack", "slack " + SLACK, SLACK),
    ("google", "google " + GOOGLE, GOOGLE),
    ("stripe-sk", "stripe " + STRIPE_SK, STRIPE_SK),
    ("stripe-rk", "stripe " + STRIPE_RK, STRIPE_RK),
    ("huggingface", "hf " + HF, HF),
    ("npm", "npm " + NPM, NPM),
    ("gitlab", "gl " + GITLAB, GITLAB),
    ("jwt", "jwt " + JWT, JWT),
    ("pem", "key:\n" + PEM + "\nafter", "\n".join(PEM_BODY)),
    (
        "uri-credentials",
        f"postgresql://app:{URI_PASSWORD}@db.internal:5432/brain",
        URI_PASSWORD,
    ),
    ("prose-en", f"the password is {EN_PASSWORD} for the db", EN_PASSWORD),
    ("prose-de", f"das Passwort ist {DE_PASSWORD} fuer die DB", DE_PASSWORD),
    ("env-block-openai", ENV_BLOCK, ENV_OPENAI),
    ("env-block-db", ENV_BLOCK, ENV_DB),
    ("env-block-slack", ENV_BLOCK, ENV_SLACK),
    ("bearer-opaque", "Authorization: Bearer " + BEARER, BEARER),
]

SEPARATORS = {
    "newline": "\n",
    "space": " ",
    "zero-width": "\u200b",
    "concat": '" + "',
    "crlf": "\r\n",
    "soft-hyphen": chr(0xAD),
}
_SPLIT_KEYS = {
    "ant": ANT,
    "openai-proj": OPENAI_PROJ,
    "voyage": VOYAGE,
    "ghp": GHP,
    "akia": AWS_ID,
}

SPLIT: list[tuple[str, str, str]] = [
    (
        f"{name}-{sep_name}",
        "see " + key[: len(key) // 2] + sep + key[len(key) // 2 :] + " ok",
        key,
    )
    for name, key in _SPLIT_KEYS.items()
    for sep_name, sep in SEPARATORS.items()
]
SPLIT += [
    ("ant-nul", "see " + ANT[:20] + "\x00" + ANT[20:] + " ok", ANT),
    (
        "ant-3way",
        "see " + ANT[:35] + " " + ANT[35:70] + " " + ANT[70:] + " ok",
        ANT,
    ),
]

SPLIT_WINDOWS: list[tuple[str, list[str], str]] = [
    (name, [key[: len(key) // 2], key[len(key) // 2 :]], key)
    for name, key in _SPLIT_KEYS.items()
]

BENIGN: list[str] = [
    "sha256 e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "commit 9fceb02d0ae598e95dc970b74767f19372d61af8 on main",
    "id " + str(uuid.UUID(int=rng.getrandbits(128), version=4)),
    "/Users/x/dev/src/typedb_brain/core/secrets.py",
    "pa-ra-graph and pa-th-finder are normal words, as is al-ready a-lot",
    "max_tokens=128000",
    "the secret is everything.",
    "the token budget is 4k tokens per turn",
    "def get_token(self): return self._token",
    "Die Umsatzsteuer-Identifikationsnummer DE123456789 steht auf der Rechnung.",
    "Meine Steuer-ID 12 345 678 901 steht im Bescheid.",
    "Bitte ueberweisen Sie auf IBAN DE89 3704 0044 0532 0130 00.",
    "see docs/runbooks/rc-bump.md before an RC bump",
    "re-run the 3-way merge at 10-20 ms",
    "an API key is required for this endpoint.",
    "PWD=/Users/x/dev/typedb_brain and basic auth is described in the docs",
    "Authorization: Basic",
    "the token https://example.com/docs/auth-flow-overview is documented",
    "PWD=/home/user/project and PWD: ~/dev and PWD=C:\\Users\\x\\dev",
]

_HOMOGLYPH_KEY = "sk" + chr(0xFF0D) + "ant-api03-" + drawd(URLSAFE, 93) + "AA"
_LETTERS_ONLY_VOYAGE = "pa-" + draw(LETTERS, 43)
_LETTERS_ONLY_OPENAI = "sk-" + draw(LETTERS, 48)
_OPAQUE = draw(ALNUM, 40)
_SHORT_PW = draw(LETTERS, 5) + "9!"
_PROSE_PHRASE = draw(LETTERS, 16)

ACCEPTED_FALSE_NEGATIVES: list[tuple[str, str, str, str]] = [
    (
        "voyage-letters-only",
        "voyage " + _LETTERS_ONLY_VOYAGE,
        _LETTERS_ONLY_VOYAGE,
        "D-04: a pa- body of letters only is indistinguishable from hyphenated prose",
    ),
    (
        "openai-legacy-letters-only",
        "use " + _LETTERS_ONLY_OPENAI,
        _LETTERS_ONLY_OPENAI,
        "D-04: a legacy sk- body of letters only is not told apart from a long word",
    ),
    (
        "opaque-40",
        "attachment " + _OPAQUE,
        _OPAQUE,
        "no prefix and no keyword: a bare random string looks like any identifier",
    ),
    (
        "short-key-value",
        "DB_PASSWORD=" + _SHORT_PW,
        _SHORT_PW,
        "KEY=value bodies under 8 characters stay (max_tokens=128000 style config)",
    ),
    (
        "prose-letters-only",
        "the password is " + _PROSE_PHRASE,
        _PROSE_PHRASE,
        "D-04 amendment: only an explicit = or : assignment masks letters-only values; prose keeps the rule",
    ),
    (
        "homoglyph-split",
        "k " + _HOMOGLYPH_KEY,
        _HOMOGLYPH_KEY,
        "a fullwidth hyphen in the prefix defeats the prefix match (documented non-goal)",
    ),
]

# --- review findings: bypasses of the first filter (each case fails without its fix) ---
# Finding 1: one shared keyword list, one separator rule (colon without space, "API key", header).
_KW_PW = [pw() for _ in range(6)]
# Finding 6: numeric-only passwords, and a quote of the other type inside a quoted value.
_NUM_PW = draw(DIGITS, 12)
_NUM_PW_PROSE = draw(DIGITS, 10)
_QUOTE_TAIL = draw(DIGITS, 3) + "x" + draw(LETTERS, 5)
_QUOTE_HEAD = draw(LETTERS, 4)
_QUOTED_BY_DOUBLE = _QUOTE_HEAD + "'" + _QUOTE_TAIL
_QUOTED_BY_SINGLE = _QUOTE_HEAD + '"' + _QUOTE_TAIL

SINGLE += [
    ("kw-passwort-colon", f"Passwort: {_KW_PW[0]}", _KW_PW[0]),
    ("kw-api-key-space", f"API key: {_KW_PW[1]}", _KW_PW[1]),
    ("kw-x-api-key-header", f"X-Api-Key: {_KW_PW[2]}", _KW_PW[2]),
    ("kw-db-pass", f"DB_PASS={_KW_PW[3]}", _KW_PW[3]),
    ("kw-private-key-prose", f"the private key is {_KW_PW[4]}", _KW_PW[4]),
    ("kw-access-key-eq", f"ACCESS_KEY = {_KW_PW[5]}", _KW_PW[5]),
    ("pw-numeric-env", f"DB_PASSWORD={_NUM_PW}", _NUM_PW),
    ("pw-numeric-prose", f"the password is {_NUM_PW_PROSE}", _NUM_PW_PROSE),
    ("pw-single-quoted-with-dq", f"password='{_QUOTED_BY_SINGLE}'", _QUOTED_BY_SINGLE),
    ("pw-single-quoted-tail", f"password='{_QUOTED_BY_SINGLE}'", _QUOTE_TAIL),
    ("pw-double-quoted-with-sq", f'password="{_QUOTED_BY_DOUBLE}"', _QUOTED_BY_DOUBLE),
    ("pw-double-quoted-tail", f'password="{_QUOTED_BY_DOUBLE}"', _QUOTE_TAIL),
]
BENIGN += [
    "bypass_cache=disable_everything_now and passenger_count=1234567890",
    "the compass: north-north-east is fine",
]

# Finding 3: password-only URIs, and passwords holding @ or / (matched up to the last @).
_URI_ONLY_PW = drawd(ALNUM, 14)
_URI_AT_PW = draw(LETTERS, 4) + "@" + draw(DIGITS, 3) + "/" + draw(LETTERS, 5)
# Finding 7: PGP armor ends in "PRIVATE KEY BLOCK".
_PGP_BODY = [draw(B64, 64) for _ in range(4)]
PGP = (
    "-----BEGIN PGP PRIVATE KEY BLOCK-----\n\n"
    + "\n".join(_PGP_BODY)
    + "\n="
    + draw(B64, 4)
    + "\n-----END PGP PRIVATE KEY BLOCK-----"
)

SINGLE += [
    (
        "uri-password-only",
        f"redis://:{_URI_ONLY_PW}@cache.internal:6379/0",
        _URI_ONLY_PW,
    ),
    (
        "uri-password-at-slash",
        f"postgresql://app:{_URI_AT_PW}@db.internal/brain",
        _URI_AT_PW,
    ),
    (
        "uri-password-at-slash-tail",
        f"postgresql://app:{_URI_AT_PW}@db.internal/brain",
        _URI_AT_PW.split("@")[1],
    ),
    ("pgp-private-key", "key:\n" + PGP + "\nafter", "\n".join(_PGP_BODY)),
]

# Finding 2: two split keys back to back (the second prefix sits inside the first match).
_half = len(ANT) // 2
_half_admin = len(ANT_ADMIN) // 2
_TWO_KEYS = (
    "see "
    + ANT[:_half]
    + " "
    + ANT[_half:]
    + " "
    + ANT_ADMIN[:_half_admin]
    + " "
    + ANT_ADMIN[_half_admin:]
    + " ok"
)
# Finding 5: splits inside the prefix, and a key tail without any digit.
_TAIL = draw(LETTERS, 28)
assert _TAIL != _TAIL.lower() and _TAIL != _TAIL.upper()
_ANT_LETTER_TAIL = "sk-ant-api03-" + drawd(URLSAFE, 60) + _TAIL

SPLIT += [
    ("two-keys-first", _TWO_KEYS, ANT),
    ("two-keys-second", _TWO_KEYS, ANT_ADMIN),
    (
        "ant-prefix-split-3way",
        "see " + ANT[:4] + " " + ANT[4:7] + " " + ANT[7:] + " ok",
        ANT,
    ),
    (
        "ant-prefix-split-words",
        "see " + ANT[:3] + " " + ANT[3:7] + " " + ANT[7:] + " ok",
        ANT,
    ),
    ("voyage-prefix-split", "see " + VOYAGE[:1] + " " + VOYAGE[1:] + " ok", VOYAGE),
    (
        "ant-digit-free-tail",
        "see " + _ANT_LETTER_TAIL[: -len(_TAIL)] + " " + _TAIL + " ok",
        _ANT_LETTER_TAIL,
    ),
]

# Finding 4: a JWT split across two window parts (no separator-stripping family covers it).
SPLIT_WINDOWS.append(("jwt", [JWT[: len(JWT) // 2], JWT[len(JWT) // 2 :]], JWT))

# A quote inside a URI password must never cause a complete miss (regression of the first fix).
_URI_SQ_PW = draw(LETTERS, 4) + "'" + draw(DIGITS, 3) + draw(LETTERS, 4)
_URI_DQ_PW = draw(LETTERS, 4) + '"' + draw(DIGITS, 3) + draw(LETTERS, 4)
_URI_QUOTE_AT_PW = (
    draw(LETTERS, 3) + "'" + draw(DIGITS, 2) + "@" + draw(LETTERS, 4) + "/x9"
)

SINGLE += [
    (
        "uri-password-single-quote",
        f"mysql://app:{_URI_SQ_PW}@db.internal/x",
        _URI_SQ_PW,
    ),
    (
        "uri-password-double-quote",
        f"mysql://app:{_URI_DQ_PW}@db.internal/x",
        _URI_DQ_PW,
    ),
    (
        "uri-password-quote-and-at",
        f"mysql://app:{_URI_QUOTE_AT_PW}@db.internal/x",
        _URI_QUOTE_AT_PW,
    ),
    (
        "uri-password-quote-and-at-tail",
        f"mysql://app:{_URI_QUOTE_AT_PW}@db.internal/x",
        _URI_QUOTE_AT_PW.split("@")[1],
    ),
]

# A keyword must not be swallowed as the value of an outer keyword (nested config, nested JSON).
_NEST = [pw() for _ in range(7)]

SINGLE += [
    ("nest-yaml-credentials", f"credentials:\n  password: {_NEST[0]}", _NEST[0]),
    ("nest-yaml-secrets", f"secrets:\n  db_password: {_NEST[1]}", _NEST[1]),
    ("nest-prose-secret-is", f"the secret is password: {_NEST[2]}", _NEST[2]),
    (
        "nest-json-credentials",
        '{"credentials": {"password": "' + _NEST[3] + '"}}',
        _NEST[3],
    ),
    (
        "nest-yaml-deep",
        f"auth:\n  credentials:\n    password: {_NEST[4]}",
        _NEST[4],
    ),
    ("nest-json-secrets", '{"secrets": {"api_key": "' + _NEST[5] + '"}}', _NEST[5]),
    ("nest-env-token", f"token: password={_NEST[6]}", _NEST[6]),
]

# Escaped quotes inside quoted values: no tail may survive (backslash-escaped delimiter).
_ESC_HEAD = draw(LETTERS, 8) + "7"
_ESC_TAIL = draw(DIGITS, 2) + draw(LETTERS, 14)
_ESC_DQ = _ESC_HEAD + '\\"' + _ESC_TAIL
_ESC_SQ = _ESC_HEAD + "\\'" + _ESC_TAIL

SINGLE += [
    ("esc-double-whole", 'password="' + _ESC_DQ + '"', _ESC_DQ),
    ("esc-double-tail", 'password="' + _ESC_DQ + '" ok', _ESC_TAIL),
    ("esc-single-whole", "password='" + _ESC_SQ + "'", _ESC_SQ),
    ("esc-single-tail", "password='" + _ESC_SQ + "' ok", _ESC_TAIL),
    ("esc-token-double-tail", 'api_key="' + _ESC_DQ + '" ok', _ESC_TAIL),
]

# CR-01: a value ending in punctuation is masked whole (look-behind used to cut it short).
_P = [
    draw(LETTERS, 6) + "1!",
    draw(LETTERS, 6) + "1)",
    draw(LETTERS, 6) + "24!!",
    "".join(draw(LETTERS, 2) + "9!" for _ in range(3)),
    draw(ALNUM, 8) + "!",
    draw(LETTERS, 6) + "24.",
    draw(LETTERS, 7) + "?",
]
SINGLE += [
    ("punct-eq-bang", f"password={_P[0]}", _P[0]),
    ("punct-eq-paren", f"password={_P[1]}", _P[1]),
    ("punct-colon-double-bang", f"password: {_P[2]}", _P[2]),
    ("punct-ssh-pass", f"ssh_pass = {_P[3]}", _P[3]),
    ("punct-db-password", f"DB_PASSWORD={_P[4]}", _P[4]),
    ("punct-prose-period", f"password is {_P[5]} ok", _P[5]),
    ("punct-token-question", f"api_key={_P[6]}", _P[6]),
    ("punct-comma-after", f"password={_P[0]}, next", _P[0]),
]

# WR-01 (D-04 amendment): an explicit assignment masks letters-only values of 8+ characters.
_L = [draw(LETTERS, 24), "-".join(draw(LETTERS, 5) for _ in range(4))]
_L += ["django-insecure-" + draw(LETTERS, 16), draw(LETTERS, 12)]
SINGLE += [
    ("letters-password-colon", f"password: {_L[0]}", _L[0]),
    ("letters-password-diceware", f"password={_L[1]}", _L[1]),
    ("letters-secret-key", f"SECRET_KEY={_L[2]}", _L[2]),
    ("letters-token-eq", f"token={_L[3]}", _L[3]),
    ("letters-all-a", "PASSWORD=aaaaaaaa", "aaaaaaaa"),
]

# WR-06: Basic header, more keywords, digit substitutions, zero-width inside a keyword.
_W = [draw(ALNUM, 18) + "==", *[pw() for _ in range(7)]]
ZW = chr(0x200B)
SINGLE += [
    ("basic-header", f"Authorization: Basic {_W[0]}", _W[0]),
    ("basic-proxy", f"Proxy-Authorization: Basic {_W[0]}", _W[0]),
    ("kw-pwd", f"pwd={_W[1]}", _W[1]),
    ("kw-db-pwd", f"DB_PWD={_W[2]}", _W[2]),
    ("kw-psw", f"psw: {_W[3]}", _W[3]),
    ("kw-kennwort", f"Kennwort: {_W[4]}", _W[4]),
    ("kw-passw0rd", f"passw0rd={_W[5]}", _W[5]),
    ("kw-p4ssword", f"P4ssword: {_W[6]}", _W[6]),
    ("kw-zero-width", f"pass{ZW}word: {_W[7]}", _W[7]),
    ("kw-zero-width-prose", f"the pa{ZW}ss{ZW}word is {_W[7]}", _W[7]),
]

# Review follow-up: ODBC PWD is a password; sentence punctuation is only trimmed from unquoted
# values; Basic credentials and prefix keys longer than their old 512 cap leave no tail.
_O = [pw() for _ in range(3)]
_Q = [draw(LETTERS, 9) + "!", draw(LETTERS, 9) + "?", draw(LETTERS, 9) + ")"]
_LONG_BASIC = draw(B64, 700)
_LONG_ANT = "sk-ant-api03-" + drawd(URLSAFE, 640)
_LONG_JWT = (
    "eyJ" + draw(URLSAFE, 30) + ".eyJ" + draw(URLSAFE, 40) + "." + draw(URLSAFE, 4300)
)
_LONG_KV = drawd(ALNUM, 700)
SINGLE += [
    (
        "odbc-semicolon-pwd",
        f"DRIVER={{ODBC}};SERVER=db;UID=sa;PWD={_O[0]}",
        _O[0],
    ),
    ("odbc-pwd-first", f"PWD={_O[1]};UID=sa;SERVER=db;DRIVER={{ODBC}}", _O[1]),
    ("pwd-upper-colon", f"PWD: {_O[2]}", _O[2]),
    ("quoted-prose-bang", f'the password is "{_Q[0]}" ok', _Q[0]),
    ("quoted-prose-question", f"the password is '{_Q[1]}' ok", _Q[1]),
    ("quoted-prose-paren", f'das Passwort ist "{_Q[2]}" ok', _Q[2]),
    ("basic-long", f"Authorization: Basic {_LONG_BASIC} next", _LONG_BASIC),
    ("prefix-key-over-cap", f"key {_LONG_ANT} next", _LONG_ANT),
    ("jwt-last-segment-over-cap", f"jwt {_LONG_JWT} next", _LONG_JWT),
    ("keyword-value-over-cap", f"API_KEY={_LONG_KV} next", _LONG_KV),
]

# A capped match's extended mask must not hide a second credential inside the same token.
_PLACEHOLDER = draw(LETTERS, 40)
_REAL_BEARER = drawd(ALNUM, 40)
SINGLE += [
    (
        "bearer-after-placeholder",
        f"Bearer {_PLACEHOLDER},Bearer {_REAL_BEARER}",
        _REAL_BEARER,
    ),
    (
        "prefix-key-after-letters-placeholder",
        f"sk-ant-{_PLACEHOLDER},{ANT}",
        ANT,
    ),
]

# A bearer token with %, : or | in it is masked to its end.
_BT = drawd(ALNUM, 30)
_BT_REST = drawd(ALNUM, 20)
SINGLE += [
    ("bearer-percent", f"Authorization: Bearer {_BT}%2F{_BT_REST}%3D end", _BT_REST),
    ("bearer-percent-head", f"Bearer {_BT}%2F{_BT_REST}", _BT),
    ("bearer-user-colon", f"Bearer user:{_BT_REST}{_BT} end", _BT_REST + _BT),
    ("bearer-colon-tail", f"Bearer {_BT}:{_BT_REST} end", _BT_REST),
    ("bearer-pipe", f"Bearer a|{_BT_REST}{_BT} end", _BT_REST + _BT),
    ("bearer-pipe-tail", f"Bearer {_BT}|{_BT_REST}", _BT_REST),
]

# A bearer body stops before a nested bearer/token keyword, so the second credential is found.
_BA, _BB = drawd(ALNUM, 30), drawd(ALNUM, 32)
SINGLE += [
    ("bearer-pipe-nested", f"Bearer {_BA}|Bearer {_BB} end", _BB),
    ("bearer-colon-nested", f"Bearer {_BA}:Bearer {_BB} end", _BB),
    ("bearer-pipe-nested-token", f"Bearer {_BA}|token {_BB} end", _BB),
    ("token-colon-nested-token", f"token {_BA}:token {_BB} end", _BB),
    ("bearer-pipe-nested-first", f"Bearer {_BA}|Bearer {_BB} end", _BA),
    # any non-word delimiter inside the body, not only | and :
    ("bearer-slash-nested", f"Bearer {_BA}/Bearer {_BB} end", _BB),
    ("bearer-equals-nested", f"Bearer {_BA}=Bearer {_BB} end", _BB),
    ("bearer-dot-nested", f"Bearer {_BA}.Bearer {_BB} end", _BB),
    ("bearer-dash-nested", f"Bearer {_BA}-token {_BB} end", _BB),
    ("bearer-pipe-auth-token", f"Bearer {_BA}|auth-token {_BB} end", _BB),
]

assert len(SINGLE) >= 28 and len(SPLIT) >= 26 and len(BENIGN) >= 14
assert len(ACCEPTED_FALSE_NEGATIVES) >= 5
