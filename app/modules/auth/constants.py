"""Constants of the auth module that are decisions of the code, not of the deployment."""

# The header that carries the API key.
API_KEY_HEADER = "X-API-Key"

# A key is KEY_PREFIX + KEY_RANDOM_BYTES random bytes (256 bits, url-safe base64).
KEY_PREFIX = "ah_"
KEY_RANDOM_BYTES = 32
# The first characters of a key are stored in clear text, to tell keys apart (`api_keys.prefix`).
VISIBLE_LENGTH = 11

# Lengths of the columns.
USER_NAME_MAX_LENGTH = 50
KEY_PREFIX_MAX_LENGTH = 16
KEY_HASH_LENGTH = 64  # SHA-256 as hex
