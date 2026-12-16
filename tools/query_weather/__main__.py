#!/usr/bin/env python3
"""
Life Index - Query Weather Tool - CLI Entry Point
查询指定日期和地点的天气信息 (使用 Open-Meteo API)
"""

import argparse
import json
import sys
from datetime import datetime

import tools.query_weather as _qw
from ..lib.config import ensure_dirs
from ..lib.errors import ErrorCode, create_error_response


def _emit_json(payload: dict) -> None:
    """Print JSON safely across Windows console encodings."""
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    try:
        print(text)
    except UnicodeEncodeError:
        fallback_text = json.dumps(payload, ensure_ascii=True, indent=2)
        print(fallback_text)


def _attach_precision_fallback(payload: dict, geo_result: dict | None) -> dict:
    """Surface geocoding precision fallback (with its warning) in CLI output."""
    fallback = geo_result.get("precision_fallback") if geo_result else None
    if fallback:
        payload["precision_fallback"] = fallback
        payload["warning"] = fallback["warning"]
    return payload


def _format_location_name(geo_result: dict) -> str:
    """Join name/admin1/country without empty segments or duplicated country."""
    name = str(geo_result.get("name") or "").strip()
    admin1 = str(geo_result.get("admin1") or "").strip()
    country = str(geo_result.get("country") or "").strip()
    if not admin1 and name and country and name.casefold() == country.casefold():
        return name
    return ", ".join(part for part in (name, admin1, country) if part)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Life Index - Query Weather Tool (Open-Meteo)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    life-index weather --location "Lagos"
    life-index weather --location "Beijing,China" --date 2026-03-04
    life-index weather --lat 6.5244 --lon 3.3792 --date 2026-03-04
    life-index weather --location "Paris" --format simple
        """,
    )

    parser.add_argument("--location", help='地点名称 (如 "Lagos", "Beijing,China")')

    parser.add_argument("--lat", type=float, help="纬度")

    parser.add_argument("--lon", type=float, help="经度")

    parser.add_argument(
        "--date",
        default=datetime.now().strftime("%Y-%m-%d"),
        help="日期 (YYYY-MM-DD), 默认今天",
    )

    parser.add_argument(
        "--format", choices=["detailed", "simple"], default="detailed", help="输出格式"
    )

    parser.add_argument("--timezone", default="auto", help="时区 (默认 auto)")

    args = parser.parse_args()
    ensure_dirs()

    # 验证参数
    if not args.location and (args.lat is None or args.lon is None):
        _emit_json(
            create_error_response(
                ErrorCode.INVALID_INPUT,
                "必须提供 --location 或 --lat/--lon",
            )
        )
        sys.exit(1)

    # 获取坐标（通过模块引用以允许测试中的 monkey-patching）
    geo_result: dict | None = None
    if args.location:
        geo_result = _qw.geocode_location(args.location)
        if geo_result is None:
            _emit_json(
                create_error_response(
                    ErrorCode.LOCATION_NOT_FOUND,
                    f"无法找到地点: {args.location}",
                    details={"location": args.location},
                )
            )
            sys.exit(1)
        if "error" in geo_result:
            geo_err = geo_result["error"]
            if (
                isinstance(geo_err, dict)
                and isinstance(geo_err.get("details"), dict)
                and geo_err["details"].get("reason") == "offline"
            ):
                _emit_json(geo_result)
            else:
                _emit_json(
                    create_error_response(
                        ErrorCode.WEATHER_API_FAILED,
                        f"地理编码错误: {geo_err}",
                        details={
                            "location": args.location,
                            "geo_error": geo_err,
                        },
                    )
                )
            sys.exit(1)

        latitude = geo_result["latitude"]
        longitude = geo_result["longitude"]
        location_name = _format_location_name(geo_result)
    else:
        latitude = args.lat
        longitude = args.lon
        location_name = f"{latitude}, {longitude}"

    # 查询天气（通过模块引用）
    result = _qw.query_weather(latitude, longitude, args.date, args.timezone)
    result["location_name"] = location_name

    # 格式化输出
    if args.format == "simple" and result["success"]:
        simple_output = {
            "success": True,
            "location": location_name,
            "date": args.date,
            "weather": result["weather"].get("simple", "未知"),
            "temp_high": result["weather"].get("temperature_max"),
            "temp_low": result["weather"].get("temperature_min"),
        }
        _emit_json(_attach_precision_fallback(simple_output, geo_result))
    else:
        _emit_json(_attach_precision_fallback(result, geo_result))

    sys.exit(0 if result["success"] else 1)


if __name__ == "__main__":
    main()
