"""Seeded fake credentials in real provider formats, for the secret-filter tests.

Nothing here is a literal key: every value is drawn from a fixed-seed generator at import time.
"""

import random

rng = random.Random(20261214)

URLSAFE = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
ALNUM = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
DIGITS = "0123456789"
B32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
B64 = ALNUM + "/+"


def draw(alphabet: str, n: int) -> str:
    return "".join(rng.choice(alphabet) for _ in range(n))


def draw_with_digit(alphabet: str, n: int) -> str:
    """A body that holds at least one digit (the D-04 rule counts digit bodies as credentials)."""
    while True:
        s = draw(alphabet, n)
        if any(c in DIGITS for c in s):
            return s


def leaked(out: str, secret: str) -> bool:
    """True when the whole secret, or any 16-character window of it (step 4), survives in out."""
    return secret in out or any(
        secret[i : i + 16] in out for i in range(0, max(1, len(secret) - 15), 4)
    )


ANT = "sk-ant-api03-" + draw_with_digit(URLSAFE, 93) + "AA"
