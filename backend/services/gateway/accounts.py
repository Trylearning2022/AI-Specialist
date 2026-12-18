"""Tài khoản, phòng ban, vai trò (1.6.0) – phân quyền theo chức năng và phạm vi dữ liệu, quản trị trên giao diện.

    Phòng ban  (auth_phong_ban)  cây trực thuộc: Ban → phòng → tổ (ma_cha). Mã phòng ban = mã "đơn vị" gắn trên tài liệu.
    Vai trò    (auth_vai_tro)    quyền chức năng (authz.PERMS) + phạm vi đơn vị (phòng ban / kèm trực thuộc / toàn đơn vị)
                                 + danh mục được xem, được nạp (authz.CATS) + cấp độ mật tối đa; có thể gắn với một phòng ban
    Tài khoản  (auth_tai_khoan)  phòng ban, các vai trò, cấp độ mật được cấp, khóa/mở. Tạo tài khoản → tạo người dùng
                                 Keycloak (mật khẩu tạm, bắt buộc đổi mật khẩu + cài OTP khi đăng nhập lần đầu).

Quyền hiệu lực = hợp quyền các vai trò; cấp độ mật = min(cấp độ cấp cho tài khoản, cấp độ tối đa của vai trò) và bằng 0
nếu không có quyền "kho_mat". Nguyên tắc an toàn: không tự khóa / tự hạ quyền quản lý tài khoản của mình; chỉ cấp vai trò
có quyền và cấp độ mật không vượt quyền của chính người cấp; mọi thay đổi ghi nhật ký kiểm toán.
"""
import logging
import secrets
import string
import time

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import JSON, Boolean, DateTime, Integer, String, select
from sqlalchemy.orm import Mapped, mapped_column

from aicommon import sysconf
from aicommon.audit import emit
from aicommon.authz import CATS, PERMS, SCOPES, roles_from_perms
from aicommon.config import get_settings
from aicommon.db import Base, init_db, session, utcnow
from aicommon.security import UserCtx

log = logging.getLogger("gateway.accounts")
S = get_settings()
CACHE_S = 15   # [TINH CHỈNH] thời gian lưu đệm hồ sơ quyền (giây) – thay đổi phân quyền có hiệu lực tối đa sau chừng này


class PhongBan(Base):
    __tablename__ = "auth_phong_ban"
    ma: Mapped[str] = mapped_column(String(64), primary_key=True)
    ten: Mapped[str] = mapped_column(String(300))
    ma_cha: Mapped[str] = mapped_column(String(64), default="")
    thu_tu: Mapped[int] = mapped_column(Integer, default=0)


class VaiTro(Base):
    __tablename__ = "auth_vai_tro"
    ma: Mapped[str] = mapped_column(String(64), primary_key=True)
    ten: Mapped[str] = mapped_column(String(300))
    mo_ta: Mapped[str] = mapped_column(String(1000), default="")
    phong_ban: Mapped[str] = mapped_column(String(64), default="")      # "" = dùng chung toàn đơn vị
    quyen: Mapped[list] = mapped_column(JSON, default=list)
    pham_vi: Mapped[str] = mapped_column(String(16), default="phong_ban")
    danh_muc: Mapped[list] = mapped_column(JSON, default=list)          # được xem; [] = mọi danh mục
    nap_danh_muc: Mapped[list] = mapped_column(JSON, default=list)      # được nạp; [] = mọi danh mục
    cap_do_toi_da: Mapped[int] = mapped_column(Integer, default=0)
    he_thong: Mapped[bool] = mapped_column(Boolean, default=False)      # vai trò mặc định – không xóa được


class TaiKhoan(Base):
    __tablename__ = "auth_tai_khoan"
    username: Mapped[str] = mapped_column(String(128), primary_key=True)
    ho_ten: Mapped[str] = mapped_column(String(300), default="")
    email: Mapped[str] = mapped_column(String(300), default="")
    phong_ban: Mapped[str] = mapped_column(String(64), default="")
    vai_tro: Mapped[list] = mapped_column(JSON, default=list)
    cap_do: Mapped[int] = mapped_column(Integer, default=0)
    khoa: Mapped[bool] = mapped_column(Boolean, default=False)
    kc_id: Mapped[str] = mapped_column(String(64), default="")
    nguoi_tao: Mapped[str] = mapped_column(String(128), default="")
    created_at = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


