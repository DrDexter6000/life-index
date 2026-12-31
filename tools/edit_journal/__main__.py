#!/usr/bin/env python3
"""
Life Index - Edit Journal Tool - CLI Entry Point
编辑已存在的日志文件，支持 frontmatter 字段修改和正文编辑
"""

import argparse
import json
import sys
from pathlib import Path

from . import edit_journal
from ..lib.cli_args import parse_args
from ..lib.paths import get_user_data_dir
from ..lib.config import ensure_dirs
from ..lib.logger import get_logger
from ..lib.topics import VALID_TOPICS
from ..lib.trace import Trace

logger = get_logger(__name__)


def _emit_json(payload: dict) -> None:
    """Print JSON safely across Windows console encodings."""
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    try:
        print(text)
    except UnicodeEncodeError:
        fallback_text = json.dumps(payload, ensure_ascii=True, indent=2)
        print(fallback_text)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Life Index - Edit Journal Tool",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
重要规则:
    结构化日志（write 生成，无 kind: fragment）：修改地点时，必须同时提供新的天气。
    推荐顺序：先 `life-index weather`；如果失败，可手动查询天气后，再一起传入
    --set-location 和 --set-weather。

原始碎片（frontmatter 带 kind: fragment）:
    edit 只接受事实字段 --set-location / --set-date / --set-links，以及增量附件操作
    --add-attachment / --remove-attachment（仅改 frontmatter，碎片原话正文与批注区逐字节
    不变；--remove-attachment 只移除引用，绝不删除磁盘文件）。
    --set-weather、解释性字段、正文改写与整表覆盖 attachments 一律拒绝（E0505）；
    location 修改不要求同步天气。原话更正用 `life-index fragment note`；当天天气归每日整理稿（digest）。

附件追加（--add-attachment，结构化日志与原始碎片均支持）:
    可重复传入本地文件/PDF/图片路径，复制/归档到 attachments/YYYY/MM/ 并追加到
    frontmatter 的 attachments（已有附件原样保留，正文与批注区逐字节不变；可读图片
    自动提取紧凑 EXIF 事实）；源文件已在目标目录内则原地复用（不复制、不加 _001）；
    同名冲突的 _001 后缀在 --dry-run 与真实写入中预测一致；
    源文件缺失（E0100）、目录/URL/空路径（E0001）一律 fail-closed 零修改。

附件移除（--remove-attachment，结构化日志与原始碎片均支持）:
    可重复传入附件引用路径或唯一 filename，仅从 frontmatter 的 attachments 移除匹配引用
    （保留其余顺序；绝不删除磁盘文件，也绝不修改正文中的行内链接）；
    目标不存在或有歧义（E0001）、空/多行参数（E0001）一律 fail-closed 零修改；支持 --dry-run。

Frontmatter 重写边界 (fail-closed, 零修改):
    E0202  frontmatter 无法无损重写时整个编辑被拒绝（文件保持原样）。
           details.reason 为以下四种之一:
           unreadable                 frontmatter 无法读取
           not_round_trippable        frontmatter 无法无损往返重写
           content_key_in_frontmatter frontmatter 中出现了正文键
           no_frontmatter_block       文件没有 frontmatter 块

碎片不可编辑:
    E0505  碎片 (fragment) 的原话与身份不可用 edit 修改；
           请改用 `life-index fragment note` 记录用户确认的更正。

