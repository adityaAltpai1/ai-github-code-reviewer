import unittest
from unittest.mock import Mock

from agent.browser_interactions import BrowserInteractionLayer, ExpectedChange


def observation(**groups):
    result = {
        "url": "http://localhost:5173/board",
        "title": "TaskBoard",
        "visible_text": "Board",
        "buttons": [],
        "links": [],
        "inputs": [],
        "selects": [],
        "other_controls": [],
    }
    result.update(groups)
    return result


def actionable_locator():
    locator = Mock()
    locator.count.return_value = 1
    locator.is_visible.return_value = True
    locator.is_enabled.return_value = True
    return locator


class BrowserInteractionLayerTests(unittest.TestCase):
    def setUp(self):
        self.page = Mock()
        self.observe = Mock()
        self.layer = BrowserInteractionLayer(self.page, self.observe, timeout_ms=100)

    def test_click_button_uses_accessible_name_and_verifies_expected_text(self):
        before = observation(buttons=[{"accessible_name": "Save", "enabled": True}])
        after = observation(visible_text="Board Saved", buttons=[{"accessible_name": "Save", "enabled": True}])
        self.observe.side_effect = [before, after]
        locator = actionable_locator()
        self.page.get_by_role.return_value = locator
        expected_text = actionable_locator()
        self.page.get_by_text.return_value = expected_text

        result = self.layer.click_button("Save", ExpectedChange("text", "Saved"))

        self.assertTrue(result.success, result.message)
        self.page.get_by_role.assert_called_once_with("button", name="Save", exact=True)
        locator.click.assert_called_once_with()
        expected_text.wait_for.assert_called_once_with(state="visible", timeout=100)
        self.assertEqual(result.observation, after)

    def test_click_link_waits_for_url_and_uses_accessible_name(self):
        before = observation(links=[
            {"accessible_name": "Tasks", "destination": "http://localhost:5173/tasks", "enabled": True}
        ])
        after = observation(url="http://localhost:5173/tasks", visible_text="Tasks")
        self.observe.side_effect = [before, after]
        locator = actionable_locator()
        self.page.get_by_role.return_value = locator

        result = self.layer.click_link("Tasks")

        self.assertTrue(result.success, result.message)
        self.page.wait_for_url.assert_called_once_with(
            "http://localhost:5173/tasks", timeout=100
        )
        locator.click.assert_called_once_with()

    def test_hidden_or_disabled_button_is_not_clicked(self):
        before = observation(buttons=[{"accessible_name": "Delete", "enabled": False}])
        self.observe.side_effect = [before, before]

        result = self.layer.click_button("Delete")

        self.assertFalse(result.success)
        self.assertIn("disabled", result.message)
        self.page.get_by_role.assert_not_called()

    def test_button_hidden_after_observation_is_not_clicked(self):
        before = observation(buttons=[{"accessible_name": "Save", "enabled": True}])
        self.observe.side_effect = [before, before]
        locator = actionable_locator()
        locator.is_visible.return_value = False
        self.page.get_by_role.return_value = locator

        result = self.layer.click_button("Save")

        self.assertFalse(result.success)
        self.assertIn("hidden", result.message)
        locator.click.assert_not_called()

    def test_missing_or_ambiguous_button_is_not_guessed(self):
        before = observation(buttons=[
            {"accessible_name": "Save", "enabled": True},
            {"accessible_name": "Save", "enabled": True},
        ])
        self.observe.side_effect = [before, before]

        result = self.layer.click_button("Save")

        self.assertFalse(result.success)
        self.assertIn("not uniquely present", result.message)
        self.page.get_by_role.assert_not_called()

    def test_fill_by_label_and_placeholder_verifies_field_value(self):
        cases = (
            ("label", "Email", "get_by_label"),
            ("placeholder", "name@example.test", "get_by_placeholder"),
        )
        for match_by, target, locator_method in cases:
            with self.subTest(match_by=match_by):
                before = observation(inputs=[{
                    "accessible_name": "Email",
                    "placeholder": "name@example.test",
                    "enabled": True,
                }])
                after = before.copy()
                self.observe.side_effect = [before, after]
                locator = actionable_locator()
                locator.input_value.return_value = "user@example.test"
                getattr(self.page, locator_method).return_value = locator

                if match_by == "label":
                    result = self.layer.fill_input_by_label(target, "user@example.test")
                else:
                    result = self.layer.fill_input_by_placeholder(target, "user@example.test")

                self.assertTrue(result.success, result.message)
                locator.fill.assert_called_once_with("user@example.test")
                locator.input_value.assert_called_once_with()

    def test_select_option_uses_observed_enabled_option_and_verifies_fresh_selection(self):
        before = observation(selects=[{
            "accessible_name": "Priority",
            "enabled": True,
            "options": [
                {"label": "Low", "value": "low", "selected": True, "disabled": False},
                {"label": "High", "value": "high", "selected": False, "disabled": False},
            ],
        }])
        after = observation(selects=[{
            "accessible_name": "Priority",
            "enabled": True,
            "options": [
                {"label": "Low", "value": "low", "selected": False, "disabled": False},
                {"label": "High", "value": "high", "selected": True, "disabled": False},
            ],
        }])
        self.observe.side_effect = [before, after]
        locator = actionable_locator()
        locator.select_option.return_value = ["high"]
        self.page.get_by_label.return_value = locator

        result = self.layer.select_option("Priority", "High")

        self.assertTrue(result.success, result.message)
        locator.select_option.assert_called_once_with(label="High")

    def test_disabled_option_is_not_selected(self):
        before = observation(selects=[{
            "accessible_name": "Priority",
            "enabled": True,
            "options": [{"label": "High", "value": "high", "disabled": True}],
        }])
        self.observe.side_effect = [before, before]

        result = self.layer.select_option("Priority", "High")

        self.assertFalse(result.success)
        self.assertIn("disabled", result.message)
        self.page.get_by_label.assert_not_called()

    def test_select_observed_option_uses_unique_observed_dropdown_and_verifies_selection(self):
        options_before = [
            {"label": label, "value": value, "selected": label == "All Priorities", "disabled": False}
            for label, value in (
                ("All Priorities", "all"),
                ("Low", "low"),
                ("Medium", "medium"),
                ("High", "high"),
            )
        ]
        options_after = [
            {**option, "selected": option["label"] == "High"}
            for option in options_before
        ]
        before = observation(selects=[{"accessible_name": "", "enabled": True, "options": options_before}])
        after = observation(selects=[{"accessible_name": "", "enabled": True, "options": options_after}])
        self.observe.side_effect = [before, after]
        locator = actionable_locator()
        locator.select_option.return_value = ["high"]
        combo = Mock()
        combo.nth.return_value = locator
        self.page.get_by_role.return_value = combo

        result = self.layer.select_observed_option(
            {"All Priorities", "Low", "Medium", "High"}, "High"
        )

        self.assertTrue(result.success, result.message)
        self.page.get_by_role.assert_called_once_with("combobox")
        combo.nth.assert_called_once_with(0)
        locator.select_option.assert_called_once_with(label="High")

    def test_click_button_by_title_resolves_observed_accessible_name(self):
        before = observation(buttons=[{
            "title": "Dark Mode", "accessible_name": "moon icon", "enabled": True
        }])
        after = observation(buttons=[{
            "title": "Light Mode", "accessible_name": "sun icon", "enabled": True
        }])
        self.observe.side_effect = [before, before, after]
        locator = actionable_locator()
        self.page.get_by_role.return_value = locator
        expected = actionable_locator()
        self.page.get_by_title.return_value = expected

        result = self.layer.click_button_by_title(
            "Dark Mode", ExpectedChange("button_title", "Light Mode")
        )

        self.assertTrue(result.success, result.message)
        self.page.get_by_role.assert_any_call("button", name="moon icon", exact=True)
        self.page.get_by_title.assert_called_once_with("Light Mode", exact=True)
        locator.click.assert_called_once_with()

    def test_navigate_to_observed_url_clicks_the_observed_link(self):
        before = observation(links=[{
            "accessible_name": "Tasks",
            "destination": "http://localhost:5173/tasks",
            "enabled": True,
        }])
        after = observation(url="http://localhost:5173/tasks", visible_text="Tasks")
        self.observe.side_effect = [before, before, after]
        locator = actionable_locator()
        self.page.get_by_role.return_value = locator

        result = self.layer.navigate_to_observed_url("http://localhost:5173/tasks")

        self.assertTrue(result.success, result.message)
        self.page.get_by_role.assert_called_once_with("link", name="Tasks", exact=True)
        locator.click.assert_called_once_with()

    def test_history_navigation_waits_for_and_verifies_url_change(self):
        before = observation(url="http://localhost:5173/board")
        after = observation(url="http://localhost:5173/login")
        self.observe.side_effect = [before, after]

        result = self.layer.go_back()

        self.assertTrue(result.success, result.message)
        self.page.go_back.assert_called_once_with(wait_until="domcontentloaded", timeout=100)
        self.page.wait_for_function.assert_called_once()
        self.assertEqual(result.observation, after)

    def test_forward_history_waits_for_and_verifies_url_change(self):
        before = observation(url="http://localhost:5173/login")
        after = observation(url="http://localhost:5173/board")
        self.observe.side_effect = [before, after]

        result = self.layer.go_forward()

        self.assertTrue(result.success, result.message)
        self.page.go_forward.assert_called_once_with(
            wait_until="domcontentloaded", timeout=100
        )
        self.page.wait_for_function.assert_called_once()
        self.assertEqual(result.observation, after)

    def test_click_without_explicit_expectation_waits_for_page_state_change(self):
        before = observation(visible_text="Before", buttons=[{"accessible_name": "Toggle", "enabled": True}])
        after = observation(visible_text="After", buttons=[{"accessible_name": "Toggle", "enabled": True}])
        self.observe.side_effect = [before, after]
        self.page.evaluate.return_value = "before-state"
        locator = actionable_locator()
        self.page.get_by_role.return_value = locator

        result = self.layer.click_button("Toggle")

        self.assertTrue(result.success, result.message)
        self.page.wait_for_function.assert_called_once()
        self.assertEqual(result.observation, after)


if __name__ == "__main__":
    unittest.main()