SEED_ROLES = [
    {"ma": "can_bo", "ten": "Cán bộ", "mo_ta": "Hỏi đáp, tóm tắt, soạn thảo, tổng hợp; xem, nạp tài liệu của phòng ban",
     "quyen": ["tro_chuyen", "ho_tro", "tom_tat", "soan_thao", "tong_hop", "du_lieu_xem", "du_lieu_nap"],
     "pham_vi": "phong_ban", "cap_do_toi_da": 0},
    {"ma": "kiem_duyet", "ten": "Cán bộ kiểm duyệt dữ liệu", "mo_ta": "Như cán bộ; kiểm duyệt tài liệu, giám định dữ liệu",
     "quyen": ["tro_chuyen", "ho_tro", "tom_tat", "soan_thao", "tong_hop", "du_lieu_xem", "du_lieu_nap",
               "du_lieu_duyet", "giam_dinh"], "pham_vi": "phong_ban_con", "cap_do_toi_da": 0},
    {"ma": "can_bo_mat", "ten": "Cán bộ được truy cập kho Mật", "mo_ta": "Bổ sung cho vai trò khác: xem, nạp tài liệu Mật",
     "quyen": ["kho_mat"], "pham_vi": "phong_ban", "cap_do_toi_da": 1},
    {"ma": "quan_tri", "ten": "Quản trị hệ thống", "mo_ta": "Toàn quyền, quản lý tài khoản",
     "quyen": list(PERMS), "pham_vi": "tat_ca", "cap_do_toi_da": 3},
]
_ready = False
_cache: dict[str, tuple[float, dict | None]] = {}


def ensure():
    global _ready
    if _ready:
        return
    init_db([PhongBan.__table__, VaiTro.__table__, TaiKhoan.__table__])
    with session() as s:
        for r in SEED_ROLES:
            if not s.get(VaiTro, r["ma"]):
                s.add(VaiTro(**r, he_thong=True))
    _ready = True


def invalidate(username: str | None = None):
    if username:
        _cache.pop(username, None)
    else:
        _cache.clear()


def _descendants(s, ma: str) -> list[str]:
    all_ = list(s.scalars(select(PhongBan)))
    out, todo = [], [ma]
    while todo:
        x = todo.pop()
        out.append(x)
        todo += [p.ma for p in all_ if p.ma_cha == x and p.ma not in out]
    return out


def profile(username: str) -> dict | None:
    """Quyền hiệu lực của tài khoản đã khai báo; None nếu chưa khai báo (dùng quyền mặc định theo Keycloak)."""
    now = time.monotonic()
    hit = _cache.get(username)
    if hit and now - hit[0] < CACHE_S:
        return hit[1]
    ensure()
    with session() as s:
        a = s.get(TaiKhoan, username)
        if not a:
            out = None
        else:
            roles = [r for r in (s.get(VaiTro, m) for m in a.vai_tro or []) if r]
            perms = list(dict.fromkeys(p for r in roles for p in r.quyen or [] if p in PERMS))
            scope = "tat_ca" if any(r.pham_vi == "tat_ca" for r in roles) else \
                "phong_ban_con" if any(r.pham_vi == "phong_ban_con" for r in roles) else "phong_ban"
            if scope == "tat_ca":
                units = ["*"]
            elif a.phong_ban:
                units = _descendants(s, a.phong_ban) if scope == "phong_ban_con" else [a.phong_ban]
            else:
                units = []
            cats = [] if any(not r.danh_muc for r in roles) else list(dict.fromkeys(c for r in roles for c in r.danh_muc))
            nap = [] if any(not r.nap_danh_muc for r in roles) else list(dict.fromkeys(c for r in roles for c in r.nap_danh_muc))
            cap = min(a.cap_do, max((r.cap_do_toi_da for r in roles), default=0)) if "kho_mat" in perms else 0
            pb = s.get(PhongBan, a.phong_ban) if a.phong_ban else None
            out = {"name": a.ho_ten, "phong_ban_ten": pb.ten if pb else "", "perms": perms, "roles": roles_from_perms(perms), "units": units, "cats": cats,
                   "nap": nap, "clearance": cap, "phong_ban": a.phong_ban, "khoa": a.khoa}
    _cache[username] = (now, out)
    return out


