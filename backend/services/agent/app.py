"""agent-svc – tác vụ dài theo hướng tác tử (agent), xử lý nền từng bước, hiển thị tiến trình:

    Tóm tắt văn bản           POST /tasks {kind: "tom_tat"}     tóm tắt chuyên sâu theo loại văn bản + 1 đoạn liên quan ngành
    Phân tích văn bản mới     POST /tasks {kind: "phan_tich"}   tóm tắt + vấn đề liên quan đến ngành, có căn cứ
    Soạn văn bản tham mưu     POST /tasks {kind: "soan_thao"}   dàn ý (chờ xác nhận) → viết từng phần → thể thức
    Tổng hợp báo cáo chung    POST /tasks {kind: "tong_hop"}    từ nhiều báo cáo riêng lẻ (kho và/hoặc tệp tải lên)
    Giám định dữ liệu         /quality/*                        tác tử chạy định kỳ, phát hiện vấn đề dữ liệu

Giao diện thăm dò GET /tasks/{id} (1–2 giây/lần) để vẽ tiến trình. Tác vụ chạy ở agent-worker (hàng đợi "agent").
"""
import asyncio
import contextlib
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from aicommon.app import create_app
from aicommon.audit import emit
from aicommon.config import get_settings
from aicommon.db import init_db, session
from aicommon.export import ExportError, md_to_docx
from aicommon.internal import ServiceError, SyncSvc
from aicommon.priority import active as interactive_active
from aicommon.resources import list_skills
from aicommon.security import UserCtx, current_user, require

from . import docs as D
from . import followup as FU
from .criteria import criteria_sets, draft_templates, get_draft_template
from .models import (
    ACTIVE,
    CHO,
    CHO_XAC_NHAN,
    DA_HUY,
    DANG_CHAY,
    KINDS,
    LOI,
    XONG,
    QaFinding,
    QaRun,
    Task,
    Upload,
)
from .quality import KIND_LABEL, llm_allowed, start_run

log = logging.getLogger("agent")
S = get_settings()


def _enqueue(task_id: str):
    from .worker import run_task
    run_task.delay(task_id)


def _enqueue_qa(run_id: str):
    from .worker import run_qa
    run_qa.delay(run_id)


# ---------------------------------------------------------------- lịch chạy nền
async def scheduler(stop: asyncio.Event):
    """Vòng lặp định kỳ (mỗi phút): khởi động lượt giám định dữ liệu đến hạn KHI HỆ THỐNG RẢNH
    (không ai đang hỏi đáp, không có tác vụ dài đang chạy); dọn tệp đính kèm quá hạn."""
    while not stop.is_set():
        try:
            await asyncio.to_thread(_tick)
        except Exception as e:
            log.warning("Lịch chạy nền lỗi: %s", e)
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=60)


def _tick():
    now = datetime.now(timezone.utc)
    if S.qa_interval_min > 0:
        with session() as s:
            last = s.scalars(select(QaRun).order_by(QaRun.started_at.desc()).limit(1)).first()
            running = s.scalar(select(func.count()).select_from(Task).where(Task.status == DANG_CHAY))
        due = not last or (now - _aware(last.started_at)) >= timedelta(minutes=S.qa_interval_min)
        if due and not running and interactive_active() == 0:
            rid = start_run("lich")
            if rid:
                _enqueue_qa(rid)
                log.info("Khởi động lượt giám định dữ liệu theo lịch %s", rid, extra={"event": "qa.schedule"})
    if S.card_interval_min > 0:
        _tick_cards(now)
    cutoff = now - timedelta(hours=S.agent_upload_ttl_h)
    with session() as s:
        for u in s.scalars(select(Upload).where(Upload.created_at < cutoff)):
            in_use = s.scalar(select(func.count()).select_from(Task).where(Task.status.in_(ACTIVE + (CHO_XAC_NHAN,))))
            if in_use:
                break  # có tác vụ đang dùng tệp: để lượt sau
            Path(u.path).unlink(missing_ok=True)
            s.delete(u)


_last_cards: datetime | None = None


def _tick_cards(now: datetime):
    """Thẻ tri thức (1.5.0): mỗi CARD_INTERVAL_MIN phút, KHI RẢNH (không ai hỏi đáp, không tác vụ dài chạy/chờ,
    không lượt giám định đang chạy) và còn thẻ chờ trích → gửi một lượt vào hàng đợi agent."""
    global _last_cards
    if _last_cards and now - _last_cards < timedelta(minutes=S.card_interval_min):
        return
    with session() as s:
        busy = s.scalar(select(func.count()).select_from(Task).where(Task.status.in_(ACTIVE))) \
            or s.scalar(select(func.count()).select_from(QaRun).where(QaRun.status == DANG_CHAY))
    if busy or interactive_active() > 0:
        return
    _last_cards = now
    from .worker import run_cards
    run_cards.delay()  # lượt tự đồng bộ sổ đăng ký; không còn thẻ chờ thì kết thúc ngay


