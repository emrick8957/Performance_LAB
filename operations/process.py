"""Bound the lifetime of the parser and all child browser processes on Windows."""
from contextvars import ContextVar
import ctypes
from ctypes import wintypes as W
import gzip
import json
import os
import signal
import subprocess
import time
from tempfile import TemporaryFile
from threading import BoundedSemaphore

from .runtime import encode
from .store import Problem, require

cancellation = ContextVar("ops_cancel", default=None)
SLOTS = BoundedSemaphore(1)
MAX_INPUT = 96 * 1024**2
MAX_OUTPUT = 32 * 1024**2
MAX_REPORT_JSON = 128 * 1024**2


def windows_job(proc):
    class Basic(ctypes.Structure):
        _fields_=[("processTime",ctypes.c_int64),("jobTime",ctypes.c_int64),("flags",W.DWORD),
                  ("minWS",ctypes.c_size_t),("maxWS",ctypes.c_size_t),("processes",W.DWORD),
                  ("affinity",ctypes.c_size_t),("priority",W.DWORD),("scheduling",W.DWORD)]
    class Extended(ctypes.Structure):
        _fields_=[("basic",Basic),("io",ctypes.c_uint64*6),("processMem",ctypes.c_size_t),
                  ("jobMem",ctypes.c_size_t),("peakProcess",ctypes.c_size_t),("peakJob",ctypes.c_size_t)]
    k=ctypes.WinDLL("kernel32",use_last_error=True)
    for name,args,ret in [
        ("CreateJobObjectW",[W.LPVOID,W.LPCWSTR],W.HANDLE),
        ("SetInformationJobObject",[W.HANDLE,ctypes.c_int,W.LPVOID,W.DWORD],W.BOOL),
        ("QueryInformationJobObject",[W.HANDLE,ctypes.c_int,W.LPVOID,W.DWORD,W.LPVOID],W.BOOL),
        ("AssignProcessToJobObject",[W.HANDLE,W.HANDLE],W.BOOL),("CloseHandle",[W.HANDLE],W.BOOL)]:
        fn=getattr(k,name);fn.argtypes=args;fn.restype=ret
    handle=k.CreateJobObjectW(None,None)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    info=Extended()
    info.basic.flags=0x2000|0x200  # KILL_ON_JOB_CLOSE and JOB_MEMORY
    info.jobMem=2304*1024**2
    if not (k.SetInformationJobObject(handle,9,ctypes.byref(info),ctypes.sizeof(info)) and
            k.AssignProcessToJobObject(handle,int(proc._handle))):
        err=ctypes.get_last_error();k.CloseHandle(handle);raise ctypes.WinError(err)
    def finish():
        try:
            if k.QueryInformationJobObject(handle,9,ctypes.byref(info),ctypes.sizeof(info),None):
                return info.peakJob
        finally:
            k.CloseHandle(handle)
    return finish


def execute(args, packet, scratch, timeout, *, compressed_report=False):
    data=encode(packet).encode()
    require(len(data)<=MAX_INPUT,"单次计算输入超过预算",413)
    require(SLOTS.acquire(blocking=False),"计算进程繁忙",503)
    start=time.monotonic()
    try:
        with TemporaryFile(dir=scratch) as out, TemporaryFile(dir=scratch) as err:
            inherited={"SYSTEMROOT","WINDIR","SYSTEMDRIVE","COMSPEC","PATH","PATHEXT","USERPROFILE","LOCALAPPDATA",
                       "APPDATA","PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMDATA","HOMEDRIVE","HOMEPATH","LANG",
                       "HOME","LD_LIBRARY_PATH","PLAYWRIGHT_BROWSERS_PATH"}
            env={k:v for k,v in os.environ.items() if k.upper() in inherited}
            env.update(PYTHONIOENCODING="utf-8",PYTHONDONTWRITEBYTECODE="1",TMP=str(scratch),TEMP=str(scratch))
            proc=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=out,stderr=err,env=env,
                                  start_new_session=os.name!="nt",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            finish=None
            try:
                if os.name=="nt":
                    finish=windows_job(proc)
                stop = cancellation.get()
                if stop is None:
                    proc.communicate(data,timeout=timeout)
                else:
                    deadline = start + timeout
                    pending = data
                    while True:
                        require(not stop.is_set(), "查询已取消", 409)
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise subprocess.TimeoutExpired(args,timeout)
                        try:
                            proc.communicate(pending,timeout=min(0.15,remaining))
                            break
                        except subprocess.TimeoutExpired:
                            pending = None
            except subprocess.TimeoutExpired:
                if os.name!="nt":
                    os.killpg(proc.pid,signal.SIGKILL)
                raise Problem(503,"计算超时")
            finally:
                peak=finish() if finish else None
                if proc.poll() is None:
                    proc.kill()
                proc.wait()
            if proc.returncode:
                err.seek(0)
                detail=err.read(1000).decode("utf8",errors="replace")
                # Detailed parser diagnostics visible only to the administrator.
                raise Problem(422,"引擎拒绝输入："+detail.split("    at ")[0][:300])
            require(out.tell()<=MAX_OUTPUT,"结果超过预算",413)
            out.seek(0)
            if compressed_report:
                with gzip.GzipFile(fileobj=out,mode="rb") as compressed:
                    raw=compressed.read(MAX_REPORT_JSON+1)
                require(len(raw)<=MAX_REPORT_JSON,"报告明细超过预算",413)
                result=json.loads(raw)
            else:
                result=json.load(out)
            return result,{"wallMs":round((time.monotonic()-start)*1000),"peakJobBytes":peak}
    finally:
        SLOTS.release()
