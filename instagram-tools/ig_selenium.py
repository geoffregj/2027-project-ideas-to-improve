#!/usr/bin/env python3
"""
ig_selenium.py — Instagram automation via real Chrome browser (Selenium)
Replaces the raw `requests` private-API calls from the Termux build.

WHY SELENIUM ON DESKTOP:
  Instagram's private API (the endpoints the old script hit directly with
  `requests`) is heavily fingerprinted and easy to get flagged/rate-limited
  from a script that never renders a page. A real Chrome instance driven by
  Selenium looks like an actual logged-in browser session — same cookies,
  same JS execution, same network fingerprint a human has — so it's far
  more durable on a PC where there's no need to fake a mobile user-agent.

CAVEAT (be honest with yourself about this):
  Instagram's DOM uses obfuscated class names that rotate. This module
  prefers aria-label / role / svg-title selectors because those are the
  most stable ones IG has, but they WILL occasionally break when IG ships
  a redesign. Run with SELENIUM_DEBUG=1 to dump a screenshot + page source
  snippet to ~/cortana_debug/ whenever a selector lookup fails, so you can
  patch it fast instead of guessing blind.

Install:
    pip install selenium --break-system-packages
    sudo apt install chromium-chromedriver     # or match your Chrome version
"""

import os
import readline  # noqa: F401 — see ig_manager.py for why
import json
import re
import time
import random
from datetime import datetime, timedelta
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    TimeoutException, NoSuchElementException, ElementClickInterceptedException,
    StaleElementReferenceException,
)

try:
    import requests as _requests
except ImportError:
    _requests = None

HOME = os.path.expanduser("~")
COOKIE_FILE = os.path.join(HOME, "ig_cookies.json")
DEBUG_DIR = os.path.join(HOME, "cortana_debug")
DEBUG = os.environ.get("SELENIUM_DEBUG", "0") == "1"
ID_CACHE_FILE = os.path.join(HOME, "python", "id_cache.json")

IG_BASE = "https://www.instagram.com"

R="\033[0m"; DIM="\033[2m"
GRN="\033[92m"; RED="\033[91m"; YLW="\033[93m"; CYN="\033[96m"

# Headers for the private API calls used ONLY for the unfollow-by-id step
# (see unfollow_batch). Ported from hunter15.py. We deliberately do NOT use
# raw requests for login or browsing — only for this one POST, riding on
# cookies from an already-authenticated, already-rendering browser session,
# to keep the fingerprint risk this module was built to avoid as low as
# possible while still being reliable.
_API_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Linux; Android 11; Pixel 5) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "X-IG-App-ID": "936619743392459",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": "https://www.instagram.com/",
    "Origin": "https://www.instagram.com",
}


# ══════════════════════════════════════════════════════════
# DRIVER SETUP
# ══════════════════════════════════════════════════════════
# --- IG BROWSER PATCH v4 ---
def _binary_location():
    """Pick the browser binary. IG_BROWSER=brave|chrome|chromium|/path overrides
    auto-detect (Chrome, then Brave, then Chromium). Checks PATH plus the usual
    deb / snap / flatpak / /opt locations."""
    import shutil
    named = {
        "chrome": ("google-chrome", "google-chrome-stable", "chrome",
                   "/opt/google/chrome/chrome"),
        "brave": ("brave-browser", "brave", "brave-browser-stable",
                  "/opt/brave.com/brave/brave-browser", "/opt/brave.com/brave/brave",
                  "/snap/bin/brave",
                  "/var/lib/flatpak/exports/bin/com.brave.Browser"),
        "chromium": ("chromium", "chromium-browser", "/snap/bin/chromium",
                     "/var/lib/flatpak/exports/bin/org.chromium.Chromium"),
    }

    def _first(cands):
        for c in cands:
            p = c if os.path.isabs(c) else shutil.which(c)
            if p and os.path.exists(p):
                return p
        return None

    want = (os.environ.get("IG_BROWSER") or "").strip()
    if want:
        if os.path.isfile(want):
            return want
        p = _first(named.get(want.lower(), ()))
        if p:
            return p
        print(f" IG_BROWSER={want!r} not found — falling back to auto-detect.")
    for key in ("chrome", "brave", "chromium"):
        p = _first(named[key])
        if p:
            return p
    return None


def _common_chrome_args(opts):
    """Flags that avoid the usual Linux launch failures."""
    for a in ("--no-first-run", "--no-default-browser-check",
              "--disable-dev-shm-usage"):
        opts.add_argument(a)


def _launch_chrome(opts):
    """Start a Chromium-family driver. Order: Selenium Manager (matches the
    driver to the browser binary) -> chromedriver on PATH -> webdriver-manager.
    Prints the real error from each step plus a likely cause."""
    import shutil
    from selenium.webdriver.chrome.service import Service
    print(f" {DIM}browser: {getattr(opts, 'binary_location', None) or '(selenium default)'}{R}")
    errs = []
    try:
        return webdriver.Chrome(options=opts)
    except Exception as e:
        errs.append(("Selenium Manager", e))
        print(f" {YLW}Selenium Manager launch failed: {str(e)[:500]}{R}")
    cd = shutil.which("chromedriver")
    if cd:
        try:
            print(f" {DIM}trying system chromedriver: {cd}{R}")
            return webdriver.Chrome(service=Service(cd), options=opts)
        except Exception as e:
            errs.append(("system chromedriver", e))
            print(f" {YLW}system chromedriver failed: {str(e)[:500]}{R}")
    try:
        from webdriver_manager.chrome import ChromeDriverManager
        return webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=opts)
    except Exception as e:
        errs.append(("webdriver-manager", e))
        print(f" {YLW}webdriver-manager fallback failed too: {str(e)[:500]}{R}")
    allmsg = " ".join(str(e) for _, e in errs).lower()
    if "devtoolsactiveport" in allmsg or "user data directory" in allmsg or "in use" in allmsg:
        print(f" {YLW}Hint: the profile is probably open in another window — close every "
              f"window using it (or `pkill -f ig_manager_profile`) and retry.{R}")
    elif "snap" in allmsg or "cannot find" in allmsg or "no such file" in allmsg:
        print(f" {YLW}Hint: set IG_BROWSER=/full/path/to/browser (snap/flatpak builds often "
              f"can't be driven; use the .deb/apt version).{R}")
    elif "unable to obtain" in allmsg or "connection" in allmsg or "resolve" in allmsg:
        print(f" {YLW}Hint: Selenium couldn't download a driver (offline/DNS). "
              f"Install chromedriver matching your browser and put it on PATH.{R}")
    elif "version" in allmsg:
        print(f" {YLW}Hint: driver/browser version mismatch — update the browser or the driver.{R}")
    raise errs[0][1]


def make_driver(headless=False):
    opts = Options()
    if headless:
        opts.add_argument("--headless=new")
    opts.add_argument("--start-maximized")
    opts.add_argument("--disable-notifications")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)
    _common_chrome_args(opts)

    binary = _binary_location()
    if binary:
        opts.binary_location = binary

    driver = _launch_chrome(opts)

    driver.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {"source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"},
    )
    return driver


def _debug_dump(driver, tag):
    if not DEBUG:
        return
    os.makedirs(DEBUG_DIR, exist_ok=True)
    ts = datetime.now().strftime("%H%M%S")
    try:
        driver.save_screenshot(os.path.join(DEBUG_DIR, f"{tag}_{ts}.png"))
        with open(os.path.join(DEBUG_DIR, f"{tag}_{ts}.html"), "w") as f:
            f.write(driver.page_source[:20000])
    except Exception:
        pass


def _dismiss_popups(driver):
    """Click away 'Save login info' / 'Turn on notifications' dialogs."""
    for label in ("Not Now", "Not now", "Cancel"):
        try:
            btn = WebDriverWait(driver, 3).until(
                EC.element_to_be_clickable((By.XPATH, f"//button[text()='{label}']"))
            )
            btn.click()
            time.sleep(1)
        except TimeoutException:
            pass


# ══════════════════════════════════════════════════════════
# LOGIN — cookie persistence so you don't 2FA every run
# ══════════════════════════════════════════════════════════
def load_cookies(driver):
    if not os.path.exists(COOKIE_FILE):
        return False
    driver.get(IG_BASE)
    time.sleep(2)
    with open(COOKIE_FILE) as f:
        cookies = json.load(f)
    for c in cookies:
        c.pop("sameSite", None)
        try:
            driver.add_cookie(c)
        except Exception:
            pass
    driver.get(f"{IG_BASE}/")
    time.sleep(2)
    return is_logged_in(driver)


def save_cookies(driver):
    with open(COOKIE_FILE, "w") as f:
        json.dump(driver.get_cookies(), f)
    os.chmod(COOKIE_FILE, 0o600)