def apply(user: UserCtx) -> UserCtx:
    """Ghi quyền hiệu lực vào ngữ cảnh người dùng (gateway gọi sau khi xác thực)."""
    try:
        p = profile(user.username)
    except Exception as e:  # CSDL lỗi: không chặn đăng nhập, dùng quyền mặc định theo Keycloak
        log.warning("Không đọc được hồ sơ phân quyền của %s: %s", user.username, e)
        p = None
    if p is None:
        return user
    if p["khoa"]:
        raise HTTPException(403, "Tài khoản đã bị khóa – liên hệ quản trị hệ thống")
    return user.model_copy(update={k: p[k] for k in ("perms", "roles", "units", "cats", "nap", "clearance", "phong_ban",
                                                     "phong_ban_ten")}
                           | ({"name": p["name"]} if p["name"] else {}))


def known(username: str) -> bool:
    try:
        return profile(username) is not None
    except Exception:
        return False


# ---------------------------------------------------------------- Keycloak (quản trị người dùng realm ai)
class KC:
    """Gọi Keycloak Admin REST bằng tài khoản quản trị (KC_BOOTSTRAP_ADMIN_*). Chế độ đăng nhập thử nghiệm: không gọi."""
    realm = "ai"

    @staticmethod
    def enabled() -> bool:
        return S.auth_mode != "dev" and bool(S.kc_admin_password)

    @staticmethod
    def _token() -> str:
        r = httpx.post(f"{S.kc_admin_url}/realms/master/protocol/openid-connect/token", timeout=15,
                       data={"grant_type": "password", "client_id": "admin-cli", "username": S.kc_admin_user,
                             "password": S.kc_admin_password})
        if r.status_code != 200:
            raise HTTPException(502, "Không đăng nhập được Keycloak bằng tài khoản quản trị (KC_BOOTSTRAP_ADMIN_*)")
        return r.json()["access_token"]

    @classmethod
    def call(cls, method: str, path: str, **kw) -> httpx.Response:
        r = httpx.request(method, f"{S.kc_admin_url}/admin/realms/{cls.realm}{path}", timeout=20,
                          headers={"Authorization": f"Bearer {cls._token()}"}, **kw)
        if r.status_code >= 400 and r.status_code != 404:
            detail = r.text[:300]
            if r.status_code == 409:
                raise HTTPException(409, "Tên đăng nhập hoặc email đã tồn tại trên Keycloak")
            raise HTTPException(502, f"Keycloak báo lỗi {r.status_code}: {detail}")
        return r

    @classmethod
    def find(cls, username: str) -> dict | None:
        r = cls.call("GET", "/users", params={"username": username, "exact": "true"})
        return (r.json() or [None])[0] if r.status_code == 200 else None

    @classmethod
    def create(cls, username: str, ho_ten: str, email: str, password: str) -> str:
        first, _, last = ho_ten.strip().rpartition(" ")
        r = cls.call("POST", "/users", json={
            "username": username, "enabled": True, "email": email or None, "firstName": first or ho_ten, "lastName": last,
            "requiredActions": ["UPDATE_PASSWORD", "CONFIGURE_TOTP"],
            "credentials": [{"type": "password", "value": password, "temporary": True}]})
        loc = r.headers.get("Location", "")
        return loc.rsplit("/", 1)[-1] if loc else (cls.find(username) or {}).get("id", "")

    @classmethod
    def set_enabled(cls, kc_id: str, enabled: bool):
        cls.call("PUT", f"/users/{kc_id}", json={"enabled": enabled})

    @classmethod
    def reset_password(cls, kc_id: str, password: str):
        cls.call("PUT", f"/users/{kc_id}/reset-password", json={"type": "password", "value": password, "temporary": True})
        cls.call("PUT", f"/users/{kc_id}", json={"requiredActions": ["UPDATE_PASSWORD"]})

    @classmethod
    def users(cls) -> list[dict]:
        r = cls.call("GET", "/users", params={"max": 1000, "briefRepresentation": "true"})
        return r.json() if r.status_code == 200 else []


