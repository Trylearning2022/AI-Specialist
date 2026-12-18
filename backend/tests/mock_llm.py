"""Máy chủ mô hình GIẢ LẬP (API tương thích OpenAI + /v1/embeddings + /v1/rerank) – CHỈ dùng kiểm thử.

Trả lời tất định theo loại tác vụ (header X-AI-Task) để kiểm thử toàn bộ luồng mà không cần mô hình thật.
Chạy: uvicorn tests.mock_llm:app --port 9000
"""
import hashlib
import json
import math
import re
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()
DIM = 64
CALLS: list[dict] = []


def _tok(t: str) -> list[str]:
    return re.findall(r"\w+", t.lower())


def _emb(t: str) -> list[float]:
    v = [0.0] * DIM
    for w in _tok(t):
        v[int(hashlib.md5(w.encode()).hexdigest(), 16) % DIM] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1
    return [x / n for x in v]


def _answer(task: str, msgs: list[dict], body: dict) -> dict | str:
    user = msgs[-1]["content"] if msgs else ""
    if task == "router":
        return {"intent": "tra_cuu"}
    if task == "rewrite":
        return {"cau_hoi": user.split("CÂU HỎI CUỐI:")[-1].strip()}
    if task == "chon-muc":
        ids = re.findall(r"^\[([^\]]+)\]", user.split("ỨNG VIÊN:")[-1], re.M)
        return {"section_ids": ids[:1]}
    if task == "dien-giai":
        verb = user.split("NGUYÊN VĂN:")[-1].split("CÂU HỎI:")[0]
        nums = re.findall(r"\d+", verb)
        dg = f"Thời hạn là {nums[-1]} theo nguyên văn." if nums else ""
        if "BỊA SỐ" in user:
            dg = "Thời hạn là 999 ngày."
        return {"dien_giai": dg}
    if task == "cau-dan":
        verb = user.split("NGUYÊN VĂN:")[-1].split("CÂU HỎI:")[0]
        nums = re.findall(r"\d+", verb)
        dg = f"Thời hạn là {nums[-1]} theo nguyên văn." if nums else ""
        if "BỊA SỐ" in user:
            dg = "Thời hạn là 999 ngày."
        return {"cau_dan": "Nội dung này được quy định như sau:", "dien_giai": dg}
    if task.startswith("answer"):
        m = re.search(r"\[1\][^\n]*\n(.+)", user)
        first = m.group(1).strip().split(". ")[0] if m else ""
        if "KHÔNG TRÍCH" in user:
            return "Câu trả lời không có nguồn."
        if "CẮT CỤT" in user.split("NHẮC LẠI CÂU HỎI:")[-1]:
            return {"_length": f"Theo tài liệu, {first} [1].\n\nNgoài ra, đơn vị còn phải thực hiện các bước bổ sung gồm"}
        if "LỆCH NGUỒN" in user.split("NHẮC LẠI CÂU HỎI:")[-1]:
            # trích [1] nhưng nội dung nằm ở nguồn khác → Verifier phải sửa chỉ số
            m2 = re.search(r"\[2\][^\n]*\n(.+)", user)
            second = m2.group(1).strip().split(". ")[0] if m2 else first
            return f"Theo tài liệu, {first} [1]. {second} [1]. Hệ thống có sẵn tàu ngầm hạt nhân phục vụ diễn tập [1]."
        return f"Theo tài liệu, {first} [1]. Chi tiết xem nguồn [7]." if first else "Không tìm thấy căn cứ trong tài liệu được cung cấp."
    if task == "metadata":
        first = next((ln.strip("# ").strip() for ln in user.splitlines() if ln.strip()), "Tài liệu")
        return {"ten": first[:100], "loai": "khac", "tom_tat": "Tóm tắt thử nghiệm.", "so_hieu": "", "co_quan_ban_hanh": "",
                "ngay_ban_hanh": ""}
    if task == "tong-hop-map":
        text = user.split(":\n", 1)[-1]
        lines = [ln.strip("-# ").strip() for ln in text.splitlines() if ln.strip() and not ln.startswith("|")]
        rows = []
        for m in re.finditer(r"(\d+)\s+(sự cố|máy|thiết bị|lượt)", text):
            rows.append({"chi_tieu": f"Số {m.group(2)}", "gia_tri": m.group(1), "don_vi_tinh": m.group(2), "doi_tuong": ""})
        rows.append({"chi_tieu": "Số bịa", "gia_tri": "123456", "don_vi_tinh": "", "doi_tuong": ""})
        return {"y_chinh": lines[1:3], "so_lieu": rows}
    # ---- 1.6.0: tóm tắt, so sánh nhiều văn bản
    if task == "so-sanh-van-ban":
        labs = sorted(set(re.findall(r"^\[(S\d+)\]", user, re.M)))
        return {"giong": [{"noi_dung": "Cùng đề cập công tác chứng thư số", "van_ban": labs},
                          {"noi_dung": "Ý chỉ một văn bản", "van_ban": labs[:1]},
                          {"noi_dung": "Nhãn lạ", "van_ban": ["S9", "S8"]}],
                "khac": [{"khia_canh": "Thời hạn", "chi_tiet": [{"van_ban": f"[{x}]", "noi_dung": f"Thời hạn của {x}"} for x in labs]},
                         {"khia_canh": "Số liệu bịa", "chi_tiet": [{"van_ban": x, "noi_dung": "777777 thiết bị"} for x in labs]}],
                "nhan_xet": "Các văn bản bổ sung cho nhau."}
    # ---- 1.6.0: tổng hợp theo mẫu của người dùng
    if task == "tong-hop-chat-loc":
        sysm = msgs[0]["content"]
        codes = [m.group(1) for m in re.finditer(r"^(M\d+) – (?!.*\[mục lớn)", sysm.split("CÁC MỤC CỦA MẪU BÁO CÁO:")[-1], re.M)]
        text = user.split(":\n", 1)[-1]
        lines = [ln.strip("-# ").strip() for ln in text.splitlines() if len(ln.strip()) > 15 and not ln.startswith("|")]
        rows = [{"chi_tieu": f"Số {m.group(2)}", "gia_tri": m.group(1), "don_vi_tinh": m.group(2), "doi_tuong": ""}
                for m in re.finditer(r"(\d+)\s+(sự cố|máy|thiết bị|lượt)", text)]
        rows.append({"chi_tieu": "Số bịa", "gia_tri": "123456", "don_vi_tinh": "", "doi_tuong": ""})
        muc = []
        if codes and lines:
            muc.append({"ma": codes[min(1, len(codes) - 1)], "y": lines[:2]})
            muc.append({"ma": codes[0], "y": ["Ý có số bịa 98765 không có trong tài liệu"]})
            muc.append({"ma": "M99", "y": ["Mã mục không tồn tại"]})
        return {"muc": muc, "so_lieu": rows}
    if task == "tong-hop-viet-muc":
        ys = re.findall(r"^- \[(S\d+)\] (.+)$", user, re.M)
        return "\n".join(f"- {y} [{lb}]" for lb, y in ys[:4]) or "Không có nội dung."
    if task == "tong-hop-bo-cuc":
        return {"muc": [{"tieu_de": "1. Tình hình chung", "huong_dan": "Bối cảnh"},
                        {"tieu_de": "2. Kết quả xử lý sự cố, cấp phát thiết bị", "huong_dan": "Kết quả, số liệu"},
                        {"tieu_de": "3. Kiến nghị", "huong_dan": ""}]}
    if task == "tong-hop-reduce":
        tbl = re.search(r"BẢNG SỐ LIỆU:\n(.*)", user, re.S).group(1)
        tong = re.findall(r"\| [^|]+ \| [^|]* \| ([\d.,]+) \|", tbl)
        return (f"# Báo cáo tổng hợp\n\n## 1. Kết quả\n- Tổng số liệu: {tong[0] if tong else 0} [S1]\n"
                f"- Nội dung các đơn vị [S1] [S2]\n\n## 2. Kiến nghị\n- Không có kiến nghị mới [S1]")
    if task == "tac-tu":
        if not any(m["role"] == "tool" for m in msgs):
            return {"_tool": {"name": "search_docs", "arguments": json.dumps({"query": user})}}
        return "Theo kết quả tra cứu, nội dung có trong tài liệu [1]."
    if task == "tom-tat-hoi-thoai":
        return {"tom_tat": "Người dùng đã hỏi về thiết bị lưu khóa."}
    if task == "chao-hoi":
        return "Xin chào, tôi là trợ lý AI nội bộ."
    # ---- 1.3.0: tác vụ dài (agent-svc)
    if task == "phan-tich-phan":
        body = user.split("NỘI DUNG:\n", 1)[-1]
        lines = [ln.strip("-#*0123456789. ").strip() for ln in body.splitlines() if len(ln.strip()) > 20]
        return {"y_chinh": lines[:2], "yeu_cau": [ln for ln in lines if "phải" in ln or "chủ trì" in ln][:2]}
    if task == "phan-tich-tong":
        notes = [ln[2:] for ln in user.splitlines() if ln.startswith("- ")]
        return {"tom_tat": "Văn bản quy định nội dung quản lý thiết bị và chứng thư số.", "noi_dung_chinh": notes[:4]}
    if task == "phan-tich-tieu-chi":
        m = re.search(r"\[D1\][^\n]*\n(.+)", user)
        first = re.split(r"(?<=[.;])\s", m.group(1).strip())[0] if m else ""
        return {"de_cap": True, "nhan_dinh": "Văn bản có nội dung liên quan tới tiêu chí.", "muc_do": "cao",
                "trich_dan": [first.strip("-*0123456789. ")[:200], "Câu trích dẫn bịa không hề có trong văn bản gốc."],
                "de_xuat": "Đề nghị rà soát quy định hiện hành của đơn vị."}
    # ---- 1.5.0: tóm tắt văn bản chuyên sâu
    if task == "tom-tat-phan":
        body = user.split("NỘI DUNG:\n", 1)[-1]
        lines = [ln.strip("-#*0123456789. ").strip() for ln in body.splitlines() if len(ln.strip()) > 20]
        return {"noi_dung": lines[:3] + ["Ý bịa có số liệu 777 không có trong văn bản."],
                "yeu_cau": [ln for ln in lines if "chủ trì" in ln or "phải" in ln][:2]}
    if task == "tom-tat-tong":
        notes = [ln[2:] for ln in user.splitlines() if ln.startswith("- ")]
        return ("# Tiêu đề mô hình tự thêm\n\nKế hoạch quy định việc cấp phát chứng thư số cho cán bộ.\n\n"
                "### Nhiệm vụ, giải pháp\n" + "\n".join(f"- {x}" for x in notes[:4])
                + "\n- Tổng số 123456 thiết bị được cấp phát.")
    if task == "phan-tich-nhan-dinh":
        # dẫn nhãn có thật ([L1], [T1] nếu có trong đầu vào) + một nhãn bịa (L9) và một số liệu bịa (8888) để kiểm tra
        labels = [lb for lb in ("L1", "T1") if f"[{lb}]" in user]
        return {"nhan_dinh_chung": "Văn bản tác động trực tiếp tới công tác chứng thực số của đơn vị, cần triển khai đúng thời hạn.",
                "van_de": [{"ten": "Rà soát cấp chứng thư số", "phan_tich": "Văn bản giao Phòng Kỹ thuật rà soát danh sách "
                            "cán bộ đề nghị cấp chứng thư số [L9]; đơn vị đã có quan điểm tương tự [T1].",
                            "de_xuat": "Đề nghị giao Phòng Kỹ thuật chủ trì, hoàn thành trong 8888 ngày.",
                            "can_cu": labels + ["L9"]}],
                "luu_y": ["Thời hạn rà soát gần, cần triển khai ngay."]}
    if task == "the-tri-thuc":
        # ý thật lấy từ câu "đề nghị" đầu tiên của văn bản; một câu trích bịa để kiểm tra chương trình gắn chưa kiểm chứng;
        # một ý có số liệu bịa (bị loại)
        body = user.split("NỘI DUNG:\n", 1)[-1]
        sents = [x.strip() for x in re.split(r"(?<=[.;:])\s+|\n+", body) if "đề nghị" in x.lower() and len(x.strip()) > 30]
        first = sents[0] if sents else ""
        return {"tom_tat": "Văn bản tham gia ý kiến dự thảo Thông tư về chữ ký số chuyên dùng.",
                "van_de": ["kiểm tra hiệu lực chứng thư số trước khi ký", "thời hạn thu hồi chứng thư số"],
                "quan_diem": [{"y": "Cần kiểm tra hiệu lực chứng thư số trước khi ký.", "trich": first},
                              {"y": "Dự thảo chưa thống nhất thuật ngữ mật mã dân sự.",
                               "trich": "Câu trích bịa không hề có trong văn bản gốc của đơn vị."}],
                "kien_nghi": [{"y": "Bổ sung quy định thu hồi chứng thư số trong 999 ngày.", "trich": ""},
                              {"y": "Đề nghị quy định rõ thời hạn thu hồi chứng thư số.", "trich": sents[1] if len(sents) > 1 else ""}]}
    if task == "tom-tat-nganh":
        return "Văn bản liên quan trực tiếp đến công tác chứng thực số: cấp phát chứng thư số và quản lý thiết bị USB Token."
    if task == "soan-dan-y":
        n = len(re.findall(r"^\d+\. ", user.split("CÁC PHẦN CỦA MẪU:")[-1].split("CĂN CỨ:")[0], re.M))
        labels = re.findall(r"^\[(S\d+)\]", user, re.M)
        return {"phan": [{"so": i + 1, "y": [f"Ý chính phần {i + 1}"], "nguon": labels[:1]} for i in range(n)]}
    if task == "soan-phan":
        m = re.search(r"\[1\][^\n]*\n(.+)", user)
        first = re.split(r"(?<=[.;])\s", m.group(1).strip())[0].strip("-*0123456789. ") if m else ""
        return (f"Theo quy định, {first} [1]. Đề xuất đơn vị chủ động triển khai thực hiện." if first
                else "Đề xuất đơn vị chủ động triển khai thực hiện.")
    if task == "gop-y-khia-canh":
        # có vấn đề khi đoạn dự thảo giao Bộ Công an kiểm tra hệ thống cơ yếu, hoặc truyền bí mật qua Internet;
        # căn cứ "Điều 99" (không có trong quy định đã cung cấp) để kiểm tra chương trình gắn "(cần đối chiếu)"
        doan = user.split("ĐOẠN DỰ THẢO", 1)[-1].split("QUY ĐỊNH LIÊN QUAN", 1)[0]
        if "Bộ Công an" in doan and "cơ yếu" in doan:
            return {"co_van_de": True, "kieu": "sua", "noi_dung_du_thao": "Bộ Công an",
                    "nhan_xet": "Giao Bộ Công an kiểm tra hệ thống thông tin cơ yếu chưa đúng thẩm quyền.",
                    "de_nghi_sua": "Ban Cơ yếu Chính phủ chủ trì đối với hệ thống thông tin cơ yếu.",
                    "can_cu": "Điều 99 Luật An ninh mạng", "muc_do": "cao"}
        if "Internet" in doan and "bí mật" in doan:
            return {"co_van_de": True, "kieu": "sua", "noi_dung_du_thao": "câu không có trong dự thảo xyz",
                    "nhan_xet": "Thông tin bí mật nhà nước chỉ đặt mật khẩu là chưa bảo đảm.",
                    "de_nghi_sua": "phải được mã hóa bằng mật mã cơ yếu.", "can_cu": "", "muc_do": "cao"}
        return {"co_van_de": False, "nhan_xet": "", "de_nghi_sua": "", "can_cu": "", "muc_do": "thap"}
    if task == "gop-y-kien-nghi":
        return {"kien_nghi": ["Đề nghị cơ quan chủ trì soạn thảo lấy ý kiến Ban Cơ yếu Chính phủ đối với nội dung về mật mã"]}
    if task == "giam-dinh-mau-thuan":
        return {"mau_thuan": True, "giai_thich": "Cùng nội dung thu hồi thiết bị nhưng thời hạn khác nhau."}
    return "OK"


