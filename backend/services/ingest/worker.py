"""Tác vụ nền của phân hệ nạp:
    process : chuyển đổi → làm sạch → metadata → chất lượng → trùng lặp           (sau khi tải lên)
    approve : lập chỉ mục (Luồng A, B) và ghi kho Git văn bản chuẩn (Luồng B cấp 2) (sau khi bấm duyệt)"""
import logging
from pathlib import Path

from sqlalchemy import select

from aicommon.audit import emit
from aicommon.config import get_settings
from aicommon.db import init_db, session, utcnow
from aicommon.internal import ServiceError, SyncSvc
from aicommon.markdown import split_frontmatter
from aicommon.guard import stamp_level
from aicommon.queue import celery_app
from aicommon.security import DO_MAT, UserCtx

from . import hanh_chinh
from .cleaning import clean_markdown, minhash, minhash_from, quality
from .convert import convert
from .metadata import extract
from .models import CHO_DUYET, DA_DUYET, DANG_DUYET, DANG_XU_LY, LOI, TU_CHOI, Document, Job
from .registry import upsert_document

log = logging.getLogger("ingest.worker")
S = get_settings()
_inited = False


def _init():
    global _inited
    if not _inited:
        init_db()
        _inited = True


def process_job(job_id: str):
    _init()
    with session() as s:
        job = s.get(Job, job_id)
        if not job:
            return
        job.status, job.error = DANG_XU_LY, ""
        path, fname, user_meta = job.original_path, job.filename, dict(job.meta or {})
    try:
        data = Path(path).read_bytes() if path else b""
        keep: dict = {}
        if user_meta.pop("_markdown_input", False):
            with session() as s:
                kind, md, ocr, warns = "md", s.get(Job, job_id).markdown, False, []
        else:
            kind, md, ocr, warns = convert(data, fname, keep)
        # nạp hàng loạt kho văn bản (tools.import_archive): chỉ trích metadata bằng quy tắc, không gọi mô hình
        use_llm = not user_meta.pop("_chi_quy_tac", False)
        fm, md, _ = split_frontmatter(md)  # frontmatter có sẵn (tệp .md chuẩn) được giữ làm metadata
        # thể thức hành chính (Kính gửi, V/v, Nơi nhận, người ký, ký hiệu "M") – đọc trên .docx trước khi làm sạch
        form = hanh_chinh.from_docx(keep["docx"]) if keep.get("docx") else hanh_chinh.from_text(md)
        md, w2, stats = clean_markdown(md)
        warns += w2
        meta = extract(md, use_llm=use_llm)
        meta.update({k: v for k, v in form.items() if k != "do_mat" and v not in (None, "", [])})
        meta.update({k: v for k, v in fm.items() if v not in (None, "", [])})
        meta.update({k: v for k, v in user_meta.items() if v not in (None, "", [])})  # người nạp quyết định độ mật, đơn vị
        meta = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in meta.items()}
        meta["do_mat"] = int(meta.get("do_mat", 0) or 0)
        # độ mật nhận ra trên văn bản (dấu MẬT/TỐI MẬT, ký hiệu "M" trong khối Nơi nhận) cao hơn mức khai báo → nâng lên
        found = max(int(form.get("do_mat", 0)), stamp_level(md[:4000] + "\n" + md[-4000:]))
        if found > meta["do_mat"]:
            warns.append(f"Văn bản mang ký hiệu độ mật “{DO_MAT.get(found, found)}”"
                         + (" (chữ M trong khối Nơi nhận)" if form.get("do_mat") else "")
                         + f" – độ mật đã được nâng từ “{DO_MAT.get(meta['do_mat'])}” lên “{DO_MAT.get(found)}”.")
            meta["do_mat"] = found
            # tệp gốc chuyển sang thư mục kho Mật (1.6.0)
            try:
                if path and found >= 1 and "/mat/" not in path.replace("\\", "/"):
                    dst = Path(S.data_dir) / "mat" / "originals" / Path(path).name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    Path(path).replace(dst)
                    path = str(dst)
                    with session() as s2:
                        s2.get(Job, job_id).original_path = path
            except OSError as e:
                log.warning("Không chuyển được tệp gốc %s sang kho Mật: %s", job_id, e)
        q = quality(md, ocr, warns)
        q["thong_ke"] = stats
        # phát hiện gần trùng với tài liệu đã có
        mh = minhash(md)
        dups = []
        with session() as s:
            for d in s.scalars(select(Document).where(Document.minhash.is_not(None))):
                sim = mh.jaccard(minhash_from(d.minhash))
                if sim >= 0.8:
                    dups.append({"doc_id": d.doc_id, "title": d.title, "tuong_dong": round(sim, 3)})
        if dups:
            warns.append(f"Phát hiện {len(dups)} tài liệu gần trùng – xem xét liên kết phiên bản thay vì nạp mới.")
        with session() as s:
            job = s.get(Job, job_id)
            job.kind, job.markdown, job.meta, job.quality = kind, md, meta, q
            job.warnings, job.duplicates = warns, sorted(dups, key=lambda x: -x["tuong_dong"])
            if meta["do_mat"] > S.system_max_clearance:
                job.status = TU_CHOI
                job.reject_reason = "Tài liệu có độ mật vượt cấp độ hệ thống được phép xử lý."
            else:
                job.status = CHO_DUYET
        emit("system", "ingest.processed", job_id, {"kind": kind, "diem": q["diem"], "canh_bao": len(warns)})
    except Exception as e:
        log.exception("Lỗi xử lý tác vụ %s", job_id)
        with session() as s:
            job = s.get(Job, job_id)
            job.status, job.error = LOI, str(e)[:2000]