def _aware(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@contextlib.asynccontextmanager
async def lifespan(app):
    init_db()
    D.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    stop = asyncio.Event()
    task = asyncio.create_task(scheduler(stop))
    yield
    stop.set()
    await task


app = create_app("agent", lifespan=lifespan)


# ---------------------------------------------------------------- danh mục
@app.get("/catalog")
def catalog(user: UserCtx = Depends(current_user)):
    """Bộ tiêu chí phân tích, mẫu văn bản tham mưu, mẫu báo cáo tổng hợp – để giao diện dựng biểu mẫu."""
    return {"kinds": KINDS, "criteria": criteria_sets(), "drafts": draft_templates(),
            "reports": [{"name": s["name"], "description": s["meta"].get("description", ""),
                         "params": s["meta"].get("params", [])} for s in list_skills() if s["meta"].get("loai") == "tong_hop"],
            "gop_y": _gopy_catalog()}


def _gopy_catalog() -> dict:
    from .gopy import config
    try:
        _, cfg = config()
    except ValueError:
        return {"khia_canh": []}
    return {"khia_canh": [{"id": a["id"], "ten": a["ten"]} for a in cfg.get("khia_canh") or [] if a.get("bat", True)],
            "so_thuat_ngu": len(cfg.get("thuat_ngu") or [])}


# ---------------------------------------------------------------- tệp đính kèm
@app.post("/uploads")
async def upload(file: UploadFile = File(...), do_mat: int = Form(0), user: UserCtx = Depends(current_user)):
    if do_mat > S.system_max_clearance:
        raise HTTPException(422, "Độ mật vượt cấp độ hệ thống được phép xử lý")
    if do_mat > user.effective_clearance:
        raise HTTPException(403, "Không được xử lý tài liệu có độ mật cao hơn quyền của người dùng")
    data = await file.read()
    if len(data) > S.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"Tệp vượt quá {S.max_upload_mb} MB")
    if not data:
        raise HTTPException(400, "Tệp rỗng")
    path, h = D.save_upload(data, file.filename or "tep")
    with session() as s:
        u = Upload(owner_sub=user.sub, filename=(file.filename or "tep")[:500], size=len(data), sha256=h,
                   do_mat=do_mat, path=path)
        s.add(u)
        s.flush()
        out = {"id": u.id, "filename": u.filename, "size": u.size}
    emit(user.username, "agent.upload", out["id"], {"filename": out["filename"], "size": out["size"]})
    return out


def _uploads(ids: list[str], user: UserCtx) -> list[dict]:
    out = []
    with session() as s:
        for uid in ids:
            u = s.get(Upload, uid)
            if not u or u.owner_sub != user.sub:
                raise HTTPException(404, f"Không tìm thấy tệp đính kèm {uid}")
            out.append({"upload_id": u.id, "filename": u.filename, "path": u.path})
    return out


# ---------------------------------------------------------------- tác vụ
class CreateTask(BaseModel):
    kind: str = Field(pattern="^(tom_tat|tom_tat_nhieu|phan_tich|soan_thao|gop_y|tong_hop)$")
    title: str = Field("", max_length=300)
    input: dict = Field(default_factory=dict)
    conversation_id: str = ""


def _out(t: Task, full: bool = False) -> dict:
    d = {"id": t.id, "kind": t.kind, "kind_label": KINDS.get(t.kind, t.kind), "title": t.title, "status": t.status,
         "progress": t.progress, "current": t.current, "note": t.note, "plan": t.plan, "error": t.error,
         "warnings": t.warnings, "created_at": t.created_at, "updated_at": t.updated_at, "started_at": t.started_at,
         "finished_at": t.finished_at, "conversation_id": t.conversation_id}
    if full:
        inp = {k: v for k, v in (t.input or {}).items() if k not in ("path", "text")}
        for key in ("uploads", "ref_uploads", "chinh"):
            if inp.get(key):
                inp[key] = [{"filename": u["filename"]} for u in inp[key]]
        if isinstance(inp.get("mau"), dict):
            inp["mau"] = {"filename": inp["mau"].get("filename", "")}
        d.update(input=inp, result=t.result, artifacts=t.artifacts, log=t.log,
                 confirm=(t.state or {}).get(f"confirm_{(t.state or {}).get('awaiting')}") if t.status == CHO_XAC_NHAN else None,
                 awaiting=(t.state or {}).get("awaiting") if t.status == CHO_XAC_NHAN else None)
        d["che_do"] = "gop_y" if is_gopy(t) else (t.input or {}).get("che_do", "")
        if t.status == CHO_XAC_NHAN and t.kind == "soan_thao" and not is_gopy(t):  # căn cứ để gắn/bỏ khi duyệt dàn ý
            d["confirm_sources"] = [{k: x.get(k) for k in ("label", "title", "breadcrumb", "so_hieu", "nguon")}
                                    | {"trich": (x.get("text") or "")[:500]} for x in (t.state or {}).get("sources", [])]
        with session() as s:  # vị trí trong hàng đợi (tác vụ chờ trước nó)
            if t.status == CHO:
                d["queue_pos"] = s.scalar(select(func.count()).select_from(Task).where(
                    Task.status.in_(ACTIVE), Task.created_at < t.created_at)) or 0
    return d


# 1.6.0: quyền chức năng cần có theo loại tác vụ (aicommon/authz.PERMS)
KIND_PERM = {"tom_tat": "tom_tat", "tom_tat_nhieu": "tom_tat", "phan_tich": "tom_tat", "soan_thao": "soan_thao",
             "gop_y": "soan_thao", "tong_hop": "tong_hop"}