@app.post("/v1/chat/completions")
async def chat(req: Request):
    body = await req.json()
    task = req.headers.get("x-ai-task", "")
    CALLS.append({"task": task, "body": body})
    out = _answer(task, body["messages"], body)
    tool_calls, finish = None, "stop"
    if isinstance(out, dict) and "_length" in out:  # mô phỏng câu trả lời bị cắt vì hết max_tokens
        out, finish = out["_length"], "length"
    if isinstance(out, dict) and "_tool" in out:
        tool_calls = [{"id": "call_1", "type": "function", "function": out["_tool"]}]
        content = ""
    else:
        content = json.dumps(out, ensure_ascii=False) if isinstance(out, dict) else out
    if body.get("stream"):
        async def gen():
            for i in range(0, len(content), 12):
                yield "data: " + json.dumps({"choices": [{"index": 0, "delta": {"content": content[i:i + 12]}}]}) + "\n\n"
            yield "data: " + json.dumps({"choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}) + "\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream")
    msg = {"role": "assistant", "content": content}
    if tool_calls:
        msg["tool_calls"] = tool_calls
    return {"id": "x", "object": "chat.completion", "created": int(time.time()), "model": body.get("model"),
            "choices": [{"index": 0, "message": msg, "finish_reason": "stop"}]}


@app.post("/v1/embeddings")
async def emb(req: Request):
    body = await req.json()
    inp = body["input"] if isinstance(body["input"], list) else [body["input"]]
    return {"data": [{"index": i, "embedding": _emb(t)} for i, t in enumerate(inp)]}


@app.post("/v1/rerank")
async def rerank(req: Request):
    body = await req.json()
    q = set(_tok(body["query"]))
    res = [{"index": i, "relevance_score": len(q & set(_tok(d))) - 1.0} for i, d in enumerate(body["documents"])]
    return {"results": sorted(res, key=lambda r: -r["relevance_score"])}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/v1/models")
async def models():
    return {"data": [{"id": "chinh"}, {"id": "nho"}]}


@app.get("/calls")
async def calls():
    return JSONResponse(CALLS[-50:])
