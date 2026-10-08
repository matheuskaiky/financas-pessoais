"""After saving an entry the real /entries page scrolls to the new row and pulses it.

The page is rendered by the app (a long month, so there is something to scroll), saved next to the
harnesses with its assets pointing at the repository's static folder, and opened in headless
Chromium/Edge at ``#entry-<id>``: the check runs inside the real page, with its real stylesheets
(sticky panel, scroll containers) and scripts.
"""

import datetime as dt
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_web import add_expense, setup_accounts

from browser import ROOT, browser_command, run_harness
from financas.container import Container

PROBE = """
<pre id="out">running</pre>
<script>
window.addEventListener("load", () => {
  const results = [];
  const check = (name, got, want) => results.push(
    (got === want ? "PASS " : "FAIL ") + name + (got === want ? "" : " :: " + JSON.stringify(got)));
  const row = document.getElementById(location.hash.slice(1));
  check("the row exists", Boolean(row), true);
  setTimeout(() => {
    const box = row.getBoundingClientRect();
    check("the page scrolled", window.scrollY > 200, true);
    check("the row is inside the viewport", box.top >= 0 && box.bottom <= window.innerHeight, true);
    check("the row is pulsing", row.classList.contains("row-highlight"), true);
    const animation = getComputedStyle(row).animationName;
    check("and the pulse animates", animation.includes("highlight-fade"), true);
    const failed = results.filter((r) => r.startsWith("FAIL")).length;
    document.getElementById("out").textContent = results.join("\\n") + "\\nDONE " + failed;
  }, 900);
});
</script>
"""


@pytest.mark.skipif(browser_command() is None, reason="no headless Chromium/Edge installed")
@pytest.mark.parametrize(
    ("size", "return_query", "days_ago"),
    [
        ("1280,800", "", 1),  # desktop: the sticky quick panel beside the feed
        ("820,900", "", 1),  # narrow: one column, the panel is a sheet
        ("1280,800", "month=all&year={year}", 1),  # the year view, with its month dividers
        ("1280,800", "", 0),  # saved on a day that already has 70 rows
    ],
)
def test_a_new_entry_is_scrolled_into_view_and_highlighted_in_the_real_page(
    client: TestClient, container: Container, size: str, return_query: str, days_ago: int
) -> None:
    checking, _ = setup_accounts(client, container)
    today = dt.date.today()
    for n in range(70):  # a long month: the new row lands far from the top
        add_expense(client, checking, description=f"Item {n:02d}", date=today.isoformat())
    saved = client.post(
        "/entries",
        data={
            "kind": "expense",
            "date": (today - dt.timedelta(days=days_ago)).isoformat(),
            "amount": "9,99",
            "description": "Recém criado",
            "account_id": checking,
            "return_query": return_query.format(year=today.year),
        },
    )
    location = saved.headers["location"]
    fragment = location.split("#")[1]
    html = client.get(location.split("#")[0]).text
    assert f'id="{fragment}"' in html
    html = html.replace('"/static/', '"/src/financas/interfaces/web/static/')
    html = html.replace("</body>", PROBE + "</body>")
    page = Path(ROOT / "tests" / "js" / "_landing_page.html")
    page.write_text(html, encoding="utf-8")
    try:
        report = run_harness(f"tests/js/_landing_page.html#{fragment}", f"--window-size={size}")
    finally:
        page.unlink(missing_ok=True)
    failures = [line for line in report.splitlines() if line.startswith("FAIL")]
    assert not failures and re.search(r"DONE 0", report), report
