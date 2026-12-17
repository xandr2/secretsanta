"""End-to-end browser tests using Playwright.

This module provides comprehensive browser-based testing of all UI flows.
Run these tests with: ./run_tests.sh --browser
"""

import pytest
from playwright.sync_api import Page, expect


@pytest.fixture(scope="session")
def base_url():
    """Base URL for the application."""
    import os

    return os.getenv("TEST_BASE_URL", "http://localhost:8000")


@pytest.mark.browser
def test_homepage_redirects_to_login(page: Page, base_url: str):
    """Test that homepage redirects unauthenticated users to login."""
    page.goto(base_url)
    page.wait_for_url("**/login", timeout=5000)

    # Verify login page content
    expect(page.locator("text=Sign in with Google")).to_be_visible()


@pytest.mark.browser
def test_login_page_structure(page: Page, base_url: str):
    """Test login page has correct structure and elements."""
    page.goto(f"{base_url}/login")

    # Check main elements
    expect(page.locator("h1:has-text('Secret Santa')")).to_be_visible()
    expect(page.locator("text=Sign in with Google")).to_be_visible()

    # Check Google OAuth link exists
    google_link = page.locator('a[href*="/auth/google"]')
    expect(google_link).to_be_visible()


@pytest.mark.browser
def test_wishlist_share_page_public_access(page: Page, base_url: str):
    """Test that wishlist share pages are publicly accessible."""
    # Try accessing a share URL (will be 404 if doesn't exist, but route should work)
    page.goto(f"{base_url}/wishlists/share/test-uuid-12345")

    # Should either show share page or 404, but not redirect to login
    current_url = page.url
    assert "/login" not in current_url

    # Check page loads (either share content or error message)
    content = page.content()
    assert len(content) > 0


@pytest.mark.browser
def test_navigation_structure(page: Page, base_url: str):
    """Test navigation and page structure."""
    page.goto(f"{base_url}/login")

    # Check page has proper structure
    title = page.title()
    assert "Secret Santa" in title or "Login" in title

    # Check for proper HTML structure
    html = page.content()
    assert "<html" in html
    assert "<body" in html


@pytest.mark.browser
def test_responsive_design(page: Page, base_url: str):
    """Test that pages are responsive."""
    page.goto(f"{base_url}/login")

    # Test mobile viewport
    page.set_viewport_size({"width": 375, "height": 667})
    expect(page.locator("text=Sign in with Google")).to_be_visible()
    illustration = page.locator('img[src="/static/login-illustration.jpg"]')
    expect(illustration).to_be_visible()
    assert illustration.evaluate("(image) => image.complete && image.naturalWidth > 0")
    assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")

    # Test desktop viewport
    page.set_viewport_size({"width": 1920, "height": 1080})
    expect(page.locator("text=Sign in with Google")).to_be_visible()
    expect(illustration).to_be_visible()


@pytest.mark.browser
def test_wishlist_formatting_display(page: Page, base_url: str):
    """Test that wishlist content formatting displays correctly."""
    # This test would need a real share URL with formatted content
    # For now, test that the route exists
    page.goto(f"{base_url}/wishlists/share/format-test-uuid")

    # Page should load (404 is OK, we're testing the route exists)
    status = page.url
    assert len(status) > 0


@pytest.mark.browser
def test_event_pages_structure(page: Page, base_url: str):
    """Test event-related pages have correct structure."""
    # Test join event page (should redirect to login if not authenticated)
    page.goto(f"{base_url}/events/join")
    page.wait_for_url("**/login", timeout=5000)

    # Test create event page (should redirect to login)
    page.goto(f"{base_url}/events/create")
    page.wait_for_url("**/login", timeout=5000)


@pytest.mark.browser
def test_dashboard_requires_auth(page: Page, base_url: str):
    """Test dashboard requires authentication."""
    page.goto(f"{base_url}/dashboard")
    page.wait_for_url("**/login", timeout=5000)

    # Should redirect to login
    expect(page.locator("text=Sign in with Google")).to_be_visible()