Examples:
    # 设置地点和天气（成对出现；仅适用于结构化日志）
    life-index edit --journal "Journals/2026/03/life-index_2026-03-05_001.md" \\
        --set-location "Beijing, China" --set-weather "多云"

    # 先查天气，再成对写回地点和天气
    life-index weather --location "Beijing" --date 2026-03-05
    life-index edit --journal "Journals/2026/03/life-index_2026-03-05_001.md" \\
        --set-location "Beijing, China" --set-weather "晴"

    # 追加正文内容
    life-index edit --journal "..." --append-content "下午还讨论了部署方案。"

    # 追加本地附件（结构化日志与原始碎片均支持；碎片正文原话保持只读不可变）
    life-index edit --journal "Journals/2026/03/life-index_2026-03-05_001.md" \\
        --add-attachment "/path/to/photo.jpg"

    # 移除附件引用（仅改 frontmatter，不删除磁盘文件）
    life-index edit --journal "Journals/2026/03/life-index_2026-03-05_001.md" \\
        --remove-attachment "attachments/2026/03/photo.jpg"

    # 修改 topic（会触发索引重建）
    life-index edit --journal "..." --set-topic "learn"

    # 批量修改多个字段（--set-location 必须搭配 --set-weather）
    life-index edit --journal "..." \\
        --set-location "Shanghai, China" \\
        --set-weather "多云" \\
        --set-mood "开心,兴奋" \\
        --set-project "New-Project"
        """,
    )

    parser.add_argument("--journal", required=True, help="日志文件路径（相对或绝对路径）")

    # Frontmatter 字段设置
    parser.add_argument("--set-title", help="设置标题")
    parser.add_argument("--set-date", help="设置日期")
    parser.add_argument("--set-location", help="设置地点")
    parser.add_argument("--set-weather", help="设置天气")
    parser.add_argument("--set-mood", help="设置心情（逗号分隔多个）")
    parser.add_argument("--set-people", help="设置人物（逗号分隔多个）")
    parser.add_argument("--set-tags", help="设置标签（逗号分隔多个）")
    parser.add_argument("--set-project", help="设置项目")
    parser.add_argument(
        "--set-topic",
        help=(
            "设置主题（逗号分隔多个，整体替换）；取值："
            + ", ".join(sorted(VALID_TOPICS))
            + "；其他值照常保存，并在 warnings[] 中提示"
        ),
    )
    parser.add_argument("--set-abstract", help="设置摘要")
    parser.add_argument("--set-links", help="设置外部链接（逗号分隔多个）")
    parser.add_argument(
        "--set-related-entries", help="设置关联日志（逗号分隔多个 Journals/... 路径）"
    )
    parser.add_argument(
        "--add-related-entry",
        action="append",
        dest="add_related_entries",
        help="追加单个关联日志路径",
    )
    parser.add_argument(
        "--remove-related-entry",
        action="append",
        dest="remove_related_entries",
        help="移除单个关联日志路径",
    )
    parser.add_argument(
        "--add-attachment",
        action="append",
        dest="add_attachments",
        metavar="PATH",
        help=(
            "追加本地附件：复制/归档到 attachments/YYYY/MM/ 并追加到 frontmatter 的 "
            "attachments（结构化日志与原始碎片均支持，碎片正文原话与批注区逐字节不变）；"
            "源文件已在目标目录内则原地复用；可重复"
        ),
    )
    parser.add_argument(
        "--remove-attachment",
        action="append",
        dest="remove_attachments",
        metavar="PATH",
        help=(
            "移除 frontmatter attachments 中的附件引用（结构化日志与原始碎片均支持；"
            "只改引用，绝不删除磁盘文件，也绝不改碎片正文）；支持旧式字符串路径与字典条目的 "
            "rel_path/path 或唯一 filename；可重复；目标缺失或有歧义报 E0001"
        ),
    )

    # 内容编辑
    content_group = parser.add_mutually_exclusive_group()
    content_group.add_argument("--append-content", help="追加内容到正文末尾")
    content_group.add_argument("--replace-content", help="替换整个正文内容（保留 frontmatter）")

    parser.add_argument("--dry-run", action="store_true", help="模拟运行，不实际写入文件")

    parser.add_argument("--verbose", action="store_true", help="输出详细日志")
    from ..lib.json_output import add_json_compat_flag

    add_json_compat_flag(parser)

    args = parse_args(parser)
    ensure_dirs()

    if args.verbose:
        logger.info("启用详细日志模式")

    # 解析日志路径
    journal_path = Path(args.journal)
    if not journal_path.is_absolute():
        # 尝试相对于用户数据目录解析
        base_dir = get_user_data_dir()
        journal_path = base_dir / journal_path

    logger.debug(f"日志路径：{journal_path}")

    # 收集 frontmatter 更新
    frontmatter_updates = {}

    if args.set_title is not None:
        frontmatter_updates["title"] = args.set_title
    if args.set_date is not None:
        frontmatter_updates["date"] = args.set_date
    if args.set_location is not None:
        frontmatter_updates["location"] = args.set_location
    if args.set_weather is not None:
        frontmatter_updates["weather"] = args.set_weather
    if args.set_mood is not None:
        normalized = args.set_mood.replace("，", ",")
        frontmatter_updates["mood"] = [m.strip() for m in normalized.split(",") if m.strip()]
    if args.set_people is not None:
        normalized = args.set_people.replace("，", ",")
        frontmatter_updates["people"] = [p.strip() for p in normalized.split(",") if p.strip()]
    if args.set_tags is not None:
        normalized = args.set_tags.replace("，", ",")
        frontmatter_updates["tags"] = [t.strip() for t in normalized.split(",") if t.strip()]
    if args.set_project is not None:
        frontmatter_updates["project"] = args.set_project
    if args.set_topic is not None:
        normalized = args.set_topic.replace("，", ",")
        frontmatter_updates["topic"] = [t.strip() for t in normalized.split(",") if t.strip()]
    if args.set_abstract is not None:
        frontmatter_updates["abstract"] = args.set_abstract
    if args.set_links is not None:
        normalized = args.set_links.replace("，", ",")
        frontmatter_updates["links"] = [
            link.strip() for link in normalized.split(",") if link.strip()
        ]
    if args.set_related_entries is not None:
        normalized = args.set_related_entries.replace("，", ",")
        frontmatter_updates["related_entries"] = [
            entry.strip() for entry in normalized.split(",") if entry.strip()
        ]
    if args.add_related_entries:
        frontmatter_updates["add_related_entries"] = [
            entry.strip() for entry in args.add_related_entries if str(entry).strip()
        ]
    if args.remove_related_entries:
        frontmatter_updates["remove_related_entries"] = [
            entry.strip() for entry in args.remove_related_entries if str(entry).strip()
        ]
    if args.add_attachments:
        frontmatter_updates["add_attachments"] = [str(p).strip() for p in args.add_attachments]
    if args.remove_attachments:
        frontmatter_updates["remove_attachments"] = [
            str(p).strip() for p in args.remove_attachments
        ]

    logger.debug(f"Frontmatter 更新：{list(frontmatter_updates.keys())}")

    # 执行编辑
    with Trace("edit") as trace:
        with trace.step("edit_journal"):
            result = edit_journal(
                journal_path=journal_path,
                frontmatter_updates=frontmatter_updates,
                append_content=args.append_content,
                replace_content=args.replace_content,
                dry_run=args.dry_run,
            )

    # 输出结果（保持 JSON 输出到 stdout）
    result["_trace"] = trace.to_dict()
    _emit_json(result)

    if result["success"]:
        logger.info("工具执行成功")
    else:
        logger.error(f"工具执行失败：{result.get('error')}")

    sys.exit(0 if result["success"] else 1)


if __name__ == "__main__":
    main()
