# -*- coding: utf-8 -*-
"""
超级预测团队 V2.1
=================
流程：
1) 8 名预测成员彼此隔离完成第一轮盲预测（Prior）
2) 聚合秘书给主席看第一轮统计；另生成“匿名争议摘要”
3) Research Layer：
   a. 研究规划员只生成检索问题/检索词
   b. Python 通过 DDGS 联网搜索
   c. 来源选择员从搜索结果中挑选优先阅读的来源
   d. Python 抓取所选网页正文
   e. 证据审计员整理统一证据包
4) 主席阅读证据包，可提出一条统一追问
5) 8 名成员第二轮独立更新：
   - 只看到自己的第一轮答案
   - 看到相同的匿名争议摘要
   - 看到相同的统一证据包
   - 不看到其他成员的具体目标概率、均值、中位数
6) 聚合秘书生成最终报告
7) 主席拥有最终决策权

联网方案：
- 使用 ddgs Python 包进行文本搜索和网页正文抽取。
- 不需要额外搜索 API Key。
- 由于 AutoGen Studio 0.4.2.x 的工具循环能力有限，本脚本把“搜索→选源→抓正文”
  放在 Python 调度层执行，避免依赖 Agent 连续多轮工具调用。

安全：
- 只读取 AutoGen Studio 导出的 Team JSON。
- 不打印或写出其中的 API Key。
"""

from __future__ import annotations

import asyncio
import os
import json
import re
import statistics
import math
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any

from autogen_agentchat.agents import AssistantAgent


FORECASTERS = [
    "ds_decomposer",
    "ds_redteam",
    "ds_base_rate",
    "ds_inside_view",
    "ds_scenario",
    "ds_signal_hunter",
    "ds_evidence_auditor",
    "ds_updater",
]

AGGREGATOR = "ds_aggregator"

CALCULATOR_SOURCE = """def calculator(a: float, b: float, operator: str) -> str:
    try:
        if operator == "+":
            return str(a + b)
        elif operator == "-":
            return str(a - b)
        elif operator == "*":
            return str(a * b)
        elif operator == "/":
            if b == 0:
                return "Error: Division by zero"
            return str(a / b)
        elif operator in ("^", "**", "pow"):
            return str(a ** b)
        else:
            return "Error: Invalid operator. Please use +, -, *, /, ^, **, or pow"
    except Exception as e:
        return f"Error: {str(e)}"
"""


def locate_team_json() -> Path:
    folder = Path(__file__).resolve().parent
    for name in [
        "超级预测团队_V2.json",
        "超级预测团队_V2.1.json",
        "超级预测团队V2.json",
    ]:
        p = folder / name
        if p.exists():
            return p

    candidates = list(folder.glob("*.json"))
    if len(candidates) == 1:
        return candidates[0]

    print("\n没有自动找到 Team JSON。")
    raw = input("请粘贴 Team JSON 完整路径：").strip().strip('"')
    path = Path(raw)
    if not path.exists():
        raise FileNotFoundError(f"找不到文件：{path}")
    return path


def preflight_ddgs() -> bool:
    try:
        from ddgs import DDGS  # noqa: F401
        return True
    except Exception:
        print("\n缺少联网搜索组件 ddgs。")
        print("请先在 CMD 运行：")
        print("python -m pip install -U ddgs")
        return False


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig") as f:
        data = json.load(f)

    # Keep credentials out of exported Team JSON. Inject at runtime instead.
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if api_key:
        def inject(obj: Any) -> None:
            if isinstance(obj, dict):
                if "api_key" in obj and str(obj.get("base_url", "")).startswith("https://api.deepseek.com"):
                    obj["api_key"] = api_key
                for value in obj.values():
                    inject(value)
            elif isinstance(obj, list):
                for value in obj:
                    inject(value)
        inject(data)
    return data


