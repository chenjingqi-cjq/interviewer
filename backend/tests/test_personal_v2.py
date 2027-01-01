"""Small dependency-free checks for the personal v2 quality guards.

Run from backend/:
    python -m unittest tests.test_personal_v2
"""

from __future__ import annotations

import io
import unittest
import zipfile

from app.services import interviewer, question_bank
from app.services.settings import DEFAULT_SETTINGS, SETTING_SPECS
from app.services.archive_guard import ArchiveTooLarge, validate_office_archive
from app.api.interviews import AnswerRequest
from pydantic import ValidationError


class QuestionTextGuardTests(unittest.TestCase):
    def test_strips_category_prefix_and_preserves_cn_punctuation(self):
        raw = "【self_intro】请说明你最有代表性的项目，以及你在其中的贡献？"
        cleaned = interviewer.clean_question_text(raw)
        self.assertEqual(cleaned, "请说明你最有代表性的项目，以及你在其中的贡献？")
        self.assertEqual(interviewer.clean_question_text("[technical] 请说明 Redis 的缓存策略。"), "请说明 Redis 的缓存策略。")

    def test_does_not_truncate_decimal_question(self):
        text = "1.5 倍的流量突增时，你会先查哪三个指标？"
        self.assertEqual(interviewer.clean_question_text(text), text)

    def test_rejects_empty_or_markup(self):
        self.assertFalse(interviewer.question_text_is_valid("```json\n{}\n```"))
        self.assertTrue(interviewer.question_text_is_valid("请解释 Redis 的常用数据结构。"))

    def test_duplicate_detection_ignores_punctuation_and_prefix(self):
        self.assertTrue(
            interviewer._questions_are_too_similar(
                ["【technical】请说明 Redis 的缓存策略。", "请说明 Redis 的缓存策略"]
            )
        )

    def test_near_rewrites_are_rejected_not_only_exact_duplicates(self):
        self.assertTrue(
            interviewer._questions_are_too_similar(
                [
                    "请说明你如何优化 MySQL 慢查询，并给出可验证的结果。",
                    "请说明你如何优化 MySQL 慢查询，并说明可验证的结果？",
                ]
            )
        )


class FollowUpGuardTests(unittest.TestCase):
    def test_accepts_follow_up_referencing_a_number_or_term(self):
        self.assertTrue(
            interviewer.follow_up_anchors_answer(
                "你提到缓存命中率 92%，请具体说说怎么测量的。",
                "我用 Redis 缓存热点数据，线上命中率 92%。",
            )
        )

    def test_follow_up_wording_varies_by_interview_context(self):
        base_question = {
            "idx": 1,
            "text": "请说明 Redis 缓存的设计与效果。",
            "category": "technical",
            "dimension": "technical_depth",
            "domain": "it",
        }
        answer = "我负责了 Redis 缓存，缓存命中率提升了 30%。"
        english_answer = "I led the Redis cache work and cut latency by 30%."
        zh = {
            interviewer._build_follow_up(
                {**base_question, "interview_id": iid}, answer, 40, language="zh"
            )["text"]
            for iid in range(1, 16)
        }
        en = {
            interviewer._build_follow_up(
                {**base_question, "interview_id": iid}, english_answer, 40, language="en"
            )["text"]
            for iid in range(1, 16)
        }
        second = {
            interviewer.build_second_follow_up(
                {**base_question, "interview_id": iid}, answer
            )["text"]
            for iid in range(1, 16)
        }
        self.assertGreater(len(zh), 1)
        self.assertGreater(len(en), 1)
        self.assertGreater(len(second), 1)

    def test_rejects_generic_follow_up(self):
        self.assertFalse(
            interviewer.follow_up_anchors_answer(
                "能再具体说说吗？",
                "我用 Redis 缓存热点数据，线上命中率 92%。",
            )
        )


class KnowledgeGroundingTests(unittest.TestCase):
    def test_uses_knowledge_point_only_when_it_is_visible_in_the_question(self):
        self.assertEqual(
            interviewer.grounded_knowledge_target(
                {"text": "请说明 Redis 的缓存策略。", "knowledge_point": "Redis"}
            ),
            "Redis",
        )
        self.assertEqual(
            interviewer.grounded_knowledge_target(
                {"text": "如何让产品经理更主动地配合？", "knowledge_point": "Kotlin"}
            ),
            "",
        )


class ScoringGuardTests(unittest.TestCase):
    def test_attitude_and_job_title_do_not_count_as_personal_ownership(self):
        question = {"text": "你在项目中负责过什么？", "category": "project"}
        neutral = interviewer._score_rule(
            question,
            "我参加过一个项目，大家分工完成了上线。我觉得只要认真负责，多沟通，就一定能做好。",
        )
        bad = interviewer._score_rule(
            question,
            "我会听技术负责人的，他们更懂技术，直接按他们说的做就行了。",
        )
        self.assertEqual(neutral["evidence"], 0)
        self.assertEqual(bad["evidence"], 0)
        self.assertLess(neutral["score"], 60)


