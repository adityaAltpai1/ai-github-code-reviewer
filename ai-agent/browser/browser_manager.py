
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Browser, BrowserContext, Page, Playwright, sync_playwright
from playwright.sync_api import Error as PlaywrightError


class BrowserManagerError(RuntimeError):
    """Raised when browser startup or an interaction fails."""


class BrowserManager:
    """Small wrapper around the Playwright browser workflow for TaskBoard."""

    def __init__(
        self,
        target_app_url: str,
        email: str,
        password: str,
        cdp_url: str = "http://127.0.0.1:9222",
    ):
        self.target_app_url = target_app_url.rstrip("/")
        self.email = email
        self.password = password
        self.user_data_dir = Path(__file__).resolve().parents[1] / ".browser-profile"
        self.cdp_url = cdp_url
        self.playwright: Playwright | None = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None

    def start(self) -> None:
        """Connect to an already-running Chrome and reuse a TaskBoard tab."""
        try:
            self.playwright = sync_playwright().start()
            self.browser = self.playwright.chromium.connect_over_cdp(self.cdp_url)
            self._verify_dedicated_profile()
            contexts = self.browser.contexts
            if not contexts:
                raise BrowserManagerError(
                    "Connected Chrome has no browser context. Start Chrome with the "
                    "dedicated agent profile and remote debugging enabled."
                )
            self.context = contexts[0]
            self.create_page()
        except BrowserManagerError:
            self.close()
            raise
        except PlaywrightError as error:
            self.close()
            raise BrowserManagerError(
                f"Could not connect to automation Chrome at {self.cdp_url}: {error}"
            ) from error

    def create_page(self) -> Page:
        """Create and store a new browser page."""
        if self.context is None:
            raise BrowserManagerError("Chrome is not connected. Call start() first.")
        try:
            open_pages = self.context.pages
            target_origin = self._origin(self.target_app_url)
            self.page = next(
                (page for page in open_pages if self._origin(page.url) == target_origin),
                None,
            )
            if self.page is None:
                self.page = next(
                    (page for page in open_pages if page.url in {"", "about:blank"}),
                    None,
                )
            if self.page is None:
                self.page = self.context.new_page()
            return self.page
        except PlaywrightError as error:
            raise BrowserManagerError(f"Could not create browser page: {error}") from error

    def navigate(self, path: str = "/login") -> None:
        """Open a path in the target application."""
        page = self._require_page()
        url = f"{self.target_app_url}/{path.lstrip('/')}"
        try:
            page.goto(url, wait_until="domcontentloaded")
        except PlaywrightError as error:
            raise BrowserManagerError(f"Could not open TaskBoard at {url}: {error}") from error

    def login(self) -> None:
        """Log in using the input and button selectors used by TaskBoard."""
        page = self._require_page()
        try:
            current_url = urlsplit(page.url)
            if (
                self._origin(page.url) == self._origin(self.target_app_url)
                and current_url.path.rstrip("/") == "/board"
            ):
                return
            if (
                self._origin(page.url) != self._origin(self.target_app_url)
                or current_url.path.rstrip("/") != "/login"
            ):
                self.navigate("/login")
            page.locator('input[type="email"]').fill(self.email)
            page.locator('input[type="password"]').fill(self.password)
            page.get_by_role("button", name="Login").click()
            page.wait_for_url("**/board", timeout=10000)
        except PlaywrightError as error:
            visible_error = ""
            if not page.is_closed():
                try:
                    visible_error = page.locator("form").inner_text().strip()
                except PlaywrightError:
                    pass
            detail = f" TaskBoard says: {visible_error}" if visible_error else ""
            raise BrowserManagerError(f"TaskBoard login failed.{detail} ({error})") from error

    def observe_page(self) -> dict[str, object]:
        """Return page metadata and a structured inventory of visible controls."""
        page = self._require_page()
        try:
            controls = page.locator(
                "button, a[href], input, select, textarea, "
                "[role=button], [role=link], [role=menuitem], [role=checkbox], "
                "[role=radio], [role=switch], [contenteditable=true], "
                "[tabindex]:not([tabindex='-1'])"
            ).evaluate_all(
                """elements => elements.filter(element => {
                    const style = window.getComputedStyle(element);
                    const box = element.getBoundingClientRect();
                    return style.visibility !== 'hidden' && style.display !== 'none' &&
                        box.width > 0 && box.height > 0;
                }).map(element => {
                    const tag = element.tagName.toLowerCase();
                    const role = element.getAttribute('role') || '';
                    const labelledBy = (element.getAttribute('aria-labelledby') || '')
                        .split(/\\s+/)
                        .map(id => document.getElementById(id)?.innerText || '')
                        .filter(Boolean)
                        .join(' ');
                    const labels = element.labels
                        ? Array.from(element.labels).map(label => label.innerText.trim()).join(' ')
                        : '';
                    const accessibleName = element.getAttribute('aria-label') || labelledBy ||
                        labels || (element.innerText || '').trim() ||
                        element.getAttribute('title') || element.getAttribute('placeholder') || '';
                    let kind = 'other_controls';
                    if (tag === 'button' || role === 'button') kind = 'buttons';
                    else if (tag === 'a' || role === 'link') kind = 'links';
                    else if (tag === 'select') kind = 'selects';
                    else if (tag === 'input' || tag === 'textarea') kind = 'inputs';
                    const item = {
                        kind,
                        accessible_name: accessibleName,
                        tag,
                        role,
                        type: element.getAttribute('type') || '',
                        field_name: element.getAttribute('name') || '',
                        placeholder: element.getAttribute('placeholder') || '',
                        title: element.getAttribute('title') || '',
                        enabled: !element.disabled &&
                            element.getAttribute('aria-disabled') !== 'true',
                    };
                    if (tag === 'a') item.destination = element.href;
                    if (tag === 'select') {
                        item.options = Array.from(element.options).map(option => ({
                            label: option.innerText.trim(),
                            value: option.value,
                            selected: option.selected,
                            disabled: option.disabled,
                        }));
                    }
                    return item;
                })"""
            )
            visible_text = page.locator("body").inner_text()
            return {
                "url": page.url,
                "title": page.title(),
                "visible_text": visible_text[:6000],
                "buttons": [item for item in controls if item["kind"] == "buttons"],
                "links": [item for item in controls if item["kind"] == "links"],
                "inputs": [item for item in controls if item["kind"] == "inputs"],
                "selects": [item for item in controls if item["kind"] == "selects"],
                "other_controls": [
                    item for item in controls if item["kind"] == "other_controls"
                ],
            }
        except PlaywrightError as error:
            raise BrowserManagerError(f"Could not observe the current page: {error}") from error

    def interaction_layer(self):
        """Build the reusable interaction layer for this CDP-connected page."""
        from agent.browser_interactions import BrowserInteractionLayer

        return BrowserInteractionLayer(self._require_page(), self.observe_page)

    def close(self) -> None:
        """Disconnect Playwright without closing Chrome, its context, or tabs."""
        if self.playwright is not None:
            try:
                self.playwright.stop()
            except PlaywrightError:
                pass
            finally:
                self.playwright = None
                self.browser = None
                self.context = None
                self.page = None

    def _verify_dedicated_profile(self) -> None:
        """Reject endpoints that are not using this project's agent profile."""
        if self.browser is None:
            raise BrowserManagerError("Chrome connection is not available.")
        session = None
        try:
            session = self.browser.new_browser_cdp_session()
            response = session.send("Browser.getBrowserCommandLine")
            arguments = response.get("arguments", [])
        except PlaywrightError as error:
            raise BrowserManagerError(
                "Could not verify Chrome's profile directory. Start the dedicated "
                "automation Chrome with --enable-automation and the documented "
                "--user-data-dir value."
            ) from error
        finally:
            if session is not None:
                try:
                    session.detach()
                except PlaywrightError:
                    pass

        profile_argument = next(
            (argument for argument in arguments if argument.startswith("--user-data-dir=")),
            None,
        )
        if profile_argument is None:
            raise BrowserManagerError(
                "Chrome did not report a --user-data-dir. Refusing to use an "
                "unverified browser profile."
            )

        connected_profile = Path(profile_argument.split("=", 1)[1]).resolve()
        expected_profile = self.user_data_dir.resolve()
        if os.path.normcase(str(connected_profile)) != os.path.normcase(str(expected_profile)):
            raise BrowserManagerError(
                "The CDP endpoint is using a different Chrome profile. Refusing to "
                f"connect; start automation Chrome with '{expected_profile}'."
            )

    @staticmethod
    def _origin(url: str) -> str:
        parts = urlsplit(url)
        return f"{parts.scheme.lower()}://{parts.netloc.lower()}" if parts.scheme else ""

    def _require_page(self) -> Page:
        if self.page is None:
            raise BrowserManagerError("Browser page is not available. Call start() first.")
        return self.page
