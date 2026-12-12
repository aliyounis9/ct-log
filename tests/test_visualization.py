import json

from ctlog.visualization import EMPTY_SLOT, PAGE, page_with_recording


def test_the_page_has_the_empty_slot():
    # if someone edits the slot in replay.html, page_with_recording would quietly do nothing
    assert PAGE.read_text().count(EMPTY_SLOT) == 1


def test_copy_has_the_recording_inside(tmp_path):
    recording = tmp_path / "run.json"
    recording.write_text(json.dumps({"seed": 7, "note": "a</script>b"}))

    html_path = page_with_recording(recording)

    assert html_path == tmp_path / "run.html"
    html = html_path.read_text()
    assert EMPTY_SLOT not in html
    assert 'data-name="run.json"' in html
    # the slot holds the recording, with "</" written as "<\/" so it can't close the tag
    start = html.index('data-name="run.json">') + len('data-name="run.json">')
    inside = html[start : html.index("</script>", start)]
    assert json.loads(inside) == {"seed": 7, "note": "a</script>b"}
