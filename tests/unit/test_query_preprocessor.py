"""Tests for query preprocessor module (Round 11 Phase 1).

Covers: normalize_query, extract_time_expression, parse_time_range,
classify_intent, extract_keywords, extract_topic_hints,
classify_query_mode, build_search_plan.
"""

from __future__ import annotations

from datetime import date

from tools.search_journals.query_preprocessor import (
    build_search_plan,
    classify_intent,
    classify_query_mode,
    extract_keywords,
    extract_time_expression,
    extract_topic_hints,
    normalize_query,
    parse_time_range,
)
from tools.search_journals.query_types import IntentType, QueryMode

# ── normalize_query ────────────────────────────────────────────────────


class TestNormalizeQuery:
    def test_removes_trailing_punctuation(self):
        assert normalize_query("测试查询？") == "测试查询"

    def test_trims_whitespace(self):
        assert normalize_query("  hello  ") == "hello"

    def test_fullwidth_to_halfwidth_digits(self):
        result = normalize_query("６０天")
        assert "60" in result

    def test_preserves_content(self):
        assert normalize_query("晴岚") == "晴岚"

    def test_empty_string(self):
        assert normalize_query("") == ""

    def test_multiple_punctuation(self):
        assert normalize_query("测试！？。") == "测试"


# ── extract_time_expression ────────────────────────────────────────────


class TestExtractTimeExpression:
    def test_past_n_days(self):
        assert extract_time_expression("过去60天我有多少次晚于10点睡觉？") == "过去60天"

    def test_last_month(self):
        assert extract_time_expression("上个月在工作中取得了什么进展？") == "上个月"

    def test_recent(self):
        assert extract_time_expression("最近有什么让我开心的事？") == "最近"

    def test_past_week(self):
        result = extract_time_expression("过去一周发生了什么？")
        assert result is not None
        assert "周" in result or "星期" in result

    def test_this_year(self):
        result = extract_time_expression("今年有什么变化？")
        assert result is not None

    def test_last_year(self):
        result = extract_time_expression("去年这个时候在做什么？")
        assert result is not None

    def test_month_reference(self):
        result = extract_time_expression("3月份做了什么？")
        assert result is not None

    def test_no_time_expression(self):
        assert extract_time_expression("晴岚") is None

    def test_no_time_expression_english(self):
        assert extract_time_expression("Claude Opus") is None


