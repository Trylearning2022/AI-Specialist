"""Tác vụ TÓM TẮT NHIỀU VĂN BẢN VÀ SO SÁNH (1.6.0) – kind "tom_tat_nhieu".

Đưa 2–10 văn bản (tải lên hoặc trong kho): tóm tắt TỪNG văn bản, rồi so sánh điểm giống, điểm khác giữa các văn bản.

    1 doc_vao   Đọc các văn bản                   chương trình  (chuyển đổi; kiểm tra độ mật; loại văn bản; chia phần)
    2 tung_vb   Tóm tắt từng văn bản              mô hình       (đọc từng phần → bản tóm tắt theo loại văn bản; lưu từng
                                                                văn bản: chạy lại tiếp từ văn bản chưa xong)
    3 so_sanh   So sánh giống, khác               mô hình       (một lượt trên các bản tóm tắt; nhãn [S#] do chương trình
                                                                kiểm tra – nhãn lạ bị loại; số liệu lạ bị đánh dấu)
    4 hoan_thien Lập báo cáo                       chương trình  (danh sách văn bản → tóm tắt từng văn bản → điểm giống →
                                                                bảng điểm khác theo khía cạnh → nhận xét chung)
"""
import logging
import re

from aicommon.config import get_settings
from aicommon.llm import LLMError
from aicommon.resources import prompt
from aicommon.security import DO_MAT
from aicommon.text import numbers, truncate_tokens

from . import docs as D
from .runner import Ctx
from .summarize import PART_SCHEMA, TEN_LOAI, _strip_heading, doc_kind, flag_numbers, type_guide

log = logging.getLogger("agent.compare")
S = get_settings()
PLAN = [("doc_vao", "Đọc các văn bản"), ("tung_vb", "Tóm tắt từng văn bản"),
        ("so_sanh", "So sánh điểm giống, điểm khác"), ("hoan_thien", "Lập báo cáo, kiểm chứng số liệu")]
MAX_DOCS = 10
CMP_SCHEMA = {"type": "object", "properties": {
    "giong": {"type": "array", "maxItems": 8, "items": {"type": "object", "properties": {
        "noi_dung": {"type": "string"}, "van_ban": {"type": "array", "items": {"type": "string"}}},
        "required": ["noi_dung", "van_ban"]}},
    "khac": {"type": "array", "maxItems": 10, "items": {"type": "object", "properties": {
        "khia_canh": {"type": "string"},
        "chi_tiet": {"type": "array", "items": {"type": "object", "properties": {
            "van_ban": {"type": "string"}, "noi_dung": {"type": "string"}}, "required": ["van_ban", "noi_dung"]}}},
        "required": ["khia_canh", "chi_tiet"]}},
    "nhan_xet": {"type": "string"}},
    "required": ["giong", "khac", "nhan_xet"]}
_LB = re.compile(r"\[?\b(S\d{1,2})\b\]?")


def _esc(s: str) -> str:
    return str(s or "").replace("|", "\\|").replace("\n", " ").strip()


