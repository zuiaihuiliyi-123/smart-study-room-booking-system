#!/usr/bin/env bash
# 智慧自习室预约与管理系统 · MySQL 逻辑恢复脚本（非容器 / 本机 MySQL 使用）
#
# 用法：
#   DATABASE_URL="mysql+pymysql://study_app:pass@127.0.0.1:3306/smart_study_room?charset=utf8mb4" \
#     bash backend/scripts/restore_db.sh backups/ssr_YYYYmmdd_HHMMSS.sql.gz --yes
#
# 安全限制：
#   - 必须显式传入 --yes，表示确认覆盖目标库中的现有数据；
#   - 目标库必须已存在且有权限访问（脚本不自动建库）；
#   - 建议先恢复到新库/新实例验证可用，再切换应用连接，避免直接覆盖唯一副本。
set -euo pipefail

backup_file="${1:?请指定 .sql.gz 备份文件}"
confirm="${2:-}"

if [[ "${confirm}" != "--yes" ]]; then
  echo "用法：DATABASE_URL=... bash backend/scripts/restore_db.sh <备份文件.sql.gz> --yes" >&2
  echo "说明：--yes 表示确认覆盖目标库中的现有数据。" >&2
  exit 2
fi
if [[ ! -f "${backup_file}" ]]; then
  echo "错误：备份文件不存在：${backup_file}" >&2
  exit 1
fi
if [[ -z "${DATABASE_URL:-}" ]]; then
  echo "错误：请先设置 DATABASE_URL。" >&2
  exit 1
fi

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

if ! command -v mysql >/dev/null 2>&1; then
  echo "错误：未找到 mysql 客户端，请安装 MySQL 客户端并加入 PATH。" >&2
  exit 1
fi

gzip -t "${backup_file}"

# 目标库必须已存在且当前用户可见
if ! MYSQL_PWD="${db_pass}" mysql \
  --host="${db_host}" --port="${db_port}" --user="${db_user}" \
  -N -e "SHOW DATABASES LIKE '${db_name}';" | grep -q .; then
  echo "错误：目标库 ${db_name} 不存在或当前账号无权限，请先创建库并授权。" >&2
  exit 1
fi

gzip -dc "${backup_file}" | MYSQL_PWD="${db_pass}" mysql \
  --host="${db_host}" --port="${db_port}" --user="${db_user}" \
  --default-character-set=utf8mb4 "${db_name}"

echo "恢复完成：${backup_file} -> ${db_host}:${db_port}/${db_name}"
echo "请启动/重启后端并访问 /health/ready 确认迁移版本与数据库可用。"