def clean_username(raw):
    """Strip anything that isn't a valid Instagram username character.

    Terminal input can occasionally leak raw control/escape bytes into a
    typed string — e.g. pressing an arrow key sends ESC[A/B/C/D, and if the
    terminal isn't fully absorbing that into line-editing, those bytes ride
    along invisibly. .strip() only trims whitespace, so this catches the
    rest. Instagram usernames are letters, digits, periods, underscores
    only, max 30 chars.
    """
    import re
    return re.sub(r"[^A-Za-z0-9_.]", "", raw).strip(".")[:30].lower()


def is_logged_in(driver):
    try:
        driver.find_element(By.XPATH, "//a[@href='/direct/inbox/']")
        return True
    except NoSuchElementException:
        try:
            driver.find_element(By.XPATH, "//*[@aria-label='Home']")
            return True
        except NoSuchElementException:
            return False


def login(username=None, password=None, headless=False):
    """
    Returns a logged-in driver, or None on failure.
    Tries saved cookies first; falls back to interactive login (asks for
    2FA in the terminal same as the old version did).
    """
    driver = make_driver(headless=headless)
    if load_cookies(driver):
        print(" ✓ Restored Instagram session from cookies.")
        return driver

    if not username:
        username = input(" Instagram username: ").strip()
    if not password:
        password = __import__("getpass").getpass(" Instagram password: ")

    driver.get(f"{IG_BASE}/accounts/login/")
    wait = WebDriverWait(driver, 15)
    try:
        user_field = wait.until(EC.presence_of_element_located((By.NAME, "username")))
        pass_field = driver.find_element(By.NAME, "password")
        user_field.clear(); user_field.send_keys(username)
        pass_field.clear(); pass_field.send_keys(password)
        pass_field.send_keys(Keys.RETURN)
    except TimeoutException:
        _debug_dump(driver, "login_form_not_found")
        print(" Could not find login form — Instagram may have changed the page.")
        return None

    time.sleep(4)

    # 2FA prompt
    try:
        code_field = WebDriverWait(driver, 5).until(
            EC.presence_of_element_located((By.NAME, "verificationCode"))
        )
        code = input(" 2FA code: ").strip()
        code_field.send_keys(code)
        code_field.send_keys(Keys.RETURN)
        time.sleep(4)
    except TimeoutException:
        pass

    _dismiss_popups(driver)

    if is_logged_in(driver):
        save_cookies(driver)
        print(" ✓ Logged in and cookies saved.")
        return driver

    _debug_dump(driver, "login_failed")
    print(" Login failed — check credentials, or Instagram is showing a challenge.")
    print(" If a 'suspicious login' / captcha page opened, solve it manually")
    print(" in the browser window, then press Enter here to retry the check.")
    input(" Press Enter once resolved (or Ctrl+C to abort)... ")
    if is_logged_in(driver):
        save_cookies(driver)
        return driver
    return None


# ══════════════════════════════════════════════════════════
# SHARED — opening the followers/following dialog reliably
# ══════════════════════════════════════════════════════════
def _find_scrollable(driver, dialog_xpath="//div[@role='dialog']"):
    """Find the real scrollable list container inside the dialog via the
    DOM itself (scrollHeight > clientHeight) instead of guessing at an
    inline style string, which breaks the instant IG changes markup."""
    try:
        dialog = driver.find_element(By.XPATH, dialog_xpath)
    except NoSuchElementException:
        return None
    try:
        candidates = driver.execute_script(
            "return Array.from(arguments[0].querySelectorAll('*')).filter("
            "  el => el.scrollHeight > el.clientHeight + 20 && el.clientHeight > 100"
            ");",
            dialog,
        )
    except Exception:
        return None
    return candidates[0] if candidates else None


def _find_stat_link(driver, username, what):
    """Try several selector strategies for the 'X following'/'X followers'
    stat, most-specific first — IG's own-profile stat elements aren't
    reliably plain <a href> across accounts/rollouts."""
    candidates = [
        (By.XPATH, f"//a[contains(@href,'/{username}/{what}/')]"),
        (By.XPATH, f"//*[@role='link'][contains(@href,'/{username}/{what}/')]"),
        (By.XPATH, f"//a[contains(@href,'/{what}/')]"),
        (By.XPATH, f"//header//*[contains(text(),'{what}')]/ancestor-or-self::*[@role='link' or self::a][1]"),
    ]
    for by, xpath in candidates:
        try:
            el = WebDriverWait(driver, 4).until(EC.presence_of_element_located((by, xpath)))
            return el
        except TimeoutException:
            continue
    return None


def open_profile_list_dialog(driver, username, what):
    """Open the followers/following modal for `username`. Tries a cold
    direct nav first (fast path); if IG doesn't actually render the modal
    from that (common — it's SPA-routed), falls back to loading the profile
    and clicking the real stat link, which triggers the client-side router.
    Returns True/False.
    """
    driver.get(f"{IG_BASE}/{username}/{what}/")
    _dismiss_popups(driver)
    try:
        WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.XPATH, "//div[@role='dialog']"))
        )
        return True
    except TimeoutException:
        pass

    # fallback: load profile like a human, click the stat link
    driver.get(f"{IG_BASE}/{username}/")
    _dismiss_popups(driver)
    time.sleep(1.5)
    link = _find_stat_link(driver, username, what)
    if link is None:
        _debug_dump(driver, f"{what}_dialog_missing")
        return False
    try:
        driver.execute_script("arguments[0].scrollIntoView({block:'center'});", link)
        time.sleep(0.3)
        driver.execute_script("arguments[0].click();", link)
        WebDriverWait(driver, 8).until(
            EC.presence_of_element_located((By.XPATH, "//div[@role='dialog']"))
        )
        return True
    except TimeoutException:
        _debug_dump(driver, f"{what}_dialog_missing")
        return False


# ══════════════════════════════════════════════════════════
# UNFOLLOW
# ══════════════════════════════════════════════════════════
def _api_session_from_driver(driver):
    """Build a requests.Session() authenticated with the same cookies the
    already-logged-in Selenium browser is using. Returns (session, user_id)
    or (None, None) if requests isn't installed or a required cookie is
    missing (falls back to DOM clicking in that case).

    Forwards the FULL cookie jar (not just sessionid/csrftoken/ds_user_id).
    Some endpoints — notably /accounts/current_user/ used for owner
    verification — are stricter than the friendship endpoints and will
    silently reject a session missing things like `mid`/`datr`/`rur`,
    which previously produced false "logged-in account doesn't match"
    warnings even when the session was genuinely correct."""
    if _requests is None:
        return None, None
    all_cookies = driver.get_cookies()
    cookie_map = {c["name"]: c["value"] for c in all_cookies}
    sessionid = cookie_map.get("sessionid")
    csrftoken = cookie_map.get("csrftoken")
    user_id = cookie_map.get("ds_user_id")
    if not (sessionid and csrftoken and user_id):
        return None, None
    s = _requests.Session()
    s.headers.update(_API_HEADERS)
    try:
        real_ua = driver.execute_script("return navigator.userAgent;")
        if real_ua:
            s.headers["User-Agent"] = real_ua
    except Exception:
        pass  # fall back to the hardcoded UA in _API_HEADERS if this ever fails
    s.headers["X-CSRFToken"] = csrftoken
    for c in all_cookies:
        try:
            s.cookies.set(c["name"], c["value"], domain=".instagram.com")
        except Exception:
            continue
    return s, user_id


def verify_api_session_owner(session):
    """Returns the authenticated account's own username (lowercased), or
    None if it can't be verified. The friendship-list-by-id endpoints below
    always operate on whoever owns the session's cookies — NOT on whatever
    username string gets passed in elsewhere — so anything using them for
    full-list analysis must confirm it's actually your own account first,
    or it'll silently hand back your own lists mislabeled as someone else's.

    2026-08-19: this consistently returns HTTP 400 with body
    {"message":"useragent mismatch","status":"fail"} for this account, even
    after forwarding the driver's real User-Agent above — ruling out the UA
    string itself as the cause. Leading theory: TLS/network-level
    fingerprinting (JA3/JA4-style) distinguishing Python's `requests` from
    real Chrome at the handshake level, independent of header content.
    Treated as a dead end for this endpoint specifically — not something
    more header changes are expected to fix."""
    try:
        r = session.get(f"{IG_BASE}/api/v1/accounts/current_user/?edit=true", timeout=10)
        if r.status_code == 200:
            return (r.json().get("user", {}).get("username") or "").lower()
        body_preview = r.text[:300].replace("\n", " ")
        print(f" {DIM}(owner-verify call returned HTTP {r.status_code} — "
              f"treating as unverified, not necessarily a real mismatch){R}")
        print(f" {DIM}(response body: {body_preview}){R}")
    except Exception as e:
        print(f" {DIM}(owner-verify call errored: {e} — treating as unverified){R}")
    return None