def get_participants(team_config: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for p in team_config.get("config", {}).get("participants", []):
        name = p.get("config", {}).get("name")
        if name:
            result[name] = p
    return result


def function_tool_config(source_code: str, name: str, description: str) -> dict[str, Any]:
    return {
        "provider": "autogen_core.tools.FunctionTool",
        "component_type": "tool",
        "version": 1,
        "component_version": 1,
        "description": "Create custom tools by wrapping standard Python functions.",
        "label": "FunctionTool",
        "config": {
            "source_code": source_code,
            "name": name,
            "description": description,
            "global_imports": [],
            "has_cancellation_support": False,
        },
    }


def calculator_tool() -> dict[str, Any]:
    return function_tool_config(
        CALCULATOR_SOURCE,
        "calculator",
        "A calculator supporting +, -, *, /, and exponentiation using ^, **, or pow.",
    )


def static_workbench(tools: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "provider": "autogen_core.tools.StaticWorkbench",
        "component_type": "workbench",
        "version": 1,
        "component_version": 1,
        "description": (
            "A workbench that provides a static set of tools that do not change "
            "after each tool execution."
        ),
        "label": "StaticWorkbench",
        "config": {"tools": tools},
    }


def patch_forecaster_component(component: dict[str, Any]) -> dict[str, Any]:
    """只在内存里修补预测 Agent，不写回 Team JSON。"""
    c = deepcopy(component)
    cfg = c.setdefault("config", {})
    cfg["reflect_on_tool_use"] = True

    workbench = cfg.get("workbench")
    found = False
    if isinstance(workbench, dict):
        tools = workbench.get("config", {}).get("tools", [])
        for tool in tools:
            tcfg = tool.get("config", {})
            if tcfg.get("name") == "calculator":
                tcfg["source_code"] = CALCULATOR_SOURCE
                tcfg["description"] = (
                    "A calculator supporting +, -, *, /, and exponentiation "
                    "using ^, **, or pow."
                )
                found = True
        if not found:
            tools.append(calculator_tool())
    else:
        cfg["workbench"] = static_workbench([calculator_tool()])

    return c


def build_special_agent(
    base_component: dict[str, Any],
    name: str,
    description: str,
    system_message: str,
    with_calculator: bool = False,
) -> dict[str, Any]:
    c = deepcopy(base_component)
    cfg = c.setdefault("config", {})
    cfg["name"] = name
    cfg["description"] = description
    cfg["system_message"] = system_message
    cfg["reflect_on_tool_use"] = True
    cfg["workbench"] = static_workbench([calculator_tool()] if with_calculator else [])
    return c


def content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for x in content:
            if hasattr(x, "content"):
                parts.append(str(x.content))
            elif isinstance(x, dict) and "content" in x:
                parts.append(str(x["content"]))
            else:
                parts.append(str(x))
        return "\n".join(parts).strip()
    return str(content).strip()


def usage_from_result(result: Any) -> tuple[int, int]:
    prompt = 0
    completion = 0
    for msg in getattr(result, "messages", []):
        usage = getattr(msg, "models_usage", None)
        if usage is not None:
            prompt += int(getattr(usage, "prompt_tokens", 0) or 0)
            completion += int(getattr(usage, "completion_tokens", 0) or 0)
    return prompt, completion


async def run_one(
    component: dict[str, Any],
    task: str,
    *,
    already_patched: bool = False,
) -> tuple[str, int, int]:
    comp = component if already_patched else patch_forecaster_component(component)
    agent = AssistantAgent.load_component(comp)
    result = await agent.run(task=task)
    final = content_to_text(result.messages[-1].content)
    pt, ct = usage_from_result(result)
    return final, pt, ct


def extract_probability(text: str, final_round: bool = False) -> float | None:
    labels = (
        ["最终概率", "第二轮概率", "重新预测", "当前概率", "最佳点估计", "事件发生概率"]
        if final_round
        else ["最佳点估计", "事件发生概率", "当前概率", "预测", "概率"]
    )
    for label in labels:
        m = re.search(
            rf"{re.escape(label)}[^0-9]{{0,20}}(\d{{1,3}}(?:\.\d+)?)\s*%",
            text,
            re.I,
        )
        if m:
            value = float(m.group(1))
            if 0 <= value <= 100:
                return value

    m = re.search(r"(?<!\d)(\d{1,3}(?:\.\d+)?)\s*%", text)
    if m:
        value = float(m.group(1))
        if 0 <= value <= 100:
            return value
    return None


def calc_stats(values: dict[str, float | None]) -> dict[str, float] | None:
    nums = [v for v in values.values() if v is not None]
    if not nums:
        return None
    return {
        "n": float(len(nums)),
        "min": min(nums),
        "max": max(nums),
        "mean": statistics.mean(nums),
        "median": statistics.median(nums),
        "range": max(nums) - min(nums),
    }


def format_stats(stats: dict[str, float] | None) -> str:
    if not stats:
        return "无法计算。"
    return (
        f"有效成员数：{int(stats['n'])}/8；"
        f"最低 {stats['min']:.1f}%；最高 {stats['max']:.1f}%；"
        f"平均 {stats['mean']:.1f}%；中位数 {stats['median']:.1f}%；"
        f"极差 {stats['range']:.1f} 个百分点。"
    )


def pack_outputs(outputs: dict[str, str]) -> str:
    return "\n\n".join(
        f"===== {name} =====\n{outputs.get(name, '[缺失]')}"
        for name in FORECASTERS
    )


def sanitize_blind_brief(text: str) -> str:
    out = []
    forbidden = [
        "中位数", "平均值", "平均：", "最高：", "最低：", "极差",
        "成员点估计", "团队分布", "ds_decomposer", "ds_redteam",
        "ds_base_rate", "ds_inside_view", "ds_scenario",
        "ds_signal_hunter", "ds_evidence_auditor", "ds_updater",
    ]
    for line in text.splitlines():
        if any(x in line for x in forbidden):
            continue
        out.append(line)
    return "\n".join(out).strip()


def parse_queries(text: str) -> list[str]:
    def normalize(q: str) -> str:
        q = q.strip().strip('"').strip("'")
        # LLM/Markdown 常见转义。搜索引擎需要真正的 ':' '_' 等字符。
        q = q.replace("\\:", ":").replace("\\_", "_")
        q = q.replace("\\-", "-").replace("\\.", ".")
        q = re.sub(r"\s+", " ", q).strip()
        return q

    queries = []
    for line in text.splitlines():
        m = re.match(r"\s*(?:QUERY|检索词|搜索词)\s*[:：]\s*(.+?)\s*$", line, re.I)
        if m:
            q = normalize(m.group(1))
            if q and q not in queries:
                queries.append(q)

    if not queries:
        for line in text.splitlines():
            m = re.match(r"\s*\d+[.)、]\s*(.+?)\s*$", line)
            if m:
                q = normalize(m.group(1))
                if 4 <= len(q) <= 180 and q not in queries:
                    queries.append(q)

    return queries[:5]


def ddgs_search(queries: list[str]) -> list[dict[str, Any]]:
    from ddgs import DDGS
    import time

    all_results: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    # 先使用此前实测成功的组合；失败后自动切换。
    backend_chain = [
        "bing,google,brave",
        "auto",
        "bing",
        "google",
        "brave",
        "duckduckgo",
    ]

    for q0 in queries:
        q = (
            q0.replace("\\:", ":")
              .replace("\\_", "_")
              .replace("\\-", "-")
              .replace("\\.", ".")
              .strip()
        )

        query_results = []
        last_error = ""

        for backend in backend_chain:
            try:
                ddgs = DDGS(timeout=15)
                results = ddgs.text(
                    q,
                    region="wt-wt",
                    safesearch="moderate",
                    max_results=8,
                    backend=backend,
                ) or []

                if results:
                    query_results = results
                    break
            except Exception as e:
                last_error = f"{type(e).__name__}: {e}"
                time.sleep(0.6)

        if not query_results:
            print(f"[搜索失败] {q}")
            if last_error:
                print(f"  最后错误：{last_error}")
            continue

        for rank, item in enumerate(query_results, 1):
            url = item.get("href", item.get("url", "")) or ""
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            all_results.append({
                "query": q,
                "rank": rank,
                "title": item.get("title", "") or "",
                "url": url,
                "snippet": item.get("body", item.get("description", "")) or "",
            })

        # 降低连续查询触发限流的概率
        time.sleep(0.5)

    return all_results[:40]


def format_search_results(results: list[dict[str, Any]]) -> str:
    blocks = []
    for i, r in enumerate(results, 1):
        blocks.append(
            f"[{i}] QUERY: {r.get('query','')}\n"
            f"TITLE: {r.get('title','')}\n"
            f"URL: {r.get('url','')}\n"
            f"SNIPPET: {r.get('snippet','')}"
        )
    return "\n\n".join(blocks)


def parse_selected_urls(text: str, allowed_urls: set[str]) -> list[str]:
    urls = []
    for line in text.splitlines():
        m = re.search(r"https?://[^\s<>\]）)\"']+", line)
        if not m:
            continue
        url = m.group(0).rstrip(".,;，；。")
        if url in allowed_urls and url not in urls:
            urls.append(url)
    return urls[:6]


def ddgs_fetch(urls: list[str]) -> list[dict[str, str]]:
    from ddgs import DDGS
    import httpx
    from lxml import html as lxml_html

    fetched: list[dict[str, str]] = []
    ddgs = DDGS(timeout=15)

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0 Safari/537.36"
        )
    }

    for url in urls:
        content = ""
        method = ""

        # 第一层：DDGS 自带正文抽取
        try:
            result = ddgs.extract(url, fmt="text_markdown")
            content = result.get("content", "") if isinstance(result, dict) else str(result)
            if content and len(content.strip()) >= 200:
                method = "ddgs.extract"
        except Exception:
            content = ""

        # 第二层：直接HTTP抓取 + lxml正文文本兜底
        if not content or len(content.strip()) < 200:
            try:
                with httpx.Client(
                    timeout=15,
                    follow_redirects=True,
                    headers=headers,
                ) as client:
                    resp = client.get(url)
                    resp.raise_for_status()
                    ctype = resp.headers.get("content-type", "").lower()
                    if "html" in ctype or not ctype:
                        doc = lxml_html.fromstring(resp.text)
                        for bad in doc.xpath(
                            "//script|//style|//noscript|//svg|//nav|//footer|//header"
                        ):
                            bad.drop_tree()
                        text = "\n".join(
                            line.strip()
                            for line in doc.text_content().splitlines()
                            if line.strip()
                        )
                        if len(text) >= 200:
                            content = text
                            method = "httpx+lxml"
            except Exception as e:
                if not content:
                    content = f"[FETCH ERROR] {e}"

        if content and not content.startswith("[FETCH ERROR]"):
            max_chars = 6500
            if len(content) > max_chars:
                content = content[:max_chars] + "\n\n[正文已截断]"
            content = f"[抓取方式: {method or 'unknown'}]\n{content}"

        fetched.append({"url": url, "content": content or "[EMPTY CONTENT]"})

    return fetched