def temp_password() -> str:
    """Mật khẩu tạm đạt chính sách realm (chữ hoa, chữ thường, số, ký tự đặc biệt), 14 ký tự."""
    alpha = string.ascii_letters + string.digits
    core = "".join(secrets.choice(alpha) for _ in range(10))
    return secrets.choice(string.ascii_uppercase) + core + secrets.choice(string.ascii_lowercase) + \
        secrets.choice(string.digits) + "@"


# ---------------------------------------------------------------- API quản trị (/api/admin/...)
router = APIRouter(prefix="/api/admin")
AUTH = None  # gateway gán hàm xác thực (services/gateway/app.authenticate)


def current(request: Request) -> UserCtx:
    return AUTH(request)


def _actor(user: UserCtx):
    if not user.can("tai_khoan"):
        raise HTTPException(403, "Chỉ cán bộ được giao quản lý tài khoản mới thực hiện được")
    ensure()


class PBIn(BaseModel):
    ma: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")
    ten: str = Field(min_length=2, max_length=300)
    ma_cha: str = ""
    thu_tu: int = 0


class VTIn(BaseModel):
    ma: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,62}$")
    ten: str = Field(min_length=2, max_length=300)
    mo_ta: str = Field("", max_length=1000)
    phong_ban: str = ""
    quyen: list[str] = Field(default_factory=list)
    pham_vi: str = "phong_ban"
    danh_muc: list[str] = Field(default_factory=list)
    nap_danh_muc: list[str] = Field(default_factory=list)
    cap_do_toi_da: int = Field(0, ge=0, le=3)


class TKIn(BaseModel):
    username: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{2,63}$")
    ho_ten: str = Field(min_length=2, max_length=300)
    email: str = Field("", max_length=300)
    phong_ban: str = ""
    vai_tro: list[str] = Field(default_factory=list)
    cap_do: int = Field(0, ge=0, le=3)


class TKEdit(BaseModel):
    ho_ten: str | None = Field(None, max_length=300)
    email: str | None = Field(None, max_length=300)
    phong_ban: str | None = None
    vai_tro: list[str] | None = None
    cap_do: int | None = Field(None, ge=0, le=3)


def _pb_out(p: PhongBan) -> dict:
    return {"ma": p.ma, "ten": p.ten, "ma_cha": p.ma_cha, "thu_tu": p.thu_tu}


def _vt_out(r: VaiTro) -> dict:
    return {k: getattr(r, k) for k in ("ma", "ten", "mo_ta", "phong_ban", "quyen", "pham_vi", "danh_muc", "nap_danh_muc",
                                       "cap_do_toi_da", "he_thong")}


def _tk_out(a: TaiKhoan) -> dict:
    return {k: getattr(a, k) for k in ("username", "ho_ten", "email", "phong_ban", "vai_tro", "cap_do", "khoa", "nguoi_tao",
                                       "created_at", "updated_at")} | {"keycloak": bool(a.kc_id)}


