"""local-verdict: decide whether a class of tasks can go to a local model on this machine."""

from importlib.metadata import PackageNotFoundError, version

APP = "local-verdict"

try:
    __version__ = version(APP)
except PackageNotFoundError:  # running from a source tree without install
    __version__ = "0.0.0"
