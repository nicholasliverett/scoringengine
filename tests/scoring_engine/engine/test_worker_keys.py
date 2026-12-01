"""Tests for staging worker SSH/scoring keys."""

import os
from unittest import mock

from scoring_engine.engine.worker_keys import install_scoring_keys


def test_install_scoring_keys_missing_source_returns_empty(tmp_path):
    missing = tmp_path / "does-not-exist"
    dest = tmp_path / "dest"
    assert install_scoring_keys(str(missing), str(dest)) == []
    assert not dest.exists()


def test_install_scoring_keys_copies_files_and_sets_modes(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    (source / "subdir").mkdir()
    (source / "redteam_ed25519").write_text("PRIVATE-KEY")
    (source / "redteam_ed25519.pub").write_text("PUBLIC-KEY")

    dest = tmp_path / "dest"
    with mock.patch("scoring_engine.engine.worker_keys.os.chmod") as mock_chmod:
        installed = install_scoring_keys(str(source), str(dest))

    priv_dst = str(dest / "redteam_ed25519")
    pub_dst = str(dest / "redteam_ed25519.pub")
    assert installed == [priv_dst, pub_dst]
    assert (dest / "redteam_ed25519").read_text() == "PRIVATE-KEY"
    assert (dest / "redteam_ed25519.pub").read_text() == "PUBLIC-KEY"
    assert mock_chmod.call_args_list == [
        mock.call(priv_dst, 0o600),
        mock.call(pub_dst, 0o644),
    ]


def test_install_scoring_keys_skips_unreadable_files(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    (source / "redteam_ed25519").write_text("PRIVATE-KEY")
    dest = tmp_path / "dest"

    with mock.patch("scoring_engine.engine.worker_keys.shutil.copyfile", side_effect=PermissionError("denied")):
        installed = install_scoring_keys(str(source), str(dest))

    assert installed == []
    assert not os.path.exists(dest / "redteam_ed25519")
