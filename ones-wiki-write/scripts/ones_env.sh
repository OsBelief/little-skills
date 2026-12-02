# ONES 访问用的环境变量（不回显凭据）。每条命令都要先 source 一次，shell 变量不会跨命令保留。
# 用法：source ones_env.sh <page_uuid> [ref_uuid] [数据目录]      team 默认 AQzvsooq；ref 不给就从页面详情取
export ONES_TOKEN="$(grep -E '^ONES_TOKEN=' ~/.xyinfpilot/.env 2>/dev/null | head -n1 | cut -d= -f2-)"
export ONES_USER_UUID="$(grep -E '^ONES_USER_UUID=' ~/.xyinfpilot/.env 2>/dev/null | head -n1 | cut -d= -f2-)"
export ONES_TEAM="${ONES_TEAM:-$(grep -E '^ONES_TEAM_UUID=' ~/.xyinfpilot/.env 2>/dev/null | head -n1 | cut -d= -f2-)}"
export ONES_TEAM="${ONES_TEAM:-AQzvsooq}"
[ -n "$1" ] || { echo "用法: source ones_env.sh <page_uuid> [ref_uuid] [数据目录]"; return 1 2>/dev/null || exit 3; }
export ONES_PAGE="$1"
[ -n "$2" ] && export ONES_REF="$2"
[ -n "$3" ] && export ONES_WIKI_DIR="$3"
[ -n "$ONES_TOKEN" ] && [ -n "$ONES_USER_UUID" ] || { echo "MISSING ONES CREDENTIALS（~/.xyinfpilot/.env 里没有 ONES_TOKEN / ONES_USER_UUID）"; return 1 2>/dev/null || exit 3; }
echo "ONES 环境：team $ONES_TEAM page $ONES_PAGE 数据目录 ${ONES_WIKI_DIR:-/tmp/ones-wiki-$ONES_PAGE}"