def _check_grant(s, user: UserCtx, vai_tro: list[str], cap_do: int):
    """Không cấp vượt quyền của chính người cấp: quyền của vai trò ⊆ quyền người cấp; cấp độ mật ≤ cấp độ người cấp."""
    mine = set(user.perms or [])
    for m in vai_tro:
        r = s.get(VaiTro, m)
        if not r:
            raise HTTPException(422, f"Vai trò không tồn tại: {m}")
        if mine and not set(r.quyen or []) <= mine:
            raise HTTPException(403, f"Không được cấp vai trò “{r.ten}” có quyền vượt quyền của chính đồng chí")
    if cap_do > user.clearance:
        raise HTTPException(403, "Không được cấp cấp độ mật cao hơn cấp độ của chính đồng chí")


@router.get("/quyen")
def catalog(user: UserCtx = Depends(current)):
    _actor(user)
    return {"quyen": PERMS, "danh_muc": CATS, "pham_vi": SCOPES, "keycloak": KC.enabled(),
            "cap_do_toi_da_he_thong": S.system_max_clearance}


@router.get("/phong-ban")
def pb_list(user: UserCtx = Depends(current)):
    _actor(user)
    with session() as s:
        return [_pb_out(p) for p in s.scalars(select(PhongBan).order_by(PhongBan.thu_tu, PhongBan.ten))]


@router.post("/phong-ban")
def pb_save(req: PBIn, user: UserCtx = Depends(current)):
    _actor(user)
    with session() as s:
        if req.ma_cha and req.ma_cha in _descendants(s, req.ma):  # gồm chính nó và các phòng ban trực thuộc
            raise HTTPException(422, "Phòng ban cấp trên không hợp lệ (vòng lặp trực thuộc)")
        if req.ma_cha and not s.get(PhongBan, req.ma_cha):
            raise HTTPException(422, "Phòng ban cấp trên không tồn tại")
        p = s.get(PhongBan, req.ma) or PhongBan(ma=req.ma)
        p.ten, p.ma_cha, p.thu_tu = req.ten, req.ma_cha, req.thu_tu
        s.add(p)
    invalidate()
    emit(user.username, "admin.phong_ban", req.ma, req.model_dump())
    return {"ok": True}


@router.delete("/phong-ban/{ma}")
def pb_delete(ma: str, user: UserCtx = Depends(current)):
    _actor(user)
    with session() as s:
        if s.scalars(select(PhongBan).where(PhongBan.ma_cha == ma)).first():
            raise HTTPException(409, "Phòng ban còn phòng ban trực thuộc")
        if s.scalars(select(TaiKhoan).where(TaiKhoan.phong_ban == ma)).first():
            raise HTTPException(409, "Phòng ban còn tài khoản – chuyển tài khoản sang phòng ban khác trước")
        p = s.get(PhongBan, ma)
        if p:
            s.delete(p)
    invalidate()
    emit(user.username, "admin.phong_ban_xoa", ma, {})
    return {"ok": True}


@router.get("/vai-tro")
def vt_list(user: UserCtx = Depends(current)):
    _actor(user)
    with session() as s:
        return [_vt_out(r) for r in s.scalars(select(VaiTro).order_by(VaiTro.he_thong.desc(), VaiTro.ten))]


@router.post("/vai-tro")
def vt_save(req: VTIn, user: UserCtx = Depends(current)):
    _actor(user)
    bad = [p for p in req.quyen if p not in PERMS] + [c for c in req.danh_muc + req.nap_danh_muc if c not in CATS]
    if bad or req.pham_vi not in SCOPES:
        raise HTTPException(422, f"Giá trị không hợp lệ: {', '.join(bad) or req.pham_vi}")
    if user.perms and not set(req.quyen) <= set(user.perms):
        raise HTTPException(403, "Không được tạo vai trò có quyền vượt quyền của chính đồng chí")
    with session() as s:
        if req.phong_ban and not s.get(PhongBan, req.phong_ban):
            raise HTTPException(422, "Phòng ban không tồn tại")
        r = s.get(VaiTro, req.ma) or VaiTro(ma=req.ma)
        if r.he_thong and r.ma == "quan_tri" and set(PERMS) - set(req.quyen):
            raise HTTPException(409, "Không bớt quyền của vai trò Quản trị hệ thống (tránh mất quyền quản trị)")
        for k, v in req.model_dump().items():
            setattr(r, k, v)
        s.add(r)
    invalidate()
    emit(user.username, "admin.vai_tro", req.ma, req.model_dump())
    return {"ok": True}


