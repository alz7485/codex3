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

sys.coinit_flags = 2  # OLE drag-and-drop requires a single-threaded apartment.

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
        class Source(QWidget):
            action = None
            def mousePressEvent(self, event):
                super().mousePressEvent(event)
                drag = QDrag(self)
                mime = QMimeData()
                mime.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
                drag.setMimeData(mime)
                self.action = drag.exec(Qt.DropAction.CopyAction)
                print("drop action", self.action, flush=True)

        source = Source()
        source.setGeometry(60, 80, 120, 80)
        source.show()
        source.raise_()
        source.activateWindow()
        app.processEvents()
        start = source.mapToGlobal(QPoint(40,40))
        from threading import Thread
        def drive():
            try:
                time.sleep(1)
                win32api.SetCursorPos((start.x(), start.y()))
                time.sleep(.25)
                print("mouse start", win32api.GetCursorPos(), "source", int(source.winId()), flush=True)
                win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN,0,0)
                time.sleep(.25)
                for i in range(1, 13):
                    win32api.SetCursorPos((start.x()+(x-start.x())*i//12,start.y()+(y-start.y())*i//12))
                    time.sleep(.07)
                print("mouse target", win32api.GetCursorPos(), "hit",win32gui.WindowFromPoint((x,y)),
                      "expected", hwnd, flush=True)
                time.sleep(.4)
            finally:
                win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP,0,0)
        driver = Thread(target=drive)
        driver.start()
        until("drag source did not receive press", lambda:source.action is not None)
        driver.join()
        print("windows after gesture",windows(proc.pid),flush=True)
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
