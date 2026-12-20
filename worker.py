"""Optional single-client session on stdin/stdout, never a network service."""
import json
import os
import queue
import sys
import threading
from api import call

def respond(raw):
    request_id=None
    try:
        request=json.loads(raw)
        if not isinstance(request,dict) or set(request)-{'id','name','arguments'}:
            raise ValueError('需要包含 name 和 arguments 的 JSON 对象')
        request_id=request.get('id')
        if type(request_id) not in (str,int,type(None)):
            request_id=None
            raise ValueError('id 需要字符串或整数')
        result=call(request['name'],request.get('arguments',{}))
        return dict(id=request_id,ok=True,result=result)
    except Exception as exc:
        return dict(id=request_id,ok=False,error=dict(type=type(exc).__name__,message=str(exc)))

def serve(idle):
    if not 1<=idle<=3600:raise ValueError('idle 应为 1–3600 秒')
    messages=queue.Queue(maxsize=1)
    ready=threading.Event()
    def send(raw):
        # On Windows a pending read can hold a CRT descriptor lock needed
        # while importing native extensions. Read only between requests.
        ready.clear()
        messages.put(raw)
        ready.wait()
    # Raw descriptor reads keep the daemon away from Python buffered stdin
    # locks when an idle process exits with its input pipe still open.
    def receive():
        pending=bytearray()
        try:
            while True:
                chunk=os.read(0,65536)
                if not chunk:break
                pending.extend(chunk)
                while b'\n' in pending:
                    line,_,pending=pending.partition(b'\n')
                    if line.strip():send(bytes(line))
                if len(pending)>1048576:
                    send(b'{}')
                    return
            if pending.strip():send(bytes(pending))
        finally:messages.put(None)
    threading.Thread(target=receive,daemon=True).start()
    while True:
        try:line=messages.get(timeout=idle)
        except queue.Empty:return
        if line is None:return
        response=respond(line)
        print(json.dumps(response,ensure_ascii=True,allow_nan=False),flush=True)
        ready.set()
