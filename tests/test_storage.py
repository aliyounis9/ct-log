import json
import pytest
from ctlog.storage import FileStorage

# tmp_path is a pytest fixture: every test that asks for it gets its own empty temporary folder
FILE_NAME = "a.jsonl"
MSG_1 = {"type": "broadcast", "origin": "a", "seq": 1, "body": {"n": 1}}
MSG_2 = {"type": "broadcast", "origin": "b", "seq": 1, "body": {"n": 2}}


def test_new_storage_is_empty(tmp_path):
    path = tmp_path / FILE_NAME
    storage = FileStorage(path)
    assert storage.load() == []


def test_messages_come_back_in_order(tmp_path):
    path = tmp_path / FILE_NAME
    storage = FileStorage(path)
    storage.append(MSG_1)
    storage.append(MSG_2)

    assert storage.load() == [MSG_1, MSG_2]


def test_messages_survive_a_new_storage_object(tmp_path):
    # what a restarted node does: open the same file again
    path = tmp_path / FILE_NAME
    before_crash = FileStorage(path)
    before_crash.append(MSG_1)

    after_restart = FileStorage(path)
    assert after_restart.load() == [MSG_1]


def test_half_written_last_line_is_skipped(tmp_path):
    path = tmp_path / FILE_NAME
    path.write_text(json.dumps(MSG_1) + "\n" + json.dumps(MSG_2)[:10])

    assert FileStorage(path).load() == [MSG_1]


def test_message_after_a_half_written_line_is_kept(tmp_path):
    # killed while writing MSG_2, restarted, then saved MSG_3
    path = tmp_path / FILE_NAME
    path.write_text(json.dumps(MSG_1) + "\n" + json.dumps(MSG_2)[:10])
    msg_3 = {"type": "broadcast", "origin": "a", "seq": 2, "body": {"n": 3}}
    FileStorage(path).append(msg_3)

    # and restarted again
    assert FileStorage(path).load() == [MSG_1, msg_3]


def test_broken_line_in_the_middle_raises(tmp_path):
    path = tmp_path / FILE_NAME
    path.write_text(json.dumps(MSG_1)[:10] + "\n" + json.dumps(MSG_2) + "\n")

    with pytest.raises(json.JSONDecodeError):
        FileStorage(path).load()
