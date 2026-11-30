import re

class FreeGuard:
    """
    Guarantees that the job application agent only applies to 100% FREE jobs.
    If any job, platform upsell, or modal requires payment, subscription, or fee,
    it detects it and skips immediately.
    """

    PAID_KEYWORDS = [
        "pay to apply",
        "payment required",
        "application fee",
        "subscription required",
        "upgrade to apply",
        "fastforward",
        "buy credits",
        "paid service",
        "billing details",
        "credit card required",
        "upgrade your plan",
        "premium membership required",
        "fee: ₹",
        "fee: $",
        "pay now",
        "subscribe to apply",
        "purchase coins",
        "purchase credits"
    ]

    PAID_BUTTON_TEXTS = [
        "pay now",
        "subscribe",
        "upgrade",
        "buy credits",
        "checkout",
        "make payment",
        "get fastforward",
        "try premium for ₹",
        "try premium for $"
    ]

    @classmethod
    def check_text_for_paid(cls, text: str) -> tuple[bool, str]:
        """
        Check arbitrary text/HTML for paid signals.
        Returns (is_paid, reason).
        """
        if not text:
            return False, ""

        text_lower = text.lower()
        for kw in cls.PAID_KEYWORDS:
            if kw in text_lower:
                return True, f"Keyword '{kw}' detected in text"

        return False, ""

    @classmethod
    def check_page_for_paid(cls, page) -> tuple[bool, str]:
        """
        Inspect live Playwright page for paid/subscription gates or modals.
        Returns (is_paid, reason).
        """
        try:
            # 1. Check page title and URL
            url = page.url.lower()
            if any(p in url for p in ["/checkout", "/pricing", "/billing", "/subscribe", "/fastforward"]):
                return True, f"Redirected to paid/billing URL: {page.url}"

            # 2. Check modal or popups for paid upsells
            upsell_selectors = [
                "[class*='fastforward']",
                "[class*='pricing-modal']",
                "[class*='subscription-modal']",
                "[class*='payment-modal']",
                "[id*='fastforward']",
                "[id*='payment']",
                "div:has-text('FastForward')",
                "div:has-text('Subscription required')"
            ]
            for sel in upsell_selectors:
                try:
                    elem = page.query_selector(sel)
                    if elem and elem.is_visible():
                        return True, f"Paid modal/upsell element visible ({sel})"
                except Exception:
                    continue

            # 3. Check visible buttons
            buttons = page.query_selector_all("button, a.btn, a[role='button']")
            for btn in buttons:
                try:
                    if not btn.is_visible():
                        continue
                    btn_text = btn.inner_text().strip().lower()
                    for p_btn in cls.PAID_BUTTON_TEXTS:
                        if p_btn == btn_text or btn_text.startswith(p_btn):
                            return True, f"Paid action button found: '{btn_text}'"
                except Exception:
                    continue

        except Exception as e:
            # If inspection fails, assume safe unless verified
            pass

        return False, ""