@celery_app.task(name="ingest.process", bind=True, max_retries=2, default_retry_delay=60)
def process(self, job_id: str):
    process_job(job_id)


# [TINH CHỈNH] Thời gian chờ tối đa cho một lần lập chỉ mục / ghi kho (giây). Tài liệu dài trên CPU: sinh vector
# hàng trăm đoạn có thể mất nhiều phút.
APPROVE_TIMEOUT_S = 3600


def approve_job(job_id: str):
    """Thực hiện phần nặng của việc duyệt (đã kiểm tra quyền, điều kiện ở API). Lỗi → trả tác vụ về trạng thái
    chờ duyệt trước đó kèm nguyên nhân để duyệt lại; lập chỉ mục và ghi kho đều ghi đè an toàn (idempotent)."""
    _init()
    S.service_name = "ingest"  # danh tính dịch vụ khi gọi exact-svc /kb/commit, search-svc /index
    with session() as s:
        j = s.get(Job, job_id)
        p = (j.meta or {}).get("_approve") if j else None
        if not j or j.status != DANG_DUYET or not p:
            return
    user = UserCtx(**p["user"])
    search, exact = SyncSvc(S.search_url, timeout=APPROVE_TIMEOUT_S), SyncSvc(S.exact_url, timeout=APPROVE_TIMEOUT_S)
    try:
        commit = ""
        if p["track"] == "B":
            r = exact.call("POST", "/kb/commit", user, json={"doc_id": p["doc_id"], "content": p["md"],
                                                            "author": user.username, "message": p["message"]})
            commit = r["commit"]
        search.call("POST", "/index", user, json={"doc_id": p["doc_id"], "markdown": p["md"], "title": p["meta"].get("ten", ""),
                                                 "meta": p["meta"], "nguon": p["track"]})
        with session() as s:
            j = s.get(Job, job_id)
            upsert_document(s, p["doc_id"], p["track"], p["meta"], j, p["md"], commit=commit)
            j.status, j.doc_id, j.error = DA_DUYET, p["doc_id"], ""
            if p["track"] == "B":
                j.markdown = p["md"]
            j.approvals = [*j.approvals, {"user": user.username, "at": utcnow().isoformat(), "track": p["track"]}]
            j.meta = {k: v for k, v in j.meta.items() if k != "_approve"}
        if p["track"] == "A":
            emit(user.username, "ingest.approve", job_id, {"track": "A", "doc_id": p["doc_id"]})
        else:
            emit(user.username, "ingest.approve_l2", job_id, {"track": "B", "doc_id": p["doc_id"], "commit": commit})
        log.info("Đã duyệt %s → %s (Luồng %s)", job_id, p["doc_id"], p["track"], extra={"event": "ingest.approved"})
    except Exception as e:
        detail = e.detail if isinstance(e, ServiceError) else f"{type(e).__name__}: {e}"
        log.warning("Ghi vào kho lỗi %s: %s", job_id, detail)
        with session() as s:
            j = s.get(Job, job_id)
            j.status = p.get("from") or CHO_DUYET
            j.error = f"Duyệt chưa hoàn tất – {detail}"[:2000]
            j.meta = {k: v for k, v in j.meta.items() if k != "_approve"}


@celery_app.task(name="ingest.approve")
def approve(job_id: str):
    approve_job(job_id)


@celery_app.task(name="ingest.batch")
def batch_check(lo: str):
    """Theo dõi lô nạp cả thư mục (1.6.0): chưa xử lý xong → hẹn kiểm tra lại, không giữ tiến trình nền chờ."""
    _init()
    from .batch import BATCH_POLL_S, check
    if not check(lo):
        batch_check.apply_async((lo,), countdown=BATCH_POLL_S)
