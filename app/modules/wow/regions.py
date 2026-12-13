"""Game regions we store data for."""

from enum import StrEnum


class Region(StrEnum):
    EU = "eu"
    US = "us"


class UnsupportedRegionError(Exception):
    """The region is not one of those we store."""


def parse_region(value: str) -> Region:
    """Turn user input ("EU ", "us") into a Region, or raise UnsupportedRegionError."""
    try:
        return Region(value.strip().lower())
    except ValueError as error:
        allowed = ", ".join(region.value for region in Region)
        raise UnsupportedRegionError(
            f"unknown region {value!r}, expected one of: {allowed}"
        ) from error
