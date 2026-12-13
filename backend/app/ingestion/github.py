from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from xml.etree import ElementTree

import httpx

from app.ingestion.base import (
    USER_AGENT,
    AdapterError,
    BaseSourceAdapter,
    RawItem,
    compute_content_hash,
)
from app.ingestion.configs import GithubConfig
from app.ingestion.rss import RssAdapter
from app.ingestion.text import (
    clean_excerpt,
    clean_title,
    normalize_published_at,
    sanitize_http_url,
)

logger = logging.getLogger("techatlas.ingestion.github")

GITHUB_API_URL = "https://api.github.com"
GITHUB_RELEASES_ATOM_URL = "https://github.com/{repo}/releases.atom"
REPO_EVENT_LIMIT = 50
TOPIC_REPO_LIMIT = 10
SINCE_WINDOW = timedelta(days=7)

_API_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}
_ATOM_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/atom+xml",
}


class GithubAdapter(BaseSourceAdapter):
    adapter_type = "GITHUB_TOPIC"

    async def fetch(
        self,
        *,
        endpoint_or_query: str,
        adapter_config: dict,
        limit: int | None = None,
    ) -> list[RawItem]:
        config = GithubConfig.model_validate(adapter_config or {})
        target = endpoint_or_query.strip()
        if not target:
            raise AdapterError("GitHub 仓库或 Topic 不能为空。")

        try:
            async with asyncio.timeout(self._timeout_sec):
                async with httpx.AsyncClient(
                    timeout=self._timeout_sec,
                    follow_redirects=True,
                    headers=_ATOM_HEADERS,
                ) as client:
                    if config.kind == "repo":
                        items = await self._fetch_repo(
                            client, target, config
                        )
                    else:
                        items = await self._fetch_topic_events(
                            client, target
                        )
        except TimeoutError as exc:
            raise AdapterError(
                "GitHub 抓取超过适配器超时上限，请稍后重试。"
            ) from exc
        if limit is not None:
            items = items[:limit]
        return items

    async def _fetch_repo(
        self,
        client: httpx.AsyncClient,
        repo: str,
        config: GithubConfig,
    ) -> list[RawItem]:
        items: list[RawItem] = []
        for event in config.events:
            if event == "release":
                items.extend(
                    await self._fetch_releases(
                        client, repo, missing_ok=False
                    )
                )
            elif event == "commit":
                items.extend(await self._fetch_commits(client, repo))
            else:
                items.extend(await self._fetch_issues(client, repo))
        return items

    async def _fetch_topic_events(
        self,
        client: httpx.AsyncClient,
        topic: str,
    ) -> list[RawItem]:
        response = await self._request_json(
            client,
            f"{GITHUB_API_URL}/search/repositories",
            params={
                "q": f"topic:{topic}",
                "sort": "updated",
                "order": "desc",
                "per_page": TOPIC_REPO_LIMIT,
            },
            label="GitHub Topic 检索",
        )
        repositories = (
            response.get("items") if isinstance(response, dict) else None
        )
        if not isinstance(repositories, list):
            raise AdapterError("GitHub Topic 检索返回数据结构异常。")

        items: list[RawItem] = []
        for repository in repositories[:TOPIC_REPO_LIMIT]:
            if not isinstance(repository, dict):
                continue
            full_name = repository.get("full_name")
            if not isinstance(full_name, str) or "/" not in full_name:
                continue
            releases = await self._fetch_releases(
                client, full_name, missing_ok=True
            )
            if releases:
                items.append(releases[0])
        return items

    async def _fetch_releases(
        self,
        client: httpx.AsyncClient,
        repo: str,
        *,
        missing_ok: bool,
    ) -> list[RawItem]:
        url = GITHUB_RELEASES_ATOM_URL.format(repo=repo)
        try:
            response = await client.get(url)
        except httpx.HTTPError as exc:
            if missing_ok:
                logger.warning(
                    "GitHub 仓库 %s 的 Release 抓取失败：%s",
                    repo,
                    exc.__class__.__name__,
                )
                return []
            raise AdapterError(
                f"GitHub Release 请求失败：{exc.__class__.__name__}"
            ) from exc

        if response.status_code == 404:
            if missing_ok:
                return []
            raise AdapterError("GitHub 仓库不存在或不是公开仓库。")
        if response.status_code >= 400:
            message = (
                f"GitHub Release 返回 HTTP {response.status_code}。"
            )
            if missing_ok:
                logger.warning("%s（%s）", message, repo)
                return []
            raise AdapterError(message)

        try:
            root = ElementTree.fromstring(response.content)
        except ElementTree.ParseError as exc:
            message = "GitHub Release 返回内容不是有效的 Atom XML。"
            if missing_ok:
                logger.warning("%s（%s）", message, repo)
                return []
            raise AdapterError(message) from exc

        if root.tag.rsplit("}", 1)[-1] != "feed":
            message = "GitHub Release 返回内容不是有效的 Atom Feed。"
            if missing_ok:
                logger.warning("%s（%s）", message, repo)
                return []
            raise AdapterError(message)

        entries = [
            entry
            for entry in root.iter()
            if entry.tag.rsplit("}", 1)[-1] == "entry"
        ]
        return RssAdapter._parse_atom_entries(entries)[
            :REPO_EVENT_LIMIT
        ]

    async def _fetch_commits(
        self,
        client: httpx.AsyncClient,
        repo: str,
    ) -> list[RawItem]:
        response = await self._request_json(
            client,
            f"{GITHUB_API_URL}/repos/{repo}/commits",
            params={
                "since": _since_iso(),
                "per_page": REPO_EVENT_LIMIT,
            },
            label="GitHub Commits",
            empty_on_409=True,
        )
        if not isinstance(response, list):
            raise AdapterError("GitHub Commits 返回数据结构异常。")

        items: list[RawItem] = []
        for commit in response[:REPO_EVENT_LIMIT]:
            if not isinstance(commit, dict):
                continue
            details = commit.get("commit")
            if not isinstance(details, dict):
                continue
            message = _text(details.get("message"))
            title = clean_title(message.strip().splitlines()[0]) if (
                message.strip()
            ) else ""
            excerpt = clean_excerpt(message)
            if not title:
                title = excerpt[:120]
            if not title and not excerpt:
                continue
            author = details.get("author")
            published = (
                normalize_published_at(_text(author.get("date")))
                if isinstance(author, dict)
                else None
            )
            sha = _text(commit.get("sha")).strip() or None
            items.append(
                RawItem(
                    title=title,
                    raw_excerpt=excerpt,
                    raw_content_hash=compute_content_hash(title, excerpt),
                    external_id=sha,
                    url=sanitize_http_url(_text(commit.get("html_url"))),
                    published_at=published,
                )
            )
        return items

    async def _fetch_issues(
        self,
        client: httpx.AsyncClient,
        repo: str,
    ) -> list[RawItem]:
        response = await self._request_json(
            client,
            f"{GITHUB_API_URL}/repos/{repo}/issues",
            params={
                "state": "all",
                "since": _since_iso(),
                "sort": "updated",
                "direction": "desc",
                "per_page": REPO_EVENT_LIMIT,
            },
            label="GitHub Issues",
        )
        if not isinstance(response, list):
            raise AdapterError("GitHub Issues 返回数据结构异常。")

        items: list[RawItem] = []
        for issue in response[:REPO_EVENT_LIMIT]:
            if not isinstance(issue, dict):
                continue
            if "pull_request" in issue:
                continue
            title = clean_title(_text(issue.get("title")))
            excerpt = clean_excerpt(_text(issue.get("body")))
            if not title:
                title = excerpt[:120]
            if not title and not excerpt:
                continue
            number = issue.get("number")
            external_id = (
                f"{repo}#issue-{number}"
                if isinstance(number, int)
                else None
            )
            items.append(
                RawItem(
                    title=title,
                    raw_excerpt=excerpt,
                    raw_content_hash=compute_content_hash(title, excerpt),
                    external_id=external_id,
                    url=sanitize_http_url(_text(issue.get("html_url"))),
                    published_at=normalize_published_at(
                        _text(issue.get("updated_at"))
                    ),
                )
            )
        return items

    async def _request_json(
        self,
        client: httpx.AsyncClient,
        url: str,
        *,
        params: dict,
        label: str,
        empty_on_409: bool = False,
    ) -> Any:
        try:
            response = await client.get(
                url, params=params, headers=_API_HEADERS
            )
        except httpx.HTTPError as exc:
            raise AdapterError(
                f"{label}请求失败：{exc.__class__.__name__}"
            ) from exc

        if response.status_code == 409 and empty_on_409:
            return []
        if response.status_code in (403, 429):
            remaining = response.headers.get("x-ratelimit-remaining")
            if response.status_code == 429 or remaining == "0":
                raise AdapterError(
                    f"{label}触发 GitHub 公共 API 速率限制，"
                    "请稍后重试。"
                )
            raise AdapterError(
                f"{label}被拒绝或触发速率限制"
                f"（HTTP {response.status_code}），"
                "请稍后重试并确认仓库公开可访问。"
            )
        if response.status_code == 404:
            raise AdapterError("GitHub 仓库不存在或不是公开仓库。")
        if response.status_code >= 400:
            raise AdapterError(
                f"{label}返回 HTTP {response.status_code}。"
            )
        try:
            return response.json()
        except ValueError as exc:
            raise AdapterError(
                f"{label}返回内容不是有效 JSON。"
            ) from exc


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _since_iso() -> str:
    since = datetime.now(UTC) - SINCE_WINDOW
    return since.isoformat().replace("+00:00", "Z")
