"""THẺ TRI THỨC kho văn bản tham mưu (bản 1.5.0) – nắm "đơn vị đã từng xử lý, nêu ý kiến, kiến nghị gì".

Kho văn bản đã ban hành (nhóm van_ban_di, nạp bằng tools/import_archive.py) mới chỉ là các đoạn văn để tìm kiếm.
Tác tử này đọc từng văn bản và lập một THẺ có cấu trúc, để các tác vụ đánh giá, tham gia ý kiến, soạn thảo dùng
quan điểm, kiến nghị của đơn vị làm tiền lệ (giai đoạn 3), thay vì chỉ nhìn 1–2 đoạn văn rời rạc.

    1 Đồng bộ sổ đăng ký     chương trình  văn bản mới / phiên bản mới → thẻ "chờ"; bản nháp, văn bản ngoài kho → bỏ qua;
                                           văn bản đã thu hồi → xóa thẻ
    2 Trích thẻ              mô hình       vấn đề, quan điểm, kiến nghị (JSON theo lược đồ – prompts/the-tri-thuc.md)
    3 Kiểm chứng             chương trình  câu trích phải có NGUYÊN VĂN trong văn bản (không có → ý vẫn giữ nhưng gắn
                                           "chưa kiểm chứng"); ý có số liệu không có trong văn bản bị loại;
                                           căn cứ viện dẫn trích bằng biểu thức số hiệu, không do mô hình
    4 Bộ văn phong           chương trình  thống kê mẫu câu theo loại văn bản (agent/van_phong.py)

Chạy NỀN khi hệ thống rảnh (agent/app.py › _tick, mỗi CARD_INTERVAL_MIN phút): không ai hỏi đáp, không có tác vụ dài
đang chạy hay đang chờ; mỗi lượt tối đa CARD_BATCH văn bản; trước mỗi lượt gọi mô hình nhường cho hỏi đáp trực tiếp.
Trên CPU khoảng 30–60 giây/văn bản: 1.000 văn bản ≈ 10–17 giờ chạy rải rác, ưu tiên văn bản mới ban hành trước.
"""
import logging
import time
from pathlib import Path

from sqlalchemy import delete, func, select

from aicommon.config import get_settings
from aicommon.db import session
from aicommon.llm import LLMError, SyncLLM
from aicommon.markdown import split_frontmatter
from aicommon.priority import wait_idle
from aicommon.resources import prompt
from aicommon.text import nfc, numbers, truncate_tokens

from . import docs as D
from .models import ACTIVE, THE_BO_QUA, THE_CHO, THE_LOI, THE_XONG, KnowledgeCard, Task

log = logging.getLogger("agent.cards")
S = get_settings()
NHOM_DI = "van_ban_di"
NGOAI_KHO = "ngoai_kho"   # tài liệu không thuộc kho văn bản đã ban hành (giữ dòng để không đọc lại tệp mỗi lượt)
LOCK = "cards:running"

ITEM = {"type": "object", "properties": {"y": {"type": "string"}, "trich": {"type": "string"}}, "required": ["y", "trich"]}
SCHEMA = {"type": "object", "properties": {
    "tom_tat": {"type": "string"},
    "van_de": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
    "quan_diem": {"type": "array", "maxItems": 8, "items": ITEM},
    "kien_nghi": {"type": "array", "maxItems": 6, "items": ITEM}},
    "required": ["tom_tat", "van_de", "quan_diem", "kien_nghi"]}


# ---------------------------------------------------------------- kiểm chứng (chương trình)
def verify_items(items: list, md: str) -> tuple[list[dict], int]:
    """Giữ ý có nội dung; loại ý có số liệu không có trong văn bản; câu trích không có nguyên văn → bỏ câu trích,
    gắn kiem_chung=False. Trả (danh sách, số ý bị loại)."""
    have, out, seen, dropped = numbers(md), [], set(), 0
    for it in items or []:
        if not isinstance(it, dict):
            continue
        y = nfc(str(it.get("y") or "")).strip()
        if len(y) < 8 or y.lower() in seen:
            continue
        if numbers(y) - have:
            dropped += 1
            continue
        seen.add(y.lower())
        tr = nfc(str(it.get("trich") or "")).strip().strip("“”\"")
        ok = bool(tr) and D.quote_ok(tr, md)
        out.append({"y": y, "trich": tr if ok else "", "kiem_chung": ok})
    return out, dropped


# ---------------------------------------------------------------- đồng bộ sổ đăng ký (chương trình)
def _frontmatter(path: str) -> tuple[dict, str]:
    try:
        meta, body, _ = split_frontmatter(Path(path).read_text(encoding="utf-8"))
        return meta, body
    except OSError:
        return {}, ""