def fetch_full_friendship_list(session, user_id, kind):
    """Fetch your COMPLETE followers or following list via the private API
    (kind='following' or 'followers'), ~200 per page — the same endpoint
    family unfollow_batch already uses successfully, just without filtering
    to a target subset. Only valid for the account that owns `session` (see
    verify_api_session_owner). Returns a set of usernames, or None if the
    very first page fails outright (caller should fall back to DOM scroll)."""
    assert kind in ("following", "followers")
    usernames = set()
    next_page = None
    page = 1
    while True:
        url = f"{IG_BASE}/api/v1/friendships/{user_id}/{kind}/?count=200"
        if next_page:
            url += f"&max_id={next_page}"
        try:
            r = session.get(url, timeout=20)
        except Exception as e:
            print(f" ⚠ network error fetching {kind} page {page}: {e}")
            return usernames if usernames else None
        if r.status_code == 429:
            print(f" ⚠ rate limited fetching {kind} — waiting 60s...")
            time.sleep(60)
            continue
        if r.status_code != 200:
            print(f" ⚠ unexpected status {r.status_code} fetching {kind} page {page}")
            return usernames if usernames else None
        try:
            data = r.json()
            users = data.get("users", [])
        except Exception:
            return usernames if usernames else None
        for u in users:
            uname = (u.get("username") or "").lower()
            if uname:
                usernames.add(uname)
        print(f" {kind}: page {page} — {len(usernames)} so far")
        next_page = data.get("next_max_id")
        if not next_page or not users:
            break
        page += 1
        time.sleep(random.uniform(2, 4))  # polite pause between pages
    return usernames


def _fetch_following_ids(session, user_id, targets_set, cache_path=ID_CACHE_FILE):
    """Bulk-fetch numeric user IDs for accounts you follow, ~200 per page,
    instead of a per-target DOM search. Ported from hunter15.py. Caches to
    disk so repeat runs don't re-fetch people we already have an ID for."""
    cached = {}
    if os.path.exists(cache_path):
        try:
            cached = json.load(open(cache_path))
        except Exception:
            cached = {}
    already = {u: cached[u] for u in targets_set if u in cached}
    need = targets_set - set(already)
    if not need:
        print(f" All {len(already)} target IDs already cached.")
        return already

    id_map = dict(cached)
    next_page = None
    page = 1
    while True:
        url = f"{IG_BASE}/api/v1/friendships/{user_id}/following/?count=200"
        if next_page:
            url += f"&max_id={next_page}"
        try:
            r = session.get(url, timeout=20)
        except Exception as e:
            print(f" ⚠ network error fetching following page {page}: {e}")
            break
        if r.status_code == 429:
            print(" ⚠ rate limited fetching following list — waiting 60s...")
            time.sleep(60)
            continue
        if r.status_code != 200:
            print(f" ⚠ unexpected status {r.status_code} fetching following page {page} — "
                  f"falling back to DOM clicking for remaining accounts.")
            break
        try:
            data = r.json()
            users = data.get("users", [])
        except Exception:
            break
        for u in users:
            uname = (u.get("username") or "").lower()
            uid = str(u.get("pk") or u.get("id") or "")
            if uname and uid:
                id_map[uname] = uid
        print(f" page {page}: {len(users)} accounts scanned "
              f"({sum(1 for u in targets_set if u in id_map)}/{len(targets_set)} targets found so far)")
        json.dump(id_map, open(cache_path, "w"))
        next_page = data.get("next_max_id")
        if not next_page or not users:
            break
        page += 1
        time.sleep(random.uniform(3, 6))  # polite pause between pages

    return {u: id_map[u] for u in targets_set if u in id_map}


def _unfollow_by_id(session, user_id):
    """Returns (status, detail) — status is 'ok', 'rate_limited',
    'checkpoint', or 'error'; detail carries the raw response text on
    anything but 'ok', for logging/diagnosis instead of a bare label.

    'checkpoint' means Instagram returned HTTP 200 (or another success-
    shaped response) but the JSON body shows the unfollow didn't actually
    take — a soft block, not a per-account failure.

    2026-08-19: confirmed in practice that the destroy endpoint can also
    return a full HTML page (a login/checkpoint interstitial) instead of
    any JSON at all — that lands in 'error' here (r.json() throws), not
    'checkpoint', since there's no parseable body to inspect. Distinct
    from the JSON-shaped soft-block case above: this looks like the same
    systemic write-action rejection already confirmed on other endpoints
    this session (current_user, DM), not an account-specific checkpoint —
    which is why the caller treats 'error' as fallback-worthy (try a real
    browser click instead) while 'checkpoint' still means stop the batch.
    """
    try:
        r = session.post(
            f"{IG_BASE}/api/v1/friendships/destroy/{user_id}/",
            data={"user_id": user_id}, timeout=15,
        )
    except Exception as e:
        return "error", str(e)

    if r.status_code == 429:
        return "rate_limited", None
    if r.status_code == 403:
        return "checkpoint", r.text[:300]
    if r.status_code != 200:
        return "error", r.text[:300]

    try:
        data = r.json()
    except Exception:
        # Not valid JSON at all — e.g. a full HTML page. Real, distinct
        # failure mode, not the same as a JSON-shaped soft block.
        return "error", r.text[:300]

    if data.get("status") != "ok":
        detail = str(data)[:300]
        return ("checkpoint", detail) if "checkpoint" in str(data).lower() else ("error", detail)
    if data.get("friendship_status", {}).get("following") is True:
        return "checkpoint", str(data)[:300]
    return "ok", None


def _dom_unfollow_one(driver, username, dialog_xpath="//div[@role='dialog']"):
    """Shared click sequence for unfollowing one account through the real
    browser — used both by the per-target fallback in unfollow_batch's API
    path (when a destroy call fails) and by the original all-or-nothing
    DOM path below (when no API session could be built at all), so the
    click logic isn't duplicated in two places. Assumes the following
    dialog is already open on `driver`. Returns (status, detail):
    "ok" / "not_found" / "button_not_found" / "stale" / "blocked" / "error"

    The search box lookup is scoped to inside the open dialog
    specifically (`{dialog_xpath}//input[@placeholder='Search']`), not a
    bare `input[placeholder='Search']` — Instagram's own global left-nav
    search box has the same placeholder text, and a bare selector matches
    whichever one comes first in document order. Confirmed in practice:
    every target came back "not found" even for an account manually
    verified to still be followed, consistent with typing landing in the
    wrong search box entirely.
    """
    try:
        search_box = WebDriverWait(driver, 8).until(
            EC.presence_of_element_located(
                (By.XPATH, f"{dialog_xpath}//input[@placeholder='Search']")
            )
        )
        # .clear() often doesn't reset React-controlled inputs, leaving the
        # previous name's results on screen — select-all + backspace does.
        search_box.click()
        search_box.send_keys(Keys.CONTROL, "a")
        search_box.send_keys(Keys.BACKSPACE)
        time.sleep(0.3)
        search_box.send_keys(username)
        time.sleep(1.5)

        row_xpath = f"{dialog_xpath}//a[contains(@href, '/{username}/')]"
        try:
            row_link = WebDriverWait(driver, 6).until(
                EC.presence_of_element_located((By.XPATH, row_xpath))
            )
        except TimeoutException:
            return "not_found", None

        try:
            row_li = row_link.find_element(By.XPATH, "./ancestor::li[1]")
        except NoSuchElementException:
            row_li = row_link.find_element(By.XPATH, "./ancestor::div[.//button][1]")

        unfollow_btn = None
        for btn_xpath in (
            ".//button[text()='Following' or text()='Requested']",
            ".//button[contains(text(),'Following') or contains(text(),'Requested')]",
            ".//button",
        ):
            try:
                unfollow_btn = row_li.find_element(By.XPATH, btn_xpath)
                break
            except NoSuchElementException:
                continue

        if unfollow_btn is None:
            return "button_not_found", None

        unfollow_btn.click()
        time.sleep(1)
        confirm = WebDriverWait(driver, 5).until(
            EC.element_to_be_clickable((
                By.XPATH,
                "//button[text()='Unfollow' or contains(text(),'Unfollow')]",
            ))
        )
        confirm.click()
        return "ok", None
    except StaleElementReferenceException:
        return "stale", None
    except ElementClickInterceptedException:
        return "blocked", None
    except Exception as e:
        return "error", str(e)


def _js_click(driver, el):
    try:
        driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
        time.sleep(0.3)
        driver.execute_script("arguments[0].click();", el)
    except Exception:
        el.click()


_GONE_PHRASES = ("isn't available", "isn’t available", "sorry, this page")


