"""Nạp kho văn bản theo LÔ (cả thư mục) – dùng chung cho giao diện (1.6.0, chọn thư mục trên trình duyệt) và
công cụ dòng lệnh tools.import_archive.

    Thư mục cấp 1 = cơ quan nhận/gửi; cấp 2 trở xuống = chủ đề (folder_meta – phía trình duyệt tính từ đường dẫn tương đối)
    BẢN NHÁP: trong cùng thư mục, các tệp nội dung gần trùng (MinHash ≥ ngưỡng) là các phiên bản của một văn bản →
              giữ một BẢN CHÍNH (có số hiệu → sửa sau cùng → tên không kiểu nháp → dài hơn); còn lại ban_nhap = true.
              Tệp ĐỨNG RIÊNG luôn dùng làm tiền lệ, kể cả tệp dự thảo chưa có số (kho đơn vị thường chỉ lưu bản dự thảo).

Lô trên giao diện không chạy chờ (không chiếm tiến trình nền): check(lo) kiểm tra, chưa xử lý xong thì tự hẹn kiểm tra
lại sau BATCH_POLL_S giây; xong → đánh dấu bản nháp → đưa từng văn bản vào hàng đợi duyệt (nếu chọn duyệt cả lô).
"""
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from aicommon.audit import emit
from aicommon.db import session
from aicommon.markdown import dump_frontmatter, slugify, split_frontmatter
from aicommon.security import UserCtx
from aicommon.text import unaccent

from .models import CHO_DUYET, DANG_DUYET, DANG_XU_LY, MOI, Batch, Job

log = logging.getLogger("ingest.batch")
BATCH_POLL_S = int(os.getenv("INGEST_BATCH_POLL_S", "20"))  # [TINH CHỈNH] chu kỳ kiểm tra lô đang xử lý (giây)
BATCH_MAX_H = 12           # quá thời gian này mà còn tệp chưa xử lý xong → dừng theo dõi, báo lỗi

# [TINH CHỈNH] Tên tệp gợi ý bản nháp, bản trung gian (so khớp không dấu, chữ thường)
DRAFT_NAME = re.compile(r"(nhap|draft|du[\s_.-]*thao|ban[\s_.-]*sua|sua[\s_.-]*(lai|doi)|chinh[\s_.-]*sua|"
                        r"\bv[\s_.-]?\d+\b|\bver[\s_.-]?\d+|\(\d+\)|\bcopy\b|\bold\b|\bcu\b|\btam\b|\bbk\b|backup)")


def is_draft_name(name: str) -> bool:
    return bool(DRAFT_NAME.search(unaccent(Path(name).stem).lower()))


def doc_id_a(meta: dict, jid: str) -> str:
    base = slugify(str(meta.get("so_hieu") or meta.get("ten") or "TL"))[:40]
    return f"TL-{base}-{jid[:6]}"


