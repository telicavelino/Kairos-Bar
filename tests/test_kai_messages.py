from __future__ import annotations

import unittest

from kairos_bar.core.kai_messages import (
    KaiMessage,
    KaiMessageAction,
    KaiMessageCategory as Category,
    KaiMessageQueue,
)


def message(
    message_id: str,
    category: Category = Category.INFORMATION,
    *,
    interactive: bool = False,
    priority: int | None = None,
    created_at: float = 0.0,
    expires_after: float = 3_600,
) -> KaiMessage:
    return KaiMessage(
        id=message_id,
        category=category,
        title=message_id,
        body="message body",
        interactive=interactive,
        priority=priority,
        created_at=created_at,
        expires_after=expires_after,
    )


class KaiMessageQueueTests(unittest.TestCase):
    def test_higher_priority_replaces_current_and_keeps_previous_pending(self):
        queue = KaiMessageQueue(clock=lambda: 1.0)
        queue.enqueue(message("info", Category.INFORMATION))
        queue.enqueue(message("reminder", Category.REMINDER))
        self.assertEqual(queue.current.id, "reminder")
        self.assertEqual(queue.pending_count, 1)
        queue.dismiss_current()
        self.assertEqual(queue.current.id, "info")

    def test_interactive_question_is_not_replaced_by_lower_priority_message(self):
        queue = KaiMessageQueue(clock=lambda: 1.0)
        question = message("question", Category.QUESTION, interactive=True)
        queue.enqueue(question)
        queue.enqueue(message("reminder", Category.REMINDER))
        self.assertEqual(queue.current, question)
        self.assertEqual(queue.pending_count, 1)
        self.assertIsNone(question.effective_duration_ms)

    def test_utility_can_preempt_question_but_question_is_retained(self):
        queue = KaiMessageQueue(clock=lambda: 1.0)
        question = message("question", Category.QUESTION, interactive=True)
        utility = message("error", Category.UTILITY)
        queue.enqueue(question)
        queue.enqueue(utility)
        self.assertEqual(queue.current, utility)
        self.assertEqual(queue.pending_count, 1)
        queue.dismiss_current()
        self.assertEqual(queue.current, question)

    def test_pending_messages_are_ordered_by_priority_then_arrival(self):
        queue = KaiMessageQueue(clock=lambda: 1.0)
        queue.enqueue(message("active", Category.QUESTION, interactive=True))
        queue.enqueue(message("info", Category.INFORMATION))
        queue.enqueue(message("reminder", Category.REMINDER))
        queue.enqueue(message("verse", Category.BIBLE_VERSE))
        self.assertEqual(queue.pending_count, 3)
        queue.dismiss_current()
        self.assertEqual(queue.current.id, "reminder")
        queue.dismiss_current()
        self.assertEqual(queue.current.id, "verse")
        queue.dismiss_current()
        self.assertEqual(queue.current.id, "info")

    def test_duplicate_ids_are_rejected_even_after_dismissal(self):
        queue = KaiMessageQueue(clock=lambda: 1.0)
        first = message("same")
        self.assertTrue(queue.enqueue(first))
        self.assertFalse(queue.enqueue(first))
        queue.dismiss_current()
        self.assertFalse(queue.enqueue(first))

    def test_unavailable_ui_keeps_messages_until_available(self):
        queue = KaiMessageQueue(clock=lambda: 1.0)
        queue.set_available(False)
        queue.enqueue(message("one"))
        self.assertFalse(queue.available)
        self.assertEqual(queue.current.id, "one")
        queue.set_available(True)
        self.assertEqual(queue.current.id, "one")

    def test_expired_pending_messages_are_dropped(self):
        now = [10.0]
        queue = KaiMessageQueue(clock=lambda: now[0])
        queue.enqueue(message("active", Category.QUESTION, interactive=True))
        queue.enqueue(message("old", Category.REMINDER, created_at=0.0, expires_after=5.0))
        now[0] = 11.0
        self.assertEqual(queue.pending_count, 0)

    def test_message_actions_are_plain_data(self):
        action = KaiMessageAction("application", "Ainda não", "holy-touch-not-yet", "walk:key")
        prompt = KaiMessage(
            id="walk:key",
            category=Category.QUESTION,
            title="Holy Touch",
            body="Question?",
            interactive=True,
            actions=(action,),
        )
        self.assertEqual(prompt.actions[0].target, "holy-touch-not-yet")

    def test_context_messages_can_be_cleared_when_their_condition_ends(self):
        queue = KaiMessageQueue(clock=lambda: 1.0)
        stale = KaiMessage(
            id="absence",
            category=Category.INFORMATION,
            title="Kai",
            body="An old prompt",
            source="holy_book_absence",
        )
        retained = KaiMessage(
            id="flow",
            category=Category.INFORMATION,
            title="Kai",
            body="A flow note",
            source="flow_file_drop",
        )
        queue.enqueue(stale)
        queue.enqueue(retained)
        self.assertEqual(queue.dismiss_sources({"holy_book_absence"}), 1)
        self.assertEqual(queue.current, retained)


if __name__ == "__main__":
    unittest.main()