def _wait_profile_or_gone(driver, timeout=12):
    """Poll until the profile header appears OR the 'page isn't available'
    text shows up, instead of always waiting the full timeout on dead
    accounts. Returns 'header' / 'gone' / 'login' / 'timeout'."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            if "/accounts/login" in driver.current_url:
                return "login"
            if driver.find_elements(By.XPATH, "//header"):
                return "header"
            body = driver.find_element(By.TAG_NAME, "body").text.lower()
            if any(p in body for p in _GONE_PHRASES):
                return "gone"
        except Exception:
            pass
        time.sleep(0.4)
    return "timeout"


def _unfollow_via_profile(driver, username):
    """Most reliable path: open instagram.com/<username>/, click the real
    'Following' (or 'Requested') button in the profile header, confirm
    'Unfollow', then CHECK the button flipped to 'Follow'. Needs no numeric
    ID, no API call and no search box, so none of those can make it miss.
    Returns (status, detail): 'ok' / 'already_unfollowed' /
    'page_unavailable' / 'button_not_found' / 'not_confirmed' / 'error'."""
    try:
        driver.get(f"{IG_BASE}/{username}/")
        _dismiss_popups(driver)
        seen = _wait_profile_or_gone(driver)
        if seen == "gone":
            return "page_unavailable", None
        if seen == "login":
            return "error", "redirected to the login page (session logged out?)"
        if seen == "timeout":
            body = ""
            try:
                body = driver.find_element(By.TAG_NAME, "body").text.lower()
            except Exception:
                pass
            if "isn't available" in body or "isn’t available" in body or "not found" in body:
                return "page_unavailable", None
            _debug_dump(driver, f"profile_header_missing_{username}")
            return "error", "profile header never loaded"
        time.sleep(1.5)

        def _btn(texts):
            # Not limited to <header>: in the narrow/mobile-style layout the
            # Following button sits outside it. Matches the button's own text
            # or text in a child element (the label is often a nested div
            # next to a chevron icon), and ignores anything inside a dialog.
            cond = " or ".join(
                f"normalize-space(.)='{t}' or .//*[normalize-space(text())='{t}']"
                for t in texts)
            xp = (f"//main//*[self::button or @role='button'][{cond}]"
                  f"[not(ancestor::div[@role='dialog'])]")
            for xpath in (xp, xp.replace("//main//", "//")):
                try:
                    return driver.find_element(By.XPATH, xpath)
                except NoSuchElementException:
                    continue
            return None

        follow_btn = _btn(("Following", "Requested"))
        if follow_btn is None:
            if _btn(("Follow", "Follow Back")) is not None:
                return "already_unfollowed", None
            _debug_dump(driver, f"profile_button_missing_{username}")
            return "button_not_found", None

        _js_click(driver, follow_btn)
        time.sleep(1)
        confirm = None
        for xp in (
            "//div[@role='dialog']//*[self::button or @role='button'][normalize-space(.)='Unfollow']",
            "//*[self::button or @role='button'][normalize-space(.)='Unfollow']",
            "//button[contains(text(),'Unfollow')]",
        ):
            try:
                confirm = WebDriverWait(driver, 5).until(
                    EC.presence_of_element_located((By.XPATH, xp)))
                break
            except TimeoutException:
                continue
        if confirm is None:
            _debug_dump(driver, f"profile_confirm_missing_{username}")
            return "button_not_found", "no Unfollow confirmation appeared"
        _js_click(driver, confirm)
        time.sleep(2.5)

        if _btn(("Follow", "Follow Back")) is not None:
            return "ok", None
        return "not_confirmed", "clicked Unfollow but the button never flipped to Follow"
    except Exception as e:
        return "error", str(e)


def _profile_fallback(driver, username, uid, log):
    """Run _unfollow_via_profile, print + log the result honestly.
    Returns 'done' / 'skipped' / 'error' for the caller's counters."""
    status, detail = _unfollow_via_profile(driver, username)
    entry = {"username": username, "timestamp": datetime.now().isoformat()}
    if uid:
        entry["uid"] = uid
    if status == "ok":
        print(f" ✔ @{username} (via profile page, verified)")
        entry.update(status="unfollowed", via="profile_page")
        outcome = "done"
    elif status == "already_unfollowed":
        print(f" ⚠ @{username} — profile shows 'Follow', so you're not following them")
        entry["status"] = "already_not_following"
        outcome = "skipped"
    elif status == "page_unavailable":
        print(f" ⚠ @{username} — profile page unavailable (deleted/renamed/blocked you)")
        entry["status"] = "page_unavailable"
        outcome = "skipped"
    else:
        print(f" ✗ @{username} — profile method failed: {status} {detail or ''}")
        entry.update(status="error", detail=f"{status}: {detail}")
        outcome = "error"
    log.append(entry)
    return outcome



def _save_deferred(path, items):
    try:
        if items:
            json.dump(items, open(path, "w"), indent=2)
        elif os.path.exists(path):
            os.remove(path)
    except Exception:
        pass


def _run_deferred(driver, deferred, log, log_path, deferred_path, budget=None):
    """Second pass: accounts the fast methods (API / search box) couldn't
    handle get opened one by one and unfollowed from their own profile page.
    Runs only after the whole first pass is finished."""
    done = skipped = errors = 0
    remaining = []
    total = len(deferred)
    for n, item in enumerate(deferred, 1):
        if budget is not None and done >= budget:
            print(f" {YLW}Daily unfollow cap reached — {len(deferred) - n + 1} account(s) "
                  f"left in the queue; they resume next run.{R}")
            remaining.extend(deferred[n - 1:])
            break
        print(f" {DIM}[profile pass {n}/{total}]{R}")
        outcome = _profile_fallback(driver, item["username"], item.get("uid"), log)
        if outcome == "done":
            done += 1
        elif outcome == "skipped":
            skipped += 1
        else:
            errors += 1
            remaining.append(item)
        json.dump(log, open(log_path, "w"), indent=2)
        _save_deferred(deferred_path, remaining + deferred[n:])
        time.sleep(random.uniform(25, 55) if outcome == "done" else random.uniform(3, 6))
    _save_deferred(deferred_path, remaining)
    return done, skipped, errors



DONE_STATUSES = {"unfollowed", "already_not_following", "page_unavailable",
                 "not_in_following"}
# Safety cap on SUCCESSFUL unfollows per rolling 24h. Instagram throttles bulk
# unfollowing, and getting an action-block is worse than finishing tomorrow.
# When hit, the run stops cleanly and the queue resumes next time. 0 = no cap.
# (200 is a cautious guess — Instagram doesn't publish exact limits.)
DAILY_UNFOLLOW_CAP = 200
# The search box is never switched off for ordinary misses (a miss is cheap,
# ~8s). This only trips if it misses this many times IN A ROW on accounts
# that ARE in your following list — that means the selector broke, not that
# the accounts are gone.
SEARCH_BREAKAGE_LIMIT = 12
API_ERROR_LIMIT = 2   # consecutive API 'error' results before we stop using it

# The API destroy call is rejected outright on some accounts. When it fails
# API_ERROR_LIMIT times it's remembered here and skipped on later runs, so
# it doesn't waste calls at the start of every run. It is retried
# automatically after API_RECHECK_DAYS, or immediately if you delete the
# state file or run with IG_FORCE_API=1.
API_STATE_FILE = os.path.join(HOME, ".ig_manager_api_state.json")
API_RECHECK_DAYS = 14

# Targets that aren't in your following list (no numeric ID). Default False:
# they get a quick profile-page check at the very end (cheap — dead pages are
# detected in ~2s), which is safe if the ID fetch ever came back incomplete.
# True = trust the list and skip them outright, logged as 'not_in_following'.
SKIP_NO_ID_ACCOUNTS = False


def _api_skip_reason():
    """Date string if the API is being skipped because it failed recently,
    else None."""
    if os.environ.get("IG_FORCE_API") == "1":
        return None
    try:
        when = json.load(open(API_STATE_FILE)).get("destroy_failed_on")
        age = (datetime.now() - datetime.fromisoformat(when)).days
    except Exception:
        return None
    return when[:10] if age < API_RECHECK_DAYS else None


def _api_mark_failed(detail):
    try:
        json.dump({"destroy_failed_on": datetime.now().isoformat(),
                   "detail": (detail or "")[:200]}, open(API_STATE_FILE, "w"))
    except Exception:
        pass


def _api_mark_ok():
    try:
        if os.path.exists(API_STATE_FILE):
            os.remove(API_STATE_FILE)
    except Exception:
        pass


def _unfollowed_last_24h(log):
    cutoff = datetime.now() - timedelta(hours=24)
    n = 0
    for e in log:
        if isinstance(e, dict) and e.get("status") == "unfollowed":
            try:
                if datetime.fromisoformat(e["timestamp"]) >= cutoff:
                    n += 1
            except Exception:
                pass
    return n


def _finished_usernames(log):
    return {(e.get("username") or "").lower() for e in log
            if isinstance(e, dict) and e.get("status") in DONE_STATUSES}


