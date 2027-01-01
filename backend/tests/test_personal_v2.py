"""Small dependency-free checks for the personal v2 quality guards.

Run from backend/:
    python -m unittest tests.test_personal_v2
"""

from __future__ import annotations

import unittest

from app.services import interviewer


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


class FollowUpGuardTests(unittest.TestCase):
    def test_accepts_follow_up_referencing_a_number_or_term(self):
        self.assertTrue(
            interviewer.follow_up_anchors_answer(
                "你提到缓存命中率 92%，请具体说说怎么测量的。",
                "我用 Redis 缓存热点数据，线上命中率 92%。",
            )
        )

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


if __name__ == "__main__":
    unittest.main()
