"""Exceptions for GridNet."""


class GridNetError(Exception):
    """Generic GridNet exception."""


class GridNetConnectionError(GridNetError):
    """GridNet connection exception."""


class GridNetAuthenticationError(GridNetError):
    """The device requires LAN authentication."""


class GridNetAPIError(GridNetError):
    """The device returned an HTTP error or a failed API status."""


class GridNetUnsupportedEndpointError(GridNetAPIError):
    """The device does not support the requested path or method."""


class GridNetUnavailableError(GridNetAPIError):
    """The device cannot currently provide the requested data."""


class GridNetInvalidResponseError(GridNetError):
    """The response cannot be decoded as the expected device data."""