@router.delete("/vai-tro/{ma}")
def vt_delete(ma: str, user: UserCtx = Depends(current)):
    _actor(user)
    with session() as s:
        r = s.get(VaiTro, ma)
        if r and r.he_thong:
            raise HTTPException(409, "Vai trò mặc định của hệ thống không xóa được")
        if any(ma in (a.vai_tro or []) for a in s.scalars(select(TaiKhoan))):
            raise HTTPException(409, "Vai trò đang được gán cho tài khoản")
        if r:
            s.delete(r)
    invalidate()
    emit(user.username, "admin.vai_tro_xoa", ma, {})
    return {"ok": True}


@router.get("/tai-khoan")
def tk_list(user: UserCtx = Depends(current)):
    _actor(user)
    with session() as s:
        out = [_tk_out(a) for a in s.scalars(select(TaiKhoan).order_by(TaiKhoan.phong_ban, TaiKhoan.username))]
    chua = []
    if KC.enabled():  # tài khoản đã có trên Keycloak nhưng chưa khai báo phân quyền (dùng quyền mặc định)
        have = {a["username"] for a in out}
        try:
            chua = [{"username": u["username"], "ho_ten": " ".join(x for x in (u.get("firstName"), u.get("lastName")) if x),
                     "email": u.get("email") or ""} for u in KC.users() if u["username"] not in have]
        except HTTPException as e:
            log.warning("Không đọc được danh sách người dùng Keycloak: %s", e.detail)
    return {"tai_khoan": out, "chua_khai_bao": chua}


@router.post("/tai-khoan")
def tk_create(req: TKIn, user: UserCtx = Depends(current)):
    """Tạo tài khoản (hoặc khai báo phân quyền cho người dùng đã có trên Keycloak). Trả mật khẩu tạm MỘT LẦN."""
    _actor(user)
    password = ""
    with session() as s:
        if s.get(TaiKhoan, req.username):
            raise HTTPException(409, "Tài khoản đã được khai báo")
        if req.phong_ban and not s.get(PhongBan, req.phong_ban):
            raise HTTPException(422, "Phòng ban không tồn tại")
        _check_grant(s, user, req.vai_tro, req.cap_do)
    kc_id = ""
    if KC.enabled():
        ex = KC.find(req.username)
        if ex:
            kc_id = ex["id"]
        else:
            password = temp_password()
            kc_id = KC.create(req.username, req.ho_ten, req.email, password)
    with session() as s:
        s.add(TaiKhoan(**req.model_dump(), kc_id=kc_id, nguoi_tao=user.username))
    invalidate(req.username)
    emit(user.username, "admin.tai_khoan_tao", req.username,
         {k: v for k, v in req.model_dump().items() if k != "email"} | {"keycloak_moi": bool(password)})
    return {"ok": True, "mat_khau_tam": password,
            "ghi_chu": "Mật khẩu tạm chỉ hiển thị một lần; cán bộ phải đổi mật khẩu và cài OTP khi đăng nhập lần đầu."
            if password else ("Người dùng đã có trên Keycloak – chỉ khai báo phân quyền." if kc_id else "")}


@router.put("/tai-khoan/{username}")
def tk_edit(username: str, req: TKEdit, user: UserCtx = Depends(current)):
    _actor(user)
    with session() as s:
        a = s.get(TaiKhoan, username)
        if not a:
            raise HTTPException(404, "Không tìm thấy tài khoản")
        new_roles = req.vai_tro if req.vai_tro is not None else a.vai_tro
        new_cap = req.cap_do if req.cap_do is not None else a.cap_do
        _check_grant(s, user, [m for m in new_roles if m not in (a.vai_tro or [])], new_cap if req.cap_do is not None else 0)
        if username == user.username and req.vai_tro is not None:
            left = {p for m in new_roles for p in (s.get(VaiTro, m).quyen if s.get(VaiTro, m) else [])}
            if "tai_khoan" not in left:
                raise HTTPException(409, "Không tự bỏ quyền quản lý tài khoản của chính mình")
        if req.phong_ban and not s.get(PhongBan, req.phong_ban):
            raise HTTPException(422, "Phòng ban không tồn tại")
        for k, v in req.model_dump(exclude_none=True).items():
            setattr(a, k, v)
    invalidate(username)
    emit(user.username, "admin.tai_khoan_sua", username, req.model_dump(exclude_none=True, exclude={"email"}))
    return {"ok": True}


