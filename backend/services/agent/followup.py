"""PHÂN TÍCH TIẾP SAU TÓM TẮT (1.6.0) – chức năng phân tích văn bản lồng vào tóm tắt.

Tóm tắt xong, giao diện hỏi "Có cần phân tích chuyên sâu không?":
  - Đồng ý  → tạo tác vụ phan_tich trên CÙNG văn bản (input.tu_tom_tat = mã tác vụ tóm tắt). Tác vụ phân tích dùng lại
              văn bản đã chuyển đổi, cấu trúc và ghi chép từng phần của bản tóm tắt (không chuyển đổi, OCR, đọc lại
              từng phần – tiết kiệm phần lớn thời gian trên CPU), chỉ chạy các bước đối chiếu, bộ tiêu chí, nhận định.
  - Bỏ qua → ghi nhận, không hỏi lại.
Yêu cầu tóm tắt có kèm phân tích, đánh giá (trò chuyện: "tóm tắt và đánh giá tác động…") → input.phan_tich_sau:
tóm tắt xong tự tạo tác vụ phân tích (summarize.run gọi after_summary).
"""
import logging

from aicommon.db import session
from aicommon.security import UserCtx

from .criteria import criteria_sets
from .models import XONG, Task

log = logging.getLogger("agent.followup")
SRC_KEYS = ("upload_id", "filename", "path", "doc_id", "text", "ten")


def _title(src: Task) -> str:
    t = src.title
    return "Phân tích: " + (t.split(":", 1)[1].strip() if t.lower().startswith("tóm tắt") and ":" in t else t)


def default_criteria() -> str:
    sets = criteria_sets()
    return next((c["name"] for c in sets if c.get("mac_dinh")), sets[0]["name"] if sets else "")


def create_analysis(src_id: str, user: UserCtx, bo_tieu_chi: str = "", yeu_cau: str = "") -> dict:
    """Tạo tác vụ phân tích từ tác vụ tóm tắt đã xong. Trả {id, kind, title, status} của tác vụ phân tích (đã có thì
    trả tác vụ cũ – không tạo trùng)."""
    with session() as s:
        src = s.get(Task, src_id)
        if not src or src.owner_sub != user.sub or src.kind != "tom_tat":
            raise LookupError("Không tìm thấy tác vụ tóm tắt")
        if src.status != XONG:
            raise ValueError("Tác vụ tóm tắt chưa hoàn thành")
        prev = (src.artifacts or {}).get("phan_tich") or {}
        if prev.get("task_id") and s.get(Task, prev["task_id"]):
            old = s.get(Task, prev["task_id"])
            return {"id": old.id, "kind": old.kind, "title": old.title, "status": old.status, "moi": False}
        inp = {k: v for k, v in (src.input or {}).items() if k in SRC_KEYS}
        inp.update(bo_tieu_chi=bo_tieu_chi or default_criteria(), yeu_cau=(yeu_cau or "").strip()[:500], tu_tom_tat=src.id)
        t = Task(kind="phan_tich", title=_title(src)[:300], owner_sub=src.owner_sub, owner=src.owner, input=inp,
                 conversation_id=src.conversation_id)
        s.add(t)
        s.flush()
        src.artifacts = {**(src.artifacts or {}), "phan_tich": {"task_id": t.id}}
        out = {"id": t.id, "kind": t.kind, "title": t.title, "status": t.status, "moi": True}
    from .worker import run_task
    run_task.delay(out["id"])
    return out


def skip_analysis(src_id: str, user: UserCtx) -> None:
    with session() as s:
        src = s.get(Task, src_id)
        if not src or src.owner_sub != user.sub or src.kind != "tom_tat":
            raise LookupError("Không tìm thấy tác vụ tóm tắt")
        if not ((src.artifacts or {}).get("phan_tich") or {}).get("task_id"):
            src.artifacts = {**(src.artifacts or {}), "phan_tich": {"bo_qua": True}}


def after_summary(task_id: str, user: UserCtx, inp: dict) -> None:
    """Gọi khi tác vụ tóm tắt hoàn thành: yêu cầu ban đầu có phân tích → tạo tác vụ phân tích tự động."""
    sau = inp.get("phan_tich_sau")
    if sau is None or sau is False:
        return
    sau = sau if isinstance(sau, dict) else {}
    try:
        create_analysis(task_id, user, sau.get("bo_tieu_chi", ""), sau.get("yeu_cau", ""))
    except Exception:  # không để lỗi tạo tác vụ phụ làm hỏng kết quả tóm tắt đã có
        log.exception("Không tạo được tác vụ phân tích tiếp sau tóm tắt %s", task_id)


def summary_state(src_id: str, user: UserCtx) -> dict | None:
    """Kết quả trung gian của tác vụ tóm tắt (văn bản, cấu trúc, ghi chép từng phần) để tác vụ phân tích dùng lại."""
    with session() as s:
        src = s.get(Task, src_id)
        if not src or src.owner_sub != user.sub or src.kind != "tom_tat" or src.status != XONG:
            return None
        st = dict(src.state or {})
    return st if st.get("doc") and st.get("parts") is not None else None
