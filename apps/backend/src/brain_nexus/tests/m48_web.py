"""An invented web for the company research (Mission 48). Not a test module: sites that answer from memory; no request leaves the machine."""

from __future__ import annotations

from brain_nexus.connectors import egress as eg

OWN, RIVAL, REG = "harbour-school.example.com", "riverbank.example.com", "authority.example.org"


def page(title: str, day: str | None, *paras: str, head: str = "", links: str = "") -> str:
    meta = f'<meta property="article:published_time" content="{day}">' if day else ""
    return (f'<html lang="en"><head><title>{title}</title>{meta}{head}</head><body><nav>Home Menu</nav><article><h1>{title}</h1>'
            + "".join(f"<p>{p}</p>" for p in paras) + f"</article>{links}<footer>Contact us</footer></body></html>")


def site(host: str, pages: dict[str, str], *, robots: str = "", sitemap: dict[str, str | None] | None = None) -> dict[str, tuple[int, str, bytes]]:
    out = {f"https://{host}{p}": (200, "text/html", b.encode()) for p, b in pages.items()}
    listed = pages if sitemap is None else sitemap
    rows = "".join(f"<url><loc>https://{host}{p}</loc>" + (f"<lastmod>{sitemap[p]}</lastmod>" if sitemap and sitemap[p] else "") + "</url>" for p in listed)
    out[f"https://{host}/robots.txt"] = (200, "text/plain", f"User-agent: *\n{robots}\nSitemap: https://{host}/sitemap.xml\n".encode())
    out[f"https://{host}/sitemap.xml"] = (200, "application/xml", f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{rows}</urlset>'.encode())
    return out


class Web:
    """``pages``: address -> (status, kind, body). Every request is kept; an unchanged page answers 304 when it is asked so."""

    def __init__(self, *parts: dict[str, tuple[int, str, bytes]]):
        self.pages = {k: v for p in parts for k, v in p.items()}
        self.asked: list[str] = []
        self.headers: list[dict[str, str]] = []
        self.fail: dict[str, Exception | tuple[int, str, bytes]] = {}

    def request(self, *, host: str, path: str, headers, **_kw):
        url = f"https://{host}{path}"
        self.asked.append(url)
        self.headers.append(dict(headers))
        if (bad := self.fail.get(host)) is not None:
            if isinstance(bad, Exception):
                raise bad
            return eg.RawResponse(bad[0], {"content-type": bad[1], "retry-after": "120"}, bad[2])
        status, kind, body = self.pages.get(url, (404, "text/html", b"<html><body>nothing here</body></html>"))
        tag = f'"{abs(hash(body))}"'
        if status == 200 and headers.get("If-None-Match") == tag:
            return eg.RawResponse(304, {"etag": tag}, b"")
        return eg.RawResponse(status, {"content-type": kind, "etag": tag}, body)

    def way(self) -> eg.EgressFetcher:
        return eg.EgressFetcher({}, transport=self, resolver=lambda _h, _p: ["93.184.216.34"], enabled=True)


def harbour() -> dict[str, tuple[int, str, bytes]]:
    """The company: nine years of news, one page without a day, one older than every range, one page that robots.txt closes."""
    news = {f"/news/{y}/03/04/story-{y}.html": page(f"Harbour School in {y}", f"{y}-03-04T09:00:00Z",
                                                  f"Harbour School launched its course number {y - 2010} on 4 March {y} for people who learn about risk.",
                                                  f"Revenue of Harbour School grew {y - 2005}% in {y}, the school said.") for y in range(2017, 2027)}
    return site(OWN, {"/": page("Harbour School", None, "Harbour School teaches people about risk since 2010, at the harbour and online.",
                                links=f'<a href="https://{REG}/">Example Conduct Authority</a><a href="https://{RIVAL}/">Riverbank Academy</a><a href="https://nothing.example.net/">other</a>',
                                head='<link rel="alternate" type="application/rss+xml" title="News of the school" href="/feed.xml">'),
                      **news, "/about.html": page("About us", None, "Harbour School appointed Dana Example as its chief executive to lead the school."),
                      "/private/plan.html": page("Plan", "2020-01-01", "Harbour School plans something nobody may read here at all.")}, robots="Disallow: /private/")


def riverbank() -> dict[str, tuple[int, str, bytes]]:
    return site(RIVAL, {"/": page("Riverbank Academy", None, "Riverbank Academy is a school for traders in the old town."),
                        "/press/deal.html": page("Riverbank buys Blue Dock", "2021-06-14", "Riverbank Academy acquired Blue Dock Media in June 2021 for USD 2.5 million."),
                        "/press/growth.html": page("Riverbank grows", "2022-02-01", "Revenue of Harbour School grew 12% in 2021, says Riverbank Academy."),
                        "/press/copy.html": page("Copied", "2023-02-01", "Riverbank Academy acquired Blue Dock Media in June 2021 for USD 2.5 million.")})