def create_task(req: CreateTask, user: UserCtx) -> dict:
    if not user.can(KIND_PERM.get(req.kind, req.kind)):
        raise HTTPException(403, "Tài khoản chưa được cấp quyền sử dụng chức năng này")
    inp = dict(req.input)
    if req.kind == "gop_y":
        # Bí danh (API 1.4.0, trò chuyện): tham gia ý kiến là một HÌNH THỨC của Công văn trong phân hệ soạn thảo
        req.kind = "soan_thao"
        inp.setdefault("mau", GOPY_SKILL)
        inp["che_do"] = "gop_y"
    if req.kind in ("phan_tich", "tom_tat"):
        ten = "Tóm tắt" if req.kind == "tom_tat" else "Phân tích"
        if inp.get("upload_id"):
            u = _uploads([inp["upload_id"]], user)[0]
            inp.update(filename=u["filename"], path=u["path"])
            title = req.title or f"{ten}: {u['filename']}"
        elif inp.get("doc_id"):
            title = req.title or f"{ten}: {inp['doc_id']}"
        elif len(inp.get("text", "")) >= 80:
            title = req.title or f"{ten} văn bản dán trực tiếp"
        else:
            raise HTTPException(400, "Cần chọn tệp, tài liệu trong kho hoặc dán nội dung văn bản (≥ 80 ký tự)")
    elif req.kind == "tom_tat_nhieu":  # 1.6.0: tóm tắt từng văn bản rồi so sánh giống, khác
        inp["uploads"] = _uploads(inp.pop("upload_ids", []) or [], user)
        inp["doc_ids"] = [str(x) for x in inp.get("doc_ids") or []]
        n = len(inp["uploads"]) + len(inp["doc_ids"])
        if not 2 <= n <= 10:
            raise HTTPException(400, "Cần từ 2 đến 10 văn bản để tóm tắt và so sánh")
        inp["yeu_cau"] = str(inp.get("yeu_cau") or "")[:500]
        title = req.title or f"Tóm tắt, so sánh {n} văn bản: " + ", ".join(u["filename"] for u in inp["uploads"][:3])[:200]
    elif req.kind == "soan_thao":
        tpl = get_draft_template(inp.get("mau", ""))
        if not tpl:
            raise HTTPException(400, "Mẫu văn bản không tồn tại")
        has_files = bool(inp.get("upload_id") or inp.get("upload_ids") or inp.get("doc_ids"))
        if not inp.get("che_do") and tpl["gop_y"] and has_files and _RE_GOPY.search(inp.get("chu_de", "")):
            inp["che_do"] = "gop_y"  # công văn + tệp đính kèm + chủ đề "tham gia ý kiến/góp ý" → hình thức tham gia ý kiến
        if inp.get("che_do") == "gop_y":
            if not tpl["gop_y"]:
                raise HTTPException(400, f"Mẫu “{tpl['ten_loai']}” không hỗ trợ hình thức tham gia ý kiến dự thảo")
            title = req.title or _gopy_input(inp, user)
        else:
            if inp.get("che_do") not in tpl["che_do"]:
                inp.pop("che_do", None)
            # 1.6.0 – Xử lý công văn: văn bản cần xử lý (chinh_ids: công văn đến, tài liệu về chủ đề) + tài liệu tham
            # khảo thêm (upload_ids, ref_upload_ids, doc_ids); chủ đề rút ra từ văn bản nếu người dùng không nêu
            inp["chinh"] = _uploads(inp.pop("chinh_ids", []) or [], user)
            inp["uploads"] = _uploads((inp.pop("upload_ids", []) or []) + (inp.pop("ref_upload_ids", []) or []), user)
            chu_de = (inp.get("chu_de") or "").strip()
            inp["chu_de_nguoi_dung"] = chu_de
            if len(chu_de) < 5 and not inp["chinh"] and len((inp.get("yeu_cau_them") or "").strip()) < 5:
                raise HTTPException(400, "Cần nạp văn bản cần xử lý hoặc nêu chủ đề, yêu cầu (ít nhất 5 ký tự)")
            inp["don_vi"] = inp.get("don_vi") or user.phong_ban_ten
            title = req.title or (f"{tpl['ten_loai']}: {chu_de[:200]}" if len(chu_de) >= 5 else
                                  f"{tpl['ten_loai']}: " + (inp["chinh"][0]["filename"] if inp["chinh"]
                                                            else inp["yeu_cau_them"].strip()[:200]))
    else:
        # 1.6.0: mẫu báo cáo do người dùng đưa lên (mau_upload_id), hoặc mẫu có sẵn (skill), hoặc không có mẫu
        # (hệ thống đề xuất bố cục)
        if inp.get("skill") and not any(s["name"] == inp["skill"] and s["meta"].get("loai") == "tong_hop" for s in list_skills()):
            raise HTTPException(400, "Mẫu báo cáo tổng hợp không tồn tại")
        if inp.get("mau_upload_id"):
            inp["mau"] = _uploads([inp.pop("mau_upload_id")], user)[0]
            inp.pop("skill", None)
        inp["uploads"] = _uploads(inp.pop("upload_ids", []) or [], user)
        if inp.pop("tu_nhan_mau", False) and not inp.get("mau") and not inp.get("skill") and len(inp["uploads"]) > 1:
            # trò chuyện: tệp đính kèm có tên "mẫu…/template…" là mẫu báo cáo, các tệp còn lại là tài liệu đầu vào
            m = next((u for u in inp["uploads"] if _RE_MAU.search(u["filename"])), None)
            if m:
                inp["mau"] = m
                inp["uploads"] = [u for u in inp["uploads"] if u is not m]
        if not inp.get("doc_ids") and not inp["uploads"]:
            raise HTTPException(400, "Cần chọn ít nhất một tài liệu đầu vào")
        inp["yeu_cau"] = str(inp.get("yeu_cau") or "")[:1000]
        title = req.title or "Báo cáo tổng hợp"
    with session() as s:
        t = Task(kind=req.kind, title=title[:300], owner_sub=user.sub, owner=user.model_dump(), input=inp,
                 conversation_id=req.conversation_id[:32])
        s.add(t)
        s.flush()
        out = _out(t)
    _enqueue(out["id"])
    emit(user.username, "agent.create", out["id"], {"kind": req.kind, "title": out["title"]})
    log.info("Tạo tác vụ %s (%s) cho %s", out["id"], req.kind, user.username, extra={"event": "agent.create"})
    return out


@app.post("/tasks")
def create(req: CreateTask, user: UserCtx = Depends(current_user)):
    return create_task(req, user)