def pending_targets(targets, log_path="unfollow_log.json"):
    """Normalize (strip @/junk, lowercase), de-duplicate, and drop anyone the
    log already shows as unfollowed — so re-running after a partial batch
    doesn't redo finished accounts or waste batch slots on them."""
    finished = set()
    if os.path.exists(log_path):
        try:
            finished = _finished_usernames(json.load(open(log_path)))
        except Exception:
            pass
    seen, out = set(), []
    for t in targets:
        u = clean_username(t)
        if u and u not in seen and u not in finished:
            seen.add(u)
            out.append(u)
    return out


def _load_deferred(path):
    """Queue left behind by an interrupted run, so it resumes instead of
    being silently forgotten."""
    try:
        data = json.load(open(path))
    except Exception:
        return []
    out = []
    for d in data if isinstance(data, list) else []:
        u = clean_username((d or {}).get("username", ""))
        if u:
            out.append({"username": u, "uid": d.get("uid")})
    return out


def _ensure_following_dialog(driver, my_username):
    """True if the Following dialog is open (re-opening it if it closed)."""
    if driver.find_elements(By.XPATH, "//div[@role='dialog']"):
        return True
    if open_profile_list_dialog(driver, my_username, "following"):
        time.sleep(2)
        return True
    return False


def unfollow_batch(driver, my_username, targets, max_batch=20, log_path="unfollow_log.json"):
    """
    Three-stage unfollow, fastest method first:

      1. API destroy-by-id — skipped automatically if it failed on this
         account recently (see API_STATE_FILE).
      2. Following-dialog search box — tried for EVERY target that is in your
         following list, and not switched off by ordinary misses.
      3. Anything those couldn't handle is saved to unfollow_deferred.json and,
         after the whole first pass, unfollowed from its own profile page
         (button flip verified). Targets with no ID go last in that queue.

    A 'checkpoint' (soft block) stops everything.
    Returns (done, skipped, errors).
    """
    log = []
    if os.path.exists(log_path):
        try:
            log = json.load(open(log_path))
        except Exception:
            log = []

    if not my_username:
        print(" No username given — can't open a following list for nobody.")
        return 0, 0, len(targets)

    def log_add(**kw):
        log.append({**kw, "timestamp": datetime.now().isoformat()})
        json.dump(log, open(log_path, "w"), indent=2)

    deferred_path = os.path.join(os.path.dirname(os.path.abspath(log_path)),
                                  "unfollow_deferred.json")
    finished = _finished_usernames(log)
    deferred = [d for d in _load_deferred(deferred_path) if d["username"] not in finished]
    resumed = {d["username"] for d in deferred}
    if deferred:
        print(f" {YLW}Resuming {len(deferred)} queued account(s) from an earlier run "
              f"(they'll be handled in the profile-page pass).{R}")

    batch = [u for u in pending_targets(targets, log_path)[:max_batch] if u not in resumed]
    if not batch and not deferred:
        print(" Nothing to do — every target is already unfollowed per the log.")
        return 0, 0, 0

    def defer(username, uid, why):
        deferred.append({"username": username, "uid": uid})
        log_add(username=username, uid=uid, status="deferred", reason=why)
        _save_deferred(deferred_path, deferred)

    # ── Set up the fast paths ───────────────────────────────────────────
    session, user_id = _api_session_from_driver(driver)
    have_session = session is not None
    api_on = have_session
    if api_on:
        skip_since = _api_skip_reason()
        if skip_since:
            api_on = False
            print(f" {DIM}API unfollow skipped — it failed on this account on {skip_since} "
                  f"(retries after {API_RECHECK_DAYS} days; IG_FORCE_API=1 or deleting "
                  f"{API_STATE_FILE} forces a retry).{R}")
        else:
            print(" Trying API-based unfollow first (reusing your browser's login cookies)...")
    else:
        print(" No API session (requests missing or a cookie missing) — "
              "using the search box, then profile pages.")

    id_map = {}
    if have_session and batch:
        id_map = _fetch_following_ids(session, user_id, set(batch))
    # If the ID fetch returned nothing at all, we can't tell "gone" from
    # "fetch failed" — so don't treat missing IDs as meaningful in that case.
    ids_trusted = bool(id_map)
    if have_session and batch:
        if ids_trusted:
            missing = [u for u in batch if u not in id_map]
            print(f" {DIM}ID lookup: {len(id_map)}/{len(batch)} targets are in your Following list; "
                  f"{len(missing)} aren't (usually pending requests or already gone) and "
                  f"go straight to the profile pass.{R}")
        else:
            print(f" {YLW}ID lookup returned nothing (the call failed or was blocked), so I can't tell "
                  f"followed accounts from pending requests. Every target will be tried in the "
                  f"Following search box first; pending requests will show 'not_found' there "
                  f"and be handled on their profile pages afterwards.{R}")

    done = skipped = errors = 0
    already_today = _unfollowed_last_24h(log)
    budget = max(0, DAILY_UNFOLLOW_CAP - already_today) if DAILY_UNFOLLOW_CAP else None
    if budget is not None:
        print(f" {DIM}Daily cap: {already_today} unfollowed in the last 24h, "
              f"{budget} more allowed this run (DAILY_UNFOLLOW_CAP={DAILY_UNFOLLOW_CAP}).{R}")
    api_errors = miss_streak = dialog_fails = 0
    box_on = True
    blocked = False
    no_id = []
    total = len(batch)

    for n, username in enumerate(batch, 1):
        if budget is not None and done >= budget:
            print(f" {YLW}Daily unfollow cap reached ({DAILY_UNFOLLOW_CAP}/24h) — stopping here "
                  f"to protect the account. Re-run later; the rest resume.{R}")
            break
        uid = id_map.get(username)

        # Not in your following list: don't waste a search on it.
        if ids_trusted and not uid:
            no_id.append(username)
            continue

        # ── Step 1: API ─────────────────────────────────────────────────
        if api_on and uid:
            result, detail = _unfollow_by_id(session, uid)
            if result == "ok":
                print(f" ✔ [{n}/{total}] @{username} (API)")
                done += 1
                api_errors = 0
                _api_mark_ok()
                log_add(username=username, uid=uid, status="unfollowed", via="api")
                time.sleep(random.uniform(25, 55))
                continue
            if result == "rate_limited":
                print(f" ⚠ @{username} — rate limited, backing off 90s (queued for the profile pass)")
                time.sleep(90)
                defer(username, uid, "rate_limited")
                continue
            if result == "checkpoint":
                print(f" 🛑 @{username} — Instagram accepted the request but the unfollow"
                      f" didn't actually take. This is a soft block on the session.")
                log_add(username=username, uid=uid, status="silent_block", detail=detail)
                print(" 🛑 Stopping batch — continuing would just log more fake 'successes'."
                      " Log into instagram.com in a real browser,")
                print("    clear any checkpoint/challenge prompt, then re-run.")
                blocked = True
                break
            api_errors += 1
            if api_errors >= API_ERROR_LIMIT:
                api_on = False
                _api_mark_failed(detail)
                print(f" {YLW}API failed {api_errors}x in a row — switching it off for the "
                      f"rest of this batch (and remembering it for later runs).{R}")
            else:
                print(f" {DIM}@{username} — API unfollow failed, trying the search box{R}")

        # ── Step 2: search box in the Following dialog ──────────────────
        why = "search_box_disabled"
        if box_on:
            if _ensure_following_dialog(driver, my_username):
                dom_status, _detail = _dom_unfollow_one(driver, username)
                if dom_status == "ok":
                    print(f" ✔ [{n}/{total}] @{username} (search box)")
                    done += 1
                    miss_streak = 0
                    log_add(username=username, uid=uid, status="unfollowed", via="search_box")
                    time.sleep(random.uniform(25, 55))
                    continue
                why = dom_status
                # Only count misses on accounts we KNOW are followed — for
                # those a miss means the search box itself is broken.
                if uid:
                    miss_streak += 1
                    if miss_streak >= SEARCH_BREAKAGE_LIMIT:
                        box_on = False
                        print(f" {YLW}Search box missed {miss_streak}x in a row on accounts that "
                              f"ARE in your list — it's likely broken. Sending the rest "
                              f"straight to the profile pass.{R}")
            else:
                dialog_fails += 1
                why = "no_dialog"
                if dialog_fails >= 2:
                    box_on = False
                    print(f" {YLW}Could not open the Following list twice — skipping the "
                          f"search box for the rest of this batch.{R}")

        # ── Step 3: queue for the profile-page pass (runs at the end) ───
        print(f" ↷ [{n}/{total}] @{username} — queued for the profile pass ({why})")
        defer(username, uid, why)
        time.sleep(random.uniform(1, 2))

    # Targets that weren't in the following list go to the very end.
    if no_id and not blocked:
        if SKIP_NO_ID_ACCOUNTS:
            for u in no_id:
                log_add(username=u, status="not_in_following")
            skipped += len(no_id)
            print(f" {DIM}{len(no_id)} target(s) aren't in your following list — "
                  f"logged as already gone.{R}")
        else:
            for u in no_id:
                defer(u, None, "no_id")
            print(f" {DIM}{len(no_id)} target(s) aren't in your following list — queued for "
                  f"a quick profile check at the end.{R}")

    # ── Second pass: profile pages ──────────────────────────────────────
    if deferred and not blocked:
        print(f"\n First pass finished. Now going through {len(deferred)} queued "
              f"account(s) on their profile pages...\n")
        d, sk, e = _run_deferred(driver, deferred, log, log_path, deferred_path,
                                 budget=None if budget is None else budget - done)
        done += d; skipped += sk; errors += e
    elif deferred:
        print(f" {YLW}{len(deferred)} queued account(s) saved to {deferred_path} — "
              f"not processed because the batch was blocked. They resume next run.{R}")
    return done, skipped, errors


