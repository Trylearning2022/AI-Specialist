"""Phân quyền theo chức năng và phạm vi dữ liệu (1.6.0) – dùng chung cho mọi dịch vụ.

Keycloak lo XÁC THỰC (mật khẩu, OTP). PHÂN QUYỀN do hệ thống quản lý (gateway/accounts.py, màn hình Quản trị):
    phòng ban (cây trực thuộc) → vai trò (quyền chức năng + phạm vi dữ liệu + cấp độ mật tối đa) → tài khoản.
Gateway tính quyền hiệu lực của tài khoản, ghi vào ngữ cảnh người dùng đã ký (UserCtx.perms, cats, nap) – dịch vụ phía
sau chỉ đọc, không tự tính.

Tài khoản chưa được khai báo trong hệ thống (chỉ có trên Keycloak, bản ≤ 1.5.0): quyền mặc định theo vai trò Keycloak
user / reviewer / admin (DEFAULT_PERMS) – nâng cấp không làm mất quyền đang có.
"""

# Quyền chức năng
PERMS: dict[str, str] = {
    "tro_chuyen": "Trò chuyện, tra cứu tài liệu, văn bản chuẩn",
    "ho_tro": "Hỗ trợ kỹ thuật",
    "tom_tat": "Tóm tắt, phân tích, so sánh văn bản",
    "soan_thao": "Soạn văn bản tham mưu, tham gia ý kiến dự thảo",
    "tong_hop": "Tổng hợp báo cáo",
    "du_lieu_xem": "Xem Kho dữ liệu",
    "du_lieu_nap": "Nạp tài liệu vào Kho dữ liệu",
    "du_lieu_duyet": "Kiểm duyệt, duyệt tài liệu; quản lý thẻ tri thức, bộ văn phong",
    "kho_mat": "Truy cập kho dữ liệu Mật (theo cấp độ mật được cấp)",
    "giam_dinh": "Giám định dữ liệu",
    "giam_sat": "Giám sát hệ thống, nhật ký kiểm toán",
    "quan_tri": "Quản trị: phản hồi người dùng, kỹ năng, cấu hình",
    "tai_khoan": "Quản lý tài khoản, phòng ban, vai trò",
}
# Danh mục dữ liệu (phạm vi xem, nạp) – trùng các thẻ của Kho dữ liệu
CATS: dict[str, str] = {
    "tham_muu": "Kho văn bản tham mưu",
    "chuan": "Văn bản chuẩn",
    "ky_thuat": "Tài liệu kỹ thuật",
    "tham_khao": "Tài liệu tham khảo",
}
TECH_TYPES = ("su_co", "huong_dan", "tai_lieu_ky_thuat")
# Phạm vi đơn vị của dữ liệu: phòng ban của tài khoản / kèm phòng ban trực thuộc / toàn đơn vị
SCOPES = {"phong_ban": "Phòng ban của cán bộ", "phong_ban_con": "Phòng ban và các phòng ban trực thuộc",
          "tat_ca": "Toàn đơn vị"}

_BASE = ["tro_chuyen", "ho_tro", "tom_tat", "soan_thao", "tong_hop", "du_lieu_xem", "du_lieu_nap"]
DEFAULT_PERMS = {
    "user": _BASE,
    "reviewer": _BASE + ["du_lieu_duyet", "kho_mat", "giam_dinh", "giam_sat"],
    "admin": list(PERMS),
}


def legacy_perms(roles: list[str]) -> list[str]:
    out: list[str] = []
    for r in roles or ["user"]:
        out += DEFAULT_PERMS.get(r, [])
    return list(dict.fromkeys(out or DEFAULT_PERMS["user"]))


def roles_from_perms(perms: list[str]) -> list[str]:
    """Vai trò kỹ thuật (user/reviewer/admin) suy ra từ quyền – các kiểm tra cũ require("reviewer", "admin") vẫn đúng."""
    roles = ["user"]
    if "du_lieu_duyet" in perms:
        roles.append("reviewer")
    if "quan_tri" in perms or "tai_khoan" in perms:
        roles.append("admin")
    return roles


def category(track: str = "", nhom: str = "", loai: str = "") -> str:
    """Danh mục của một tài liệu đã duyệt."""
    if nhom == "van_ban_di":
        return "tham_muu"
    if track == "B":
        return "chuan"
    if loai in TECH_TYPES:
        return "ky_thuat"
    return "tham_khao"
