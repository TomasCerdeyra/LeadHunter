"""Normalization and filtering of email addresses.

Not every address that shows up in a database is useful for prospecting. The
ones from automated systems (noreply@), from unfilled templates (tu@email.com),
and the generic platform ones that reach no actual person have to go.

Nothing is sent from here: this decides whether a text string is a usable
address, and prospecting asks that question when it saves a lead.
"""

import re

# Not the "perfect" RFC 5322 regex — that one is unmanageable and does not
# guarantee the mailbox exists anyway. Discarding the obviously broken is enough.
PATRON_EMAIL = re.compile(r"^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$")

# Mailboxes nobody reads or that bounce by design.
PREFIJOS_AUTOMATICOS = (
    "noreply",
    "no-reply",
    "donotreply",
    "no_reply",
    "mailer-daemon",
    "postmaster",
    "abuse",
    "webmaster@wordpress",
)

# Template leftovers that got saved as if they were the business's email.
EMAILS_DE_EJEMPLO = (
    "tu@email.com",
    "tuemail@ejemplo.com",
    "email@ejemplo.com",
    "ejemplo@ejemplo.com",
    "correo@ejemplo.com",
    "nombre@dominio.com",
    "usuario@dominio.com",
    "test@test.com",
    "example@example.com",
    "info@example.com",
    "sample@email.com",
)

# Domains that belong not to the business but to the platform hosting it.
DOMINIOS_DE_PLATAFORMA = (
    "sentry.io",
    "wixpress.com",
    "wordpress.org",
    "godaddy.com",
    "squarespace.com",
    "facebook.com",
    "instagram.com",
    "sentry.wixpress.com",
)


def normalizar_email(crudo: str | None) -> str | None:
    """Returns the address lowercased and stripped of extras, or None if unusable."""
    if not crudo:
        return None

    texto = crudo.strip().lower()
    texto = texto.removeprefix("mailto:")
    # Formats like "Juan Pérez <juan@gmail.com>"
    if m := re.search(r"<([^>]+)>", texto):
        texto = m.group(1).strip()
    texto = texto.split("?")[0].strip().strip(".,;:")

    if not PATRON_EMAIL.match(texto):
        return None
    return texto


def es_email_util(email: str | None) -> bool:
    """True if that address is worth writing to."""
    normalizado = normalizar_email(email)
    if normalizado is None:
        return False

    usuario, _, dominio = normalizado.partition("@")

    if any(usuario.startswith(p) for p in PREFIJOS_AUTOMATICOS):
        return False
    if normalizado in EMAILS_DE_EJEMPLO:
        return False
    if any(dominio == d or dominio.endswith("." + d) for d in DOMINIOS_DE_PLATAFORMA):
        return False
    # A single-letter address is usually parsing junk.
    return len(usuario) >= 2


def es_dominio_propio(email: str) -> bool:
    """True if the domain belongs to the business and is not a free mailbox.

    Useful for prioritizing: `contacto@gimnasioolimpo.com.ar` is more professional
    and tends to get read more than a personal Gmail. But careful: in real
    Argentine data the vast majority are the owner's Gmail and Hotmail, and those
    convert well precisely because they go straight to the decision maker.
    """
    gratuitos = {
        "gmail.com",
        "hotmail.com",
        "hotmail.com.ar",
        "outlook.com",
        "outlook.com.ar",
        "yahoo.com",
        "yahoo.com.ar",
        "live.com",
        "live.com.ar",
        "icloud.com",
        "aol.com",
        "protonmail.com",
        "fibertel.com.ar",
        "speedy.com.ar",
    }
    return email.partition("@")[2] not in gratuitos