# ══════════════════════════════════════════════════════════
# DM AUTO-REPLY
# ══════════════════════════════════════════════════════════
_TIME_AGO_RE = re.compile(r"(\d+\s*[smhdw]|\bago\b)", re.IGNORECASE)

def _looks_like_note_bubble(el):
    """The broadest fallback selector (any button-role element with an
    avatar image) matches Instagram's Notes tray just as well as real
    conversation rows — both are clickable divs containing an <img>, and
    notes render first in the page, so the scan was locking onto them and
    never reaching real threads ('clicking it didn't navigate anywhere').
    Real inbox rows show a trailing time-ago suffix ('2h', '57m', '9h',
    '1d'); note bubbles just show a name or 'Your note'. Not a DOM
    property — a text heuristic based on what's actually visible."""
    try:
        text = el.text.strip()
    except Exception:
        return False
    return bool(text) and not _TIME_AGO_RE.search(text)


def _find_dm_rows(driver):
    """Instagram's inbox list doesn't reliably expose conversation rows as
    plain <a href="/direct/t/..."> — try several structural selectors,
    most specific first, and use whichever actually finds something."""
    for xpath in (
        "//a[contains(@href,'/direct/t/')]",
        "//div[@role='listbox']//div[@role='listitem']",
        "//div[@role='listitem']//div[@role='button']",
        "//div[@role='listitem']",
        "//div[@role='row']",
        "//div[@role='button'][.//img]",  # last resort — rows generally have an avatar
    ):
        try:
            els = driver.find_elements(By.XPATH, xpath)
        except Exception:
            continue
        if not els:
            continue
        # Only the broad last-resort selector is ambiguous with the notes
        # tray — the more specific ones above it don't match notes at all,
        # so only filter when we actually fell through to that one.
        if xpath == "//div[@role='button'][.//img]":
            filtered = [e for e in els if not _looks_like_note_bubble(e)]
            if filtered:
                return filtered, xpath + " (notes filtered out)"
            continue  # everything matched looked like a note — try nothing left, fall through
        return els, xpath
    return [], None


# --- IG DM PATCH v1 ---
import hashlib

DM_REPLY_DELAY = (4, 40)          # seconds to wait before replying (random)

# "send"    = reply automatically
# "confirm" = show each reply and ask before sending (single-run only)
# "draft"   = write replies to dm_drafts.json, send nothing
DM_MODE = "send"
DM_DRAFTS_PATH = "dm_drafts.json"

# Messages that need the real person, not the bot: people asking whether
# they're talking to a bot/AI/program, or asking for money. The bot never
# answers these.
# Set True to make the bot stay silent (and flag the thread for you) when
# someone asks whether they're talking to a bot/AI. Default False: the bot
# just answers, following the persona rule that it never claims to be human.
FLAG_BOT_QUESTIONS = False

_MONEY_RE = re.compile(
    r"\b((send|lend|borrow|loan)\s+(me\s+)?(some\s+)?(money|cash|mpesa|m-pesa)|"
    r"mpesa|m-pesa|till number|paybill)\b", re.IGNORECASE)

_BOT_Q_RE = re.compile(
    r"\b(bot|robot|chat\s?gpt|gpt|a\.?i\.?|artificial|program|script|automat\w*|"
    r"auto[- ]?repl\w*|machine|"
    r"(are|r)\s+(you|u|ya)\s+(even\s+)?(a\s+)?(human|real|person|alive)|"
    r"(is|this)\s+(this\s+)?(really|actually)\s+(you|u)|"
    r"who('?s| is)\s+(this|typing))\b", re.IGNORECASE)

# Replies the model must never send: claiming to be human, denying or
# half-confessing to being automated, or "caught me" style jokes about it.
_BAD_REPLY_RE = re.compile(
    r"(not a bot|no bot|i'?m (a )?(real )?(human|person)|just (a )?human)",
    re.IGNORECASE)


def _needs_human(text):
    if _MONEY_RE.search(text or ""):
        return True
    return FLAG_BOT_QUESTIONS and bool(_BOT_Q_RE.search(text or ""))


def _save_draft(sender, last_text, reply):
    try:
        data = json.load(open(DM_DRAFTS_PATH))
    except Exception:
        data = []
    data.append({"when": datetime.now().isoformat(timespec="seconds"),
                 "sender": sender, "they_said": last_text, "draft": reply})
    _save_json(DM_DRAFTS_PATH, data)

DM_TYPING_DELAY = (0.03, 0.09)    # seconds between keystrokes
DM_HISTORY_BUBBLES = 20           # how many recent bubbles to give the model
DM_THREAD_CACHE = "dm_threads.json"


def _norm_name(s):
    return (s or "").strip().lstrip("@").lower()


def _load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path) as f:
                return json.load(f)
        except Exception:
            pass
    return default


def _save_json(path, data):
    try:
        with open(path, "w") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


def _thread_sender(driver):
    try:
        return driver.title.split("•")[0].strip() or "unknown"
    except Exception:
        return "unknown"


# --- IG DM PATCH v2 ---
_HANDLE_RE = re.compile(r"^https?://(?:www\.)?instagram\.com/([A-Za-z0-9_.]{1,30})/?$")
_RESERVED_PATHS = {"direct", "explore", "reels", "reel", "p", "stories", "accounts",
                   "tv", "about", "legal", "web", "challenge"}


def _row_name(row):
    """First non-empty line of an inbox row = the contact's display name."""
    try:
        for line in row.text.split("\n"):
            line = line.strip()
            if line:
                return line
    except Exception:
        pass
    return None


def _thread_ids(driver, box, row_name=None):
    """(label, ids) for the open thread. ids = every normalized name we can
    prove belongs to it: the inbox-row display name, the page title if it's
    not the generic "Instagram", and the @handle from the first profile link
    in the thread header (geometry-filtered to the conversation pane, above
    the reply box, so the left-nav "profile" link isn't picked up).
    UNTESTED on live markup — the debug line on a skip shows what it found."""
    ids, label = set(), None
    if row_name:
        ids.add(_norm_name(row_name))
        label = row_name
    title = _thread_sender(driver)
    if title.lower() not in ("unknown", "instagram"):
        ids.add(_norm_name(title))
        label = label or title
    if box is not None:
        try:
            bl, br, bt = driver.execute_script(
                "const q = arguments[0].getBoundingClientRect(); return [q.left, q.right, q.top];", box)
            anchors = driver.find_elements(By.XPATH, "//a[@href]")
            infos = driver.execute_script(
                "return arguments[0].map(a => {const q = a.getBoundingClientRect();"
                " return [a.href, q.left, q.right, q.top];});", anchors)
            for href, l, r, t in infos:
                m = _HANDLE_RE.match(href or "")
                if not m or m.group(1).lower() in _RESERVED_PATHS:
                    continue
                if l >= bl - 8 and r <= br + 8 and t < bt:
                    h = m.group(1).lower()
                    ids.add(h)
                    label = label or h
                    break
        except Exception:
            pass
    ids.discard("")
    return label or "unknown", ids


# --- IG DM PATCH v3 ---
DM_TABS = (None,)   # None = plain inbox = Primary only. General (your vault) is NEVER opened.


def _click_inbox_tab(driver, label):
    """Click the inbox tab named `label` (Primary / General / Requests).
    UNTESTED on live markup, so it tries three structural selectors."""
    for xp in (
        f"//*[@role='tab'][normalize-space(.)='{label}']",
        f"//*[@role='button' or @role='tab' or self::button or self::a][normalize-space(.)='{label}']",
        f"//span[normalize-space(text())='{label}']/ancestor::*[@role='tab' or @role='button' or self::button or self::a][1]",
    ):
        try:
            els = driver.find_elements(By.XPATH, xp)
        except Exception:
            continue
        for el in els:
            try:
                if el.is_displayed():
                    driver.execute_script("arguments[0].click();", el)
                    time.sleep(1.5)
                    return True
            except Exception:
                continue
    return False