def _own(s, tid: str, user: UserCtx) -> Task:
    t = s.get(Task, tid)
    if not t or (t.owner_sub != user.sub and not user.has("admin")):
        raise HTTPException(404, "Không tìm thấy tác vụ")
    return t


@app.get("/tasks")
def tasks(kind: str = "", status: str = "", all: bool = False, limit: int = 100, user: UserCtx = Depends(current_user)):
    with session() as s:
        q = select(Task).order_by(Task.created_at.desc()).limit(min(limit, 300))
        if not (all and user.has("admin")):
            q = q.where(Task.owner_sub == user.sub)
        if kind:
            q = q.where(Task.kind == kind)
        if status:
            q = q.where(Task.status.in_(status.split(",")))
        return [_out(t) | ({"owner": t.owner.get("username")} if all else {}) for t in s.scalars(q)]


@app.get("/tasks/{tid}")
def task(tid: str, user: UserCtx = Depends(current_user)):
    with session() as s:
        return _out(_own(s, tid, user), full=True)


@app.post("/tasks/{tid}/cancel")
def cancel(tid: str, user: UserCtx = Depends(current_user)):
    with session() as s:
        t = _own(s, tid, user)
        if t.status in (XONG, LOI, DA_HUY):
            raise HTTPException(409, "Tác vụ đã kết thúc")
        t.status, t.note = DA_HUY, "Đã hủy theo yêu cầu"
    emit(user.username, "agent.cancel", tid, {})
    return {"ok": True}


class Confirm(BaseModel):
    phan: list[dict] = Field(default_factory=list, max_length=20)   # soạn thảo: dàn ý
    gop_y: dict | None = None                                       # tham gia ý kiến: {y_kien_chung, muc, kien_nghi}


def _clean_gopy(g: dict) -> dict:
    """Chuẩn hóa danh sách ý kiến người dùng đã chọn, sửa (giới hạn độ dài, chỉ giữ trường hợp lệ)."""
    keep = ("id", "khia_canh", "vi_tri", "trich", "kieu", "du_thao", "nhan_xet", "de_nghi_sua", "can_cu", "muc_do", "boi",
            "nguon_tra_cuu", "tien_le", "lech_tien_le")
    muc = []
    for m in (g.get("muc") or [])[:80]:
        if not isinstance(m, dict) or not str(m.get("nhan_xet", "")).strip():
            continue
        x = {k: m.get(k) for k in keep if k in m}
        for k in ("vi_tri", "trich", "du_thao", "nhan_xet", "de_nghi_sua", "can_cu"):
            x[k] = str(x.get(k) or "").strip()[:1500]
        x["chon"] = bool(m.get("chon", True))
        x["khia_canh"] = str(x.get("khia_canh") or "khac")
        muc.append(x)
    return {"y_kien_chung": str(g.get("y_kien_chung") or "").strip()[:1500], "muc": muc,
            "kien_nghi": [str(k).strip()[:1000] for k in (g.get("kien_nghi") or []) if str(k).strip()][:6]}


@app.post("/tasks/{tid}/confirm")
def confirm(tid: str, req: Confirm, user: UserCtx = Depends(current_user)):
    """Người dùng xác nhận (có thể đã sửa) dàn ý / danh sách ý kiến → tác vụ chạy tiếp."""
    with session() as s:
        t = _own(s, tid, user)
        if t.status != CHO_XAC_NHAN:
            raise HTTPException(409, "Tác vụ không ở trạng thái chờ xác nhận")
        sid = (t.state or {}).get("awaiting")
        if is_gopy(t):
            if not req.gop_y:
                raise HTTPException(400, "Thiếu danh sách ý kiến")
            data = _clean_gopy(req.gop_y)
            n = sum(1 for m in data["muc"] if m["chon"])
        else:
            phan = [{"tieu_de": str(p.get("tieu_de", "")).strip()[:300], "huong_dan": str(p.get("huong_dan", ""))[:500],
                     "y": [str(y)[:500] for y in p.get("y", []) if str(y).strip()][:8],
                     "nguon": [str(n) for n in p.get("nguon", [])][:6]} for p in req.phan if str(p.get("tieu_de", "")).strip()]
            if not phan:
                raise HTTPException(400, "Dàn ý không có phần nào")
            data, n = {"phan": phan}, len(phan)
        t.state = {**(t.state or {}), f"confirmed_{sid}": data, "awaiting": None}
        t.status, t.note = CHO, "Đã xác nhận, chờ xử lý tiếp"
    emit(user.username, "agent.confirm", tid, {"step": sid, "so_muc": n})
    _enqueue(tid)
    return {"ok": True}


class FollowUp(BaseModel):
    bo_tieu_chi: str = Field("", max_length=120)
    yeu_cau: str = Field("", max_length=500)


@app.post("/tasks/{tid}/phan-tich")
def followup_analysis(tid: str, req: FollowUp, user: UserCtx = Depends(current_user)):
    """1.6.0 – tóm tắt xong, người dùng chọn phân tích chuyên sâu: tác vụ phân tích dùng lại kết quả tóm tắt."""
    try:
        out = FU.create_analysis(tid, user, req.bo_tieu_chi, req.yeu_cau)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))
    if out.get("moi"):
        emit(user.username, "agent.create", out["id"], {"kind": "phan_tich", "title": out["title"], "tu_tom_tat": tid})
    return out


@app.post("/tasks/{tid}/phan-tich/bo-qua")
def followup_skip(tid: str, user: UserCtx = Depends(current_user)):
    try:
        FU.skip_analysis(tid, user)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return {"ok": True}