def group_drafts(items: list[dict], threshold: float = 0.8) -> None:
    """Đánh dấu bản nháp TRONG TỪNG THƯ MỤC. Mỗi item: {ten_tep, thu_muc, mh (MinHash), so_hieu, ngay_sua_tep, size}.
    Ghi item["ban_nhap"], item["ly_do_nhap"], item["ban_chinh"] (tên tệp bản chính)."""
    by_dir: dict[str, list[dict]] = {}
    for it in items:
        it.setdefault("ban_nhap", False)
        by_dir.setdefault(it["thu_muc"], []).append(it)
    for group in by_dir.values():
        parent = list(range(len(group)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                if group[i]["mh"] is not None and group[j]["mh"] is not None \
                        and group[i]["mh"].jaccard(group[j]["mh"]) >= threshold:
                    parent[find(i)] = find(j)
        clusters: dict[int, list[dict]] = {}
        for i, it in enumerate(group):
            clusters.setdefault(find(i), []).append(it)
        for cl in clusters.values():
            if len(cl) == 1:
                continue  # tệp đứng riêng: luôn là bản dùng làm tiền lệ
            main = max(cl, key=lambda x: (bool(x.get("so_hieu")), x.get("ngay_sua_tep") or "",
                                          not is_draft_name(x["ten_tep"]), x.get("size", 0)))
            for it in cl:
                if it is not main:
                    sim = it["mh"].jaccard(main["mh"])
                    it.update(ban_nhap=True, ban_chinh=main["ten_tep"],
                              ly_do_nhap=f"Phiên bản khác của “{main['ten_tep']}” (giống {round(sim * 100)}%)")


def pending_a(j: Job, user: UserCtx, doc_id: str = "") -> dict:
    """Chuẩn bị duyệt Luồng A (phần nặng – lập chỉ mục – chạy ở worker.approve_job)."""
    meta = {k: v for k, v in j.meta.items() if not k.startswith("_")}
    did = doc_id or j.doc_id or doc_id_a(meta, j.id)
    md = dump_frontmatter({"id": did, **meta, "nguoi_duyet": user.username}, split_frontmatter(j.markdown)[1])
    return {"track": "A", "doc_id": did, "md": md, "meta": meta, "from": j.status, "user": user.model_dump()}


def jobs_of(s, lo: str) -> list[Job]:
    return list(s.scalars(select(Job).where(Job.meta["lo"].as_string() == lo).order_by(Job.created_at)))


def check(lo: str) -> bool:
    """Một lượt kiểm tra lô. Trả True khi đã xong phần việc của lô (không cần hẹn kiểm tra lại)."""
    from .cleaning import minhash
    from .worker import approve as approve_task
    with session() as s:
        b = s.get(Batch, lo)
        if not b or b.status not in ("dang_xu_ly",):
            return True
        jobs = jobs_of(s, lo)
        pending = [j for j in jobs if j.status in (MOI, DANG_XU_LY)]
        if pending:
            age = datetime.now(timezone.utc) - (b.created_at if b.created_at.tzinfo else b.created_at.replace(tzinfo=timezone.utc))
            if age > timedelta(hours=BATCH_MAX_H):
                b.status, b.error = "loi", f"Quá {BATCH_MAX_H} giờ còn {len(pending)} tệp chưa xử lý xong – xem Tiến trình nạp."
                return True
            b.stats = {**(b.stats or {}), "dang_xu_ly": len(pending)}
            return False
        # ---- tất cả đã xử lý: đánh dấu bản nháp trong từng thư mục
        items = []
        for j in jobs:
            if j.status != CHO_DUYET:
                continue
            m = j.meta or {}
            items.append({"job": j, "ten_tep": m.get("ten_tep") or j.filename, "thu_muc": m.get("thu_muc", ""),
                          "so_hieu": m.get("so_hieu", ""), "ngay_sua_tep": m.get("ngay_sua_tep", ""), "size": j.size,
                          "mh": minhash(j.markdown) if (j.markdown or "").strip() else None})
        group_drafts(items, float((b.options or {}).get("nguong_nhap") or 0.8))
        n_draft = 0
        for it in items:
            if it["ban_nhap"]:
                n_draft += 1
                it["job"].meta = {**it["job"].meta, "ban_nhap": True, "ban_chinh": it.get("ban_chinh", ""),
                                  "ly_do_nhap": it.get("ly_do_nhap", "")}
        user = UserCtx(**b.user)
        approve_ids = []
        if (b.options or {}).get("duyet") and user.has("reviewer", "admin"):
            for it in items:
                j = it["job"]
                j.meta = {**j.meta, "_approve": pending_a(j, user)}
                j.status, j.target, j.doc_id, j.error = DANG_DUYET, "A", j.meta["_approve"]["doc_id"], ""
                approve_ids.append(j.id)
        b.status = "dang_duyet" if approve_ids else "xong"
        b.stats = {**(b.stats or {}), "dang_xu_ly": 0, "ban_nhap": n_draft, "cho_duyet": len(items) - len(approve_ids),
                   "dua_duyet": len(approve_ids)}
        uname = b.uploader
    for jid in approve_ids:
        approve_task.delay(jid)
    emit(uname, "ingest.batch_done", lo, {"ban_nhap": n_draft, "duyet": len(approve_ids)})
    log.info("Lô %s: %d văn bản, %d bản nháp, đưa duyệt %d", lo, len(items), n_draft, len(approve_ids))
    return True


def summary(s, b: Batch) -> dict:
    """Trạng thái lô kèm danh sách từng tệp (giao diện, báo cáo)."""
    jobs = jobs_of(s, b.id)
    count: dict[str, int] = {}
    rows = []
    for j in jobs:
        count[j.status] = count.get(j.status, 0) + 1
        m = j.meta or {}
        rows.append({"job_id": j.id, "tep": "/".join(x for x in (m.get("thu_muc"), m.get("ten_tep") or j.filename) if x),
                     "trang_thai": j.status, "co_quan": m.get("co_quan_lien_quan", ""), "chu_de": m.get("chu_de", ""),
                     "so_hieu": m.get("so_hieu", ""), "ten": m.get("trich_yeu") or m.get("ten", ""), "loai": m.get("loai", ""),
                     "do_mat": int(m.get("do_mat", 0) or 0), "ban_nhap": bool(m.get("ban_nhap")),
                     "ly_do": m.get("ly_do_nhap") or j.error or j.reject_reason or "", "doc_id": j.doc_id})
    status = b.status
    if status == "dang_duyet" and not count.get(DANG_DUYET):
        status = "xong"
        with session() as s2:
            x = s2.get(Batch, b.id)
            if x and x.status == "dang_duyet":
                x.status = "xong"
    return {"id": b.id, "ten": b.ten, "status": status, "options": b.options, "stats": b.stats, "dem": count,
            "so_tep": len(jobs), "bo_qua": b.skipped, "error": b.error, "created_at": b.created_at,
            "updated_at": b.updated_at, "uploader": b.uploader, "rows": rows}
