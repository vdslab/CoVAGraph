"""Git commit and tag metadata recorded in replies and study exports."""

import json

from app.core import app_version
from app.services import study_export, turn_service
from app.services.llm.providers.types import UsageData
from common import models


def test_app_version_reads_env_and_handles_empty(monkeypatch):
    app_version.clear_cache()
    monkeypatch.setenv("APP_GIT_COMMIT", "abc1234")
    monkeypatch.setenv("APP_GIT_TAG", "v1.2.0")
    monkeypatch.setenv("APP_GIT_DESCRIBE", "v1.2.0-0-gabc1234")
    assert app_version.current() == {
        "commit": "abc1234",
        "tag": "v1.2.0",
        "describe": "v1.2.0-0-gabc1234",
    }

    app_version.clear_cache()
    monkeypatch.delenv("APP_GIT_COMMIT", raising=False)
    monkeypatch.delenv("APP_GIT_TAG", raising=False)
    monkeypatch.delenv("APP_GIT_DESCRIBE", raising=False)
    monkeypatch.setattr(app_version, "_find_git_root", lambda: None)
    assert app_version.current() is None
    app_version.clear_cache()


def test_store_reply_and_study_export_include_app_version(db, monkeypatch):
    app_version.clear_cache()
    monkeypatch.setenv("APP_GIT_COMMIT", "a93fbf5")
    monkeypatch.setenv("APP_GIT_TAG", "study-v1")
    monkeypatch.setenv("APP_GIT_DESCRIBE", "study-v1")

    user = models.User(username="ver-user", hashed_password="x")
    net = models.Network(name="TestNet")
    db.add_all([user, net])
    db.flush()
    chat = models.Chat(name="VerChat", user_id=user.id, network_id=net.id)
    db.add(chat)
    db.flush()
    db.add(models.ChatMessage(chat_id=chat.id, role="user", content="hello"))
    db.commit()

    turn_service._store_reply(
        db,
        chat.id,
        "world",
        [],
        UsageData(input_tokens=10, output_tokens=5),
        "google",
        "gemini-test",
    )

    record = study_export.chat_record(db, chat.id)
    expected = {"commit": "a93fbf5", "tag": "study-v1", "describe": "study-v1"}
    assert record["turns"][0]["app_version"] == expected
    assert record["app_versions"] == [expected]

    # Deduplication across identical version metadata.
    db.add(models.ChatMessage(chat_id=chat.id, role="user", content="again"))
    db.commit()
    turn_service._store_reply(
        db,
        chat.id,
        "reply2",
        [],
        UsageData(input_tokens=10, output_tokens=5),
        "google",
        "gemini-test",
    )
    record2 = study_export.chat_record(db, chat.id)
    assert len(record2["app_versions"]) == 1
    assert json.loads(json.dumps(record2))["app_versions"] == [expected]
    app_version.clear_cache()


def test_read_git_dir_branch_detached_and_packed_tags(tmp_path):
    sha = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
    git_dir = tmp_path / ".git"
    (git_dir / "refs" / "heads").mkdir(parents=True)
    (git_dir / "refs" / "tags").mkdir(parents=True)
    (git_dir / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (git_dir / "refs" / "heads" / "main").write_text(f"{sha}\n", encoding="utf-8")
    (git_dir / "refs" / "tags" / "v2.0").write_text(f"{sha}\n", encoding="utf-8")
    assert app_version._read_git_dir(git_dir) == {
        "commit": "a1b2c3d",
        "tag": "v2.0",
        "describe": "v2.0",
    }

    # Detached HEAD + peeled annotated tag in packed-refs.
    (git_dir / "refs" / "tags" / "v2.0").unlink()
    (git_dir / "HEAD").write_text(f"{sha}\n", encoding="utf-8")
    (git_dir / "packed-refs").write_text(
        "# pack-refs with: peeled\n"
        "9999999999999999999999999999999999999999 refs/tags/v2.1\n"
        f"^{sha}\n",
        encoding="utf-8",
    )
    assert app_version._read_git_dir(git_dir) == {
        "commit": "a1b2c3d",
        "tag": "v2.1",
        "describe": "v2.1",
    }


def test_current_falls_back_to_baked_file(tmp_path, monkeypatch):
    baked = tmp_path / ".app_version.json"
    expected = {"commit": "deadbee", "tag": "study-v2", "describe": "study-v2"}
    baked.write_text(json.dumps(expected), encoding="utf-8")

    app_version.clear_cache()
    monkeypatch.delenv("APP_GIT_COMMIT", raising=False)
    monkeypatch.delenv("APP_GIT_TAG", raising=False)
    monkeypatch.delenv("APP_GIT_DESCRIBE", raising=False)
    monkeypatch.setattr(app_version, "_find_git_root", lambda: None)
    monkeypatch.setattr(app_version, "_BAKED_PATH", baked)
    assert app_version.current() == expected
    app_version.clear_cache()


def test_read_archive_info_unexpanded_and_expanded(tmp_path):
    raw = tmp_path / "_git_archive_info.txt"
    raw.write_text(
        "commit=$Format:%h$\n"
        "describe=$Format:%(describe:tags=true,always=true)$\n"
        "decorations=$Format:%D$\n",
        encoding="utf-8",
    )
    assert app_version._read_archive_info(raw) is None

    raw.write_text(
        "commit=ca76e5f\n"
        "describe=v1.0.0-2-gca76e5f\n"
        "decorations=HEAD -> main, tag: v1.0.0, origin/main\n",
        encoding="utf-8",
    )
    assert app_version._read_archive_info(raw) == {
        "commit": "ca76e5f",
        "tag": "v1.0.0",
        "describe": "v1.0.0-2-gca76e5f",
    }

    raw.write_text(
        "commit=ca76e5f\n"
        "describe=%(describe:tags=true,always=true)\n"
        "decorations=HEAD -> main\n",
        encoding="utf-8",
    )
    assert app_version._read_archive_info(raw) == {
        "commit": "ca76e5f",
        "tag": None,
        "describe": "ca76e5f",
    }