def _open_inbox(driver, tab=None):
    """Load the inbox and switch to `tab` (None = leave whatever IG shows).
    Returns False if the tab couldn't be found."""
    driver.get(f"{IG_BASE}/direct/inbox/")
    _dismiss_popups(driver)
    if tab is None:
        return True
    time.sleep(1.5)
    if _click_inbox_tab(driver, tab):
        return True
    was_debug = DEBUG
    globals()["DEBUG"] = True
    _debug_dump(driver, f"inbox_tab_{tab}_missing")
    globals()["DEBUG"] = was_debug
    return False


def _find_reply_box(driver, timeout=4):
    for by, xpath in [
        (By.XPATH, "//textarea[@placeholder='Message...']"),
        (By.XPATH, "//textarea[contains(@placeholder,'Message')]"),
        (By.XPATH, "//div[@contenteditable='true'][contains(@aria-label,'Message')]"),
        (By.XPATH, "//div[@role='textbox'][@contenteditable='true']"),
    ]:
        try:
            return WebDriverWait(driver, timeout).until(
                EC.presence_of_element_located((by, xpath)))
        except TimeoutException:
            continue
    return None


def _read_thread(driver, box=None):
    """Last DM_HISTORY_BUBBLES bubbles as [{"role","content"}], oldest first.

    UNTESTED against live IG markup. When the reply box is known, its left/right
    edges are used as the bounds of the conversation pane: bubbles outside it
    (e.g. inbox-list previews that share div[@dir='auto']) are dropped, and a
    bubble counts as "yours" if it sits closer to the pane's right edge than
    its left edge. Without the box it falls back to the old left-position
    clustering."""
    bubbles = driver.find_elements(By.XPATH, "//div[@dir='auto']")
    texts, elems = [], []
    for b in bubbles[-(DM_HISTORY_BUBBLES * 3):]:
        try:
            t = b.text.strip()
        except StaleElementReferenceException:
            continue
        if t:
            texts.append(t)
            elems.append(b)
    if not elems:
        return []

    rects = driver.execute_script(
        "return arguments[0].map(el => {const q = el.getBoundingClientRect();"
        " return [q.left, q.right];});", elems)

    bounds = None
    if box is not None:
        try:
            bounds = driver.execute_script(
                "const q = arguments[0].getBoundingClientRect(); return [q.left, q.right];", box)
        except Exception:
            bounds = None

    if bounds:
        bl, br = bounds
        keep = [i for i, (rl, rr) in enumerate(rects) if rl >= bl - 8 and rr <= br + 8]
        if keep:
            texts = [texts[i] for i in keep]
            rects = [rects[i] for i in keep]
        texts = texts[-DM_HISTORY_BUBBLES:]
        rects = rects[-DM_HISTORY_BUBBLES:]
        return [{"role": "assistant" if (br - rr) < (rl - bl) else "user", "content": t}
                for t, (rl, rr) in zip(texts, rects)]

    texts = texts[-DM_HISTORY_BUBBLES:]
    lefts = [r[0] for r in rects][-DM_HISTORY_BUBBLES:]
    mid = (max(lefts) + min(lefts)) / 2
    return [{"role": "assistant" if l > mid else "user", "content": t}
            for t, l in zip(texts, lefts)]


def _split_pending(recent):
    """(prior, pending): pending = the unbroken run of their messages at the
    end of the thread (everything after your last bubble)."""
    i = len(recent)
    while i > 0 and recent[i - 1]["role"] != "assistant":
        i -= 1
    return recent[:i], recent[i:]


def _type_like_human(box, text, delay_range=None):
    delay_range = delay_range or DM_TYPING_DELAY
    box.click()
    for ch in text:
        if ch == "\n":
            box.send_keys(Keys.SHIFT, Keys.ENTER)   # plain Enter would send early
        else:
            box.send_keys(ch)
        time.sleep(random.uniform(*delay_range))
    box.send_keys(Keys.RETURN)


def _note_failure(state):
    state["fail"] += 1
    if state["fail"] >= 3:
        print(f" {YLW}Multiple failures — backing off {state['backoff']}s.{R}")
        time.sleep(state["backoff"])
        state["backoff"] = min(state["backoff"] * 2, 600)


def _handle_open_thread(driver, href, reply_fn, avoid_fn, log, log_path,
                         allow_set, cache, cache_path, state, row_name=None):
    """Thread `href` is already open in `driver`. Returns True if a reply was sent."""
    box = _find_reply_box(driver)
    sender, ids = _thread_ids(driver, box, row_name)
    if ids:
        for n in ids:
            cache[n] = href                    # every name/handle -> this thread URL
        _save_json(cache_path, cache)

    if allow_set is not None and not (ids & allow_set):
        print(f" {DIM}{sender}: not on the allow-list "
              f"(ids seen: {', '.join(sorted(ids)) or 'none'}) — skipping.{R}")
        return False

    if box is None:
        print(f" {RED}{sender}: couldn't find the reply box (tried 4 selectors).{R}")
        was_debug = DEBUG
        globals()["DEBUG"] = True
        _debug_dump(driver, "dm_box_missing")
        globals()["DEBUG"] = was_debug
        _note_failure(state)
        return False

    try:
        recent = _read_thread(driver, box)
    except Exception as e:
        print(f" {YLW}{href}: error reading bubbles: {e}{R}")
        return False

    prior, pending = _split_pending(recent)
    if not pending:
        print(f" {DIM}{sender}: last message is already yours — nothing new.{R}")
        return False

    last_text = "\n".join(p["content"] for p in pending)
    anchor = prior[-1]["content"] if prior else ""
    digest = hashlib.sha1((anchor + "\x00" + last_text).encode("utf-8", "replace")).hexdigest()[:16]
    key = f"{href}:{digest}"

    tag = f"{len(pending)} msgs" if len(pending) > 1 else "1 msg"
    print(f" {DIM}{sender} ({tag} pending): " + " | ".join(
        f"{'You' if h['role']=='assistant' else 'Them'}: {h['content'][:30]}"
        for h in recent[-6:]) + f"{R}")

    if key in log:
        print(f" {DIM}{sender}: already handled this — skipping.{R}")
        return False
    if avoid_fn(last_text):
        print(f" {DIM}{sender}: matched an avoided topic — skipping.{R}")
        log[key] = {"skipped": True}
        _save_json(log_path, log)
        return False

    if _needs_human(last_text):
        print(f" {YLW}\a⚑ {sender} needs YOU, not the bot (money request or bot question): "
              f"{last_text[:80]!r} — no reply sent.{R}")
        log[key] = {"status": "needs_you", "sender": sender, "message": last_text,
                    "at": datetime.now().isoformat(timespec="seconds")}
        _save_json(log_path, log)
        return False

    try:
        reply = reply_fn(f"IG DM from {sender}", last_text, prior)
    except Exception as e:
        print(f" {RED}{sender}: reply generation failed: {e}{R}")
        _note_failure(state)
        return False

    if not reply or reply.strip().upper() == "SKIP":
        print(f" {DIM}{sender}: model chose to skip — no reply sent.{R}")
        log[key] = {"status": "skipped_by_model"}
        _save_json(log_path, log)
        return False

    safe_reply = "".join(ch for ch in reply if ord(ch) <= 0xFFFF)
    if safe_reply != reply:
        print(f" {DIM}Stripped non-BMP characters (likely emoji) ChromeDriver can't type.{R}")
    if not safe_reply.strip():
        print(f" {YLW}{sender}: reply was emoji-only after stripping — skipping send.{R}")
        log[key] = {"status": "skipped_emoji_only"}
        _save_json(log_path, log)
        return False

    if _BAD_REPLY_RE.search(safe_reply):
        print(f" {YLW}{sender}: draft reply claimed or joked about being human/automated "
              f"— blocked, nothing sent: {safe_reply[:60]!r}{R}")
        log[key] = {"status": "blocked_reply", "sender": sender, "message": last_text,
                    "draft": safe_reply}
        _save_json(log_path, log)
        return False

    if DM_MODE == "draft":
        _save_draft(sender, last_text, safe_reply)
        print(f" {CYN}[draft] {sender}: {safe_reply[:70]}  → saved to {DM_DRAFTS_PATH}{R}")
        log[key] = {"status": "drafted", "sender": sender, "message": last_text,
                    "draft": safe_reply}
        _save_json(log_path, log)
        return False
    if DM_MODE == "confirm":
        print(f"\n {CYN}{sender} said:{R} {last_text[:200]}")
        print(f" {CYN}Draft reply:{R} {safe_reply}")
        ans = input(" Send? [y = send / n = skip / e = edit]: ").strip().lower()
        if ans == "e":
            edited = input(" Your version: ").strip()
            safe_reply = "".join(ch for ch in edited if ord(ch) <= 0xFFFF)
            ans = "y" if safe_reply else "n"
        if ans != "y":
            print(f" {DIM}{sender}: skipped by you.{R}")
            log[key] = {"status": "declined_by_user", "sender": sender}
            _save_json(log_path, log)
            return False

    # Human-ish pause BEFORE re-finding the box, so the element can't go stale.
    delay = random.uniform(*DM_REPLY_DELAY)
    print(f" {CYN}Replying to {sender} in {delay:.0f}s...{R}")
    time.sleep(delay)

    box = _find_reply_box(driver)
    if box is None:
        print(f" {RED}{sender}: reply box disappeared during the delay.{R}")
        _note_failure(state)
        return False

    try:
        _type_like_human(box, safe_reply)
    except Exception as e:
        # Deliberately NOT logged: a failed send should be retried next round,
        # not blacklisted like a message that was actually answered.
        print(f" {RED}{sender}: error sending reply: {e}{R}")
        _note_failure(state)
        return False

    print(f" {GRN}✔ Replied to {sender}: {safe_reply[:50]}{R}")
    log[key] = {"sender": sender, "message": last_text, "reply": safe_reply,
                "sent_at": datetime.now().isoformat(), "status": "sent"}
    _save_json(log_path, log)
    state["fail"] = 0
    state["backoff"] = 30
    time.sleep(random.uniform(3, 6))
    return True