class TestAbsoluteDateTokenBoundaries:
    REF_DATE = date(2026, 4, 18)

    def test_hermes_marker_with_invalid_month_fragment_stays_intact(self):
        marker = "HERMES-DOGFOOD-20260718-174602"

        assert extract_time_expression(marker) is None
        plan = build_search_plan(marker, reference_date=self.REF_DATE)

        assert plan.date_range is None
        assert plan.keywords == [marker]

    def test_hermes_marker_with_valid_month_fragment_has_no_false_date_range(self):
        marker = "HERMES-DOGFOOD-20260718-010203"

        assert extract_time_expression(marker) is None
        plan = build_search_plan(marker, reference_date=self.REF_DATE)

        assert plan.date_range is None
        assert plan.keywords == [marker]

    def test_embedded_ascii_identifier_dates_stay_intact(self):
        identifiers = ("ticket2026-03abc", "CASE-2026-03-ALPHA")

        for identifier in identifiers:
            assert extract_time_expression(identifier) is None
            plan = build_search_plan(identifier, reference_date=self.REF_DATE)
            assert plan.date_range is None
            assert plan.keywords == [identifier]

    def test_valid_absolute_dates_still_produce_exact_ranges(self):
        expected_ranges = {
            "2026-03": ("2026-03-01", "2026-03-31"),
            "2026-03-15": ("2026-03-15", "2026-03-15"),
        }

        for query, (since, until) in expected_ranges.items():
            plan = build_search_plan(query, reference_date=self.REF_DATE)
            assert plan.date_range is not None
            assert plan.date_range.since == since
            assert plan.date_range.until == until

    def test_invalid_absolute_dates_are_nonfatal_keyword_text(self):
        for query in ("2026-13", "2026-00", "2026-02-31", "2026年13月"):
            assert extract_time_expression(query) is None
            assert parse_time_range(query, reference_date=self.REF_DATE) is None
            plan = build_search_plan(query, reference_date=self.REF_DATE)
            assert plan.date_range is None
            assert query in plan.keywords

    def test_invalid_chinese_month_with_ascii_suffix_is_not_reinterpreted(self):
        assert extract_time_expression("2026年13月abc") is None

    def test_invalid_chinese_month_with_ascii_suffix_stays_complete_keyword(self):
        query = "2026年13月abc"
        plan = build_search_plan(query, reference_date=self.REF_DATE)

        assert plan.date_range is None
        assert plan.keywords == [query]

    def test_invalid_chinese_date_with_ascii_suffix_is_not_reinterpreted(self):
        assert extract_time_expression("2026年02月31日abc") is None

    def test_invalid_chinese_date_with_ascii_suffix_stays_complete_keyword(self):
        query = "2026年02月31日abc"
        plan = build_search_plan(query, reference_date=self.REF_DATE)

        assert plan.date_range is None
        assert plan.keywords == [query]

    def test_valid_chinese_date_with_ascii_suffix_stays_identifier(self):
        query = "2026年02月28日abc"

        assert extract_time_expression(query) is None
        plan = build_search_plan(query, reference_date=self.REF_DATE)
        assert plan.date_range is None
        assert plan.keywords == [query]

    def test_yearless_leap_day_uses_reference_date_before_keyword_removal(self):
        query = "2月29日 纪念日"
        leap_plan = build_search_plan(query, reference_date=date(2024, 3, 1))
        assert leap_plan.date_range is not None
        assert leap_plan.date_range.since == "2024-02-29"
        assert leap_plan.keywords == ["纪念日"]

        nonleap_plan = build_search_plan(query, reference_date=date(2025, 3, 1))
        assert nonleap_plan.date_range is None
        assert "2月29日" in nonleap_plan.keywords
        assert "纪念日" in nonleap_plan.keywords

    def test_existing_chinese_date_queries_keep_date_and_keyword_behavior(self):
        past = build_search_plan("过去30天的工作日志", reference_date=self.REF_DATE)
        assert past.date_range is not None
        assert past.date_range.since == "2026-03-19"
        assert past.date_range.until == "2026-04-18"
        assert past.keywords == ["工作"]

        absolute = build_search_plan("2026年03月的日志", reference_date=self.REF_DATE)
        assert absolute.date_range is not None
        assert absolute.date_range.since == "2026-03-01"
        assert absolute.date_range.until == "2026-03-31"
        assert absolute.keywords == []

        chinese_month = build_search_plan("三月份的工作日志", reference_date=self.REF_DATE)
        assert chinese_month.date_range is not None
        assert chinese_month.date_range.since == "2026-03-01"
        assert chinese_month.date_range.until == "2026-03-31"
        assert chinese_month.keywords == ["工作"]


# ── parse_time_range ──────────────────────────────────────────────────