def fetch_with_fallback(
    selected_urls: list[str],
    search_results: list[dict[str, Any]],
    target_success: int = 4,
    max_attempts: int = 10,
) -> list[dict[str, str]]:
    """
    先抓来源选择员选中的URL；抓不到时，自动从剩余搜索结果里补位。
    目标是至少拿到 target_success 个可读正文，最多尝试 max_attempts 个URL。
    """
    candidates: list[str] = []
    for u in selected_urls:
        if u and u not in candidates:
            candidates.append(u)

    for r in search_results:
        u = r.get("url", "")
        if u and u not in candidates:
            candidates.append(u)

    pages: list[dict[str, str]] = []
    success = 0
    attempts = 0

    for url in candidates:
        if attempts >= max_attempts or success >= target_success:
            break
        attempts += 1

        page = ddgs_fetch([url])[0]
        pages.append(page)

        content = page.get("content", "")
        if (
            content
            and not content.startswith("[FETCH ERROR]")
            and not content.startswith("[EMPTY CONTENT]")
            and len(content) >= 250
        ):
            success += 1

    return pages


def format_fetched_pages(pages: list[dict[str, str]]) -> str:
    return "\n\n".join(
        f"===== SOURCE {i} =====\nURL: {p['url']}\nCONTENT:\n{p['content']}"
        for i, p in enumerate(pages, 1)
    )