@router.post("/tai-khoan/{username}/khoa")
def tk_lock(username: str, user: UserCtx = Depends(current), mo: bool = False):
    _actor(user)
    if username == user.username:
        raise HTTPException(409, "Không tự khóa tài khoản của chính mình")
    with session() as s:
        a = s.get(TaiKhoan, username)
        if not a:
            raise HTTPException(404, "Không tìm thấy tài khoản")
        a.khoa = not mo
        kc_id = a.kc_id
    if kc_id and KC.enabled():
        KC.set_enabled(kc_id, mo)
    invalidate(username)
    emit(user.username, "admin.tai_khoan_mo" if mo else "admin.tai_khoan_khoa", username, {})
    return {"ok": True}


@router.post("/tai-khoan/{username}/mat-khau")
def tk_reset(username: str, user: UserCtx = Depends(current)):
    _actor(user)
    with session() as s:
        a = s.get(TaiKhoan, username)
        if not a:
            raise HTTPException(404, "Không tìm thấy tài khoản")
        kc_id = a.kc_id
    if not (kc_id and KC.enabled()):
        raise HTTPException(409, "Tài khoản không liên kết Keycloak – không đặt lại mật khẩu được")
    pw = temp_password()
    KC.reset_password(kc_id, pw)
    emit(user.username, "admin.tai_khoan_dat_lai_mat_khau", username, {})
    return {"ok": True, "mat_khau_tam": pw}


@router.delete("/tai-khoan/{username}")
def tk_delete(username: str, user: UserCtx = Depends(current)):
    """Xóa khai báo phân quyền (tài khoản Keycloak giữ nguyên, bị vô hiệu hóa – khôi phục bằng khai báo lại)."""
    _actor(user)
    if username == user.username:
        raise HTTPException(409, "Không tự xóa tài khoản của chính mình")
    with session() as s:
        a = s.get(TaiKhoan, username)
        if not a:
            raise HTTPException(404, "Không tìm thấy tài khoản")
        kc_id = a.kc_id
        s.delete(a)
    if kc_id and KC.enabled():
        KC.set_enabled(kc_id, False)
    invalidate(username)
    emit(user.username, "admin.tai_khoan_xoa", username, {})
    return {"ok": True}


# ---------------------------------------------------------------- Cấu hình hệ thống (aicommon/sysconf.py)
class CaiDatIn(BaseModel):
    khoa: str = Field(min_length=1, max_length=64)
    gia_tri: bool | int | str


def _sysadmin(user: UserCtx):
    if not user.can("quan_tri"):
        raise HTTPException(403, "Chỉ quản trị hệ thống mới xem, sửa cấu hình hệ thống")


@router.get("/cai-dat")
def settings_list(user: UserCtx = Depends(current)):
    _sysadmin(user)
    return sysconf.listing()


@router.put("/cai-dat")
def settings_put(req: CaiDatIn, user: UserCtx = Depends(current)):
    _sysadmin(user)
    old = sysconf.get(req.khoa)
    try:
        sysconf.put(req.khoa, req.gia_tri, user.username)
    except KeyError:
        raise HTTPException(404, "Không có cấu hình này")
    except ValueError as e:
        raise HTTPException(422, str(e))
    emit(user.username, "admin.cai_dat", req.khoa, {"cu": old, "moi": req.gia_tri})
    return sysconf.listing()
