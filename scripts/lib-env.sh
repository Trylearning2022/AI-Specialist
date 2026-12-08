# Nạp .env theo đúng cú pháp của Docker Compose (KEY=giá trị, giá trị có thể chứa dấu cách, có/không ngoặc),
# không thực thi nội dung tệp như lệnh shell. Dùng: . scripts/lib-env.sh; load_env .env
load_env() {
  local f=${1:-.env} line k v
  while IFS= read -r line || [ -n "$line" ]; do
    line=${line%$'\r'}
    [[ $line =~ ^[[:space:]]*(#|$) ]] && continue
    [[ $line =~ ^[[:space:]]*([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]] || continue
    k=${BASH_REMATCH[1]}; v=${BASH_REMATCH[2]}
    if [[ $v =~ ^\"(.*)\"[[:space:]]*(#.*)?$ ]] || [[ $v =~ ^\'(.*)\'[[:space:]]*(#.*)?$ ]]; then
      v=${BASH_REMATCH[1]}
    else
      v=${v%%[[:space:]]#*}; v=${v%"${v##*[![:space:]]}"}
    fi
    export "$k=$v"
  done < "$f"
}

# Đối chiếu SHA256SUMS của gói chuyển giao. Dùng: verify_sums <thư-mục> [bo-qua-docker-debs-neu-vang=1]
# - Sai mã băm hoặc thiếu tệp bắt buộc → trả mã lỗi (gọi bằng "verify_sums ... || exit 1").
# - Thư mục tùy chọn vắng mặt → bỏ qua, có thông báo: docker-debs/ (máy chủ đã có Docker), wheels/ (gói Python,
#   chỉ dùng khi build lại ảnh – ảnh đã chứa đủ), scan/ (nhật ký quét mã độc).
# - Tên tệp .deb chứa "%3a" bị công cụ chép (WinSCP) đổi thành ":" → vẫn đối chiếu theo tên đã đổi.
verify_sums() {
  local d=$1 skip_debs=${2:-1} h p alt list opt miss=0
  [ -f "$d/SHA256SUMS" ] || { echo "Thiếu $d/SHA256SUMS" >&2; return 1; }
  list=$(mktemp)
  while IFS= read -r line || [ -n "$line" ]; do
    line=${line%$'\r'}; [ -n "$line" ] || continue
    h=${line%% *}; p=${line#* }; p=${p# }; p=${p#\*}
    if [ "$skip_debs" = 1 ]; then
      opt=${p#./}; opt=${opt%%/*}
      case "$opt" in docker-debs|wheels|scan) [ -d "$d/$opt" ] || continue ;; esac
    fi
    if [ ! -e "$d/$p" ]; then
      alt=${p//%3a/:}; alt=${alt//%3A/:}
      if [ "$alt" != "$p" ] && [ -e "$d/$alt" ]; then p=$alt; else echo "THIẾU: $p" >&2; miss=1; continue; fi
    fi
    printf '%s  %s\n' "$h" "$p" >> "$list"
  done < "$d/SHA256SUMS"
  if [ "$skip_debs" = 1 ]; then
    for opt in docker-debs wheels scan; do
      [ ! -d "$d/$opt" ] && grep -q " \./$opt/\| $opt/" "$d/SHA256SUMS" && echo "Ghi chú: không có thư mục $opt/ (không bắt buộc trên máy chủ) – bỏ qua."
    done
  fi
  (cd "$d" && sha256sum --quiet -c "$list") || miss=1
  rm -f "$list"
  return $miss
}

# Các script vận hành chạy bằng tài khoản thuộc nhóm docker, KHÔNG dùng sudo (sudo làm tệp thuộc quyền root,
# lần chạy sau bằng tài khoản thường sẽ lỗi quyền ghi).
no_root() {
  if [ "$(id -u)" = 0 ] && [ "${CHO_PHEP_ROOT:-0}" != 1 ]; then
    echo "Không chạy script này bằng sudo/root. Chạy bằng tài khoản thuộc nhóm docker, ví dụ: bash $0 ..." >&2
    echo "(Nếu đã lỡ chạy bằng sudo: sudo chown -R \$(id -un):\$(id -gn) <thư mục ai-local>)" >&2
    exit 1
  fi
}
