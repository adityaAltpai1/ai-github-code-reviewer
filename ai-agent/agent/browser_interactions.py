"""Reusable, observation-driven Playwright interactions."""

from dataclasses import dataclass
from typing import Callable

from playwright.sync_api import Page


@dataclass(frozen=True)
class ExpectedChange:
    """A visible browser change to wait for and verify after a click."""

    kind: str
    value: str


@dataclass(frozen=True)
class InteractionResult:
    """Outcome and fresh observation for one browser interaction."""

    success: bool
    action: str
    message: str
    observation: dict[str, object]


class BrowserInteractionLayer:
    """Resolve controls from a fresh observation and operate through Playwright."""

    _STATE_SIGNATURE = """() => JSON.stringify({
        url: window.location.href,
        title: document.title,
        text: (document.body?.innerText || '').slice(0, 6000),
        controls: Array.from(document.querySelectorAll(
            'button, a[href], input, select, textarea, [role=button], [role=link], '
            + '[role=menuitem], [role=checkbox], [role=radio], [role=switch], '
            + '[contenteditable=true], [tabindex]:not([tabindex="-1"])'
        )).filter(element => {
            const style = window.getComputedStyle(element);
            const box = element.getBoundingClientRect();
            return style.visibility !== 'hidden' && style.display !== 'none' &&
                box.width > 0 && box.height > 0;
        }).map(element => [
            element.tagName,
            element.getAttribute('aria-label'),
            element.innerText,
            element.getAttribute('title'),
            element.getAttribute('href'),
            element.getAttribute('placeholder'),
            element.tagName === 'SELECT' ? element.value : null,
        ]),
    })"""

    def __init__(
        self,
        page: Page,
        observe_page: Callable[[], dict[str, object]],
        timeout_ms: int = 5000,
    ):
        self.page = page
        self.observe_page = observe_page
        self.timeout_ms = timeout_ms

    def click_button(
        self, accessible_name: str, expected: ExpectedChange | None = None
    ) -> InteractionResult:
        action = f"click button {accessible_name!r}"
        try:
            observation = self._fresh_observation()
            self._require_unique_control(observation, "buttons", "accessible_name", accessible_name)
            self._validate_expected_change(observation, expected)
            locator = self.page.get_by_role("button", name=accessible_name, exact=True)
            self._require_actionable(locator, action)
            before_signature = self._state_signature() if expected is None else None
            locator.click()
            return self._finish_click(action, before_signature, expected)
        except Exception as error:
            return self._failure(action, error)

    def click_button_by_title(
        self, title: str, expected: ExpectedChange | None = None
    ) -> InteractionResult:
        action = f"click observed button titled {title!r}"
        try:
            observation = self._fresh_observation()
            matches = [item for item in observation.get("buttons", []) if item.get("title") == title]
            if len(matches) != 1 or matches[0].get("enabled") is not True:
                raise ValueError(f"button title {title!r} was not uniquely visible and enabled")
            accessible_name = matches[0].get("accessible_name", "")
            if not accessible_name:
                raise ValueError(f"button titled {title!r} has no observed accessible name")
            return self.click_button(accessible_name, expected)
        except Exception as error:
            return self._failure(action, error)

    def click_link(
        self, accessible_name: str, expected: ExpectedChange | None = None
    ) -> InteractionResult:
        action = f"click link {accessible_name!r}"
        try:
            observation = self._fresh_observation()
            matches = self._require_unique_control(
                observation, "links", "accessible_name", accessible_name
            )
            locator = self.page.get_by_role("link", name=accessible_name, exact=True)
            self._require_actionable(locator, action)
            destination = matches[0].get("destination")
            link_expectation = expected or (
                ExpectedChange("url", destination) if destination else None
            )
            self._validate_expected_change(observation, link_expectation)
            before_signature = self._state_signature() if link_expectation is None else None
            locator.click()
            return self._finish_click(action, before_signature, link_expectation)
        except Exception as error:
            return self._failure(action, error)

    def fill_input_by_label(self, label: str, value: str) -> InteractionResult:
        return self._fill_input("label", label, value)

    def fill_input_by_placeholder(self, placeholder: str, value: str) -> InteractionResult:
        return self._fill_input("placeholder", placeholder, value)

    def _fill_input(self, match_by: str, target: str, value: str) -> InteractionResult:
        action = f"fill input by {match_by} {target!r}"
        try:
            observation = self._fresh_observation()
            field = "accessible_name" if match_by == "label" else "placeholder"
            self._require_unique_control(observation, "inputs", field, target)
            locator = (
                self.page.get_by_label(target, exact=True)
                if match_by == "label"
                else self.page.get_by_placeholder(target, exact=True)
            )
            self._require_actionable(locator, action)
            locator.fill(value)
            if locator.input_value() != value:
                raise RuntimeError("the input value did not match the requested text")
            after = self._fresh_observation()
            self._require_unique_control(after, "inputs", field, target)
            return InteractionResult(True, action, "Input filled and verified.", after)
        except Exception as error:
            return self._failure(action, error)

    def select_option(
        self, label: str, option: str, *, by: str = "label"
    ) -> InteractionResult:
        action = f"select option {option!r} in {label!r}"
        try:
            if by not in {"label", "value"}:
                raise ValueError("option matching must be by 'label' or 'value'")
            observation = self._fresh_observation()
            matches = self._require_unique_control(
                observation, "selects", "accessible_name", label
            )
            options = matches[0].get("options", [])
            option_matches = [item for item in options if item.get(by) == option]
            if len(option_matches) != 1:
                raise ValueError(
                    f"option {option!r} was not uniquely present in the observed dropdown"
                )
            if option_matches[0].get("disabled", False):
                raise ValueError(f"option {option!r} is disabled")

            locator = self.page.get_by_label(label, exact=True)
            self._require_actionable(locator, action)
            selected_values = (
                locator.select_option(label=option)
                if by == "label"
                else locator.select_option(value=option)
            )
            expected_value = option_matches[0].get("value")
            if not selected_values or selected_values[0] != expected_value:
                raise RuntimeError("the dropdown did not select the requested option")

            after = self._fresh_observation()
            fresh_select = self._require_unique_control(
                after, "selects", "accessible_name", label
            )[0]
            selected_option = next(
                (item for item in fresh_select.get("options", []) if item.get("selected")),
                None,
            )
            if selected_option is None or selected_option.get("value") != expected_value:
                raise RuntimeError("the selected option was not visible in the fresh observation")
            return InteractionResult(True, action, "Dropdown selection verified.", after)
        except Exception as error:
            return self._failure(action, error)

    def select_observed_option(
        self, required_option_labels: set[str], option_label: str
    ) -> InteractionResult:
        """Select from the unique observed dropdown containing the supplied option set."""
        action = f"select observed option {option_label!r}"
        try:
            observation = self._fresh_observation()
            selects = observation.get("selects", [])
            candidates = []
            for index, item in enumerate(selects):
                options = item.get("options", [])
                labels = {option.get("label") for option in options}
                if required_option_labels.issubset(labels):
                    candidates.append((index, item, options))
            if len(candidates) != 1:
                raise ValueError("dropdown option set did not identify exactly one observed select")

            index, item, options = candidates[0]
            if item.get("enabled") is not True:
                raise ValueError("the observed dropdown is disabled")
            option_matches = [option for option in options if option.get("label") == option_label]
            if len(option_matches) != 1:
                raise ValueError(f"option {option_label!r} is not uniquely available in the observed dropdown")
            if option_matches[0].get("disabled", False):
                raise ValueError(f"option {option_label!r} is disabled")

            locator = self.page.get_by_role("combobox").nth(index)
            self._require_actionable(locator, action)
            selected_values = locator.select_option(label=option_label)
            expected_value = option_matches[0].get("value")
            if not selected_values or selected_values[0] != expected_value:
                raise RuntimeError("the dropdown did not select the requested option")

            after = self._fresh_observation()
            fresh_selects = after.get("selects", [])
            if index >= len(fresh_selects):
                raise RuntimeError("the selected dropdown disappeared from the fresh observation")
            selected = next(
                (option for option in fresh_selects[index].get("options", []) if option.get("selected")),
                None,
            )
            if selected is None or selected.get("value") != expected_value:
                raise RuntimeError("the selected dropdown option was not verified")
            return InteractionResult(True, action, "Dropdown selection verified from observation.", after)
        except Exception as error:
            return self._failure(action, error)

    def navigate_to_observed_url(self, url: str) -> InteractionResult:
        action = f"navigate to observed URL {url!r}"
        try:
            observation = self._fresh_observation()
            matches = [
                link
                for link in observation.get("links", [])
                if link.get("destination") == url and link.get("enabled") is True
            ]
            if len(matches) != 1:
                raise ValueError(
                    "destination must match exactly one visible, enabled link in the current observation"
                )
            name = matches[0].get("accessible_name", "")
            if not name:
                raise ValueError("the observed link has no accessible name to activate safely")
            return self.click_link(name, ExpectedChange("url", url))
        except Exception as error:
            return self._failure(action, error)

    def go_back(self) -> InteractionResult:
        return self._go_history("back")

    def go_forward(self) -> InteractionResult:
        return self._go_history("forward")

    def _go_history(self, direction: str) -> InteractionResult:
        action = f"go {direction} in browser history"
        try:
            before = self._fresh_observation()
            before_url = before.get("url")
            if direction == "back":
                self.page.go_back(wait_until="domcontentloaded", timeout=self.timeout_ms)
            else:
                self.page.go_forward(wait_until="domcontentloaded", timeout=self.timeout_ms)
            self.page.wait_for_function(
                "previous => window.location.href !== previous",
                arg=before_url,
                timeout=self.timeout_ms,
            )
            after = self._fresh_observation()
            if after.get("url") == before_url:
                raise RuntimeError(f"browser URL did not change after going {direction}")
            return InteractionResult(True, action, f"Browser went {direction} and URL change verified.", after)
        except Exception as error:
            return self._failure(action, error)

    def _finish_click(
        self,
        action: str,
        before_signature: str | None,
        expected: ExpectedChange | None,
    ) -> InteractionResult:
        if expected is not None:
            self._wait_for_expected(expected)
        else:
            self.page.wait_for_function(
                """previous => JSON.stringify({
                    url: window.location.href,
                    title: document.title,
                    text: (document.body?.innerText || '').slice(0, 6000),
                    controls: Array.from(document.querySelectorAll(
                        'button, a[href], input, select, textarea, [role=button], [role=link], '
                        + '[role=menuitem], [role=checkbox], [role=radio], [role=switch], '
                        + '[contenteditable=true], [tabindex]:not([tabindex="-1"])'
                    )).filter(element => {
                        const style = window.getComputedStyle(element);
                        const box = element.getBoundingClientRect();
                        return style.visibility !== 'hidden' && style.display !== 'none' &&
                            box.width > 0 && box.height > 0;
                    }).map(element => [element.tagName, element.getAttribute('aria-label'),
                        element.innerText, element.getAttribute('title'),
                        element.getAttribute('href'), element.getAttribute('placeholder'),
                        element.tagName === 'SELECT' ? element.value : null]),
                }) !== previous""",
                arg=before_signature,
                timeout=self.timeout_ms,
            )
        after = self._fresh_observation()
        if expected is not None and not self._expectation_present(after, expected):
            raise RuntimeError(f"expected UI change was not verified: {expected.kind} {expected.value!r}")
        return InteractionResult(True, action, "Interaction completed and UI change verified.", after)

    @classmethod
    def _validate_expected_change(
        cls, observation: dict[str, object], expected: ExpectedChange | None
    ) -> None:
        if expected is None:
            return
        if expected.kind not in {"url", "text", "button", "button_title", "link"} or not expected.value:
            raise ValueError("expected change must specify url, text, button name/title, or link and a value")
        if cls._expectation_present(observation, expected):
            raise ValueError(
                f"expected UI change is already present: {expected.kind} {expected.value!r}"
            )

    def _wait_for_expected(self, expected: ExpectedChange) -> None:
        if expected.kind == "url":
            self.page.wait_for_url(expected.value, timeout=self.timeout_ms)
        elif expected.kind == "text":
            self.page.get_by_text(expected.value, exact=False).wait_for(
                state="visible", timeout=self.timeout_ms
            )
        elif expected.kind == "button":
            self.page.get_by_role("button", name=expected.value, exact=True).wait_for(
                state="visible", timeout=self.timeout_ms
            )
        elif expected.kind == "button_title":
            self.page.get_by_title(expected.value, exact=True).wait_for(
                state="visible", timeout=self.timeout_ms
            )
        elif expected.kind == "link":
            self.page.get_by_role("link", name=expected.value, exact=True).wait_for(
                state="visible", timeout=self.timeout_ms
            )
        else:
            raise ValueError("expected change kind must be url, text, button, or link")

    @staticmethod
    def _expectation_present(
        observation: dict[str, object], expected: ExpectedChange
    ) -> bool:
        if expected.kind == "url":
            return observation.get("url") == expected.value
        if expected.kind == "text":
            return expected.value in str(observation.get("visible_text", ""))
        if expected.kind == "button":
            return any(
                item.get("accessible_name") == expected.value
                for item in observation.get("buttons", [])
            )
        if expected.kind == "button_title":
            return any(
                item.get("title") == expected.value
                for item in observation.get("buttons", [])
            )
        if expected.kind == "link":
            return any(
                item.get("accessible_name") == expected.value
                for item in observation.get("links", [])
            )
        return False

    @staticmethod
    def _require_unique_control(
        observation: dict[str, object], category: str, field: str, value: str
    ) -> list[dict[str, object]]:
        matches = [
            item for item in observation.get(category, []) if item.get(field) == value
        ]
        if len(matches) != 1:
            raise ValueError(
                f"{category[:-1]} {field.replace('_', ' ')} {value!r} was not uniquely present in the current observation"
            )
        if matches[0].get("enabled") is not True:
            raise ValueError(f"{category[:-1]} {value!r} is disabled")
        return matches

    @staticmethod
    def _require_actionable(locator, action: str) -> None:
        count = locator.count()
        if count != 1:
            raise ValueError(f"{action} resolved to {count} Playwright elements; refusing to guess")
        if not locator.is_visible():
            raise ValueError(f"{action} resolved to a hidden element")
        if not locator.is_enabled():
            raise ValueError(f"{action} resolved to a disabled element")

    def _fresh_observation(self) -> dict[str, object]:
        observation = self.observe_page()
        if not isinstance(observation, dict):
            raise TypeError("browser observation did not return an object")
        return observation

    def _state_signature(self) -> str:
        return self.page.evaluate(self._STATE_SIGNATURE)

    def _failure(self, action: str, error: Exception) -> InteractionResult:
        try:
            observation = self._fresh_observation()
        except Exception:
            observation = {}
        return InteractionResult(False, action, str(error), observation)