BINANCE_KLINES_URL = "https://data-api.binance.vision/api/v3/klines"


def _pct(x: float) -> str:
    return f"{x * 100:.2f}%"


def _seven_day_at_least_once(p_daily: float) -> float:
    return 1.0 - (1.0 - p_daily) ** 7


def btc_binance_data_layer(question: str) -> str:
    """
    V2.1 第一个确定性数据适配器：
    当问题涉及 Bitcoin/BTC 时，从 Binance Market Data Only API
    读取 BTCUSDT 1d K线并计算客观统计。

    目前固定口径：
    - 交易对：BTCUSDT
    - 日线：UTC
    - 单日收益：close-to-close
    - 阈值：仅当问题文本明显涉及“5%下跌”时，输出该阈值统计
    """
    q = question.lower()
    if not ("btc" in q or "bitcoin" in q or "比特币" in question):
        return "【确定性数据层】本题暂无已配置的结构化数据适配器。"

    try:
        import httpx
        from datetime import datetime, timezone

        params = {
            "symbol": "BTCUSDT",
            "interval": "1d",
            "limit": 400,
        }
        headers = {
            "User-Agent": "Mozilla/5.0 ChatGPT-Superforecast-V2.1"
        }

        with httpx.Client(
            timeout=20,
            follow_redirects=True,
            headers=headers,
        ) as client:
            r = client.get(BINANCE_KLINES_URL, params=params)
            r.raise_for_status()
            klines = r.json()

        if not isinstance(klines, list) or len(klines) < 366:
            return (
                "【确定性数据层】Binance 数据不足："
                f"只获得 {len(klines) if isinstance(klines, list) else 0} 根日K。"
            )

        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        completed = []

        for k in klines:
            try:
                open_time = int(k[0])
                close_price = float(k[4])
                close_time = int(k[6])
            except Exception:
                continue
            if close_time <= now_ms:
                completed.append((open_time, close_time, close_price))

        completed.sort(key=lambda x: x[0])

        if len(completed) < 366:
            return (
                "【确定性数据层】完整日K不足："
                f"{len(completed)} 根，至少需要 366 根。"
            )

        returns = []
        for i in range(1, len(completed)):
            prev_close = completed[i - 1][2]
            curr_close = completed[i][2]
            ret = curr_close / prev_close - 1.0
            d = datetime.fromtimestamp(
                completed[i][0] / 1000.0, tz=timezone.utc
            ).date().isoformat()
            returns.append((d, ret, prev_close, curr_close))

        last_date = returns[-1][0]
        lines = [
            "【确定性数据层：Binance BTCUSDT】",
            f"数据截止：最近完整 UTC 日 = {last_date}",
            "数据源：https://data-api.binance.vision/api/v3/klines",
            "口径：BTCUSDT，UTC 1d K线，close-to-close。",
        ]

        # 只有问题明显涉及“跌5%”时才输出该事件统计
        has_5pct_down = (
            ("5%" in question or "5％" in question)
            and ("跌" in question or "drop" in q or "decline" in q or "down" in q)
        )

        if has_5pct_down:
            lines.append("")
            lines.append("【历史经验频率：单日 close-to-close 跌幅 >5%】")
            for n in (30, 90, 365):
                sample = returns[-n:]
                hits = [x for x in sample if x[1] < -0.05]
                p_daily = len(hits) / len(sample)
                p7 = _seven_day_at_least_once(p_daily)
                lines.append(
                    f"- 近{n}个完整UTC日：{len(hits)}/{len(sample)} 次；"
                    f"经验日频率 {_pct(p_daily)}；"
                    f"若机械假设每日独立同分布，7日至少一次 {_pct(p7)}。"
                )

            hits_365 = [x for x in returns[-365:] if x[1] < -0.05]
            if hits_365:
                hit_text = "；".join(
                    f"{d} {ret*100:.2f}%"
                    for d, ret, _, _ in hits_365
                )
                lines.append(f"- 近365日命中日期：{hit_text}")

            lines.append(
                "- 重要：0/30 只表示近30个样本中未观察到事件，"
                "绝不等于真实日概率为0%。"
            )

        # 实现波动率
        lines.append("")
        lines.append("【实现波动率】")
        for n in (30, 90):
            sample = [x[1] for x in returns[-n:]]
            mean = sum(sample) / len(sample)
            variance = sum((x - mean) ** 2 for x in sample) / (len(sample) - 1)
            daily_sd = math.sqrt(variance)
            annualized = daily_sd * math.sqrt(365)
            lines.append(
                f"- 近{n}日：日收益标准差 {_pct(daily_sd)}；"
                f"年化实现波动率 {_pct(annualized)}。"
            )

        lines.extend([
            "",
            "【数据层限制】",
            "- 这是单一交易所 BTCUSDT 的确定性统计，不代表全市场唯一口径。",
            "- 历史经验频率不是最终预测；BTC 存在厚尾、波动聚集和状态切换。",
            "- 若预测题未明确结算口径，主席应优先固定交易对、时区、日线定义和阈值。",
        ])

        return "\n".join(lines)

    except Exception as e:
        return f"【确定性数据层】Binance 数据获取/计算失败：{type(e).__name__}: {e}"


