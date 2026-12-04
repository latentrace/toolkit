"""Where a provider key may travel.

The keyed clients (Aleph, OpenSanctions, OpenCorporates, TypeSafe) take their host from a setting
(ALEPH_HOST, OPENSANCTIONS_BASE_URL, OPENCORPORATES_BASE_URL, TYPESAFE_API_URL), so a command run with one
of those names set wrong would send the real key wherever it points. `route` is the rule every keyed
client applies before a request leaves:

  * the provider's own host, over https on the default port, takes the provider's key;
  * any other host is refused, and so is plain http.

A refusal names the setting and the host, never the key.

The host is read the way the request will be sent. urllib.parse takes the host after the last '@', and
urllib3, which requests sends through, ends it at a backslash, so `https://evil\\@provider` reads as the
provider to one parser and goes to evil through the other. A
URL is refused unless its authority is a plain host and an optional port (ASCII letters, digits, dots and
hyphens: no '@', backslash, percent-encoding, whitespace or bracketed address) and urllib3, where it is
installed, reads the same scheme, host and port.
"""
import re
from urllib.parse import urlparse

AUTHORITY = re.compile(r"[A-Za-z0-9.-]+(:[0-9]+)?")   # a plain host and an optional port, nothing else


class RouteRefused(ValueError):
    """A host the key may not travel to. The message carries no credential."""


def _origin(parsed):
    """(host, port); a port urlparse cannot read becomes -1, which matches nothing, so its own error,
    which quotes the port, never surfaces."""
    try:
        return parsed.hostname, parsed.port
    except ValueError:
        return parsed.hostname, -1


def _transport_origin(url):
    """(scheme, host, port) as urllib3 reads `url`, None where urllib3 is not installed, and a tuple that
    matches nothing where it cannot parse it."""
    try:
        from urllib3.util import parse_url
    except ImportError:
        return None
    try:
        u = parse_url(url)
    except Exception:  # noqa: BLE001 - any parse failure refuses
        return ("", "", -1)
    return (u.scheme or "").lower(), (u.host or "").lower() or None, u.port


def _scrubbed(message, key):
    """`message` with `key` replaced whatever its case, since urlparse lowercases a hostname."""
    return re.sub(re.escape(key), "<key>", message, flags=re.I) if key else message


def route(url, key, *, provider_hosts, setting):
    """`url` when `key` may travel there, else RouteRefused naming `setting` and the host, never the key."""
    url = url or ""
    target = urlparse(url)
    host, port = _origin(target)
    sent = _transport_origin(url) if AUTHORITY.fullmatch(target.netloc) else ("", "", -1)
    if sent is not None and sent != (target.scheme, host, port):
        raise RouteRefused("%s names a URL whose authority is not a plain host and port, or that two parsers "
                           "read differently (a backslash, '@', whitespace, percent-encoding, a bracketed or "
                           "non-ASCII host, or a host the transport reads otherwise)" % setting)
    if target.scheme == "https" and host in provider_hosts and port in (None, 443):
        return url
    raise RouteRefused(_scrubbed("%s names %s, which is not %s over https on the default port"
                                 % (setting, host or "no host", " or ".join(sorted(provider_hosts))), key))
