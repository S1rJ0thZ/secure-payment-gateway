"""Shared server-side password policy for account credentials."""


MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def validate_password(password: str, *, field_name: str = "Password") -> str | None:
    """Return a user-facing policy error, or ``None`` when valid."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"{field_name} must be at least {MIN_PASSWORD_LENGTH} characters long."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"{field_name} must be {MAX_PASSWORD_LENGTH} characters or fewer."
    if not any(character.isupper() for character in password):
        return f"{field_name} must include at least one uppercase letter."
    if not any(character.isdigit() for character in password):
        return f"{field_name} must include at least one digit."
    if not any(
        not character.isalnum() and not character.isspace()
        for character in password
    ):
        return f"{field_name} must include at least one special character."
    return None
