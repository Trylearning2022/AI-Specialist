"""Nạp HÀNG LOẠT kho văn bản tham mưu của đơn vị (tờ trình, công văn tham gia ý kiến, công văn đề nghị, báo cáo…)
vào Luồng A, nhóm "van_ban_di", để AI Local dùng làm TIỀN LỆ (quan điểm, cách viết) khi đánh giá, tham gia ý kiến,
soạn thảo. Bản 1.5.0.

Cấu trúc kho:   <thư mục gốc>/<cơ quan nhận/gửi>/<chủ đề>/…/<tệp>
    thư mục cấp 1 → co_quan_lien_quan, cấp 2 trở xuống → chu_de (lọc, tra cứu "đã gửi gì cho cơ quan X về chủ đề Y")

    python -m tools.import_archive /du-lieu/kho-van-ban --thu                  # chỉ liệt kê, không nạp
    python -m tools.import_archive /du-lieu/kho-van-ban --duyet                # nạp, đánh dấu bản nháp, duyệt cả lô
    python -m tools.import_archive /du-lieu/kho-van-ban --bao-cao bao-cao.csv  # chỉ nạp, chờ kiểm duyệt; báo cáo CSV

Xử lý:
  1. Mặc định chỉ nạp .docx, .doc (.doc chuyển bằng LibreOffice – ảnh cần INSTALL_LIBREOFFICE=1); --tat-ca thêm .pdf,
     .odt, .rtf, .md, .txt. Bỏ qua tệp tạm "~$…", tệp ẩn, tệp rỗng, tệp trùng mã băm (kể cả trùng giữa hai thư mục).
  2. Metadata trích bằng QUY TẮC (không gọi mô hình – nhanh trên CPU): số, ký hiệu, ngày, loại, trích yếu V/v,
     Kính gửi, Nơi nhận, người ký (services/ingest/hanh_chinh.py).
  3. Độ mật: chữ "M" đứng riêng một dòng trong khối Nơi nhận → Mật (phân hệ nạp tự nâng độ mật, chỉ người có quyền
     mới xem được). Văn bản vượt cấp độ hệ thống được phép xử lý (SYSTEM_MAX_CLEARANCE) bị từ chối, ghi trong báo cáo.
  4. BẢN NHÁP: trong cùng thư mục, các tệp có nội dung gần trùng (MinHash ≥ --nguong-nhap) là các phiên bản của một
     văn bản → giữ một BẢN CHÍNH (có số hiệu → sửa sau cùng → tên tệp không có "nháp/v2…" → dài hơn); các bản còn
     lại được nạp nhưng gắn ban_nhap = true (không dùng làm tiền lệ). Tệp ĐỨNG RIÊNG luôn được dùng làm tiền lệ, kể cả
     khi là tệp dự thảo chưa có số công văn (kho của đơn vị thường chỉ lưu bản dự thảo của văn bản đã gửi).
  5. Báo cáo CSV (mở bằng Excel) liệt kê từng tệp: trạng thái, thông tin trích được, bản nháp, lý do – để cán bộ rà
     một lần thay vì duyệt từng văn bản. --duyet: duyệt Luồng A cả lô bằng tài khoản hệ thống (ghi vết kiểm toán).

Chạy lại nhiều lần an toàn: tệp đã nạp (trùng mã băm) được bỏ qua.
"""
import argparse
import csv
import hashlib
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from aicommon.internal import ServiceError
from aicommon.text import unaccent
from tools.seed import R1, ingest, wait, wait_approved

EXT_MAC_DINH = {".docx", ".doc"}
EXT_TAT_CA = EXT_MAC_DINH | {".pdf", ".odt", ".rtf", ".md", ".txt"}
# [TINH CHỈNH] Tên tệp gợi ý bản nháp, bản trung gian (so khớp không dấu, chữ thường)
DRAFT_NAME = re.compile(r"(nhap|draft|du[\s_.-]*thao|ban[\s_.-]*sua|sua[\s_.-]*(lai|doi)|chinh[\s_.-]*sua|"
                        r"\bv[\s_.-]?\d+\b|\bver[\s_.-]?\d+|\(\d+\)|\bcopy\b|\bold\b|\bcu\b|\btam\b|\bbk\b|backup)")