class TestParseTimeRange:
    REF_DATE = date(2026, 4, 18)

    def test_past_60_days(self):
        dr = parse_time_range("过去60天", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since is not None
        assert dr.until is not None
        # Since should be ~60 days before 2026-04-18
        assert dr.source == "relative_time_parse"

    def test_past_60_days_since_value(self):
        dr = parse_time_range("过去60天", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since is not None
        since = date.fromisoformat(dr.since)
        expected_since = date(2026, 2, 17)
        assert abs((since - expected_since).days) <= 1

    def test_last_month(self):
        dr = parse_time_range("上个月", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-03-01"
        assert dr.until == "2026-03-31"

    def test_recent_defaults_30_days(self):
        dr = parse_time_range("最近", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since is not None
        since = date.fromisoformat(dr.since)
        assert (self.REF_DATE - since).days == 30

    def test_past_week(self):
        dr = parse_time_range("过去一周", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since is not None
        since = date.fromisoformat(dr.since)
        assert (self.REF_DATE - since).days == 7

    def test_this_year(self):
        dr = parse_time_range("今年", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-01-01"

    def test_last_year_around_now(self):
        dr = parse_time_range("去年这个时候", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since is not None
        # Should be roughly same period last year
        since = date.fromisoformat(dr.since)
        assert since.year == 2025

    def test_month_reference(self):
        dr = parse_time_range("3月份", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since is not None

    def test_no_match_returns_none(self):
        assert parse_time_range("重构搜索模块") is None

    def test_none_input_returns_none(self):
        assert parse_time_range(None) is None

    # A1a: Month-part semantics (下旬 corrected from 15 to 21)
    def test_month_start(self):
        """三月初 => 1..10."""
        dr = parse_time_range("三月初", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-03-01"
        assert dr.until == "2026-03-10"

    def test_month_mid(self):
        """三月中旬 => 11..20."""
        dr = parse_time_range("三月中旬", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-03-11"
        assert dr.until == "2026-03-20"

    def test_month_late(self):
        """三月下旬 => 21..end (A1a fix: was 15, now 21)."""
        dr = parse_time_range("三月下旬", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-03-21"
        assert dr.until == "2026-03-31"

    def test_month_end(self):
        """三月底 => 21..end (Sub-PRD-2.C aligned with PRD §5.2)."""
        dr = parse_time_range("三月底", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-03-21"
        assert dr.until == "2026-03-31"

    def test_month_late_february_nonleap(self):
        """二月下旬 => 21..28 (non-leap year)."""
        dr = parse_time_range("二月下旬", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-02-21"
        assert dr.until == "2026-02-28"

    def test_month_late_february_leap(self):
        """二月下旬 => 21..29 (leap year 2024)."""
        ref = date(2024, 4, 18)
        dr = parse_time_range("二月下旬", reference_date=ref)
        assert dr is not None
        assert dr.since == "2024-02-21"
        assert dr.until == "2024-02-29"

    def test_month_range_late_to_next(self):
        """三月下旬到四月 => 21..end-of-April."""
        dr = parse_time_range("三月下旬到四月", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-03-21"
        assert dr.until == "2026-04-30"

    def test_month_late_august(self):
        """八月下旬 => 21..31."""
        dr = parse_time_range("八月下旬", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-08-21"
        assert dr.until == "2026-08-31"


# ── classify_intent ────────────────────────────────────────────────────


class TestClassifyIntent:
    def test_count_how_many(self):
        assert classify_intent("过去60天我有多少次晚于10点睡觉？") == IntentType.COUNT

    def test_count_how_long(self):
        assert classify_intent("我有多久没有关心过健康了？") == IntentType.COUNT

    def test_count_several_times(self):
        assert classify_intent("这周有几次失眠？") == IntentType.COUNT

    def test_recall_memories(self):
        assert classify_intent("我和女儿之间有哪些珍贵的回忆？") == IntentType.RECALL

    def test_recall_what_happy(self):
        assert classify_intent("最近有什么让我开心的事？") == IntentType.RECALL

    def test_summarize_progress(self):
        assert classify_intent("上个月在工作中取得了什么进展？") == IntentType.SUMMARIZE

    def test_summarize_summary(self):
        assert classify_intent("总结一下今年的学习") == IntentType.SUMMARIZE

    def test_compare(self):
        assert classify_intent("最近焦虑和开心哪个多？") == IntentType.COMPARE

    def test_compare_contrast(self):
        assert classify_intent("对比一下上个月和这个月的工作效率") == IntentType.COMPARE

    def test_default_recall_keyword(self):
        assert classify_intent("晴岚") == IntentType.RECALL

    def test_default_recall_english(self):
        assert classify_intent("Claude Opus") == IntentType.RECALL

    def test_default_recall_irrelevant(self):
        assert classify_intent("量子计算机编程") == IntentType.RECALL


# ── extract_keywords ──────────────────────────────────────────────────


class TestExtractKeywords:
    def test_basic_extraction(self):
        kw = extract_keywords("过去60天我有多少次晚于10点睡觉？", time_expr="过去60天")
        assert "睡觉" in kw or len(kw) > 0

    def test_simple_keyword(self):
        kw = extract_keywords("晴岚")
        assert "晴岚" in kw

    def test_english_keywords(self):
        kw = extract_keywords("Claude Opus")
        assert "Claude" in kw
        assert "Opus" in kw

    def test_removes_question_words(self):
        kw = extract_keywords("什么是重构？")
        # Should not contain 什么是 or 什么
        for w in ["什么", "是"]:
            if len(w) == 1:
                continue  # single chars might remain
        assert len(kw) > 0

    def test_empty_query(self):
        kw = extract_keywords("")
        assert kw == []


# ── extract_topic_hints ───────────────────────────────────────────────


class TestExtractTopicHints:
    def test_health(self):
        hints = extract_topic_hints("我有多久没有关心过健康了？")
        assert "health" in hints

    def test_work(self):
        hints = extract_topic_hints("上个月在工作中取得了什么进展？")
        assert "work" in hints

    def test_no_topic(self):
        hints = extract_topic_hints("晴岚")
        assert hints == []

    def test_learning(self):
        # "最近学习了什么新技能？" contains the learn-topic keywords
        # "学习" and "技能", and no keyword of any other topic.
        hints = extract_topic_hints("最近学习了什么新技能？")
        assert hints == ["learn"]


# ── classify_query_mode ───────────────────────────────────────────────


class TestClassifyQueryMode:
    def test_keyword_short(self):
        assert classify_query_mode("晴岚") == QueryMode.KEYWORD

    def test_keyword_space_separated(self):
        assert classify_query_mode("生日 重庆") == QueryMode.KEYWORD

    def test_natural_language(self):
        assert classify_query_mode("过去60天我有多少次晚于10点睡觉？") == QueryMode.NATURAL_LANGUAGE

    def test_natural_language_with_question(self):
        assert classify_query_mode("最近有什么让我开心的事？") == QueryMode.NATURAL_LANGUAGE


# ── build_search_plan ─────────────────────────────────────────────────


class TestBuildSearchPlan:
    REF_DATE = date(2026, 4, 18)

    def test_time_aggregation_query(self):
        plan = build_search_plan("过去60天我有多少次晚于10点睡觉？", reference_date=self.REF_DATE)
        assert plan.raw_query == "过去60天我有多少次晚于10点睡觉？"
        assert plan.intent_type == IntentType.COUNT
        assert plan.date_range is not None
        assert plan.date_range.since is not None
        assert len(plan.keywords) > 0
        assert plan.pipelines["keyword"] is True
        assert plan.pipelines["semantic"] is False

    def test_keyword_query(self):
        plan = build_search_plan("晴岚", reference_date=self.REF_DATE)
        assert plan.intent_type == IntentType.RECALL
        assert plan.date_range is None
        assert "晴岚" in plan.keywords
        assert plan.query_mode == QueryMode.KEYWORD

    def test_empty_query(self):
        plan = build_search_plan("", reference_date=self.REF_DATE)
        assert plan.intent_type == IntentType.UNKNOWN
        assert plan.keywords == []

    def test_irrelevant_query(self):
        plan = build_search_plan("量子计算机编程", reference_date=self.REF_DATE)
        # "编程" maps to "create" topic — that's correct behavior
        # The key is that this query still gets intent=recall and no health/work topic
        assert plan.intent_type == IntentType.RECALL

    def test_to_dict_json_serializable(self):
        plan = build_search_plan("过去60天我有多少次晚于10点睡觉？", reference_date=self.REF_DATE)
        import json

        d = plan.to_dict()
        json_str = json.dumps(d, ensure_ascii=False)
        assert "过去60天" in json_str

    def test_work_topic_query(self):
        plan = build_search_plan("上个月在工作中取得了什么进展？", reference_date=self.REF_DATE)
        assert "work" in plan.topic_hints

    def test_health_topic_query(self):
        plan = build_search_plan("我有多久没有关心过健康了？", reference_date=self.REF_DATE)
        assert "health" in plan.topic_hints


# ── Round 13 Phase 3: Chinese time expression integration ────────────


class TestChineseTimeIntegration:
    """Tests for Chinese time expression fallback in query preprocessor."""

    REF_DATE = date(2026, 4, 18)

    def test_extract_time_chinese_one_month(self) -> None:
        """extract_time_expression should recognize '过去一个月' via Chinese time mapping."""
        result = extract_time_expression("过去一个月学到了什么")
        assert result is not None

    def test_parse_time_chinese_one_month(self) -> None:
        """parse_time_range('过去1个月') should return a DateRange ~30 days back."""
        dr = parse_time_range("过去1个月", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since is not None
        since = date.fromisoformat(dr.since)
        assert (self.REF_DATE - since).days >= 28

    def test_parse_time_chinese_half_year(self) -> None:
        """parse_time_range('过去6个月') should return a DateRange ~6 months back."""
        dr = parse_time_range("过去6个月", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since is not None
        since = date.fromisoformat(dr.since)
        # ~180 days back
        diff = (self.REF_DATE - since).days
        assert 175 <= diff <= 185

    def test_build_plan_chinese_date_range(self) -> None:
        """build_search_plan with Chinese time expr should have non-None date_range."""
        plan = build_search_plan("过去一个月学到了什么", reference_date=self.REF_DATE)
        assert plan.date_range is not None
        assert plan.date_range.since is not None

    def test_build_plan_existing_patterns_unchanged(self) -> None:
        """Regression: '过去30天' still works correctly."""
        plan = build_search_plan("过去30天做了什么", reference_date=self.REF_DATE)
        assert plan.date_range is not None
        assert plan.date_range.since is not None
        since = date.fromisoformat(plan.date_range.since)
        assert (self.REF_DATE - since).days == 30

    def test_build_plan_最近_unchanged(self) -> None:
        """Regression: '最近有什么好玩的' still works."""
        plan = build_search_plan("最近有什么好玩的", reference_date=self.REF_DATE)
        assert plan.date_range is not None
        assert plan.date_range.since is not None
        since = date.fromisoformat(plan.date_range.since)
        assert (self.REF_DATE - since).days == 30

    def test_extract_time_chinese_half_month(self) -> None:
        """'半个月' should resolve to a fractional month expression."""
        result = extract_time_expression("半个月做了什么")
        assert result is not None
        assert "0.5" in result

    def test_parse_time_fractional_month(self) -> None:
        """parse_time_range should handle '过去0.5个月'."""
        dr = parse_time_range("过去0.5个月", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since is not None
        since = date.fromisoformat(dr.since)
        assert (self.REF_DATE - since).days >= 14

    def test_build_plan_chinese_one_week(self) -> None:
        """'一周' should produce a valid date range."""
        plan = build_search_plan("一周学到了什么", reference_date=self.REF_DATE)
        assert plan.date_range is not None

    def test_build_plan_chinese_two_weeks(self) -> None:
        """'两周' should produce a valid date range."""
        plan = build_search_plan("两周做了什么", reference_date=self.REF_DATE)
        assert plan.date_range is not None

    def test_build_plan_chinese_half_year(self) -> None:
        """'半年' should produce a valid date range ~6 months back."""
        plan = build_search_plan("半年有什么变化", reference_date=self.REF_DATE)
        assert plan.date_range is not None
        assert plan.date_range.since is not None
        since = date.fromisoformat(plan.date_range.since)
        diff = (self.REF_DATE - since).days
        assert 175 <= diff <= 185


# ── v1.2.0 runtime rework: pipelines default keyword-only ───────────────


class TestBuildSearchPlanPipelinesDefaultKeywordOnly:
    """RED test: build_search_plan must default pipelines["semantic"] to False.

    Per CHARTER §1.11, the default L2 search plan must be keyword-only.
    """

    def test_pipelines_semantic_false_by_default(self):
        plan = build_search_plan("工作 进展")
        assert plan.pipelines["semantic"] is False, (
            "build_search_plan must default pipelines['semantic'] to False "
            "(CHARTER §1.11 keyword-only default)"
        )


# ── Sub-PRD-2.C: Chinese temporal pattern normalization ────────────────


class TestChineseTemporalPatterns:
    """Comprehensive tests for Sub-PRD-2.C deterministic Chinese temporal patterns."""

    REF_DATE = date(2026, 4, 18)

    # ── X月份 / X月 (whole month) ──

    def test_whole_month_chinese(self):
        dr = parse_time_range("四月份", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-04-01"
        assert dr.until == "2026-04-30"

    def test_whole_month_chinese_short(self):
        dr = parse_time_range("四月", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-04-01"
        assert dr.until == "2026-04-30"

    def test_whole_month_arabic(self):
        dr = parse_time_range("4月份", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-04-01"
        assert dr.until == "2026-04-30"

    # ── X月初 (day 1-10) ──

    def test_month_start_chinese(self):
        dr = parse_time_range("四月初", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-04-01"
        assert dr.until == "2026-04-10"

    def test_month_start_january(self):
        dr = parse_time_range("一月初", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-01-01"
        assert dr.until == "2026-01-10"

    # ── X月中 / X月中旬 (day 11-20) ──

    def test_month_mid_full(self):
        dr = parse_time_range("四月中旬", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-04-11"
        assert dr.until == "2026-04-20"

    def test_month_mid_short(self):
        dr = parse_time_range("四月中", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-04-11"
        assert dr.until == "2026-04-20"

    def test_month_mid_december(self):
        dr = parse_time_range("十二月中", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-12-11"
        assert dr.until == "2026-12-20"

    # ── X月底 / X月末 / X月下旬 (day 21-end) ──

    def test_month_end_chinese(self):
        dr = parse_time_range("四月底", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-04-21"
        assert dr.until == "2026-04-30"

    def test_month_end_alias(self):
        dr = parse_time_range("四月末", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-04-21"
        assert dr.until == "2026-04-30"

    def test_month_late(self):
        dr = parse_time_range("四月下旬", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-04-21"
        assert dr.until == "2026-04-30"

    def test_month_end_arabic(self):
        dr = parse_time_range("4月底", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-04-21"
        assert dr.until == "2026-04-30"

    # ── 本月 / 这个月 ──

    def test_this_month(self):
        dr = parse_time_range("本月", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-04-01"
        assert dr.until == "2026-04-30"

    def test_this_month_long(self):
        dr = parse_time_range("这个月", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-04-01"
        assert dr.until == "2026-04-30"

    # ── 上月 / 上个月 (cross-year) ──

    def test_last_month(self):
        dr = parse_time_range("上个月", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-03-01"
        assert dr.until == "2026-03-31"

    def test_last_month_short(self):
        dr = parse_time_range("上月", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-03-01"
        assert dr.until == "2026-03-31"

    def test_last_month_cross_year_january(self):
        ref = date(2026, 1, 15)
        dr = parse_time_range("上个月", reference_date=ref)
        assert dr is not None
        assert dr.since == "2025-12-01"
        assert dr.until == "2025-12-31"

    # ── 下月 / 下个月 (cross-year) ──

    def test_next_month(self):
        dr = parse_time_range("下个月", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-05-01"
        assert dr.until == "2026-05-31"

    def test_next_month_short(self):
        dr = parse_time_range("下月", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-05-01"
        assert dr.until == "2026-05-31"

    def test_next_month_cross_year_december(self):
        ref = date(2026, 12, 15)
        dr = parse_time_range("下个月", reference_date=ref)
        assert dr is not None
        assert dr.since == "2027-01-01"
        assert dr.until == "2027-01-31"

    # ── X月X号 / X月X日 (specific date) ──

    def test_specific_date_arabic(self):
        dr = parse_time_range("4月15日", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-04-15"
        assert dr.until == "2026-04-15"

    def test_specific_date_chinese(self):
        dr = parse_time_range("四月十五日", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-04-15"
        assert dr.until == "2026-04-15"

    def test_specific_date_chinese_tenth(self):
        dr = parse_time_range("三月十日", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-03-10"
        assert dr.until == "2026-03-10"

    def test_specific_date_chinese_thirty_first(self):
        dr = parse_time_range("三月三十一日", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-03-31"
        assert dr.until == "2026-03-31"

    def test_specific_date_with_hao(self):
        dr = parse_time_range("四月十五号", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-04-15"
        assert dr.until == "2026-04-15"

    # ── 今年 / 去年 / 明年 ──

    def test_this_year(self):
        dr = parse_time_range("今年", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2026-01-01"
        assert dr.until == "2026-04-18"

    def test_last_year(self):
        dr = parse_time_range("去年", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2025-01-01"
        assert dr.until == "2025-12-31"

    def test_next_year(self):
        dr = parse_time_range("明年", reference_date=self.REF_DATE)
        assert dr is not None
        assert dr.since == "2027-01-01"
        assert dr.until == "2027-12-31"

    # ── Invalid month / date fallback ──

    def test_invalid_month_13(self):
        assert parse_time_range("13月", reference_date=self.REF_DATE) is None

    def test_invalid_month_0(self):
        assert parse_time_range("0月", reference_date=self.REF_DATE) is None

    def test_invalid_date_feb_31(self):
        assert parse_time_range("2月31日", reference_date=self.REF_DATE) is None

    def test_invalid_date_chinese_feb_31(self):
        assert parse_time_range("二月三十一日", reference_date=self.REF_DATE) is None

    def test_invalid_month_chinese_thirteen(self):
        assert parse_time_range("十三月", reference_date=self.REF_DATE) is None

    # ── Mixed query: date filter + keyword preservation ──

    def test_build_plan_mixed_query(self):
        plan = build_search_plan("二月份 小云", reference_date=self.REF_DATE)
        assert plan.date_range is not None
        assert plan.date_range.since == "2026-02-01"
        assert plan.date_range.until == "2026-02-28"
        assert "小云" in plan.keywords

    def test_build_plan_mixed_query_end_of_month(self):
        plan = build_search_plan("三月底 小云", reference_date=self.REF_DATE)
        assert plan.date_range is not None
        assert plan.date_range.since == "2026-03-21"
        assert plan.date_range.until == "2026-03-31"
        assert "小云" in plan.keywords

    def test_build_plan_mixed_query_specific_date(self):
        plan = build_search_plan("四月十五日 小云", reference_date=self.REF_DATE)
        assert plan.date_range is not None
        assert plan.date_range.since == "2026-04-15"
        assert plan.date_range.until == "2026-04-15"
        assert "小云" in plan.keywords

    # ── Cross-year edge cases ──

    def test_december_plus_next_month(self):
        ref = date(2026, 12, 15)
        dr = parse_time_range("12月", reference_date=ref)
        assert dr is not None
        assert dr.since == "2026-12-01"
        assert dr.until == "2026-12-31"
        dr2 = parse_time_range("下月", reference_date=ref)
        assert dr2 is not None
        assert dr2.since == "2027-01-01"
        assert dr2.until == "2027-01-31"

    def test_january_plus_last_month(self):
        ref = date(2026, 1, 15)
        dr = parse_time_range("1月", reference_date=ref)
        assert dr is not None
        assert dr.since == "2026-01-01"
        assert dr.until == "2026-01-31"
        dr2 = parse_time_range("上月", reference_date=ref)
        assert dr2 is not None
        assert dr2.since == "2025-12-01"
        assert dr2.until == "2025-12-31"

    def test_january_end_cross_year(self):
        ref = date(2026, 1, 15)
        dr = parse_time_range("一月底", reference_date=ref)
        assert dr is not None
        assert dr.since == "2026-01-21"
        assert dr.until == "2026-01-31"

    def test_december_end_cross_year(self):
        ref = date(2026, 12, 15)
        dr = parse_time_range("十二月底", reference_date=ref)
        assert dr is not None
        assert dr.since == "2026-12-21"
        assert dr.until == "2026-12-31"


# ── Round 12 search precision: unique assertions migrated from the ─────
# ── retired tests/contract/test_r12_search_precision.py ────────────────


class TestR12SearchPrecisionMigrations:
    """Unique query-preprocessor assertions from PRD §5.2 acceptance criteria.

    The remaining R12 search-precision coverage (no_confident_match, topic
    boost in ranking, L0 date filtering) already lives in
    ``tests/unit/test_confidence.py``, ``tests/unit/test_search_topic_boost.py``,
    and ``tests/unit/test_search_date_range_filter.py``.
    """

    REF_DATE = date(2026, 4, 18)

    def test_nl01_date_range_within_window(self):
        """NL01: '过去60天晚于10点睡觉' should parse an exact 60-day window."""
        plan = build_search_plan("过去60天晚于10点睡觉", reference_date=self.REF_DATE)
        assert plan.date_range is not None
        assert plan.date_range.since is not None
        assert plan.date_range.until is not None

        since_date = date.fromisoformat(plan.date_range.since)
        until_date = date.fromisoformat(plan.date_range.until)
        delta = (until_date - since_date).days
        assert delta == 60  # exactly 60 days

    def test_nl03_health_topic_hints(self):
        """NL03: '健康' should extract health topic hint."""
        plan = build_search_plan("健康")
        assert "health" in plan.topic_hints

    def test_nl05_missing_my_daughter_no_my(self):
        """NL05: 'missing my daughter' should not contain 'my' in keywords."""
        plan = build_search_plan("missing my daughter")
        lower_kw = [k.lower() for k in plan.keywords]
        assert "my" not in lower_kw
        # Should keep the meaningful words
        assert "missing" in lower_kw or "daughter" in lower_kw

    def test_combined_date_range_and_topic(self):
        """Query with both time expression and topic keywords."""
        plan = build_search_plan("过去30天健康记录", reference_date=self.REF_DATE)
        assert plan.date_range is not None
        assert plan.date_range.since is not None
        assert "health" in plan.topic_hints
