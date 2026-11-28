"""对仓库内置的高德原始返回样本，按线上瘦身两步统计体积降幅。

线上链路（tools.slim_data_interceptor）：
    raw text -> json.loads -> recursive_clean -> json.dumps(separators=(",", ":"))
样本为 2026-11-27 对 https://mcp.amap.com/sse 的真实调用，原始 text 原样存在
tests/fixtures/*.json 的 raw_text 字段；工具目录样本存在 amap_tools_catalog.json。

另外统计挂载前被剔除的工具定义体积（tools.get_amap_tools 的 unwanted_tools），
这部分 schema 不会进入模型的每次请求。

用法（离线，不发起网络请求）：
    uv run python tests/bench_payload.py
"""

import json
import sys
from pathlib import Path

# 以 tests/ 为脚本目录启动时，把仓库根目录加进 sys.path，才能 import tools
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import recursive_clean  # 直接复用线上黑名单，不另抄一份

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures"
TOOL_CATALOG = FIXTURE_DIR / "amap_tools_catalog.json"


def measure(raw_text: str) -> dict:
    payload = json.loads(raw_text)
    clean = recursive_clean(payload)  # 线上第一步：递归剔除黑名单字段
    raw_bytes = len(raw_text.encode("utf-8"))
    # 原始样本本身就是紧凑格式，重排一遍作为字段过滤的对照基线，避免把空格差异算进降幅
    raw_min = len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    # 线上第二步：紧凑 JSON 回填后的体积
    clean_min = len(json.dumps(clean, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    # 默认 separators=(", ", ": ") 会带空格，用它衡量“紧凑编码”本身省了多少
    clean_default = len(json.dumps(clean, ensure_ascii=False).encode("utf-8"))
    return {
        "raw_bytes": raw_bytes,
        "raw_min": raw_min,
        "clean_min": clean_min,
        "filter_saving": 1 - clean_min / raw_min,      # 只算字段过滤
        "compact_saving": 1 - clean_min / clean_default,  # 只算紧凑编码
        "total_saving": 1 - clean_min / raw_bytes,     # 端到端（线上实际效果）
    }


def bench_tool_defs() -> None:
    """统计被剔除工具的定义体积（不挂载 = schema 不进请求）。"""
    if not TOOL_CATALOG.exists():
        return
    data = json.loads(TOOL_CATALOG.read_text(encoding="utf-8"))
    excluded = set(data["excluded_tools"])

    def size(tool: dict) -> int:
        # 与模型侧 tool 定义同构：name + description + parameters
        return len(json.dumps(
            {"name": tool["name"], "description": tool["description"], "parameters": tool["parameters"]},
            ensure_ascii=False, separators=(",", ":"),
        ).encode("utf-8"))

    hidden = [t for t in data["tools"] if t["name"] in excluded]
    total = sum(size(t) for t in data["tools"])
    hidden_bytes = sum(size(t) for t in hidden)
    # 名单里可能有已下线的工具，如实报告“名单 N 个 / 目录实际命中 M 个”
    missing = sorted(excluded - {t["name"] for t in data["tools"]})
    print(f"工具定义（{data.get('fetched_at', '?')}，共 {len(data['tools'])} 个，{total} B）")
    print(f"  剔除名单 {len(excluded)} 个，目录命中 {len(hidden)} 个，合计 {hidden_bytes} B"
          f"（占全部 {hidden_bytes / total:.1%}）" + (f"；目录中已不存在：{missing}" if missing else ""))


def main() -> None:
    rows = []
    # 遍历 fixtures 下所有高德样本，文件名带工具名方便对照
    for path in sorted(FIXTURE_DIR.glob("amap_*_raw.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        m = measure(data["raw_text"])
        rows.append((data["tool"], m))
        print(f"{data['tool']}（{data.get('fetched_at', '?')}）")
        print(f"  原始 {m['raw_bytes']} B -> 过滤后 {m['clean_min']} B"
              f"（字段过滤省 {m['filter_saving']:.1%}，紧凑编码再省 {m['compact_saving']:.1%}，"
              f"合计省 {m['total_saving']:.1%}）")

    # 多样本合计，对应 README 里“合计”的说法
    total_raw = sum(m["raw_bytes"] for _, m in rows)
    total_clean = sum(m["clean_min"] for _, m in rows)
    print(f"合计：{total_raw} B -> {total_clean} B（省 {1 - total_clean / total_raw:.1%}）")

    bench_tool_defs()


if __name__ == "__main__":
    main()
