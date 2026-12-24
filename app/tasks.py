# -*- coding: utf-8 -*-
"""当前用户计划任务的安装与卸载，不需要管理员权限。"""
from __future__ import annotations

import datetime as dt
import html
import os
from pathlib import Path

from .core import (APP_WATCHDOG_TASK, APP_GUARD_TASK, app_command,
                   run_schtasks)
from .paths import runtime_root


def _account_name() -> str:
    try:
        import win32api
        import win32con
        return win32api.GetUserNameEx(win32con.NameSamCompatible)
    except Exception:
        return os.environ.get("USERDOMAIN", "") + "\\" + os.environ.get("USERNAME", "")


def _task_xml(name: str, worker: str) -> str:
    command, *args = app_command(worker, background=True)
    account = _account_name()
    start = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    if worker == "watchdog":
        trigger = """<LogonTrigger><Enabled>true</Enabled>
      <Delay>PT30S</Delay><UserId>%s</UserId></LogonTrigger>""" % html.escape(account)
        limit = "PT0S"
        description = "校园网自动重连：网络探测与签名标志（Windows 应用）"
    else:
        trigger = """<TimeTrigger><Enabled>true</Enabled>
      <StartBoundary>%s</StartBoundary>
      <Repetition><Interval>PT1M</Interval></Repetition>
    </TimeTrigger>""" % start
        limit = "PT15M"
        description = "校园网自动重连：每分钟消费认证标志（Windows 应用）"
    return """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>%s</Description><URI>\\%s</URI></RegistrationInfo>
  <Principals><Principal id="Author"><UserId>%s</UserId>
    <LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel>
  </Principal></Principals>
  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <Enabled>true</Enabled><Hidden>false</Hidden>
    <ExecutionTimeLimit>%s</ExecutionTimeLimit><Priority>7</Priority>
  </Settings>
  <Triggers>%s</Triggers>
  <Actions Context="Author"><Exec><Command>%s</Command>
    <Arguments>%s</Arguments>
  </Exec></Actions>
</Task>
""" % (description, html.escape(name), html.escape(account), limit, trigger,
       html.escape(command), html.escape(" ".join('"%s"' % a if " " in a else a for a in args)))


def install_app_tasks() -> tuple[bool, str]:
    directory = runtime_root() / "tasks"
    directory.mkdir(parents=True, exist_ok=True)
    results = []
    success = True
    for name, worker in ((APP_WATCHDOG_TASK, "watchdog"),
                         (APP_GUARD_TASK, "guard")):
        path = directory / (name + ".xml")
        path.write_text(_task_xml(name, worker), encoding="utf-16")
        ok, msg = run_schtasks(["/Create", "/TN", name, "/XML", str(path), "/F"],
                               timeout=40)
        success = success and ok
        results.append("%s：%s" % (name, msg))
    return success, "\n".join(results)


def uninstall_app_tasks() -> tuple[bool, str]:
    results = []
    success = True
    for name in (APP_WATCHDOG_TASK, APP_GUARD_TASK):
        run_schtasks(["/End", "/TN", name])
        ok, msg = run_schtasks(["/Delete", "/TN", name, "/F"])
        success = success and ok
        results.append("%s：%s" % (name, msg))
    return success, "\n".join(results)
