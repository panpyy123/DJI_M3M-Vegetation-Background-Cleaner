"""隐私脱敏测试：路径与用户名不出现在输出文本中。"""
import os

from tifclean.privacy import redact


def test_redact_home_directory():
    home = os.path.expanduser("~")
    text = f"processed {home}\\data\\R1.tif → {home}/data/out"
    out = redact(text)
    assert home not in out
    assert "~" in out


def test_redact_appdata():
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return
    out = redact(f"{appdata}\\VegExtract\\config.json")
    assert appdata not in out
    assert "%APPDATA%" in out


def test_redact_username_pattern():
    username = os.environ.get("USERNAME")
    if not username:
        return
    out = redact(f"C:\\Users\\{username}\\Desktop\\x.tif")
    assert username not in out


def test_redact_none_and_plain_text():
    assert redact(None) == ""
    assert redact("") == ""
    assert redact("hello world") == "hello world"


def test_redact_traceback_like_text():
    text = (f'File "{os.path.expanduser("~")}\\app\\main.py", line 3\n'
            "  raise ValueError('x')")
    out = redact(text)
    assert os.path.expanduser("~") not in out
