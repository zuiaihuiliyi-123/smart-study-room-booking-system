#!/usr/bin/env bash
# 智慧自习室预约与管理系统 · MySQL 逻辑备份脚本（非容器 / 本机 MySQL 使用）
#
# 用法：
#   DATABASE_URL="mysql+pymysql://study_app:pass@127.0.0.1:3306/smart_study_room?charset=utf8mb4" \
#     bash backend/scripts/backup_db.sh [输出目录]
#
# 说明：
#   - 默认输出到仓库根目录 backups/ssr_YYYYmmdd_HHMMSS.sql.gz（backups/ 已被 .gitignore 忽略）
#   - 密码经 MYSQL_PWD 环境变量传给 mysqldump，不出现在命令行参数中
#   - 备份后执行 gzip -t 校验压缩包完整性并打印文件大小
#   - 容器化部署（docker compose）的备份命令见 docs/运维部署手册.md
#   - 建议每日执行一次，并把备份文件另存到应用服务器之外的位置
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
OUT_DIR="${1:-${REPO_ROOT}/backups}"

if [[ -z "${DATABASE_URL:-}" ]]; then
  echo "错误：请先设置 DATABASE_URL（可参考 backend/.env 的取值）。" >&2
  exit 1
fi

# 解析 mysql+pymysql://user:pass@host:port/dbname?params
proto_rest="${DATABASE_URL#*://}"
creds="${proto_rest%%@*}"
hostpart="${proto_rest#*@}"
db_user="${creds%%:*}"
db_pass="${creds#*:}"
hostport="${hostpart%%/*}"
dbpart="${hostpart#*/}"
db_name="${dbpart%%\?*}"
db_host="${hostport%%:*}"
db_port="${hostport##*:}"
if [[ "${db_port}" == "${db_host}" ]]; then
  db_port=3306
fi

if ! command -v mysqldump >/dev/null 2>&1; then
  echo "错误：未找到 mysqldump，请安装 MySQL 客户端并加入 PATH。" >&2
  exit 1
fi

mkdir -p "${OUT_DIR}"
stamp="$(date +%Y%m%d_%H%M%S)"
out_file="${OUT_DIR}/ssr_${stamp}.sql.gz"

MYSQL_PWD="${db_pass}" mysqldump \
  --host="${db_host}" --port="${db_port}" --user="${db_user}" \
  --single-transaction --routines --triggers --set-gtid-purged=OFF \
  --default-character-set=utf8mb4 \
  "${db_name}" | gzip -c > "${out_file}"

# 校验压缩包可读，避免把损坏/空文件当成可用备份
gzip -t "${out_file}"
size="$(du -h "${out_file}" | cut -f1)"
echo "备份完成：${out_file}（${size}）"
