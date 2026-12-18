"""Cấu hình hệ thống chỉnh trên giao diện Quản trị (1.7.0) – bảng sys_cai_dat: khóa → giá trị JSON.

Khác tham số .env (cần khởi động lại): các cờ ở đây đổi được khi hệ thống đang chạy, có hiệu lực ở mọi dịch vụ sau tối đa
CACHE_S giây. Chỉ quản trị hệ thống (quyền "quan_tri") được sửa – qua gateway /api/admin/cai-dat; mọi thay đổi ghi kiểm toán.

    duyet_2_buoc   bật (mặc định): văn bản chuẩn (Luồng B) duyệt hai bước bởi hai cán bộ khác nhau;
                   tắt: một cán bộ kiểm duyệt duyệt một lần là ghi vào kho văn bản chuẩn.
"""
import time

from sqlalchemy import JSON, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, init_db, session, utcnow

CACHE_S = 5  # [TINH CHỈNH] thời gian lưu đệm cấu hình ở mỗi tiến trình (giây)

DEFAULTS: dict[str, object] = {"duyet_2_buoc": True}
LABELS: dict[str, dict[str, str]] = {
    "duyet_2_buoc": {
        "ten": "Duyệt văn bản chuẩn hai bước",
        "mo_ta": "Văn bản chuẩn (Luồng B) phải qua duyệt cấp 1 và cấp 2 do hai cán bộ khác nhau thực hiện. "
                 "Tắt: một cán bộ kiểm duyệt duyệt một lần là ghi vào kho văn bản chuẩn. "
                 "Quản trị hệ thống luôn được duyệt ở mọi bước.",
        "nhom": "Kiểm duyệt dữ liệu",
    },
}


class CaiDat(Base):
    __tablename__ = "sys_cai_dat"
    khoa: Mapped[str] = mapped_column(String(64), primary_key=True)
    gia_tri: Mapped[object] = mapped_column(JSON)
    nguoi_sua: Mapped[str] = mapped_column(String(128), default="")
    updated_at = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


_ready = False
_cache: tuple[float, dict] | None = None


def _ensure():
    global _ready
    if not _ready:
        init_db([CaiDat.__table__])
        _ready = True


def _load() -> dict:
    global _cache
    now = time.monotonic()
    if _cache and now - _cache[0] < CACHE_S:
        return _cache[1]
    _ensure()
    with session() as s:
        rows = {r.khoa: r for r in s.query(CaiDat).all()}
        data = {k: (rows[k].gia_tri if k in rows else v) for k, v in DEFAULTS.items()}
        meta = {k: {"nguoi_sua": rows[k].nguoi_sua, "updated_at": rows[k].updated_at} for k in rows}
    _cache = (now, {"values": data, "meta": meta})
    return _cache[1]


def get(key: str):
    """Giá trị hiện hành; CSDL lỗi → giá trị mặc định (an toàn: duyệt hai bước)."""
    try:
        return _load()["values"].get(key, DEFAULTS.get(key))
    except Exception:
        return DEFAULTS.get(key)


def listing() -> list[dict]:
    d = _load()
    return [{"khoa": k, "gia_tri": d["values"][k], "mac_dinh": DEFAULTS[k], **LABELS.get(k, {}),
             **d["meta"].get(k, {"nguoi_sua": "", "updated_at": None})} for k in DEFAULTS]


def put(key: str, value, username: str):
    global _cache
    if key not in DEFAULTS:
        raise KeyError(key)
    if type(value) is not type(DEFAULTS[key]):
        raise ValueError(f"Giá trị của {key} phải có kiểu {type(DEFAULTS[key]).__name__}")
    _ensure()
    with session() as s:
        row = s.get(CaiDat, key)
        if row:
            row.gia_tri, row.nguoi_sua = value, username
        else:
            s.add(CaiDat(khoa=key, gia_tri=value, nguoi_sua=username))
    _cache = None
