"""The "ERROR:" lines of yt-dlp turned into a HostError with a short Italian message."""

import re

from .errors import (DOWNLOAD_FAILED, LOGIN_REQUIRED, NO_SPACE, PROBE_FAILED, UNAVAILABLE,
                     UNSUPPORTED_URL, HostError)
from .formats import SINGLE_MEDIA_MESSAGE

# (pattern, code, message). The first matching rule wins; a None code keeps the caller's
# PROBE_FAILED or DOWNLOAD_FAILED. Order matters: "Private video. Sign in if..." must stay
# unavailable, "Requested format is not available" is not a removed video.
_ERROR_RULES = tuple((re.compile(pattern, re.IGNORECASE), code, message) for pattern, code, message in (
    (r"not a bot", LOGIN_REQUIRED, "YouTube chiede di confermare che non sei un bot: riprova più tardi."),
    (r"confirm your age|age-restricted", LOGIN_REQUIRED, "Video con limite d'età: YouTube richiede l'accesso."),
    (r"\[instagram\S*\].*(?:log(?:ged)?[ -]?in|cookies|registered users)", LOGIN_REQUIRED,
     "Instagram richiede l'accesso: accedi a Instagram nel browser e scegli «Consenti accesso» in Nagare."),
    (r"private video|video is private", UNAVAILABLE, "Video privato."),
    (r"members-only", UNAVAILABLE, "Video riservato ai membri del canale."),
    (r"available in your country|geo restriction", UNAVAILABLE, "Contenuto non disponibile nel tuo paese."),
    (r"live event will begin|premieres in", UNAVAILABLE, "La diretta non è ancora iniziata."),
    (r"drm protected", UNAVAILABLE, "Contenuto protetto da DRM."),
    (r"no video in this post|no video formats found", UNAVAILABLE, "Qui non c'è nessun video da scaricare."),
    (r"requested format is not available", None, "Nessun formato scaricabile: aggiorna yt-dlp e riprova."),
    (r"try again later|http error 429", None, "Troppe richieste: riprova più tardi."),
    (r"video (?:is )?unavailable|is not available|has been removed|has been terminated", UNAVAILABLE,
     "Contenuto rimosso o non disponibile."),
    (r"unsupported url", UNSUPPORTED_URL, SINGLE_MEDIA_MESSAGE),
    (r"http error 403", DOWNLOAD_FAILED, "Il server ha rifiutato il download: aggiorna yt-dlp e riprova."),
    (r"no space left on device", NO_SPACE, "Spazio su disco esaurito."),
    (r"unable to download (?:webpage|api)|urlopen error|transporterror|timed out|name resolution"
     r"|network is unreachable|connection (?:refused|reset)", None,
     "Connessione non riuscita: controlla la rete e riprova."),
))
_FALLBACK_MESSAGES = {PROBE_FAILED: "Analisi non riuscita.", DOWNLOAD_FAILED: "Download non riuscito."}


def error_lines(stderr: str) -> str:
    return "\n".join(line for line in stderr.splitlines() if line.startswith("ERROR:"))


def classify_error(stderr: str, code: str) -> HostError:
    """The HostError for a failed run; `code` (PROBE_FAILED or DOWNLOAD_FAILED) unless a rule is more precise."""
    errors = error_lines(stderr)
    for pattern, rule_code, message in _ERROR_RULES:
        if pattern.search(errors):
            return HostError(rule_code or code, message)
    return HostError(code, _FALLBACK_MESSAGES[code])