@app.post("/tasks/{tid}/retry")
def retry(tid: str, user: UserCtx = Depends(current_user)):
    """Chạy lại tác vụ lỗi/đã hủy: các bước đã xong được giữ, chạy tiếp từ bước lỗi."""
    with session() as s:
        t = _own(s, tid, user)
        if t.status not in (LOI, DA_HUY):
            raise HTTPException(409, "Chỉ chạy lại tác vụ lỗi hoặc đã hủy")
        t.plan = [{**p, "status": "cho" if p["status"] in ("loi", "dang_chay") else p["status"]} for p in t.plan or []]
        t.status, t.error, t.note = CHO, "", "Chờ chạy lại"
    _enqueue(tid)
    return {"ok": True}


class EditResult(BaseModel):
    result: str
    ban: str = ""  # soạn thảo: "can_cu" để sửa bản kèm căn cứ


@app.put("/tasks/{tid}/result")
def edit_result(tid: str, req: EditResult, user: UserCtx = Depends(current_user)):
    with session() as s:
        t = _own(s, tid, user)
        if req.ban == "can_cu":
            t.artifacts = {**(t.artifacts or {}), "ban_can_cu": req.result}
        else:
            t.result = req.result
            if t.kind in ("soan_thao", "gop_y"):
                t.artifacts = {**(t.artifacts or {}), "ban_sach": req.result}
    return {"ok": True}


GOPY_SKILL = "soan-cong-van-gop-y"
_RE_GOPY = re.compile(r"\b(tham gia ý kiến|góp ý|cho ý kiến)\b", re.I)
# tệp mẫu báo cáo đính kèm trong trò chuyện (1.6.0): tên có "mẫu", "mau", "template", "biểu mẫu"
_RE_MAU = re.compile(r"(?i)(m[ẫa]u|template|bi[ểe]u\s*m)")


def is_gopy(t: Task) -> bool:
    """Tác vụ tham gia ý kiến dự thảo: hình thức gop_y của mẫu Công văn (kind "gop_y" cũ của bản 1.4.0 vẫn nhận)."""
    return t.kind == "gop_y" or (t.kind == "soan_thao" and (t.input or {}).get("che_do") == "gop_y")


def _gopy_input(inp: dict, user: UserCtx) -> str:
    """Dự thảo (bắt buộc) + văn bản đề nghị tham gia ý kiến (tùy chọn). upload_id / cv_upload_id chỉ rõ vai trò;
    upload_ids: hệ thống tự nhận dự thảo (tệp có chữ "dự thảo" hoặc dài hơn). Trả tiêu đề tác vụ."""
    ups = []
    if inp.get("upload_id"):
        ups.append({**_uploads([inp.pop("upload_id")], user)[0], "role": "du_thao"})
    if inp.get("cv_upload_id"):
        ups.append({**_uploads([inp.pop("cv_upload_id")], user)[0], "role": "de_nghi"})
    else:
        inp.pop("cv_upload_id", None)
    ups += _uploads(inp.pop("upload_ids", []) or [], user)
    inp["uploads"] = ups
    # tài liệu tham khảo thêm (1.6.0): căn cứ lập luận khi rà soát dự thảo
    inp["ref_uploads"] = _uploads(inp.pop("ref_upload_ids", []) or [], user)
    inp["ref_doc_ids"] = [str(x) for x in inp.get("ref_doc_ids") or []]
    inp["don_vi"] = inp.get("don_vi") or user.phong_ban_ten or "Đơn vị"
    if not ups and not inp.get("doc_ids"):
        raise HTTPException(400, "Cần tải lên dự thảo văn bản cần tham gia ý kiến")
    name = inp.get("ten_du_thao") or next((u["filename"] for u in ups if u.get("role") == "du_thao"),
                                          ups[0]["filename"] if ups else inp["doc_ids"][0])
    inp.setdefault("chu_de", f"tham gia ý kiến {name}"[:300])
    return f"Công văn: Tham gia ý kiến {name[:200]}"


class ArchiveReq(BaseModel):
    so_hieu: str = Field("", max_length=60)        # số, ký hiệu văn bản đã ban hành
    ngay_ban_hanh: str = Field("", max_length=10)   # YYYY-MM-DD
    do_mat: int = 0
    don_vi: list[str] = Field(default_factory=lambda: ["chung"])


@app.post("/tasks/{tid}/archive")
def archive(tid: str, req: ArchiveReq, user: UserCtx = Depends(current_user)):
    """Đưa văn bản ĐÃ KÝ BAN HÀNH (bản sạch, sau khi cán bộ chỉnh sửa) vào kho văn bản đơn vị đã ban hành.
    Đi qua hàng chờ kiểm duyệt như mọi tài liệu khác; sau khi duyệt trở thành tiền lệ cho lần tham mưu sau."""
    from .archive import NHOM_DI, clean_for_archive
    with session() as s:
        t = _own(s, tid, user)
        if t.status != XONG or t.kind not in ("soan_thao", "gop_y"):
            raise HTTPException(409, "Chỉ đưa vào kho văn bản soạn thảo, tham gia ý kiến đã hoàn thành")
        md, title, gopy = (t.artifacts or {}).get("ban_sach") or t.result, t.title, is_gopy(t)
        art = dict(t.artifacts or {})
    if art.get("luu_kho"):
        raise HTTPException(409, f"Đã gửi vào kho (tác vụ nạp {art['luu_kho']})")
    meta = {"nhom": NHOM_DI, "ten": title.split(":", 1)[-1].strip()[:250] or title, "loai": "cong_van" if gopy else
            {"Tờ trình": "to_trinh", "Kế hoạch": "ke_hoach", "Báo cáo": "bao_cao", "Công văn": "cong_van"}.get(
                art.get("ten_loai", ""), "khac"), "do_mat": req.do_mat, "don_vi": req.don_vi or ["chung"]}
    if req.so_hieu.strip():
        meta["so_hieu"] = req.so_hieu.strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", req.ngay_ban_hanh):
        meta["ngay_ban_hanh"] = req.ngay_ban_hanh
    try:
        j = SyncSvc(S.ingest_url).call("POST", "/jobs/from-markdown", user, json={
            "filename": f"{tid}.md", "markdown": clean_for_archive(md), "meta": meta})
    except ServiceError as e:
        raise HTTPException(e.status, e.detail) from e
    with session() as s:
        t = s.get(Task, tid)
        t.artifacts = {**(t.artifacts or {}), "luu_kho": j["id"]}
    emit(user.username, "agent.archive", tid, {"job": j["id"]})
    return {"ok": True, "job_id": j["id"]}