def sync_registry() -> dict:
    """Đối chiếu sổ đăng ký tài liệu với bảng thẻ. Chỉ đọc tệp của tài liệu MỚI hoặc có PHIÊN BẢN MỚI."""
    from services.ingest.models import Document

    n_new = n_skip = n_del = 0
    with session() as s:
        docs = {d.doc_id: (d.version, d.path, d.track) for d in s.scalars(select(Document))}
        cards = {c.doc_id: c.doc_version for c in s.scalars(select(KnowledgeCard))}
        gone = [k for k in cards if k not in docs]
        if gone:
            s.execute(delete(KnowledgeCard).where(KnowledgeCard.doc_id.in_(gone)))
            n_del = len(gone)
    for doc_id, (ver, path, track) in docs.items():
        if cards.get(doc_id) == ver:
            continue
        meta, _ = _frontmatter(path) if track == "A" else ({}, "")
        with session() as s:
            c = s.get(KnowledgeCard, doc_id) or KnowledgeCard(doc_id=doc_id)
            s.add(c)
            c.doc_version = ver
            if meta.get("nhom") != NHOM_DI:
                c.status, c.reason = NGOAI_KHO, "Không thuộc kho văn bản đã ban hành"
                continue
            don_vi = meta.get("don_vi") or ["chung"]
            c.title, c.so_hieu = str(meta.get("trich_yeu") or meta.get("ten") or doc_id)[:500], str(meta.get("so_hieu") or "")[:120]
            c.loai, c.ngay_ban_hanh = str(meta.get("loai") or "khac")[:40], str(meta.get("ngay_ban_hanh") or "")[:10]
            c.do_mat, c.don_vi = int(meta.get("do_mat", 0) or 0), don_vi if isinstance(don_vi, list) else [don_vi]
            c.co_quan_lien_quan, c.chu_de = str(meta.get("co_quan_lien_quan") or "")[:300], str(meta.get("chu_de") or "")[:300]
            kg = meta.get("kinh_gui") or []
            c.kinh_gui, c.nguoi_ky = kg if isinstance(kg, list) else [str(kg)], str(meta.get("nguoi_ky") or "")[:120]
            c.ban_nhap = bool(meta.get("ban_nhap"))
            c.ten_tep, c.thu_muc = str(meta.get("ten_tep") or "")[:300], str(meta.get("thu_muc") or "")[:500]
            if c.ban_nhap:
                c.status, c.reason = THE_BO_QUA, "Bản nháp, bản trung gian – không dùng làm tiền lệ"
                n_skip += 1
            elif not c.edited_by:  # thẻ đã được cán bộ sửa: không tự trích đè, chờ cán bộ bấm "Trích lại"
                c.status, c.reason = THE_CHO, ""
                n_new += 1
    return {"moi": n_new, "bo_qua": n_skip, "xoa": n_del}


# ---------------------------------------------------------------- trích một thẻ (mô hình)
def extract(doc_id: str, llm: SyncLLM | None = None) -> dict:
    """Trích và lưu thẻ cho một văn bản. Trả {status, …}."""
    from services.ingest.models import Document

    with session() as s:
        d = s.get(Document, doc_id)
        c = s.get(KnowledgeCard, doc_id)
        path = d.path if d else ""
        title, so_hieu, loai = (c.title, c.so_hieu, c.loai) if c else ("", "", "")
    if not path or not c:
        return {"status": THE_LOI, "reason": "Không tìm thấy văn bản trong sổ đăng ký"}
    meta, body = _frontmatter(path)
    t0 = time.monotonic()
    if len(body.strip()) < 80:
        return _save(doc_id, status=THE_BO_QUA, reason="Văn bản quá ngắn, không có nội dung để trích")
    text = truncate_tokens(body, S.card_max_tokens)
    head = f"VĂN BẢN: {title}\nSỐ, KÝ HIỆU: {so_hieu or 'không rõ'}\nLOẠI: {loai}\n"
    if meta.get("kinh_gui"):
        head += f"KÍNH GỬI: {'; '.join(map(str, meta['kinh_gui']))}\n"
    try:
        out = (llm or SyncLLM()).chat_json([{"role": "system", "content": prompt("the-tri-thuc")},
                                            {"role": "user", "content": f"{head}\nNỘI DUNG:\n{text}"}],
                                           schema=SCHEMA, model=S.model_main, max_tokens=1400, task="the-tri-thuc")
    except LLMError as e:
        return _save(doc_id, status=THE_LOI, reason=f"Lỗi mô hình: {str(e)[:250]}")
    qd, d1 = verify_items(out.get("quan_diem"), body)
    kn, d2 = verify_items(out.get("kien_nghi"), body)
    van_de = [nfc(str(x)).strip() for x in out.get("van_de") or [] if str(x).strip()][:5]
    tom_tat = nfc(str(out.get("tom_tat") or "")).strip()
    if numbers(tom_tat) - numbers(body):
        tom_tat = ""  # tóm tắt có số liệu lạ → bỏ, giữ các ý đã kiểm chứng
    refs = D.references(D.Doc("VB", title, body, {"so_hieu": so_hieu}))
    reason = f"Đã loại {d1 + d2} ý có số liệu không có trong văn bản" if d1 + d2 else ""
    if len(body) > len(text) + 200:
        reason = (reason + "; " if reason else "") + "Văn bản dài: chỉ trích phần đầu"
    return _save(doc_id, status=THE_XONG, reason=reason, tom_tat=tom_tat, van_de=van_de, quan_diem=qd, kien_nghi=kn,
                 can_cu=refs, seconds=int(time.monotonic() - t0))