def dm_check_and_reply(driver, reply_fn, avoid_fn, log_path="dm_log.json",
                        max_threads=15, safety_limit=200, allowed_senders=None,
                        thread_cache_path=DM_THREAD_CACHE):
    """
    reply_fn(context, message, history) -> str
        message = their whole trailing run of messages, newline-joined
        history = earlier bubbles ONLY (the pending run is not repeated in it)
    avoid_fn(text) -> bool

    Allow-list behaviour: sender names are matched against the conversation
    title IG shows (the DISPLAY NAME, not necessarily the @handle). Once a
    name has been seen, its thread URL is cached in dm_threads.json and later
    rounds open it directly. Inbox is only scanned while some allowed names
    are still unresolved (or when there is no allow-list).
    """
    allow_set = {_norm_name(s) for s in allowed_senders} if allowed_senders else None
    log = _load_json(log_path, {})
    cache = _load_json(thread_cache_path, {})
    state = {"fail": 0, "backoff": 30}
    args = (reply_fn, avoid_fn, log, log_path, allow_set, cache, thread_cache_path, state)
    replied = 0

    # ── Fast path: every allowed contact already has a cached thread URL ──
    if allow_set and all(n in cache for n in allow_set):
        for name in sorted(allow_set)[:max_threads]:
            url = cache[name]
            driver.get(url)
            _dismiss_popups(driver)
            try:
                WebDriverWait(driver, 10).until(
                    EC.presence_of_element_located((By.XPATH, "//div[@dir='auto']")))
            except TimeoutException:
                print(f" {YLW}{name}: cached thread didn't load — will rediscover next round.{R}")
                cache.pop(name, None)
                _save_json(thread_cache_path, cache)
                continue
            if driver.current_url.split("?")[0].rstrip("/") != url.split("?")[0].rstrip("/"):
                print(f" {YLW}{name}: cached URL now shows a different thread — "
                      f"dropping it, will rediscover next round.{R}")
                cache.pop(name, None)
                _save_json(thread_cache_path, cache)
                continue
            if _handle_open_thread(driver, url, *args):
                replied += 1
        print(f" {DIM}DM scan (cached threads) complete. Replied: {replied}.{R}")
        return replied

    # ── Discovery path: scan the default inbox (Primary only) ────────────
    seen_hrefs = set()

    def _scan_tab(tab):
        """Returns True if the tab opened (or tab is None)."""
        nonlocal replied
        label = tab or "inbox"
        if not _open_inbox(driver, tab):
            print(f" {DIM}[{label}] tab not found — skipping it "
                  f"(screenshot saved to ~/cortana_debug/).{R}")
            return False
        try:
            WebDriverWait(driver, 12).until(lambda d: _find_dm_rows(d)[0])
        except TimeoutException:
            print(f" {DIM}[{label}] no thread rows — empty, or the row selectors missed.{R}")
            return True
        rows, matched_selector = _find_dm_rows(driver)
        n_threads = min(len(rows), max_threads)
        print(f" {DIM}[{label}] {len(rows)} row(s) via `{matched_selector}` "
              f"(checking first {n_threads}).{R}")

        for i in range(n_threads):
            if len(seen_hrefs) >= safety_limit:
                break
            if not _open_inbox(driver, tab):
                break
            try:
                WebDriverWait(driver, 15).until(lambda d: len(_find_dm_rows(d)[0]) > i)
            except TimeoutException:
                driver.refresh()
                time.sleep(3)
                _dismiss_popups(driver)
                try:
                    WebDriverWait(driver, 15).until(lambda d: len(_find_dm_rows(d)[0]) > i)
                except TimeoutException:
                    print(f" {YLW}[{label}] row {i}: inbox still doesn't have that many "
                          f"rows after a reload — moving on.{R}")
                    break
            rows, _ = _find_dm_rows(driver)
            if i >= len(rows):
                break
            row = rows[i]
            row_name = _row_name(row)
            try:
                driver.execute_script("arguments[0].scrollIntoView({block:'center'});", row)
                time.sleep(0.2)
                driver.execute_script("arguments[0].click();", row)
            except Exception as e:
                print(f" {YLW}[{label}] row {i}: click failed ({e}) — skipping.{R}")
                continue
            try:
                WebDriverWait(driver, 8).until(
                    lambda d: d.current_url != f"{IG_BASE}/direct/inbox/")
            except TimeoutException:
                print(f" {YLW}[{label}] row {i}: clicking it didn't navigate anywhere — skipping.{R}")
                continue

            href = driver.current_url
            if href in seen_hrefs:
                continue                      # same thread already handled via the other tab
            seen_hrefs.add(href)
            _dismiss_popups(driver)
            try:
                WebDriverWait(driver, 8).until(
                    EC.presence_of_element_located((By.XPATH, "//div[@dir='auto']")))
            except TimeoutException:
                print(f" {YLW}{href}: no message bubbles rendered — skipping.{R}")
                continue

            if _handle_open_thread(driver, href, *args, row_name=row_name):
                replied += 1
        return True

    opened_any = False
    for tab in DM_TABS:
        if _scan_tab(tab):
            opened_any = True
    if not opened_any:
        print(f" {YLW}Neither tab could be clicked — scanning the plain inbox instead.{R}")
        _scan_tab(None)

    if allow_set:
        missing = [n for n in sorted(allow_set) if n not in cache]
        if missing:
            print(f" {YLW}No thread found yet for: {', '.join(missing)}.{R}")

    print(f" {DIM}DM scan complete. Replied: {replied}, scanned: {len(seen_hrefs)}.{R}")
    return replied


def dm_reply_loop(driver, reply_fn, avoid_fn, interval_seconds=60, allowed_senders=None,
                   log_path="dm_log.json", max_threads=15, pause_event=None, stop_event=None):
    """
    Repeatedly calls dm_check_and_reply every `interval_seconds`, until
    stop_event is set. Meant to be run on a background thread while the
    main thread (in ig_manager.py) listens for pause/resume/stop commands.

    pause_event: threading.Event — while set(), the loop skips scanning
                 and just sleeps in short ticks, so a pause takes effect
                 almost immediately instead of waiting out the full
                 interval. Safe to leave None to run un-pausable.
    stop_event:  threading.Event — once set(), the loop exits after the
                 current scan (or current pause) finishes.
    """
    import threading
    if pause_event is None:
        pause_event = threading.Event()
    if stop_event is None:
        stop_event = threading.Event()

    round_n = 0
    while not stop_event.is_set():
        if pause_event.is_set():
            print(f" {YLW}[paused] DM loop idle — waiting to resume...{R}")
            while pause_event.is_set() and not stop_event.is_set():
                time.sleep(1)
            continue

        round_n += 1
        who = f"anyone in {sorted(allowed_senders)}" if allowed_senders else "anyone"
        print(f" {CYN}── DM loop round {round_n} (replying to: {who}) ──{R}")
        try:
            n = dm_check_and_reply(driver, reply_fn, avoid_fn, log_path=log_path,
                                    max_threads=max_threads, allowed_senders=allowed_senders)
            print(f" {DIM}Round {round_n}: replied to {n} thread(s). "
                  f"Next check in {interval_seconds}s.{R}")
        except Exception as e:
            print(f" {RED}DM loop round {round_n} errored: {e} — continuing after backoff.{R}")

        # Sleep in 1s ticks (rather than one long time.sleep) so pause/stop
        # commands from the control thread take effect right away instead
        # of waiting out the full interval.
        slept = 0
        while slept < interval_seconds:
            if stop_event.is_set() or pause_event.is_set():
                break
            time.sleep(1)
            slept += 1

    print(f" {DIM}DM loop stopped after {round_n} round(s).{R}")
