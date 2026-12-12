"""Opens viz/replay.html in the browser, empty or with a recording already loaded.

A page opened from disk isn't allowed to read other files on disk by itself, so to
show a recording straight away we write a copy of the page with the recording inside it."""

import webbrowser
from pathlib import Path

PAGE = Path(__file__).resolve().parents[1] / "viz" / "replay.html"
EMPTY_SLOT = '<script id="recording" type="application/json"></script>'


def page_with_recording(recording_path: Path) -> Path:
    """Writes recordings/<name>.html: the page with this recording inside, next to
    the recording. Returns its path."""
    page = PAGE.read_text()
    # "</" inside the JSON would end the <script> tag early; "<\/" means the same in JSON
    data = recording_path.read_text().replace("</", "<\\/")
    filled = (
        f'<script id="recording" type="application/json" data-name="{recording_path.name}">'
        f"{data}</script>"
    )
    html_path = recording_path.with_suffix(".html")
    html_path.write_text(page.replace(EMPTY_SLOT, filled))
    return html_path


def open_page(recording_path: Path | None = None) -> None:
    """Opens the empty page, or a copy with this recording loaded."""
    path = PAGE if recording_path is None else page_with_recording(recording_path)
    print(f"opening {path} in the browser")
    if recording_path is None:
        print("click LOAD RECORDING there and pick a .json file from recordings/")
    webbrowser.open(path.resolve().as_uri())
