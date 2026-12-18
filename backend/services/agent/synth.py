"""Tác vụ TỔNG HỢP BÁO CÁO theo MẪU CỦA NGƯỜI DÙNG (1.6.0) từ các tài liệu riêng lẻ (trong kho và/hoặc tải lên).

Không gắn cứng mẫu: người dùng đưa mẫu báo cáo (tệp .docx/.md…), hoặc chọn mẫu có sẵn (kỹ năng loai: tong_hop), hoặc để
hệ thống đề xuất bố cục từ yêu cầu và các tài liệu.

    1 doc_vao    Đọc tài liệu, mẫu báo cáo       chương trình  (chuyển đổi tệp; tài liệu trong kho: kiểm quyền)
    2 bo_cuc     Nhận diện bố cục mẫu             chương trình  (report_tpl.parse: phần đầu, các mục đánh số, hướng dẫn,
                                                                phần cuối); không có mẫu → mô hình đề xuất bố cục
    3 chat_loc   Chắt lọc nội dung theo mục       mô hình       (từng tài liệu, từng phần: xếp ý vào đúng mã mục của mẫu,
                                                                trích số liệu; ý/số liệu không có trong tài liệu bị loại)
    4 tinh       Tính bảng số liệu                chương trình  (cộng tổng theo chỉ tiêu – mô hình KHÔNG tự tính)
    5 viet       Viết từng mục theo văn phong     mô hình       (mỗi mục một lượt: ý đã chắt lọc [S#] + hướng dẫn của mục +
                                                                mẫu câu đơn vị hay dùng (bộ văn phong) + một đoạn văn mẫu
                                                                từ kho văn bản tham mưu – chỉ học cách viết)
    6 kiem_chung Kiểm chứng, phụ lục              chương trình  (số liệu có nguồn; nguồn chưa dùng; bảng số liệu, danh mục nguồn)

Lõi tính bảng số liệu, kiểm chứng: report_core.py (trước 1.6.0 dùng chung với summary-svc, nay đã gỡ).
"""
import logging
import re

from aicommon.llm import LLMError
from aicommon.resources import domain_context, get_skill, prompt, skill_template
from aicommon.text import estimate_tokens, numbers, truncate_tokens

from .report_core import _num, check_report, compute_table

from . import docs as D
from . import report_tpl as RT
from .runner import Ctx

log = logging.getLogger("agent.synth")
PLAN = [("doc_vao", "Đọc tài liệu đầu vào và mẫu báo cáo"), ("bo_cuc", "Nhận diện bố cục mẫu báo cáo"),
        ("chat_loc", "Chắt lọc nội dung từng tài liệu theo mục của mẫu"), ("tinh", "Tính bảng số liệu tổng hợp"),
        ("viet", "Viết từng mục theo văn phong của đơn vị"), ("kiem_chung", "Kiểm chứng số liệu, nguồn; lập phụ lục")]
PART_BUDGET = 3500      # [TINH CHỈNH] token mỗi phần tài liệu ở bước chắt lọc (CPU: 2500–4000)
ITEMS_PER_SECTION = 40  # tối đa số ý đưa vào một lượt viết mục

PICK_SCHEMA = {"type": "object", "properties": {
    "muc": {"type": "array", "items": {"type": "object", "properties": {
        "ma": {"type": "string"}, "y": {"type": "array", "items": {"type": "string"}}}, "required": ["ma", "y"]}},
    "so_lieu": {"type": "array", "items": {"type": "object", "properties": {
        "chi_tieu": {"type": "string"}, "gia_tri": {"type": "string"}, "don_vi_tinh": {"type": "string"},
        "doi_tuong": {"type": "string"}}, "required": ["chi_tieu", "gia_tri"]}}},
    "required": ["muc", "so_lieu"]}
OUTLINE_SCHEMA = {"type": "object", "properties": {"muc": {"type": "array", "minItems": 3, "maxItems": 9, "items": {
    "type": "object", "properties": {"tieu_de": {"type": "string"}, "huong_dan": {"type": "string"}}, "required": ["tieu_de"]}}},
    "required": ["muc"]}


