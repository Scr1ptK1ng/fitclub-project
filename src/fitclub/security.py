"""Сұрау, сессия және байланыс деректерін қорғау."""
import re
from functools import wraps

from flask import abort, redirect, session, url_for
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_wtf.csrf import CSRFProtect

csrf = CSRFProtect()
limiter = Limiter(key_func=get_remote_address)


def normalize_contact(value):
    value = value.strip().lower()
    if "@" in value:
        return value
    digits = re.sub(r"\D", "", value)
    if len(digits) == 11 and digits[0] in "78":
        return "+7" + digits[1:]
    return value


def roles_required(*roles):
    def decorate(view):
        @wraps(view)
        def guarded(*args, **kwargs):
            if not session.get("user_id"):
                return redirect(url_for("web.login"))
            if session.get("role") not in roles:
                abort(403)
            return view(*args, **kwargs)
        return guarded
    return decorate
