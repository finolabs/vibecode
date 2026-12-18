"""Account handlers, sharing one validation of each field."""

import re

USERNAME = re.compile(r"[a-z0-9_]{3,20}")
EMAIL_MAX = 254


def _username_error(username):
    if not isinstance(username, str) or not USERNAME.fullmatch(username):
        return 400, {"error": "invalid username"}
    return None


def _email_error(email):
    if not isinstance(email, str) or "@" not in email or len(email) > EMAIL_MAX:
        return 400, {"error": "invalid email"}
    return None


def create_account(payload):
    username, email = payload.get("username"), payload.get("email")
    error = _username_error(username) or _email_error(email)
    if error:
        return error
    return 201, {"username": username, "email": email}


def rename_account(payload):
    username = payload.get("username")
    if isinstance(username, str):
        username = username.strip()
    error = _username_error(username)
    if error:
        return error
    return 200, {"username": username}


def invite_account(payload):
    username, email = payload.get("username"), payload.get("email")
    error = _email_error(email) or _username_error(username)
    if error:
        return error
    return 202, {"username": username, "email": email.lower()}
