"""Errors shared by every module, with the codes of docs/PROTOCOL.md."""

# Codes the host may report (mirrors ERROR in extension/shared/protocol.js).
TIMEOUT = "TIMEOUT"
BAD_REQUEST = "BAD_REQUEST"
UNSUPPORTED_URL = "UNSUPPORTED_URL"
TOOL_MISSING = "TOOL_MISSING"
LOGIN_REQUIRED = "LOGIN_REQUIRED"
UNAVAILABLE = "UNAVAILABLE"
PROBE_FAILED = "PROBE_FAILED"
DOWNLOAD_FAILED = "DOWNLOAD_FAILED"
CONVERT_FAILED = "CONVERT_FAILED"
UPLOAD_INVALID = "UPLOAD_INVALID"
TOO_LARGE = "TOO_LARGE"
NO_SPACE = "NO_SPACE"
NOT_FOUND = "NOT_FOUND"
UNSUPPORTED = "UNSUPPORTED"
POUNDSAD_CLOSED = "POUNDSAD_CLOSED"
POUNDSAD_REFUSED = "POUNDSAD_REFUSED"
INTERNAL = "INTERNAL"

# Shown for bugs and other unexpected failures; the details go to the log only.
INTERNAL_MESSAGE = "Si è verificato un errore imprevisto."
# The same for a send to PoundSad, which never fails its job.
POUNDSAD_UNEXPECTED_MESSAGE = "Invio a PoundSad non riuscito per un errore imprevisto."


class HostError(Exception):
    """An expected failure, reported to the extension as {code, message}."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message  # short Italian sentence, shown to the user


class Cancelled(Exception):
    """Raised inside a job's work once the user has canceled the job."""
