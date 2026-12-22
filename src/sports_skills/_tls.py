"""One TLS context for every request.

Without a context, ``urlopen`` on Python 3.11 and older loads the system's certificates again for each
connection, about 20 ms of processor time. A context is safe to share between threads.
"""

import functools
import ssl


@functools.lru_cache(maxsize=1)
def shared_context():
    """The default, verifying context, built on first use."""
    return ssl.create_default_context()