PLANNER_SYSTEM = """
你是“超级预测团队 V2.1”的研究规划员，不是预测者。
你的任务是把预测问题转换成少量、高信息价值的互联网检索问题。
不得给出目标事件的预测概率。
优先查：基准率、当前状态、关键机制、已知时间表、反面证据。

检索策略必须分层：
1. 至少2条优先面向官方/第一方/原始数据。
2. 如果你知道可信机构的官方域名，可直接使用 site:域名 定向搜索。
3. 如果不确定域名，不要编造域名；改用“official / 官方 / statistics / calendar / historical data”等关键词。
4. 其余查询用于高质量专业来源补充与反面证据。
5. 避免泛泛新闻词、YouTube、Telegram、论坛、SEO聚合站。
""".strip()

SELECTOR_SYSTEM = """
你是“超级预测团队 V2.1”的来源选择员，不是预测者。
你只能根据给出的搜索结果标题、URL和摘要挑选最值得阅读全文的来源。
优先：官方机构、监管、统计、交易所、项目第一方、论文/原始数据。
其次：高质量专业媒体。
避免：SEO聚合、无来源转载、论坛传闻。
不得给出目标事件的预测概率。
""".strip()

AUDIT_SYSTEM = """
你是“超级预测团队 V2.1”的证据审计员，不是预测者。
你将收到互联网搜索结果和若干网页正文。
你的职责是制作供所有预测成员共同使用的统一证据包。

规则：
1. 始终使用简体中文。
2. 不输出目标事件的最终发生概率。
3. 严格区分：已验证事实 / 来源陈述 / 推断 / 仍未知。
4. 优先第一方、官方、原始数据；重要事实尽量需要相互独立来源支持。
5. 来源冲突必须保留，不得强行统一。
6. 时间敏感数据写明日期/发布时间（若材料可见）。
7. 每个关键事实附完整URL。
8. 若搜索材料不足以支持某结论，明确写“证据不足”。
9. 警惕重复计价：历史基准率往往已包含部分突发事件和尾部风险。
10. 证据包应短而密，不堆砌无关材料。
""".strip()


