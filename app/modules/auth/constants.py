"""Constants of the auth module that are decisions of the code, not of the deployment."""

from enum import StrEnum

# The header that carries the API key.
API_KEY_HEADER = "X-API-Key"

# A key is KEY_PREFIX + KEY_RANDOM_BYTES random bytes (256 bits, url-safe base64).
KEY_PREFIX = "ah_"
KEY_RANDOM_BYTES = 32
# The first characters of a key are stored in clear text, to tell keys apart (`api_keys.prefix`).
VISIBLE_LENGTH = 11

# A one-time login code of the web chat: LOGIN_CODE_RANDOM_BYTES random bytes (128 bits, 22
# url-safe base64 characters), valid for LOGIN_CODE_TTL_MINUTES.
LOGIN_CODE_RANDOM_BYTES = 16
LOGIN_CODE_TTL_MINUTES = 10

# A web session: SESSION_TOKEN_RANDOM_BYTES random bytes, valid for SESSION_TTL_DAYS.
SESSION_TOKEN_RANDOM_BYTES = 32
SESSION_TTL_DAYS = 30

# Lengths of the columns.
USER_NAME_MAX_LENGTH = 50
KEY_PREFIX_MAX_LENGTH = 16
KEY_HASH_LENGTH = 64  # SHA-256 as hex (keys, login codes and session tokens)


class IdentityProvider(StrEnum):
    """A messenger whose accounts write to the assistant through its bot."""

    TELEGRAM = "telegram"
    DISCORD = "discord"


# A user created by a bot is named "<provider>:<external_id>". People cannot take such a name.
IDENTITY_NAME_SEPARATOR = ":"
PROVIDER_MAX_LENGTH = 16
EXTERNAL_ID_MAX_LENGTH = 20  # Telegram ids and Discord snowflakes are 64-bit numbers
DISPLAY_NAME_MAX_LENGTH = 100
