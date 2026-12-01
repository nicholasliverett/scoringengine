"""Stage SSH/scoring key files into the worker container with strict permissions."""

import os
import shutil

from scoring_engine.logger import logger

DEFAULT_SOURCE_DIR = "/run/scoringengine-keys"
DEFAULT_DEST_DIR = "/etc/scoringengine/keys"


def install_scoring_keys(source_dir=DEFAULT_SOURCE_DIR, dest_dir=DEFAULT_DEST_DIR):
    """Copy key files from a read-only mount into ``dest_dir`` with 0600/0644 modes.

    OpenSSH ignores private keys whose permissions are wider than 0600 or that
    cannot be read by the ``engine`` user. Copying from a read-only bind mount
    into an ``engine``-owned directory guarantees OpenSSH accepts the key.
    """
    if not os.path.isdir(source_dir):
        return []

    os.makedirs(dest_dir, mode=0o700, exist_ok=True)
    installed = []
    for name in sorted(os.listdir(source_dir)):
        src = os.path.join(source_dir, name)
        if not os.path.isfile(src):
            continue
        dst = os.path.join(dest_dir, name)
        mode = 0o644 if name.endswith(".pub") else 0o600
        try:
            shutil.copyfile(src, dst)
            os.chmod(dst, mode)
            installed.append(dst)
        except OSError as exc:
            logger.warning("Failed to install scoring key %s -> %s: %s", src, dst, exc)

    if installed:
        logger.info("Installed %d scoring key(s) in %s", len(installed), dest_dir)
    return installed