def _parts(text: str, budget: int = PART_BUDGET) -> list[str]:
    if estimate_tokens(text) <= budget:
        return [text]
    out, cur = [], ""
    for p in re.split(r"\n\s*\n", text):
        if cur and estimate_tokens(cur + p) > budget:
            out.append(cur)
            cur = ""
        cur += p + "\n\n"
    return out + ([cur] if cur.strip() else [])


def _skill_text(skill: dict | None) -> str:
    return f"\n\nKỸ NĂNG (yêu cầu nghiệp vụ của loại báo cáo):\n{skill['body']}" if skill else ""


def run(ctx: Ctx):
    ctx.plan(PLAN)
    inp, st = ctx.input, ctx.state
    title, params = ctx.title, dict(inp.get("params") or {})
    yeu_cau = (inp.get("yeu_cau") or "").strip()
    skill = get_skill(inp.get("skill") or "") if inp.get("skill") else None
    if inp.get("skill") and not skill:
        raise ValueError(f"Không tìm thấy mẫu báo cáo có sẵn “{inp.get('skill')}”.")

    # ---------------------------------------------------------------- 1. Đọc tài liệu, mẫu
    if not ctx.done("doc_vao"):
        with ctx.step("doc_vao") as h:
            items = [("doc", d) for d in inp.get("doc_ids") or []] + [("up", u) for u in inp.get("uploads") or []]
            if not items:
                raise ValueError("Chưa chọn tài liệu đầu vào.")
            docs = []
            for k, (typ, x) in enumerate(items, 1):
                h.sub(k, len(items), f"Đang đọc tài liệu {k}/{len(items)}")
                d = D.load_registered(ctx.user, x, f"S{k}") if typ == "doc" else \
                    D.load_upload(x["upload_id"], x["filename"], x["path"], f"S{k}")
                lv = D.doc_level(d)
                if lv > ctx.user.clearance:
                    raise PermissionError(f"Tài liệu [S{k}] mang dấu độ mật vượt quyền của tài khoản.")
                for w in d.warnings:
                    ctx.warn(f"[S{k}] {w}")
                docs.append({"label": f"S{k}", "ten": d.title, "so_hieu": d.meta.get("so_hieu", ""),
                             "ma": x if typ == "doc" else x["filename"], "doc_id": x if typ == "doc" else "",
                             "don_vi": d.meta.get("co_quan_ban_hanh") or d.meta.get("don_vi_quan_ly", ""), "body": d.markdown})
            mau_md = ""
            if inp.get("mau"):
                m = inp["mau"]
                mau_md = D.load_upload(m["upload_id"], m["filename"], m["path"], "MAU").markdown
            elif skill:
                mau_md = skill_template(skill)
            h.out(f"{len(docs)} tài liệu" + (" · có mẫu báo cáo" if mau_md.strip() else " · chưa có mẫu"))
            ctx.save_state(docs=docs, mau_md=mau_md)
    docs = st["docs"]

    # ---------------------------------------------------------------- 2. Bố cục
    if not ctx.done("bo_cuc"):
        with ctx.step("bo_cuc") as h:
            tpl = RT.parse(st.get("mau_md", "")) if st.get("mau_md", "").strip() else {"muc": []}
            if len(tpl["muc"]) < 2:
                if st.get("mau_md", "").strip():
                    ctx.warn("Không nhận diện được các mục của mẫu báo cáo (cần đề mục đánh số I., 1., 1.1… hoặc in đậm) – "
                             "hệ thống tự đề xuất bố cục.")
                tpl = _auto_outline(ctx, title, yeu_cau, docs, skill)
                h.out(f"Đề xuất {len(tpl['muc'])} mục")
            else:
                h.out(f"{len(tpl['muc'])} mục · {sum(1 for m in tpl['muc'] if m['la'])} mục điền nội dung")
            ctx.save_state(tpl=tpl)
    tpl = st["tpl"]
    leaves = [m for m in tpl["muc"] if m["la"]]
    codes = {m["ma"] for m in leaves}

    # ---------------------------------------------------------------- 3. Chắt lọc theo mục
    if not ctx.done("chat_loc"):
        with ctx.step("chat_loc") as h:
            picks, rows, warns = st.get("picks", {}), st.get("rows", {}), []
            outline = RT.outline_text(tpl)
            sys_p = prompt("tong-hop-chat-loc") + _skill_text(skill) + (f"\n\nYÊU CẦU CỦA NGƯỜI LẬP BÁO CÁO: {yeu_cau}" if yeu_cau else "") \
                + f"\n\nCÁC MỤC CỦA MẪU BÁO CÁO:\n{outline}"
            # 1.6.0 – tăng tốc: mọi phần của mọi tài liệu chưa xong được gọi mô hình SONG SONG (AGENT_LLM_CONCURRENCY);
            # tài liệu nào đủ các phần thì xử lý, lưu ngay (chạy lại tiếp từ tài liệu chưa xong)
            todo = [d for d in docs if d["label"] not in picks]
            jobs = [(d, i, part) for d in todo for i, part in enumerate(_parts(d["body"]))]
            need = {d["label"]: sum(1 for j in jobs if j[0] is d) for d in todo}
            raw: dict[str, dict[int, dict]] = {d["label"]: {} for d in todo}

            def pick(job):  # luồng phụ: chỉ gọi mô hình
                d, i, part = job
                try:
                    return ctx.llm_json([{"role": "system", "content": sys_p},
                                         {"role": "user", "content": f"TÀI LIỆU [{d['label']}] {d.get('so_hieu', '')} – {d['ten']}:\n{part}"}],
                                        PICK_SCHEMA, task="tong-hop-chat-loc", max_tokens=1400)
                except LLMError as e:
                    ctx.warn(f"[{d['label']}] Không chắt lọc được phần {i + 1} ({e}).")
                    return {}

            def collect(_k, job, out):  # luồng chính
                d, i, _ = job
                raw[d["label"]][i] = out or {}
                n_done = sum(len(v) for v in raw.values())
                h.sub(n_done, len(jobs), f"Đã chắt lọc {n_done}/{len(jobs)} phần của {len(todo)} tài liệu")
                if len(raw[d["label"]]) < need[d["label"]]:
                    return
                have = numbers(d["body"])
                got: dict[str, list[str]] = {}
                rr = []
                for i2 in sorted(raw[d["label"]]):
                    o = raw[d["label"]][i2]
                    for m in o.get("muc", []):
                        ma = str(m.get("ma", "")).strip().upper()
                        if ma not in codes:
                            continue
                        for y in m.get("y", []):
                            y = str(y).strip()
                            if not y:
                                continue
                            if numbers(y) - have:
                                warns.append(f"[{d['label']}] Loại ý có số liệu không có trong tài liệu: {y[:120]}")
                                continue
                            got.setdefault(ma, []).append(y)
                    for r in o.get("so_lieu", []):
                        val = _num(r.get("gia_tri", ""))
                        if val is None:
                            continue
                        if not (numbers(str(r.get("gia_tri"))) & have):
                            warns.append(f"[{d['label']}] Bỏ số liệu không tìm thấy trong tài liệu: {r.get('chi_tieu')} = {r.get('gia_tri')}")
                            continue
                        rr.append({"nguon": d["label"], "chi_tieu": str(r.get("chi_tieu", "")).strip(), "gia_tri": val,
                                   "don_vi_tinh": str(r.get("don_vi_tinh", "")).strip(), "doi_tuong": str(r.get("doi_tuong", "")).strip()})
                picks[d["label"]] = {ma: list(dict.fromkeys(v)) for ma, v in got.items()}
                rows[d["label"]] = rr
                ctx.save_state(picks=picks, rows=rows)

            ctx.llm_map(jobs, pick, collect)
            for w in warns[:30]:
                ctx.warn(w)
            n_y = sum(len(v) for p in picks.values() for v in p.values())
            empty = [m["tieu_de"] for m in leaves if not any(p.get(m["ma"]) for p in picks.values())]
            h.out(f"{n_y} ý · {sum(len(r) for r in rows.values())} số liệu" + (f" · {len(empty)} mục chưa có nội dung" if empty else ""))
            ctx.save_state(picks=picks, rows=rows)

    rows = [r for d in docs for r in st["rows"].get(d["label"], [])]
    with ctx.step("tinh", "Đang cộng tổng theo chỉ tiêu…") as h:
        table, tbl_md = compute_table(rows)
        h.out(f"{len(table)} chỉ tiêu")

    # ---------------------------------------------------------------- 5. Viết từng mục
    if not ctx.done("viet"):
        with ctx.step("viet") as h:
            bodies = st.get("bodies", {})
            style = _style_block(ctx, title, yeu_cau)
            sys_p = prompt("tong-hop-viet-muc") + _skill_text(skill) + (f"\n\n{domain_context()}" if domain_context() else "") \
                + (f"\n\n{style}" if style else "")
            def write(m):  # luồng phụ: viết một mục (các mục độc lập – viết song song)
                ys = [(d["label"], y) for d in docs for y in st["picks"].get(d["label"], {}).get(m["ma"], [])][:ITEMS_PER_SECTION]
                is_num = bool(re.search(r"số liệu|thống kê|chỉ tiêu", m["tieu_de"], re.I))
                if not ys and not (is_num and table):
                    return "_Các tài liệu đầu vào không có nội dung cho mục này._"
                src = "\n".join(f"- [{lb}] {y}" for lb, y in ys)
                user = (f"BÁO CÁO: {title}\n" + (f"YÊU CẦU: {yeu_cau}\n" if yeu_cau else "")
                        + "".join(f"{k}: {v}\n" for k, v in params.items())
                        + f"\nMỤC CẦN VIẾT: {m['tieu_de']}\n" + (f"HƯỚNG DẪN CỦA MẪU: {m['huong_dan']}\n" if m["huong_dan"] else "")
                        + f"\nCÁC Ý ĐÃ CHẮT LỌC (kèm nguồn):\n{src or '(không có)'}"
                        + (f"\n\nBẢNG SỐ LIỆU (chương trình đã tính):\n{tbl_md}" if is_num or re.search(r"\d", src) else ""))
                try:
                    text = ctx.llm_text([{"role": "system", "content": sys_p}, {"role": "user", "content": user}],
                                        task="tong-hop-viet-muc", max_tokens=900, temperature=0.2)
                except LLMError as e:
                    ctx.warn(f"Không viết được mục “{m['tieu_de']}” ({e}) – dùng các ý đã chắt lọc.")
                    text = src
                text = re.sub(r"^```(?:markdown)?\s*|\s*```$", "", text.strip())
                text = re.sub(r"^\s*#+\s*[^\n]*\n+", "", text) if text.lstrip().startswith("#") else text  # bỏ tiêu đề mô hình tự thêm
                return text.strip()

            def keep(_i, m, text):  # luồng chính: lưu từng mục – chạy lại tiếp từ mục chưa viết
                bodies[m["ma"]] = text
                ctx.save_state(bodies=bodies)
                h.sub(len(bodies), len(leaves), f"Đã viết {len(bodies)}/{len(leaves)} mục")

            ctx.llm_map([m for m in leaves if m["ma"] not in bodies], write, keep)
            h.out(f"{len(leaves)} mục")
            ctx.save_state(bodies=bodies)

    report = RT.assemble(tpl, st["bodies"], title)
    with ctx.step("kiem_chung", "Đang kiểm chứng số liệu, nguồn…") as h:
        warns: list[str] = []
        sources = [{k: v for k, v in d.items() if k != "body"} for d in docs]
        summaries = [f"[{d['label']}] " + "\n".join(y for ys in st["picks"].get(d["label"], {}).values() for y in ys) for d in docs]
        # số trong phần đầu, phần cuối, tiêu đề mục của mẫu là của mẫu (số hiệu, năm, đánh số) – không phải số liệu bịa
        mau_nums = "\n".join(tpl.get("dau", []) + tpl.get("cuoi", []) + [m["tieu_de"] + " " + m["huong_dan"] for m in tpl["muc"]])
        result = check_report(report, title, {**params, "_mau": mau_nums, "_yc": yeu_cau}, summaries, tbl_md, sources, warns)
        for w in warns:
            ctx.warn(w)
        h.out("Đạt" if not warns else f"{len(warns)} cảnh báo")
    ctx.finish(result, {"table": table, "sources": sources, "skill": skill["name"] if skill else "",
                        "bo_cuc": [{k: m[k] for k in ("ma", "tieu_de", "cap", "la")} for m in tpl["muc"]],
                        "mau": (inp.get("mau") or {}).get("filename", "")})


