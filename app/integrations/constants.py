"""Numbers of the raider.io integration that are decisions of the code."""

# The longest wait for one answer of raider.io.
REQUEST_TIMEOUT_SECONDS = 30

# What raider.io writes in a 403 answer when the owner hides the character ("Profile is private").
# Compared in lower case, as a prefix: any other 403 is not a private profile.
PRIVATE_PROFILE_MESSAGE = "profile is private"