def is_draft_name(name: str) -> bool:
    return bool(DRAFT_NAME.search(unaccent(Path(name).stem).lower()))


def scan(root: Path, exts: set[str]) -> tuple[list[Path], list[tuple[Path, str]]]:
    """Tệp cần nạp và tệp bỏ qua (kèm lý do)."""
    keep, skip = [], []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        if any(part.startswith(".") for part in rel.parts) or p.name.startswith("~$") or p.name.lower() == "thumbs.db":
            skip.append((p, "tệp tạm, tệp ẩn"))
        elif p.suffix.lower() not in exts:
            skip.append((p, f"định dạng {p.suffix.lower() or '(không có)'} không nạp"))
        elif p.stat().st_size == 0:
            skip.append((p, "tệp rỗng"))
        else:
            keep.append(p)
    return keep, skip


def folder_meta(root: Path, p: Path) -> dict:
    """Thư mục cấp 1 = cơ quan nhận/gửi; cấp 2 trở xuống = chủ đề."""
    parts = p.relative_to(root).parts[:-1]
    return {"co_quan_lien_quan": parts[0] if parts else "", "chu_de": " / ".join(parts[1:]),
            "thu_muc": "/".join(parts), "ten_tep": p.name,
            "ngay_sua_tep": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


def group_drafts(items: list[dict], threshold: float = 0.8) -> None:
    """Đánh dấu bản nháp TRONG TỪNG THƯ MỤC. Mỗi item: {ten_tep, thu_muc, mh (MinHash), so_hieu, ngay_ban_hanh,
    ngay_sua_tep, size}. Ghi item["ban_nhap"], item["ly_do_nhap"], item["ban_chinh"] (tên tệp bản chính)."""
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
                # Kho của đơn vị thường chỉ lưu tệp dự thảo (chưa có số công văn) của văn bản đã gửi: tệp đứng riêng
                # LUÔN là bản dùng làm tiền lệ, kể cả tên có "dự thảo", không có số hiệu
                continue
            # bản chính trong nhóm phiên bản: có số hiệu → sửa sau cùng → tên không kiểu nháp → dài hơn
            main = max(cl, key=lambda x: (bool(x.get("so_hieu")), x.get("ngay_sua_tep") or "",
                                          not is_draft_name(x["ten_tep"]), x.get("size", 0)))
            for it in cl:
                if it is not main:
                    sim = it["mh"].jaccard(main["mh"])
                    it.update(ban_nhap=True, ban_chinh=main["ten_tep"],
                              ly_do_nhap=f"Phiên bản khác của “{main['ten_tep']}” (giống {round(sim * 100)}%)")


def default_report() -> Path:
    """Container tools chạy hệ tệp chỉ đọc, người dùng không đặc quyền: chỉ ghi được vào volume dữ liệu (DATA_DIR)."""
    from aicommon.config import get_settings
    name = f"{datetime.now():%Y%m%d-%H%M}.csv"
    d = Path(get_settings().data_dir) / "bao-cao-nap-kho"
    try:
        d.mkdir(parents=True, exist_ok=True)
        return d / name
    except OSError:
        return Path(f"bao-cao-nap-kho-{name}")


def _minhash(md: str):
    from services.ingest.cleaning import minhash
    return minhash(md) if md and md.strip() else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Nạp kho văn bản tham mưu của đơn vị (nhóm van_ban_di)")
    ap.add_argument("thu_muc")
    ap.add_argument("--don-vi", default="chung", help="đơn vị được xem (phân cách dấu phẩy), mặc định: chung")
    ap.add_argument("--do-mat", type=int, default=0, help="độ mật khai báo cho cả lô (0 = thường); "
                                                          "văn bản có ký hiệu M được tự nâng lên Mật")
    ap.add_argument("--nhom", default="van_ban_di", choices=["van_ban_di", "van_ban_den", "tai_lieu"])
    ap.add_argument("--duyet", action="store_true", help="duyệt Luồng A cả lô bằng tài khoản hệ thống")
    ap.add_argument("--thu", action="store_true", help="chỉ liệt kê tệp sẽ nạp")
    ap.add_argument("--tat-ca", action="store_true", help="nạp cả .pdf .odt .rtf .md .txt (mặc định chỉ .docx .doc)")
    ap.add_argument("--nguong-nhap", type=float, default=0.8, help="độ giống nội dung để coi là phiên bản của nhau")
    ap.add_argument("--bao-cao", default="", help="tệp báo cáo CSV (mặc định: <DATA_DIR>/bao-cao-nap-kho/<thời điểm>.csv)")
    a = ap.parse_args(argv)

    root = Path(a.thu_muc)
    if not root.is_dir():
        print(f"Không tìm thấy thư mục {root}")
        return 2
    files, skipped = scan(root, EXT_TAT_CA if a.tat_ca else EXT_MAC_DINH)
    co_quan = sorted({f.relative_to(root).parts[0] for f in files if len(f.relative_to(root).parts) > 1})
    print(f"Tìm thấy {len(files)} tệp cần nạp trong {len(co_quan)} thư mục cơ quan; bỏ qua {len(skipped)} tệp.")
    if a.thu:
        for p in files:
            print(" -", p.relative_to(root), "(tên kiểu bản nháp)" if is_draft_name(p.name) else "")
        return 0

    report = Path(a.bao_cao) if a.bao_cao else default_report()
    rows: list[dict] = [{"tep": str(p.relative_to(root)), "trang_thai": "bo_qua", "ly_do": why} for p, why in skipped]
    try:
        known = {j.get("sha256") for j in ingest.call("GET", "/jobs", R1) if j.get("sha256")}
    except ServiceError:
        known = set()
    items: list[dict] = []
    t0 = time.time()
    # ---- 1. Tải lên, xử lý (chuyển đổi, làm sạch, trích thể thức) ----
    for i, p in enumerate(files, 1):
        rel = str(p.relative_to(root))
        data = p.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        if sha in known:
            rows.append({"tep": rel, "trang_thai": "bo_qua", "ly_do": "Trùng hoàn toàn với tệp đã nạp"})
            continue
        known.add(sha)
        fm = folder_meta(root, p)
        try:
            r = ingest.call("POST", "/jobs", R1, files={"file": (p.name, data)},
                            data={"do_mat": str(a.do_mat), "don_vi": a.don_vi, "nhom": a.nhom,
                                  "them": json.dumps({**fm, "_chi_quy_tac": True}, ensure_ascii=False)})
            j = wait(r["id"])
        except (ServiceError, TimeoutError) as e:
            rows.append({"tep": rel, "trang_thai": "loi", "ly_do": getattr(e, "detail", str(e))})
            print(f"[{i}/{len(files)}] [LỖI] {rel}: {getattr(e, 'detail', e)}")
            continue
        m = j.get("meta") or {}
        row = {"tep": rel, "trang_thai": j["status"], "job_id": j["id"], "co_quan_lien_quan": fm["co_quan_lien_quan"],
               "chu_de": fm["chu_de"], "loai": m.get("loai", ""), "so_hieu": m.get("so_hieu", ""),
               "ngay_ban_hanh": m.get("ngay_ban_hanh", ""), "ten": m.get("trich_yeu") or m.get("ten", ""),
               "kinh_gui": "; ".join(m.get("kinh_gui") or []), "nguoi_ky": m.get("nguoi_ky", ""),
               "do_mat": m.get("do_mat", 0), "canh_bao": " | ".join(j.get("warnings") or []),
               "ly_do": j.get("error") or j.get("reject_reason") or ""}
        rows.append(row)
        if j["status"] != "cho_duyet":
            print(f"[{i}/{len(files)}] [{j['status'].upper()}] {rel}: {row['ly_do']}")
            continue
        md = j.get("markdown")
        if md is None:
            md = ingest.call("GET", f"/jobs/{j['id']}", R1).get("markdown", "")
        items.append({**row, "ten_tep": p.name, "thu_muc": fm["thu_muc"], "ngay_sua_tep": fm["ngay_sua_tep"],
                      "size": len(data), "mh": _minhash(md), "_row": row})
        print(f"[{i}/{len(files)}] [OK] {rel}" + (f" · {row['so_hieu']}" if row["so_hieu"] else "")
              + (" · MẬT" if int(row["do_mat"] or 0) else ""))

    # ---- 2. Đánh dấu bản nháp trong từng thư mục ----
    group_drafts(items, a.nguong_nhap)
    n_draft = 0
    for it in items:
        it["_row"]["ban_nhap"] = "có" if it["ban_nhap"] else ""
        it["_row"]["ban_chinh"] = it.get("ban_chinh", "")
        if it["ban_nhap"]:
            n_draft += 1
            it["_row"]["ly_do"] = it.get("ly_do_nhap", "")
            try:
                ingest.call("PUT", f"/jobs/{it['job_id']}", R1,
                            json={"meta": {"ban_nhap": True, "ban_chinh": it.get("ban_chinh", "")}})
            except ServiceError as e:
                it["_row"]["ly_do"] += f" (không ghi được dấu bản nháp: {e.detail})"

    # ---- 3. Duyệt cả lô (tùy chọn) ----
    ok = err = 0
    if a.duyet:
        for k, it in enumerate(items, 1):
            try:
                ingest.call("POST", f"/jobs/{it['job_id']}/approve", R1, json={"track": "A"})
                done = wait_approved(it["job_id"])
            except ServiceError as e:
                done = {"status": "loi", "error": e.detail}
            it["_row"]["trang_thai"] = done["status"]
            if done["status"] == "da_duyet":
                ok += 1
            else:
                err += 1
                it["_row"]["ly_do"] = (it["_row"].get("ly_do", "") + " " + str(done.get("error") or "")).strip()
            if k % 20 == 0:
                print(f"Đã duyệt {k}/{len(items)}")
    cols = ["tep", "trang_thai", "co_quan_lien_quan", "chu_de", "loai", "so_hieu", "ngay_ban_hanh", "ten", "kinh_gui",
            "nguoi_ky", "do_mat", "ban_nhap", "ban_chinh", "ly_do", "canh_bao", "job_id"]
    with report.open("w", encoding="utf-8-sig", newline="") as fh:  # utf-8-sig: Excel đọc đúng tiếng Việt
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    n_mat = sum(1 for r in rows if int(r.get("do_mat") or 0))
    n_rej = sum(1 for r in rows if r["trang_thai"] in ("tu_choi", "loi"))
    print(f"Hoàn thành sau {int(time.time() - t0)} giây: {len(items)} văn bản xử lý xong · {n_draft} bản nháp · "
          f"{n_mat} văn bản Mật · {n_rej} lỗi/từ chối · bỏ qua {sum(1 for r in rows if r['trang_thai'] == 'bo_qua')} tệp"
          + (f" · đã duyệt {ok}, lỗi duyệt {err}" if a.duyet else " · chờ kiểm duyệt"))
    print(f"Báo cáo: {report.resolve()}")
    if str(report.resolve()).startswith("/data/"):  # trong container tools: báo cáo nằm trên volume appdata
        print(f"Lấy báo cáo ra máy chủ: docker compose --profile tools run --rm tools cat {report.resolve()} > bao-cao-nap-kho.csv")
    return 0 if not (n_rej or err) else 1


if __name__ == "__main__":
    sys.exit(main())
