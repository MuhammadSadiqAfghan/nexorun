import asyncio, contextlib
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session
from app.core.database import SessionLocal
from app.core.security import validate_telegram_init_data
from app.models.entities import User, Project
from app.core.config import settings
from app.services.runner import open_terminal_exec
from app.services.billing import has_active_access
router=APIRouter(tags=["terminal"])
_session_guard=asyncio.Lock()
_active_sessions: dict[int,int] = {}

async def _claim_session(user_id:int):
    async with _session_guard:
        count=_active_sessions.get(user_id,0)
        if count>=max(1,settings.max_terminal_sessions):
            return False
        _active_sessions[user_id]=count+1
        return True

async def _release_session(user_id:int):
    async with _session_guard:
        count=_active_sessions.get(user_id,0)-1
        if count<=0: _active_sessions.pop(user_id,None)
        else: _active_sessions[user_id]=count

@router.websocket("/ws/projects/{project_id}/terminal")
async def terminal(websocket:WebSocket,project_id:int):
    await websocket.accept()
    sock=None
    raw=None
    output_task=None
    input_task=None
    terminal_session=None
    claimed_user_id=None
    db:Session=SessionLocal()
    try:
        auth=await asyncio.wait_for(websocket.receive_json(),timeout=10)
        payload=validate_telegram_init_data(str(auth.get("initData","")))
        user=db.query(User).filter_by(telegram_id=int(payload["id"])).first()
        if not user or user.is_blocked: await websocket.close(code=4403);return
        if not user.is_admin and (user.balance_usd <= 0 or not has_active_access(db,user)):
            await websocket.close(code=4403,reason="Active trial or subscription and available credit required");return
        if not await _claim_session(user.id):
            await websocket.close(code=4429,reason="Terminal session limit reached")
            return
        claimed_user_id=user.id
        project=db.query(Project).filter_by(id=project_id).first()
        if project and project.user_id!=user.id and not user.is_admin: project=None
        if not project or project.status!="running" or not project.container_id: await websocket.close(code=4404);return
        terminal_session=open_terminal_exec(project.container_id)
        sock=terminal_session["socket"]
        await websocket.send_text("\r\n\x1b[32mNexoRun isolated shell connected.\x1b[0m\r\n\r\n")
        raw=getattr(sock,"_sock",sock)
        async def output_loop():
            while True:
                data=await asyncio.to_thread(raw.recv,4096)
                if not data: break
                await websocket.send_text(data.decode(errors="replace"))

        async def input_loop():
            while True:
                msg=await websocket.receive_text()
                if len(msg)>65536:
                    await websocket.send_text("\r\nInput too long (max 64 KB per message).\r\n")
                    continue
                if msg.startswith("__NEXORUN_RESIZE__:"):
                    try:
                        import json
                        size=json.loads(msg.split(":",1)[1])
                        await asyncio.to_thread(terminal_session["client"].api.exec_resize,
                            terminal_session["exec_id"],height=int(size.get("rows",32)),width=int(size.get("cols",120)))
                    except Exception:
                        pass
                    continue
                await asyncio.to_thread(raw.sendall,msg.encode())

        output_task=asyncio.create_task(output_loop())
        input_task=asyncio.create_task(input_loop())
        done,pending=await asyncio.wait({output_task,input_task},return_when=asyncio.FIRST_COMPLETED)
        for finished in done:
            finished.result()
        for pending_task in pending:
            pending_task.cancel()
    except WebSocketDisconnect: pass
    except Exception as exc:
        with contextlib.suppress(Exception): await websocket.send_text(f"\r\nTerminal error: {str(exc)[:180]}\r\n")
        with contextlib.suppress(Exception): await websocket.close(code=1011)
    finally:
        if output_task:
            output_task.cancel()
        if input_task:
            input_task.cancel()
        if sock:
            with contextlib.suppress(Exception): sock.close()
        if claimed_user_id is not None:
            await _release_session(claimed_user_id)
        db.close()
