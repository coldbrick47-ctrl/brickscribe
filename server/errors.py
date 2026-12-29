"""Shared error type for expected, user-facing failures."""


class AppError(Exception):
    """An error with a stable code, a friendly message, and an HTTP status."""

    def __init__(self, code: str, message: str, status: int = 502):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