def run(ctx: Ctx):
    ctx.plan(PLAN)
    inp, st = ctx.input, ctx.state
    yeu_cau = (inp.get("yeu_cau") or "").strip()

    # ---------------------------------------------------------------- 1. Đọc các văn bản
    if not ctx.done("doc_vao"):
        with ctx.step("doc_vao") as h:
            items = [("doc", d) for d in inp.get("doc_ids") or []] + [("up", u) for u in inp.get("uploads") or []]
            if len(items) < 2:
                raise ValueError("Cần ít nhất 2 văn bản để tóm tắt và so sánh.")
            if len(items) > MAX_DOCS:
                raise ValueError(f"Tối đa {MAX_DOCS} văn bản mỗi lượt so sánh.")
            docs = []
            for k, (typ, x) in enumerate(items, 1):
                h.sub(k, len(items), f"Đang đọc văn bản {k}/{len(items)}")
                d = D.load_registered(ctx.user, x, f"S{k}") if typ == "doc" else \
                    D.load_upload(x["upload_id"], x["filename"], x["path"], f"S{k}")
                if len(d.markdown.strip()) < 80:
                    raise ValueError(f"Văn bản [S{k}] quá ngắn hoặc không đọc được nội dung.")
                lv = D.doc_level(d)
                if lv > S.system_max_clearance or lv > ctx.user.clearance:
                    raise PermissionError(f"Văn bản [S{k}] mang dấu độ mật “{DO_MAT.get(lv, lv)}” vượt cấp độ được phép xử lý.")
                for w in d.warnings:
                    ctx.warn(f"[S{k}] {w}")
                kind = doc_kind(d.meta)
                docs.append({"label": f"S{k}", "ten": d.title, "kind": kind, "ten_loai": TEN_LOAI.get(kind, "Văn bản"),
                             "so_hieu": d.meta.get("so_hieu", ""), "ngay": d.meta.get("ngay_ban_hanh", ""),
                             "ma": x if typ == "doc" else x["filename"], "markdown": d.markdown, "meta": d.meta,
                             "parts": D.parts(d)})
            h.out(f"{len(docs)} văn bản · {sum(len(d['parts']) for d in docs)} phần")
            ctx.save_state(docs=docs)
    docs = st["docs"]

    # ---------------------------------------------------------------- 2. Tóm tắt từng văn bản
    if not ctx.done("tung_vb"):
        with ctx.step("tung_vb") as h:
            sums = st.get("sums", {})
            part_p = prompt("tom-tat-phan") + (f"\n\nTRỌNG TÂM NGƯỜI DÙNG YÊU CẦU: {yeu_cau}" if yeu_cau else "")
            for k, d in enumerate(docs):
                if d["label"] in sums:
                    continue
                h.sub(k + 1, len(docs), f"[{d['label']}] {d['ten'][:70]} – đọc {len(d['parts'])} phần")

                def read(ip, d=d):  # luồng phụ (gọi mô hình song song – AGENT_LLM_CONCURRENCY)
                    i, p = ip
                    try:
                        out = ctx.llm_json([{"role": "system", "content": part_p},
                                            {"role": "user", "content": f"VĂN BẢN: {d['ten_loai']} – {d['ten']}\nVỊ TRÍ: {p['breadcrumb']}\n"
                                                                        f"NỘI DUNG:\n{p['text']}"}],
                                           PART_SCHEMA, task="tom-tat-phan", max_tokens=700)
                    except LLMError as e:
                        ctx.warn(f"[{d['label']}] Không đọc được phần {i + 1} ({e}).")
                        return None
                    have = numbers(p["text"])
                    ys = [str(x).strip() for x in out.get("noi_dung", []) + out.get("yeu_cau", []) if str(x).strip()]
                    return {"breadcrumb": p["breadcrumb"], "y": [y for y in ys if not (numbers(y) - have)]}

                notes = [n for n in ctx.llm_map(list(enumerate(d["parts"])), read) if n]
                joined = truncate_tokens("\n\n".join(f"[{n['breadcrumb']}]\n" + "\n".join(f"- {y}" for y in n["y"]) for n in notes), 6000)
                guide = type_guide(d["kind"])
                sys_p = prompt("tom-tat-tong") + (f"\n\nBỐ CỤC THEO LOẠI VĂN BẢN ({d['ten_loai']}):\n{guide}" if guide else "") \
                    + "\n\nBản tóm tắt này nằm trong báo cáo so sánh nhiều văn bản: viết gọn (khoảng 150–350 từ)." \
                    + (f"\n\nTRỌNG TÂM NGƯỜI DÙNG YÊU CẦU: {yeu_cau}" if yeu_cau else "")
                text = ""
                if notes:
                    try:
                        text = ctx.llm_text([{"role": "system", "content": sys_p},
                                             {"role": "user", "content": f"LOẠI VĂN BẢN: {d['ten_loai']}\nTÊN: {d['ten']}\n"
                                                                         f"SỐ, KÝ HIỆU: {d['so_hieu'] or 'không rõ'}\n\nGHI CHÉP TỪNG PHẦN:\n{joined}"}],
                                            task="tom-tat-tong", max_tokens=700, temperature=0.2)
                    except LLMError as e:
                        ctx.warn(f"[{d['label']}] Không viết được bản tóm tắt liền mạch ({e}); dùng ghi chép từng phần.")
                if not text.strip():
                    text = "\n".join(f"- {y}" for n in notes for y in n["y"][:3]) or "(Chưa tóm tắt được nội dung.)"
                text = re.sub(r"(?m)^(#+)\s", r"\1## ", _strip_heading(text))  # đề mục của bản tóm tắt lùi xuống dưới mục văn bản
                sums[d["label"]] = flag_numbers(text, d["markdown"], ctx, f"Tóm tắt [{d['label']}]")
                ctx.save_state(sums=sums)
            h.out(f"{len(sums)}/{len(docs)} văn bản")
            ctx.save_state(sums=sums)
    sums = st["sums"]

    # ---------------------------------------------------------------- 3. So sánh
    labels = {d["label"] for d in docs}
    if not ctx.done("so_sanh"):
        with ctx.step("so_sanh", "Đang so sánh điểm giống, điểm khác giữa các văn bản…") as h:
            src = "\n\n".join(f"[{d['label']}] {d['ten_loai']} {d['so_hieu']} – {d['ten']}\n{truncate_tokens(sums[d['label']], 900)}"
                              for d in docs)
            try:
                c = ctx.llm_json([{"role": "system", "content": prompt("so-sanh-van-ban")
                                   + (f"\n\nTRỌNG TÂM SO SÁNH NGƯỜI DÙNG YÊU CẦU: {yeu_cau}" if yeu_cau else "")},
                                  {"role": "user", "content": f"CÁC VĂN BẢN (nhãn {', '.join(sorted(labels))}):\n\n{src}"}],
                                 CMP_SCHEMA, task="so-sanh-van-ban", max_tokens=1600)
            except LLMError as e:
                ctx.warn(f"Không so sánh được bằng mô hình ({e}); báo cáo chỉ gồm tóm tắt từng văn bản.")
                c = {"giong": [], "khac": [], "nhan_xet": ""}
            allowed = "\n".join(d["markdown"] for d in docs)
            giong = []
            for g in c.get("giong", []):
                vb = [x for x in dict.fromkeys(_LB.sub(r"\1", str(v)).strip() for v in g.get("van_ban", [])) if x in labels]
                txt = str(g.get("noi_dung", "")).strip()
                if txt and len(vb) >= 2:
                    giong.append({"noi_dung": _flag(txt, allowed), "van_ban": vb})
            khac = []
            for k in c.get("khac", []):
                ct = {}
                for x in k.get("chi_tiet", []):
                    lb = _LB.sub(r"\1", str(x.get("van_ban", ""))).strip()
                    if lb in labels and str(x.get("noi_dung", "")).strip():
                        ct[lb] = _flag(str(x["noi_dung"]).strip(), allowed)
                if str(k.get("khia_canh", "")).strip() and len(ct) >= 2:
                    khac.append({"khia_canh": str(k["khia_canh"]).strip(), "chi_tiet": ct})
            bad = len(c.get("giong", [])) + len(c.get("khac", [])) - len(giong) - len(khac)
            if bad:
                ctx.warn(f"Đã loại {bad} ý so sánh không ghi đúng nhãn văn bản hoặc chỉ nêu một văn bản.")
            h.out(f"{len(giong)} điểm giống · {len(khac)} khía cạnh khác nhau")
            ctx.save_state(cmp={"giong": giong, "khac": khac, "nhan_xet": _flag(str(c.get("nhan_xet") or "").strip(), allowed)})
    cmp_ = st["cmp"]

    # ---------------------------------------------------------------- 4. Báo cáo
    with ctx.step("hoan_thien", "Đang lập báo cáo…") as h:
        md = build(docs, sums, cmp_, yeu_cau)
        n_flag = md.count("(số liệu cần đối chiếu)")
        h.out("Đạt" if not n_flag else f"{n_flag} chỗ số liệu cần đối chiếu")
    ctx.finish(md, {"docs": [{k: d[k] for k in ("label", "ten", "ten_loai", "so_hieu", "ngay", "ma")} for d in docs],
                    "tom_tat": sums, "so_sanh": cmp_})