@app.delete("/tasks/{tid}")
def remove(tid: str, user: UserCtx = Depends(current_user)):
    with session() as s:
        t = _own(s, tid, user)
        if t.status in ACTIVE:
            t.status = DA_HUY  # tiến trình nền sẽ dừng ở bước kế tiếp
        s.delete(t)
    return {"deleted": tid}


@app.get("/tasks/{tid}/docx")
def docx(tid: str, ban: str = "", user: UserCtx = Depends(current_user)):
    with session() as s:
        t = _own(s, tid, user)
        md = (t.artifacts or {}).get("ban_can_cu") if ban == "can_cu" else t.result
        title = t.title
    if not md:
        raise HTTPException(409, "Tác vụ chưa có kết quả")
    try:
        out = md_to_docx(md, title)
    except ExportError as e:
        raise HTTPException(e.status, str(e))
    emit(user.username, "agent.export", tid, {"ban": ban or "chinh"})
    return FileResponse(out, filename=f"{title[:80]}.docx",
                        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@app.get("/queue")
def queue(user: UserCtx = Depends(require("admin", "reviewer"))):
    """Tình trạng hàng đợi tác vụ dài – phục vụ màn hình Giám sát."""
    with session() as s:
        by = dict(s.execute(select(Task.status, func.count()).group_by(Task.status)).all())
        kinds = dict(s.execute(select(Task.kind, func.count()).group_by(Task.kind)).all())
        running = [_out(t) | {"owner": t.owner.get("username")} for t in
                   s.scalars(select(Task).where(Task.status.in_(ACTIVE + (CHO_XAC_NHAN,)))
                             .order_by(Task.created_at).limit(50))]
    return {"by_status": by, "by_kind": kinds, "active": running, "interactive": interactive_active()}


# ---------------------------------------------------------------- giám định dữ liệu
@app.get("/quality/summary")
def quality_summary(user: UserCtx = Depends(require("reviewer", "admin"))):
    with session() as s:
        open_by = dict(s.execute(select(QaFinding.kind, func.count()).where(QaFinding.status == "moi")
                                 .group_by(QaFinding.kind)).all())
        sev = dict(s.execute(select(QaFinding.severity, func.count()).where(QaFinding.status == "moi")
                             .group_by(QaFinding.severity)).all())
        st = dict(s.execute(select(QaFinding.status, func.count()).group_by(QaFinding.status)).all())
        runs = [{"id": r.id, "trigger": r.trigger, "mode": r.mode, "status": r.status, "stats": r.stats, "plan": r.plan,
                 "error": r.error, "started_at": r.started_at, "finished_at": r.finished_at}
                for r in s.scalars(select(QaRun).order_by(QaRun.started_at.desc()).limit(10))]
    last = runs[0]["started_at"] if runs else None
    nxt = (_aware(last) + timedelta(minutes=S.qa_interval_min)) if (last and S.qa_interval_min) else None
    return {"open_by_kind": open_by, "open_by_severity": sev, "by_status": st, "runs": runs, "labels": KIND_LABEL,
            "schedule": {"interval_min": S.qa_interval_min, "next_due": nxt, "llm_mode": S.qa_llm_mode,
                         "llm_hours": S.qa_llm_hours, "llm_allowed_now": llm_allowed(),
                         "hardware": S.hardware_profile}}


@app.post("/quality/runs")
def quality_run(user: UserCtx = Depends(require("reviewer", "admin"))):
    rid = start_run("thu_cong")
    if not rid:
        raise HTTPException(409, "Đang có lượt giám định chạy")
    _enqueue_qa(rid)
    emit(user.username, "qa.run", rid, {})
    return {"id": rid}


@app.get("/quality/findings")
def findings(kind: str = "", status: str = "moi", severity: str = "", limit: int = 300,
             user: UserCtx = Depends(require("reviewer", "admin"))):
    order = {"cao": 0, "trung_binh": 1, "thap": 2}
    with session() as s:
        q = select(QaFinding).order_by(QaFinding.last_seen.desc()).limit(min(limit, 1000))
        if kind:
            q = q.where(QaFinding.kind == kind)
        if status:
            q = q.where(QaFinding.status == status)
        if severity:
            q = q.where(QaFinding.severity == severity)
        rows = [{"id": f.id, "kind": f.kind, "kind_label": KIND_LABEL.get(f.kind, f.kind), "severity": f.severity,
                 "title": f.title, "detail": f.detail, "doc_ids": f.doc_ids, "data": f.data, "status": f.status,
                 "verified": f.verified, "resolution": f.resolution, "resolved_by": f.resolved_by,
                 "first_seen": f.first_seen, "last_seen": f.last_seen} for f in s.scalars(q)]
    return sorted(rows, key=lambda r: order.get(r["severity"], 3))


class Resolve(BaseModel):
    status: str = Field(pattern="^(moi|da_xu_ly|bo_qua)$")
    resolution: str = ""


@app.post("/quality/findings/{fid}")
def resolve_finding(fid: int, req: Resolve, user: UserCtx = Depends(require("reviewer", "admin"))):
    with session() as s:
        f = s.get(QaFinding, fid)
        if not f:
            raise HTTPException(404, "Không tìm thấy phát hiện")
        f.status, f.resolution, f.resolved_by = req.status, req.resolution[:2000], user.username
    emit(user.username, "qa.resolve", str(fid), {"status": req.status})
    return {"ok": True}


@app.post("/quality/findings/{fid}/apply")
def apply_fix(fid: int, user: UserCtx = Depends(require("reviewer", "admin"))):
    """Áp dụng đề xuất sửa thông tin mô tả (chỉ sổ đăng ký tài liệu tham khảo – Luồng A).
    Văn bản chuẩn (Luồng B) phải sửa qua quy trình nạp – duyệt hai cấp để giữ vết phiên bản."""
    from services.ingest.models import Document
    with session() as s:
        f = s.get(QaFinding, fid)
        if not f or f.kind != "thieu_meta" or not (f.data or {}).get("fix"):
            raise HTTPException(400, "Phát hiện này không có đề xuất sửa tự động")
        if (f.data or {}).get("track") == "B":
            raise HTTPException(409, "Văn bản chuẩn (Luồng B) sửa qua quy trình nạp – duyệt hai cấp")
        d = s.get(Document, f.doc_ids[0])
        if not d:
            raise HTTPException(404, "Tài liệu không còn trong kho")
        fix = f.data["fix"]
        for k in ("so_hieu", "ngay_ban_hanh", "title"):
            if fix.get(k):
                setattr(d, k, str(fix[k])[:500])
        f.status, f.resolution, f.resolved_by = "da_xu_ly", f"Đã áp dụng đề xuất: {fix}", user.username
    emit(user.username, "qa.apply", str(fid), {"doc_id": f.doc_ids[0], "fix": fix})
    return {"ok": True, "applied": fix}


@app.get("/health/deep")
def deep(user: UserCtx = Depends(require("admin"))):
    t0 = time.perf_counter()
    with session() as s:
        s.scalar(select(func.count()).select_from(Task))
    return {"db_ms": round((time.perf_counter() - t0) * 1000, 1)}


# ---------------------------------------------------------------- 1.5.0: thẻ tri thức kho văn bản tham mưu
def _card_filter(q, status: str, co_quan: str, chu_de: str, loai: str, text: str):
    from .cards import NGOAI_KHO
    from .models import KnowledgeCard as K
    q = q.where(K.status != NGOAI_KHO)
    if status:
        q = q.where(K.status == status)
    if co_quan:
        q = q.where(K.co_quan_lien_quan == co_quan)
    if chu_de:
        q = q.where(K.chu_de == chu_de)
    if loai:
        q = q.where(K.loai == loai)
    if text:
        like = f"%{text}%"
        q = q.where(K.title.ilike(like) | K.so_hieu.ilike(like) | K.tom_tat.ilike(like) | K.chu_de.ilike(like))
    return q


@app.get("/cards")
def cards_list(status: str = "", co_quan: str = "", chu_de: str = "", loai: str = "", q: str = "",
               limit: int = 100, offset: int = 0, user: UserCtx = Depends(current_user)):
    """Danh sách thẻ tri thức người dùng được xem (theo độ mật, đơn vị); văn bản mới ban hành trước."""
    from aicommon.security import can_access

    from .cards import card_out
    from .models import KnowledgeCard as K
    with session() as s:
        stmt = _card_filter(select(K), status, co_quan, chu_de, loai, q).order_by(K.ngay_ban_hanh.desc(), K.doc_id)
        rows = [c for c in s.scalars(stmt) if can_access(user, c.do_mat, c.don_vi)] if user.cat_ok("tham_muu") else []
        # danh sách cơ quan, chủ đề, loại để giao diện dựng bộ lọc (chỉ trong phạm vi người dùng được xem)
        facet_rows = s.execute(_card_filter(select(K.co_quan_lien_quan, K.chu_de, K.loai, K.do_mat, K.don_vi), "", "", "", "", "")).all()
        vis = [r for r in facet_rows if can_access(user, r.do_mat, r.don_vi)]
        facets = {"co_quan": sorted({r.co_quan_lien_quan for r in vis if r.co_quan_lien_quan}),
                  "chu_de": sorted({r.chu_de for r in vis if r.chu_de and (not co_quan or r.co_quan_lien_quan == co_quan)}),
                  "loai": sorted({r.loai for r in vis if r.loai})}
        return {"total": len(rows), "facets": facets,
                "items": [card_out(c, full=False) for c in rows[offset:offset + min(limit, 500)]]}


@app.get("/cards/stats")
def cards_stats(user: UserCtx = Depends(require("reviewer", "admin"))):
    """Tiến độ trích thẻ: theo trạng thái, theo cơ quan; lịch chạy nền."""
    from .cards import NGOAI_KHO
    from .models import KnowledgeCard as K
    with session() as s:
        by_status = dict(s.execute(select(K.status, func.count()).where(K.status != NGOAI_KHO).group_by(K.status)).all())
        by_cq = s.execute(select(K.co_quan_lien_quan, func.count()).where(K.status != NGOAI_KHO)
                          .group_by(K.co_quan_lien_quan).order_by(func.count().desc()).limit(50)).all()
    return {"trang_thai": by_status, "co_quan": [{"co_quan": c or "(không rõ)", "so_van_ban": n} for c, n in by_cq],
            "lich": {"interval_min": S.card_interval_min, "batch": S.card_batch}}


@app.post("/cards/run")
def cards_run(user: UserCtx = Depends(require("reviewer", "admin"))):
    """Chạy ngay một lượt trích thẻ (không chờ lịch). Lượt vẫn nhường hỏi đáp trực tiếp và tác vụ người dùng."""
    from .worker import run_cards
    run_cards.delay()
    emit(user.username, "card.run", "", {})
    return {"ok": True}


def _get_card(s, doc_id: str, user: UserCtx):
    from aicommon.security import can_access

    from .models import KnowledgeCard as K
    c = s.get(K, doc_id)
    if not c or not can_access(user, c.do_mat, c.don_vi) or not user.cat_ok("tham_muu"):
        raise HTTPException(404, "Không tìm thấy thẻ tri thức")
    return c


@app.get("/cards/{doc_id}")
def card_get(doc_id: str, user: UserCtx = Depends(current_user)):
    from .cards import card_out
    with session() as s:
        return card_out(_get_card(s, doc_id, user))


class CardItem(BaseModel):
    y: str = Field(min_length=3, max_length=1000)
    trich: str = Field("", max_length=2000)


class CardEdit(BaseModel):
    tom_tat: str | None = Field(None, max_length=2000)
    van_de: list[str] | None = None
    quan_diem: list[CardItem] | None = None
    kien_nghi: list[CardItem] | None = None
    khong_dung: bool | None = None


@app.put("/cards/{doc_id}")
def card_edit(doc_id: str, req: CardEdit, user: UserCtx = Depends(require("reviewer", "admin"))):
    """Cán bộ sửa thẻ: câu trích phải có nguyên văn trong văn bản mới được đánh dấu đã kiểm chứng.
    khong_dung = true: loại văn bản khỏi tiền lệ (quan điểm đã thay đổi, văn bản không còn phù hợp)."""
    from pathlib import Path as P

    from aicommon.markdown import split_frontmatter
    from services.ingest.models import Document

    from .cards import card_out
    with session() as s:
        c = _get_card(s, doc_id, user)
        d = s.get(Document, doc_id)
        try:
            body = split_frontmatter(P(d.path).read_text(encoding="utf-8"))[1] if d else ""
        except OSError:
            body = ""
        if req.tom_tat is not None:
            c.tom_tat = req.tom_tat.strip()
        if req.van_de is not None:
            c.van_de = [x.strip() for x in req.van_de if x.strip()][:10]
        for f in ("quan_diem", "kien_nghi"):
            items = getattr(req, f)
            if items is not None:
                # cán bộ chịu trách nhiệm nội dung ý: giữ nguyên câu trích cán bộ nhập; kiem_chung cho biết câu trích
                # có nguyên văn trong văn bản không (giai đoạn 3 chỉ dẫn nguyên văn các câu đã kiểm chứng)
                setattr(c, f, [{"y": it.y.strip(), "trich": it.trich.strip(),
                                "kiem_chung": bool(it.trich.strip()) and D.quote_ok(it.trich.strip(), body)}
                               for it in items])
        if req.khong_dung is not None:
            c.khong_dung = req.khong_dung
        c.edited_by = user.username
        if c.status != "xong" and (req.quan_diem is not None or req.kien_nghi is not None):
            c.status, c.reason = "xong", "Cán bộ nhập thẻ"
        out = card_out(c)
    emit(user.username, "card.edit", doc_id, {"khong_dung": req.khong_dung})
    return out


@app.post("/cards/{doc_id}/redo")
def card_redo(doc_id: str, user: UserCtx = Depends(require("reviewer", "admin"))):
    """Trích lại thẻ ở lượt chạy nền tới (bỏ nội dung cán bộ đã sửa)."""
    with session() as s:
        c = _get_card(s, doc_id, user)
        if c.ban_nhap:
            raise HTTPException(409, "Bản nháp không trích thẻ tri thức")
        c.status, c.reason, c.edited_by = "cho", "", ""
    emit(user.username, "card.redo", doc_id, {})
    return {"ok": True}


@app.get("/style")
def style_list(user: UserCtx = Depends(current_user)):
    """Bộ văn phong theo loại văn bản (mẫu câu khái quát – không chứa số hiệu, tên riêng của văn bản gốc)."""
    from .models import StyleBank
    from .van_phong import GROUPS
    with session() as s:
        return {"nhom": GROUPS, "items": [{"loai": x.loai, "so_van_ban": x.so_van_ban, "data": x.data, "ghi_chu": x.ghi_chu,
                                           "updated_at": x.updated_at} for x in s.scalars(select(StyleBank))]}


class StyleEdit(BaseModel):
    ghi_chu: str | None = Field(None, max_length=4000)
    an: dict[str, list[int]] | None = None   # {nhóm: [chỉ số mẫu cần ẩn]} – danh sách đầy đủ của nhóm


@app.put("/style/{loai}")
def style_edit(loai: str, req: StyleEdit, user: UserCtx = Depends(require("reviewer", "admin"))):
    from .models import StyleBank
    with session() as s:
        sb = s.get(StyleBank, loai)
        if not sb:
            raise HTTPException(404, "Chưa có bộ văn phong cho loại văn bản này")
        if req.ghi_chu is not None:
            sb.ghi_chu = req.ghi_chu
        if req.an is not None:
            data = {g: [dict(e) for e in es] for g, es in (sb.data or {}).items()}
            for g, idx in req.an.items():
                for i, e in enumerate(data.get(g, [])):
                    e["an"] = i in set(idx)
            sb.data = data
    emit(user.username, "style.edit", loai, {})
    return {"ok": True}


@app.post("/style/rebuild")
def style_rebuild(user: UserCtx = Depends(require("reviewer", "admin"))):
    from .van_phong import rebuild
    return {"ok": True, "loai": rebuild()}
