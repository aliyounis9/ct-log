import json
from pathlib import Path


class FileStorage:
    """Saves messages to a file, one JSON object per line, and reads them back."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._drop_half_written_line()
        # open the file in append mode
        # if it doesn't exist, it gets created
        self._file = open(self._path, "a")

    def append(self, msg: dict) -> None:
        self._file.write(json.dumps(msg) + "\n")
        # By default, Python uses buffering to group small write
        # operations together for speeding up performance.
        # flush forces data to be sent to the OS without waiting for the
        # buffer to fill up or the file to close.
        # This makes messages survive if the process gets killed.
        self._file.flush()

    def _drop_half_written_line(self) -> None:
        """If the process was killed while writing, the file ends in the middle of a
        line. Cut that piece off, so the next message starts on a line of its own."""
        if not self._path.exists():
            return
        text = self._path.read_text()
        if text and not text.endswith("\n"):
            self._path.write_text(text[: text.rfind("\n") + 1])

    def load(self) -> list[dict]:
        lines = self._path.read_text().splitlines()
        messages = []
        for i, line in enumerate(lines):
            try:
                messages.append(json.loads(line))
            except json.JSONDecodeError:
                if i == len(lines) - 1:
                    break  # killed while writing the last line, so it never counted
                raise
        return messages
