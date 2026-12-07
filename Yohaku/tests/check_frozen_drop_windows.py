"""Drive the unmodified portable EXE from a separate Windows drag-source window."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import py7zr
import win32api
import win32con
import win32gui
import win32process
from pywinauto import Desktop
from PySide6.QtCore import QMimeData, QPoint, QTimer, Qt, QUrl
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import QApplication, QWidget


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def windows(pid):
    result = []
    def collect(hwnd, _):
        if win32process.GetWindowThreadProcessId(hwnd)[1] == pid and win32gui.IsWindowVisible(hwnd):
            result.append((hwnd, win32gui.GetWindowRect(hwnd), win32gui.GetClassName(hwnd)))
    win32gui.EnumWindows(collect, None)
    return result


def until(label, callback):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        QApplication.processEvents()
        value = callback()
        if value:
            return value
        time.sleep(.1)
    raise RuntimeError(label)


def button(pid, title):
    for hwnd, bounds, _ in windows(pid):
        if bounds[2] - bounds[0] < 200:
            continue
        for control in Desktop(backend="uia").window(handle=hwnd).descendants(control_type="Button"):
            if control.window_text() == title and control.is_visible():
                return control


def check(executable):
    app = QApplication([])
    root = Path(tempfile.mkdtemp(prefix="Yohaku-qa-"))
    output = root/"出力先"
    output.mkdir()
    member = "./月報/日報.txt"
    payload = "照合用ダミー・日本語\n".encode()
    paths = [root/"資料ZIP.zip", root/"資料7z.7z"]
    with zipfile.ZipFile(paths[0], "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(member, payload)
    with py7zr.SevenZipFile(paths[1], "w") as archive:
        archive.writestr(payload, "note.txt")
        archive.header.files_info.files[-1]["filename"] = member
    with zipfile.ZipFile(paths[0]) as archive:
        assert archive.namelist() == [member] and not archive.infolist()[0].flag_bits & 1
    with py7zr.SevenZipFile(paths[1]) as archive:
        assert archive.getnames() == [member] and not archive.needs_password()
    hashes = [hashlib.sha256(path.read_bytes()).digest() for path in paths]
    data = executable.parent/"Data"
    data.mkdir(exist_ok=False)
    write_json(data/"settings.json", dict(animation=False, walking=False, chatter=False,
                                         position_set=True, position_x=360, position_y=280,
                                         outlook_enabled=False, context_enabled=False))
    write_json(data/"file_destinations.json", dict(schema_version=1, destinations=[
        dict(id="qa", name="QA extraction", path=str(output))]))
    proc = subprocess.Popen([executable])
    try:
        def mascot():
            for hwnd, (x,y,r,b), cls in windows(proc.pid):
                if 70 <= r-x <= 170 and 70 <= b-y <= 170:
                    return hwnd,(x+r)//2,(y+b)//2
        hwnd,x,y = until("mascot window missing", mascot)
        print("resident", hwnd,x,y, flush=True)
        source = QWidget()
        source.setGeometry(60, 80, 120, 80)
        source.show()
        app.processEvents()
        start = source.mapToGlobal(QPoint(40,40))
        win32api.SetCursorPos((start.x(), start.y()))
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN,0,0)
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
        drag = QDrag(source)
        drag.setMimeData(mime)
        def move():
            win32api.SetCursorPos((x,y))
            win32api.mouse_event(win32con.MOUSEEVENTF_MOVE,1,0)
        def release():
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP,0,0)
        QTimer.singleShot(150,move)
        QTimer.singleShot(800,release)
        action = drag.exec(Qt.DropAction.CopyAction)
        print("OLE drop result", action, "windows",windows(proc.pid), flush=True)
        until("extract button missing", lambda: button(proc.pid, "解凍する")).invoke()
        until("destination button missing", lambda: button(proc.pid, "QA extraction")).invoke()
        for path, original in zip(paths, hashes):
            result = output/path.stem/"月報"/"日報.txt"
            until("missing extracted file: "+path.suffix, result.is_file)
            assert result.read_bytes() == payload
            assert hashlib.sha256(path.read_bytes()).digest() == original
            print("PASS",path.suffix,member,len(payload),"bytes",hashlib.sha256(payload).hexdigest(),flush=True)
    finally:
        proc.terminate()
        proc.wait(timeout=10)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