def _save(doc_id: str, **kw) -> dict:
    with session() as s:
        c = s.get(KnowledgeCard, doc_id)
        if c:
            for k, v in kw.items():
                setattr(c, k, v)
    return kw


# ---------------------------------------------------------------- lượt chạy nền
def _lock(ttl: int) -> bool:
    from aicommon.priority import _sync
    try:
        return bool(_sync().set(LOCK, "1", nx=True, ex=ttl))
    except Exception:
        return True  # không có Redis (chạy thử): không khóa


def _unlock():
    from aicommon.priority import _sync
    try:
        _sync().delete(LOCK)
    except Exception:
        pass


def tasks_busy() -> int:
    """Tác vụ dài của người dùng đang chạy hoặc đang chờ: thẻ tri thức nhường trước."""
    with session() as s:
        return s.scalar(select(func.count()).select_from(Task).where(Task.status.in_(ACTIVE))) or 0


def run_batch(limit: int | None = None) -> dict:
    """Một lượt: đồng bộ sổ đăng ký → trích tối đa `limit` thẻ (văn bản mới ban hành trước) → cập nhật bộ văn phong."""
    limit = S.card_batch if limit is None else limit
    if not _lock(ttl=3600):
        return {"bo_qua": "Đang có lượt trích thẻ khác chạy"}
    stats = {"xong": 0, "loi": 0, "bo_qua": 0}
    try:
        stats["dong_bo"] = sync_registry()
        with session() as s:
            ids = list(s.scalars(select(KnowledgeCard.doc_id).where(KnowledgeCard.status == THE_CHO)
                                 .order_by(KnowledgeCard.ngay_ban_hanh.desc()).limit(limit)))
        llm = SyncLLM()
        for doc_id in ids:
            if tasks_busy():
                stats["dung_som"] = "Nhường cho tác vụ của người dùng"
                break
            wait_idle()
            r = extract(doc_id, llm)
            stats[{THE_XONG: "xong", THE_LOI: "loi"}.get(r["status"], "bo_qua")] += 1
            log.info("Thẻ tri thức %s: %s %s", doc_id, r["status"], r.get("reason", ""), extra={"event": "card.extract"})
        if stats["xong"]:
            from .van_phong import rebuild
            stats["van_phong"] = rebuild()
    finally:
        _unlock()
    return stats


def card_out(c: KnowledgeCard, full: bool = True) -> dict:
    d = {"doc_id": c.doc_id, "status": c.status, "reason": c.reason, "title": c.title, "so_hieu": c.so_hieu,
         "loai": c.loai, "ngay_ban_hanh": c.ngay_ban_hanh, "do_mat": c.do_mat, "co_quan_lien_quan": c.co_quan_lien_quan,
         "chu_de": c.chu_de, "kinh_gui": c.kinh_gui, "ban_nhap": c.ban_nhap, "khong_dung": c.khong_dung,
         "van_de": c.van_de, "tom_tat": c.tom_tat, "edited_by": c.edited_by, "updated_at": c.updated_at,
         "ten_tep": c.ten_tep, "thu_muc": c.thu_muc, "link": f"/tai-lieu?xem={c.doc_id}",
         "so_quan_diem": len(c.quan_diem or []), "so_kien_nghi": len(c.kien_nghi or [])}
    if full:
        d.update(quan_diem=c.quan_diem, kien_nghi=c.kien_nghi, can_cu=c.can_cu, nguoi_ky=c.nguoi_ky)
    return d


def cards_for(user, doc_ids: list[str]) -> list[dict]:
    """Thẻ đã trích của các văn bản (giai đoạn 3: tiền lệ) – chỉ thẻ người dùng được xem, không bản nháp, không bị loại."""
    from aicommon.security import can_access
    if not doc_ids:
        return []
    with session() as s:
        rows = s.scalars(select(KnowledgeCard).where(KnowledgeCard.doc_id.in_(doc_ids), KnowledgeCard.status == THE_XONG,
                                                     KnowledgeCard.khong_dung.is_(False), KnowledgeCard.ban_nhap.is_(False)))
        by = {c.doc_id: card_out(c) for c in rows if can_access(user, c.do_mat, c.don_vi) and user.cat_ok("tham_muu")}
    return [by[i] for i in doc_ids if i in by]