class QuestionVarietyTests(unittest.TestCase):
    def test_signature_spots_paraphrased_duplicate_but_not_unrelated(self):
        original = "请说明你如何优化 MySQL 慢查询，并给出可验证的结果。"
        paraphrase = "请说明你如何优化 MySQL 慢查询，并说明可验证的结果？"
        unrelated = "请说明你在 Redis 缓存穿透防护上的方案与取舍。"
        self.assertTrue(
            question_bank._is_near_recent_question(
                paraphrase,
                question_bank._RecentUsage(
                    text_signatures=[question_bank._question_signature(original)]
                ),
            )
        )
        self.assertFalse(
            question_bank._is_near_recent_question(
                unrelated,
                question_bank._RecentUsage(
                    text_signatures=[question_bank._question_signature(original)]
                ),
            )
        )

    def test_choice_avoids_a_different_id_with_a_near_duplicate_stem(self):
        old_stem = "请说明你如何优化 MySQL 慢查询，并给出可验证的结果。"
        recent = question_bank._RecentUsage(
            text_signatures=[question_bank._question_signature(old_stem)]
        )
        pool = [
            {
                "id": 1,
                "category": "technical",
                "difficulty": "mid",
                "text": old_stem.replace("给出", "说明"),
                "skill_tags": [],
            },
            {
                "id": 2,
                "category": "technical",
                "difficulty": "mid",
                "text": "请说明 Redis 持久化 RDB 与 AOF 的取舍。",
                "skill_tags": [],
            },
        ]
        chosen = question_bank._choose(
            "technical", "mid", set(), None, {}, pool, recent_ids=recent
        )
        self.assertEqual(chosen["id"], 2)

    def test_exhausted_history_reuses_a_question_instead_of_blocking_creation(self):
        pool = [
            {
                "id": 1,
                "category": "technical",
                "difficulty": "mid",
                "text": "请说明你如何优化 MySQL 慢查询，并给出可验证的结果。",
                "skill_tags": [],
            },
            {
                "id": 2,
                "category": "technical",
                "difficulty": "mid",
                "text": "请说明 Redis 持久化 RDB 与 AOF 的取舍。",
                "skill_tags": [],
            },
        ]
        recent = question_bank._RecentUsage(
            {q["id"] for q in pool},
            text_signatures=[question_bank._question_signature(q["text"]) for q in pool],
        )
        chosen = question_bank._choose(
            "technical", "mid", set(), None, {}, pool, recent_ids=recent
        )
        self.assertIsNotNone(chosen)
        self.assertIn(chosen["id"], {q["id"] for q in pool})


class RuleEngineUpgradeTests(unittest.TestCase):
    def test_strong_star_answer_gets_full_evidence_and_structure(self):
        question = {
            "text": "请介绍一个项目，说明你的角色、量化结果和结果变化。",
            "category": "project",
        }
        answer = (
            "在订单系统项目中，我负责性能治理，通过复合索引与缓存把接口耗时"
            "从320ms降低到90ms，错误率下降80%。"
        )
        result = interviewer._score_rule(question, answer)
        self.assertTrue(result["signals"]["star"])
        self.assertTrue(result["signals"]["outcome"])
        self.assertEqual(result["evidence"], 20)
        self.assertEqual(result["structure"], 20)
        self.assertGreater(result["score"], 75)

    def test_role_and_metric_without_result_change_is_only_partial_evidence(self):
        question = {"text": "请说明你负责的接口改造。", "category": "technical"}
        result = interviewer._score_rule(question, "我负责了接口改造，当前延迟为500ms。")
        self.assertFalse(result["signals"]["outcome"])
        self.assertEqual(result["evidence"], 18)
        self.assertTrue(any("结果变化" in item for item in result["improvements"]))

    def test_question_echo_is_discounted_and_classified_as_job_mismatch(self):
        question = {
            "text": "请说明你如何优化 MySQL 慢查询，并给出可验证的结果。",
            "category": "technical",
        }
        result = interviewer._score_rule(question, question["text"])
        self.assertTrue(result["signals"]["echo"])
        self.assertLessEqual(result["score"], 35)
        self.assertTrue(any("复述" in item for item in result["improvements"]))
        self.assertEqual(interviewer.classify_gap(question, question["text"], result), "job_match")

    def test_english_rule_engine_has_symmetric_result_and_echo_guards(self):
        question = {
            "text": "How would you optimize slow MySQL queries and prove the result?",
            "category": "technical",
        }
        strong = interviewer._score_rule_en(
            question,
            "In my project I led the query work. A composite index reduced latency from 320ms to 90ms and cut errors by 80%.",
        )
        self.assertTrue(strong["signals"]["star"])
        self.assertTrue(strong["signals"]["outcome"])
        self.assertEqual(strong["evidence"], 20)
        echo = interviewer._score_rule_en(question, question["text"])
        self.assertTrue(echo["signals"]["echo"])
        self.assertLessEqual(echo["score"], 35)
        self.assertTrue(any("repeats the question" in item for item in echo["improvements"]))


class InterviewCreationDefaultsTests(unittest.TestCase):
    def test_logged_in_daily_limit_defaults_to_unlimited(self):
        self.assertEqual(DEFAULT_SETTINGS["max_interviews_per_day"], "0")
        spec = next(item for item in SETTING_SPECS if item["key"] == "max_interviews_per_day")
        self.assertEqual(spec["default"], "0")

    def test_guest_experience_limit_is_still_kept(self):
        self.assertEqual(DEFAULT_SETTINGS["guest_interview_limit"], "2")


class InputBudgetTests(unittest.TestCase):
    def test_oversized_answer_is_rejected_by_schema(self):
        with self.assertRaises(ValidationError):
            AnswerRequest(answer="A" * 20001)

    def test_office_zip_bomb_is_rejected_before_parsing(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", "A" * 200000)
        with self.assertRaises(ArchiveTooLarge):
            validate_office_archive(buffer.getvalue(), max_member=100000)


if __name__ == "__main__":
    unittest.main()