def _flag(text: str, allowed: str) -> str:
    return text + " *(số liệu cần đối chiếu)*" if numbers(text) - numbers(allowed) - {str(i) for i in range(0, 32)} else text


def build(docs: list[dict], sums: dict, cmp_: dict, yeu_cau: str) -> str:
    L = [f"# Tóm tắt và so sánh {len(docs)} văn bản", ""]
    if yeu_cau:
        L += [f"*Trọng tâm: {yeu_cau}*", ""]
    L += ["## I. Các văn bản", "", "| Nhãn | Văn bản | Loại | Số, ký hiệu | Ngày |", "|---|---|---|---|---|"]
    L += [f"| [{d['label']}] | {_esc(d['ten'])} | {d['ten_loai']} | {_esc(d['so_hieu'])} | {_esc(d['ngay'])} |" for d in docs]
    L += ["", "## II. Tóm tắt từng văn bản", ""]
    for d in docs:
        L += [f"### [{d['label']}] {d['ten']}", "", sums.get(d["label"], "").strip(), ""]
    L += ["## III. Điểm giống nhau", ""]
    L += [f"- {g['noi_dung'].rstrip('.')}. ({', '.join(g['van_ban'])})" for g in cmp_["giong"]] or \
         ["- Các văn bản không có nội dung trùng hợp đáng kể."]
    L += ["", "## IV. Điểm khác nhau", ""]
    if cmp_["khac"]:
        labs = [d["label"] for d in docs]
        L += ["| Khía cạnh | " + " | ".join(f"[{x}]" for x in labs) + " |", "|---|" + "---|" * len(labs)]
        L += [f"| {_esc(k['khia_canh'])} | " + " | ".join(_esc(k["chi_tiet"].get(x, "—")) for x in labs) + " |" for k in cmp_["khac"]]
    else:
        L += ["- Chưa xác định được điểm khác nhau rõ rệt."]
    if cmp_.get("nhan_xet"):
        L += ["", "## V. Nhận xét chung", "", cmp_["nhan_xet"]]
    return "\n".join(L).strip() + "\n"