def _auto_outline(ctx: Ctx, title: str, yeu_cau: str, docs: list[dict], skill: dict | None) -> dict:
    """Không có mẫu: mô hình đề xuất bố cục từ tiêu đề, yêu cầu và phần đầu các tài liệu; lỗi → bố cục mặc định."""
    brief = "\n".join(f"[{d['label']}] {d['ten']}: {truncate_tokens(d['body'], 250)}" for d in docs[:12])
    try:
        out = ctx.llm_json([{"role": "system", "content": prompt("tong-hop-bo-cuc") + _skill_text(skill)},
                            {"role": "user", "content": f"BÁO CÁO CẦN LẬP: {title}\n" + (f"YÊU CẦU: {yeu_cau}\n" if yeu_cau else "")
                                                        + f"\nCÁC TÀI LIỆU ĐẦU VÀO:\n{brief}"}],
                           OUTLINE_SCHEMA, task="tong-hop-bo-cuc", max_tokens=600)
        tpl = RT.from_titles(out.get("muc", []))
        if len(tpl["muc"]) >= 3:
            return tpl
    except LLMError as e:
        ctx.warn(f"Không đề xuất được bố cục ({e}) – dùng bố cục báo cáo thông dụng.")
    return RT.from_titles(RT.DEFAULT)