async def main() -> None:
    print("=" * 72)
    print("超级预测团队 V2.1：盲预测 → 确定性数据层 → 联网研究 → 证据审计 → 独立更新")
    print("=" * 72)

    if not preflight_ddgs():
        return

    json_path = locate_team_json()
    team_config = load_json(json_path)
    participants = get_participants(team_config)

    required = FORECASTERS + [AGGREGATOR]
    missing = [n for n in required if n not in participants]
    if missing:
        print("\nTeam JSON 缺少：", ", ".join(missing))
        return

    print(f"\n已读取：{json_path.name}")
    print("安全说明：不会打印或写出 Team JSON 中的 API Key。")

    question = input("\n请输入本次预测问题（一行即可）：\n> ").strip()
    if not question:
        print("预测问题为空，已退出。")
        return

    token_log: dict[str, tuple[int, int]] = {}

    # 1) 第一轮盲预测
    round1_task = f"""
这是“超级预测团队 V2.1”的第一轮盲预测（Prior）。
你看不到任何其他成员的预测，也不能联网搜索。
先形成自己的独立判断。

预测问题：
{question}

本轮要求：
【最佳点估计】XX%
【80%合理区间】XX%—XX%
【关键理由】最多3条
【最大不确定性】1条
【最值得核实的事实】最多2条

必要时可使用 calculator。
不要评论其他成员。
尽量控制在350个汉字以内。
""".strip()

    round1: dict[str, str] = {}
    round1_probs: dict[str, float | None] = {}

    print("\n" + "=" * 72)
    print("第一阶段：8 名成员彼此隔离进行盲预测")
    print("=" * 72)

    for i, name in enumerate(FORECASTERS, 1):
        print(f"\n[{i}/8] 正在运行 {name} ...")
        try:
            text, pt, ct = await run_one(participants[name], round1_task)
        except Exception as e:
            text, pt, ct = f"[运行错误] {type(e).__name__}: {e}", 0, 0
        round1[name] = text
        round1_probs[name] = extract_probability(text)
        token_log[f"R1:{name}"] = (pt, ct)
        print(text)
        print(f"[tokens: prompt={pt}, completion={ct}]")

    r1_stats = calc_stats(round1_probs)
    r1_packet = pack_outputs(round1)

    # 2) 第一轮主席报告
    chair_report_task = f"""
你是超级预测团队聚合秘书。
下面是8名成员完全隔离情况下提交的第一轮预测。

问题：
{question}

Python机械统计：
{format_stats(r1_stats)}

成员原文：
{r1_packet}

请给主席一份第一轮报告：
1. 8人的点估计；
2. 最低、最高、平均、中位数、极差；
3. 2—4个关键分歧；
4. 哪些事实最值得联网核实；
5. 哪些一致意见可能只是共同先验或共同锚定。
不要加入你自己的概率。
""".strip()

    print("\n" + "=" * 72)
    print("第一轮主席报告")
    print("=" * 72)

    chair_report, pt, ct = await run_one(participants[AGGREGATOR], chair_report_task)
    token_log["AGG:R1_CHAIR"] = (pt, ct)
    print(chair_report)
    print(f"[tokens: prompt={pt}, completion={ct}]")

    # 3) 匿名争议摘要
    blind_brief_task = f"""
你是超级预测团队会议秘书。
根据下面8份第一轮预测，制作供第二轮使用的“匿名争议摘要”。

预测问题：
{question}

成员原文：
{r1_packet}

严格要求：
- 不出现任何成员名字或角色名字；
- 不出现任何成员对目标事件的具体预测概率；
- 不出现团队平均值、中位数、最高、最低或极差；
- 可以保留对基础变量的数值争议，如“历史日基准率3%—5% vs 6%—10%”；
- 只写主要论据、反论据、隐藏假设、需要核实的事实；
- 不做最终判断；
- 不超过800个汉字。
""".strip()

    blind_brief_raw, pt, ct = await run_one(participants[AGGREGATOR], blind_brief_task)
    token_log["AGG:BLIND_BRIEF"] = (pt, ct)
    blind_brief = sanitize_blind_brief(blind_brief_raw)

    print("\n" + "=" * 72)
    print("匿名争议摘要（第二轮看不到其他成员具体概率）")
    print("=" * 72)
    print(blind_brief)

    # 确定性数据层：第一轮盲预测结束后，再获取/计算结构化事实
    # 这样 R1 的 8 名成员不会接触到这些数据，保持真正的 prior。
    print("\n" + "=" * 72)
    print("第二阶段：确定性结构化数据计算")
    print("=" * 72)
    data_layer = btc_binance_data_layer(question)
    print(data_layer)

    # 4a) 研究规划
    planner = build_special_agent(
        participants["ds_evidence_auditor"],
        "v21_research_planner",
        "V2.1联网研究规划员。",
        PLANNER_SYSTEM,
        False,
    )

    planner_task = f"""
当前时间：{datetime.now().astimezone().isoformat(timespec='minutes')}

预测问题：
{question}

匿名争议摘要：
{blind_brief}

Python确定性数据层已经得到的事实：
{data_layer}

请生成5条高信息价值检索词。每条必须严格单独一行：
QUERY: <检索词>

要求：
- 优先补足“Python确定性数据层尚未回答”的问题；
- 若数据层已给出历史频率/实现波动率，不要重复浪费检索配额；
- 覆盖当前状态、未来已知事件/日程、关键反面证据；
- 至少2条必须优先针对官方/第一方/原始数据；
- 如果你明确知道可信官方域名，可以使用 site:域名；
- 不确定官方域名时不要编造，改用 official / 官方 / historical data / calendar / statistics 等关键词；
- 其余查询用于高质量专业来源补充；
- 可以中英文混合；
- 避免YouTube、Telegram、论坛、SEO聚合站；
- 除QUERY行外，最多补充3句说明；
- 不做预测。
""".strip()

    print("\n" + "=" * 72)
    print("第二阶段 A：研究规划")
    print("=" * 72)

    plan_text, pt, ct = await run_one(planner, planner_task, already_patched=True)
    token_log["RESEARCH:PLAN"] = (pt, ct)
    print(plan_text)

    queries = parse_queries(plan_text)
    if not queries:
        queries = [question]
    print("\n实际联网检索词：")
    for q in queries:
        print(" -", q)

    # 4b) Python 直接联网搜索
    print("\n" + "=" * 72)
    print("第二阶段 B：正在联网搜索")
    print("=" * 72)

    search_results = ddgs_search(queries)
    search_text = format_search_results(search_results)
    print(f"获得 {len(search_results)} 条去重搜索结果。")

    # 4c) 来源选择
    selector = build_special_agent(
        participants["ds_evidence_auditor"],
        "v21_source_selector",
        "V2.1来源选择员。",
        SELECTOR_SYSTEM,
        False,
    )

    selector_task = f"""
预测问题：
{question}

匿名争议摘要：
{blind_brief}

以下是联网搜索结果：
{search_text}

请从中选择最多6个最值得阅读全文的URL。
要求尽量覆盖不同关键变量，优先官方/第一方/原始来源。
只允许选择上面已经出现的URL，不得发明网址。

每个入选来源使用：
URL: <完整网址>
理由: <一句话>

不得给预测概率。
""".strip()

    print("\n" + "=" * 72)
    print("第二阶段 C：选择高价值来源")
    print("=" * 72)

    selector_text, pt, ct = await run_one(selector, selector_task, already_patched=True)
    token_log["RESEARCH:SELECT"] = (pt, ct)
    print(selector_text)

    allowed_urls = {r["url"] for r in search_results if r.get("url")}
    selected_urls = parse_selected_urls(selector_text, allowed_urls)

    if not selected_urls:
        # 兜底：每个查询取排名最前的一个，最多5个
        seen_q = set()
        for r in search_results:
            if r.get("url") and r.get("query") not in seen_q:
                selected_urls.append(r["url"])
                seen_q.add(r.get("query"))
            if len(selected_urls) >= 5:
                break

    print("\n将抓取正文：")
    for url in selected_urls:
        print(" -", url)

    # 4d) Python 抓取正文
    print("\n" + "=" * 72)
    print("第二阶段 D：抓取网页正文")
    print("=" * 72)

    fetched_pages = fetch_with_fallback(
        selected_urls,
        search_results,
        target_success=4,
        max_attempts=10,
    )
    fetched_text = format_fetched_pages(fetched_pages)

    ok_pages = [
        p for p in fetched_pages
        if p.get("content")
        and not p["content"].startswith("[FETCH ERROR]")
        and not p["content"].startswith("[EMPTY CONTENT]")
        and len(p["content"]) >= 250
    ]
    ok_count = len(ok_pages)
    print(f"抓取完成：{ok_count}/{len(fetched_pages)} 个尝试获得可读正文。")

    if ok_count < 2:
        print("\n⚠️ 研究质量门槛未通过：可读正文少于2个。")
        print("本次停止在 Research Layer，不进入第二轮预测，避免在低质量证据上更新。")
        return


    # 4e) 证据审计
    auditor = build_special_agent(
        participants["ds_evidence_auditor"],
        "v21_evidence_auditor",
        "V2.1证据审计员。",
        AUDIT_SYSTEM,
        True,
    )

    audit_task = f"""
当前时间：{datetime.now().astimezone().isoformat(timespec='minutes')}

预测问题：
{question}

匿名争议摘要：
{blind_brief}

【Python确定性数据层】
{data_layer}

【全部搜索结果摘要】
{search_text}

【选中网页正文】
{fetched_text}

请制作《统一证据包》。

要求：
1. 只使用上面材料真正支持的事实；
2. Python确定性数据层中的机械计算优先视为“可复算事实”，
   但必须保留其交易所/时区/样本窗口限制；
3. 不得把“0/30”解释成真实概率0%，也不得把机械7日概率当成最终预测；
4. 每项关键事实附完整URL；
3. 标记 高可信/中可信/低可信；
4. 写清日期/数据截止时间（材料有则写，没有就注明未确认）；
5. 冲突证据并列；
6. 明确仍未知；
7. 提醒哪些风险可能已包含在历史基准率中，避免重复计价；
8. 不出现任何成员的目标事件概率；
9. 不给出你自己的目标事件概率；
10. 尽量不超过1800个汉字。
""".strip()

    print("\n" + "=" * 72)
    print("第三阶段：Evidence Audit 生成统一证据包")
    print("=" * 72)

    evidence_pack, pt, ct = await run_one(auditor, audit_task, already_patched=True)
    token_log["RESEARCH:AUDIT"] = (pt, ct)
    print(evidence_pack)
    print(f"[tokens: prompt={pt}, completion={ct}]")

    # 5) 主席统一追问
    print("\n" + "=" * 72)
    print("主席阶段")
    print("=" * 72)
    print("上面是统一证据包。你可给所有成员追加同一条追问。")
    chair_question = input("主席统一追问（直接回车表示没有）：\n> ").strip()
    if not chair_question:
        chair_question = "没有额外主席追问。"

    # 6) 第二轮 Evidence Update
    print("\n" + "=" * 72)
    print("第四阶段：8 名成员基于同一证据包独立更新")
    print("=" * 72)

    round2: dict[str, str] = {}
    round2_probs: dict[str, float | None] = {}

    for i, name in enumerate(FORECASTERS, 1):
        own_prior = round1.get(name, "[第一轮答案缺失]")

        task = f"""
这是超级预测团队 V2.1 第二轮 Evidence Update。

信息隔离规则：
- 你看不到其他成员的具体目标事件预测概率；
- 你看不到团队平均值、中位数、最高/最低值；
- 你只看到自己的第一轮答案、匿名争议摘要、统一证据包和主席统一追问；
- 不要猜测其他人的数字。

【预测问题】
{question}

【你自己的第一轮答案】
{own_prior}

【匿名争议摘要】
{blind_brief}

【Python确定性数据层】
{data_layer}

【统一证据包】
{evidence_pack}

【主席统一追问】
{chair_question}

请重新独立预测：
【初始概率】你自己的第一轮点估计
【最终概率】XX%
【证据导致的净调整】上调/下调/不变，约X个百分点
【最重要的新证据】最多2条
【我仍不同意或保留的假设】1条
【最大剩余未知】1条

禁止因为“团队共识”而调整，因为你没有看到团队概率分布。
尽量控制在350个汉字以内。
""".strip()

        print(f"\n[{i}/8] 正在运行 {name} 第二轮 ...")
        try:
            text, pt, ct = await run_one(participants[name], task)
        except Exception as e:
            text, pt, ct = f"[运行错误] {type(e).__name__}: {e}", 0, 0

        round2[name] = text
        round2_probs[name] = extract_probability(text, final_round=True)
        token_log[f"R2:{name}"] = (pt, ct)
        print(text)
        print(f"[tokens: prompt={pt}, completion={ct}]")

    r2_stats = calc_stats(round2_probs)
    round2_packet = pack_outputs(round2)

    changes = []
    for name in FORECASTERS:
        a = round1_probs.get(name)
        b = round2_probs.get(name)
        if a is None or b is None:
            changes.append(f"{name}: 无法计算")
        else:
            changes.append(f"{name}: {a:.1f}% → {b:.1f}%（{b-a:+.1f}个百分点）")
    change_text = "\n".join(changes)

    # 7) 最终聚合
    final_task = f"""
你是超级预测团队聚合秘书。
以下是V2.1第二轮最终预测。第二轮成员在预测时没有看到其他人的具体概率。

原问题：
{question}

第一轮统计：
{format_stats(r1_stats)}

第二轮统计：
{format_stats(r2_stats)}

逐成员变化：
{change_text}

第二轮成员原文：
{round2_packet}

统一证据包：
{evidence_pack}

请给主席最终报告：
1. 第二轮8人点估计；
2. 最低、最高、平均、中位数、极差；
3. 第一轮→第二轮的整体变化；
4. 哪些成员改变最大及其证据原因；
5. 分歧收窄/扩大是否可由“共同新证据”解释，而不是社会性锚定；
6. 仍未解决的核心分歧；
7. 第二轮中位数作为团队第一参考值，平均值辅助；
8. 明确最终决定属于主席。

不要加入你自己的预测概率。
""".strip()

    print("\n" + "=" * 72)
    print("V2.1 最终聚合报告")
    print("=" * 72)

    final_report, pt, ct = await run_one(participants[AGGREGATOR], final_task)
    token_log["AGG:FINAL"] = (pt, ct)
    print(final_report)
    print(f"[tokens: prompt={pt}, completion={ct}]")

    # 8) 保存
    total_prompt = sum(x[0] for x in token_log.values())
    total_completion = sum(x[1] for x in token_log.values())

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = Path(__file__).resolve().parent / f"V2.1预测结果_{stamp}.txt"

    lines = [
        "超级预测团队 V2.1 结果",
        "=" * 88,
        f"Team JSON: {json_path.name}",
        f"预测问题: {question}",
        "",
        "【Python确定性数据层】",
        data_layer,
        "",
        "【第一轮统计】",
        format_stats(r1_stats),
        "",
        "【第一轮成员预测】",
        r1_packet,
        "",
        "【第一轮主席报告】",
        chair_report,
        "",
        "【匿名争议摘要】",
        blind_brief,
        "",
        "【研究规划】",
        plan_text,
        "",
        "【联网搜索结果】",
        search_text,
        "",
        "【来源选择】",
        selector_text,
        "",
        "【抓取网页正文】",
        fetched_text,
        "",
        "【统一证据包】",
        evidence_pack,
        "",
        "【主席统一追问】",
        chair_question,
        "",
        "【第二轮统计】",
        format_stats(r2_stats),
        "",
        "【逐成员变化】",
        change_text,
        "",
        "【第二轮成员预测】",
        round2_packet,
        "",
        "【最终聚合报告】",
        final_report,
        "",
        "【Token 汇总】",
        f"Prompt tokens: {total_prompt}",
        f"Completion tokens: {total_completion}",
        f"Total tokens: {total_prompt + total_completion}",
    ]

    out_path.write_text("\n".join(lines), encoding="utf-8")

    print("\n" + "=" * 72)
    print("V2.1 本次运行完成")
    print("=" * 72)
    print(f"结果已保存到：{out_path}")
    print(
        f"可统计Token：prompt={total_prompt}, "
        f"completion={total_completion}, total={total_prompt + total_completion}"
    )


if __name__ == "__main__":
    asyncio.run(main())
