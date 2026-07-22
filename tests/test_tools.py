from __future__ import annotations

from pathlib import Path
import sys
import threading
import time

from scu.tools import run_command


def test_run_command_streams_log_while_running(tmp_path: Path) -> None:
    log_path = tmp_path / "stream.log"
    command = [
        sys.executable,
        "-c",
        "import sys,time; print('start', flush=True); time.sleep(1); print('end', flush=True); print('err', file=sys.stderr, flush=True)",
    ]

    holder: dict[str, object] = {}

    def target() -> None:
        holder["result"] = run_command(command, log_path=log_path)

    thread = threading.Thread(target=target)
    thread.start()

    deadline = time.time() + 2
    while time.time() < deadline and not log_path.exists():
        time.sleep(0.05)
    assert log_path.exists()

    deadline = time.time() + 2
    content = ""
    while time.time() < deadline:
        content = log_path.read_text(encoding="utf-8")
        if "start" in content:
            break
        time.sleep(0.05)
    assert "start" in content
    assert "\nend\n" not in content

    thread.join(timeout=3)
    assert not thread.is_alive()
    final_content = log_path.read_text(encoding="utf-8")
    assert "# command:" in final_content
    assert "# pid:" in final_content
    assert "[stdout] start" in final_content
    assert "[stdout] end" in final_content
    assert "[stderr] err" in final_content
    assert "# returncode: 0" in final_content
    assert "end" in final_content
    assert "err" in final_content