def _style_block(ctx: Ctx, title: str, yeu_cau: str) -> str:
    """Văn phong của đơn vị: mẫu câu (bộ văn phong loại báo cáo) + một đoạn văn mẫu từ báo cáo đơn vị đã ban hành."""
    parts = []
    try:
        from .van_phong import style_text
        s = style_text("bao_cao")
        if s:
            parts.append(s)
    except Exception as e:  # bộ văn phong chưa dựng: bỏ qua
        log.info("Không đọc được bộ văn phong: %s", e)
    try:  # đoạn văn của báo cáo đơn vị đã ban hành gần chủ đề nhất (kho văn bản tham mưu, bỏ bản nháp)
        from aicommon.config import get_settings
        from aicommon.internal import SyncSvc
        hits = SyncSvc(get_settings().search_url).call("POST", "/search", ctx.user, json={
            "query": f"{title} {yeu_cau}".strip()[:600], "top_k": 2, "max_per_doc": 1,
            "filters": {"nhom": "van_ban_di", "bo_ban_nhap": True, "loai": "bao_cao"}})["results"]
        if hits and hits[0].get("text"):
            # chỉ lấy cách viết: số liệu của văn mẫu bị che để mô hình không chép sang báo cáo mới
            sample = re.sub(r"\d[\d.,/]*", "…", truncate_tokens(hits[0]["text"], 450))
            parts.append(f"VĂN MẪU CỦA ĐƠN VỊ ({hits[0].get('title', '')}) – CHỈ HỌC CÁCH DIỄN ĐẠT, KHÔNG LẤY SỰ KIỆN, SỐ LIỆU:\n{sample}")
    except Exception as e:
        log.info("Không tra được văn mẫu: %s", e)
    return "\n\n".join(parts)
