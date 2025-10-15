#!/usr/bin/env python3
"""
Fannie Mae Website Scraper
A comprehensive web scraper for extracting data from Fannie Mae's website
with proper error handling, rate limiting, and database integration.
"""

import asyncio
import json
import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from urllib.parse import urljoin, urlparse
from typing import Dict, List, Optional, Set, Any
from dataclasses import dataclass
import os
import aiofiles  # type: ignore
import dateutil.parser  # type: ignore

import aiohttp
from email.utils import parsedate_to_datetime
import asyncpg  # type: ignore
from config_loader import get_database_url, load_config
from bs4 import BeautifulSoup

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[logging.FileHandler("scraper.log"), logging.StreamHandler()],
)
logger = logging.getLogger(__name__)


@dataclass
class ScrapingConfig:
    """Configuration class for the scraper"""

    base_url: str = "https://www.fanniemae.com"
    max_concurrent_requests: int = 5  # Reduced from 10 to be more conservative
    request_delay: float = 2.0  # Increased from 1.0 to 2.0 seconds
    timeout: int = 30
    max_retries: int = 3
    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
    respect_robots_txt: bool = True
    max_pages_per_session: int = 1000
    download_files: bool = True
    downloads_dir: str = "downloads"
    database_url: str = "postgresql://user:password@localhost:5432/fanniemae_scraper"


class FannieMaeScraper:
    """Main scraper class for Fannie Mae website"""

    def __init__(self, config: ScrapingConfig):
        self.config = config
        self.session: Optional[aiohttp.ClientSession] = None
        self.db_pool: Optional[asyncpg.Pool] = None
        self.scraped_urls: Set[str] = set()
        self.failed_urls: Set[str] = set()
        self.current_session_id: Optional[str] = None
        self.semaphore = asyncio.Semaphore(config.max_concurrent_requests)

        # Track 403 errors for exponential backoff
        self._last_403_url: Optional[str] = None

        # URLs that are known to return 403 or should be skipped
        self.problematic_url_patterns = [
            "/media/document/pdf/safety-and-emergency-preparedness",
            "/media/document/pdf/horizon-daas/",
            "/media/document/pdf/optimal-internet-speed",
            "/media/document/pdf/connect-desk-monitors",
            "/media/document/pdf/common-daas-performance-issues",
            "/media/document/pdf/daas-new-hire-guide",
            "/welcome-rtc",
            "/media/document/pdf/freespace-teams-app-guide-desktop",
            "/media/document/pdf/welcome-office-network",
            "/media/document/pdf/new-phone-same-number-different-carrier",
            "/media/document/pdf/hardware-and-os",
            "/media/document/pdf/ricoh-print-driver-and-plotter-printing",
            "/media/document/pdf/new-phone-different-number-same-carrier",
            "/media/document/pdf/new-phone-same-number-same-carrier",
            "/media/document/pdf/welcome-office-personal-devices",
            "/horizon-daas",
            "/media/document/pdf/welcome-office-conference-rooms",
            "/media/document/pdf/additional-set",
            "/media/document/pdf/mail-services-and-multifunction-devices",
            # URLs that redirect to external domains with DNS issues
            "/media/document/pdf/day-one-certainity-faqspdf",
        ]

        # External domains that are known to have connectivity issues
        self.problematic_external_domains = [
            "www.duvalidationcenter.com",
            "duvalidationcenter.com",
        ]

    def should_skip_url(self, url: str) -> bool:
        """Check if URL should be skipped based on known problematic patterns"""
        for pattern in self.problematic_url_patterns:
            if pattern in url:
                logger.info("Skipping known problematic URL: %s", url)
                return True

        # Check if URL points to a problematic external domain
        parsed_url = urlparse(url)
        if parsed_url.netloc in self.problematic_external_domains:
            logger.info("Skipping URL with problematic external domain: %s", url)
            return True

        return False

    async def __aenter__(self):
        """Async context manager entry"""
        await self.initialize()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit"""
        await self.cleanup()

    async def initialize(self):
        """Initialize the scraper"""
        # Create HTTP session with more realistic headers
        connector = aiohttp.TCPConnector(limit=100, limit_per_host=30)
        timeout = aiohttp.ClientTimeout(total=self.config.timeout)

        # More comprehensive headers to appear more like a real browser
        headers = {
            "User-Agent": self.config.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,image/apng,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate, br",
            "DNT": "1",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Cache-Control": "max-age=0",
        }

        self.session = aiohttp.ClientSession(
            connector=connector,
            timeout=timeout,
            headers=headers,
        )

        # Create database connection pool. If pool creation fails, make sure
        # to close the HTTP session to avoid leaving an unclosed client session.
        try:
            self.db_pool = await asyncpg.create_pool(
                self.config.database_url, min_size=5, max_size=20
            )
        except (asyncpg.PostgresError, ValueError, RuntimeError):
            # Ensure HTTP session is closed on failure to create DB pool
            if self.session and not self.session.closed:
                await self.session.close()
            raise

        # Start scraping session
        self.current_session_id = await self.start_scraping_session()

        logger.info("Scraper initialized successfully")

    async def cleanup(self):
        """Cleanup resources"""
        if self.session:
            await self.session.close()
        # End scraping session first (it needs the DB pool), then close the pool.
        if self.current_session_id:
            try:
                await self.end_scraping_session()
            except (asyncpg.PostgresError, RuntimeError):
                logger.exception("Failed to properly end scraping session")

        if self.db_pool:
            await self.db_pool.close()
        logger.info("Scraper cleanup completed")

    async def start_scraping_session(self) -> str:
        """Start a new scraping session"""
        if not self.db_pool:
            raise RuntimeError("Database pool not initialized")
        async with self.db_pool.acquire() as conn:
            session_id = await conn.fetchval(
                "INSERT INTO scraping_sessions (session_name, status) VALUES ($1, $2) RETURNING id",
                f"Scraping Session {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                "running",
            )
            return str(session_id)

    async def end_scraping_session(self):
        """End the current scraping session"""
        if not self.current_session_id:
            return

        if not self.db_pool:
            raise RuntimeError("Database pool not initialized")
        async with self.db_pool.acquire() as conn:
            await conn.execute(
                """UPDATE scraping_sessions 
                   SET end_time = $1, status = $2, total_pages = $3, 
                       successful_pages = $4, failed_pages = $5
                   WHERE id = $6""",
                datetime.now(),
                "completed",
                len(self.scraped_urls) + len(self.failed_urls),
                len(self.scraped_urls),
                len(self.failed_urls),
                self.current_session_id,
            )

    async def log_error(
        self,
        url: str,
        error_type: str,
        error_message: str,
        status_code: Optional[int] = None,
    ):
        """Log scraping error to database"""
        if not self.db_pool:
            raise RuntimeError("Database pool not initialized")
        async with self.db_pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO scraping_errors 
                   (session_id, url, error_type, error_message, http_status_code)
                   VALUES ($1, $2, $3, $4, $5)""",
                self.current_session_id,
                url,
                error_type,
                error_message,
                status_code,
            )

    async def fetch_sitemap_urls(self) -> List[str]:
        """Fetch all URLs from sitemap"""
        all_urls = []
        sitemap_files = []

        try:
            if not self.session:
                raise RuntimeError("HTTP session not initialized")

            # First, fetch the main sitemap index
            async with self.session.get(
                f"{self.config.base_url}/sitemap.xml"
            ) as response:
                if response.status == 200:
                    content = await response.text()
                    root = ET.fromstring(content)

                    # Handle sitemap index - collect sitemap files to process
                    for sitemap in root.findall(
                        ".//{http://www.sitemaps.org/schemas/sitemap/0.9}sitemap"
                    ):
                        loc = sitemap.find(
                            "{http://www.sitemaps.org/schemas/sitemap/0.9}loc"
                        )
                        if loc is not None:
                            sitemap_files.append(loc.text)

                    # Handle individual URLs in the main sitemap
                    for url in root.findall(
                        ".//{http://www.sitemaps.org/schemas/sitemap/0.9}url"
                    ):
                        loc = url.find(
                            "{http://www.sitemaps.org/schemas/sitemap/0.9}loc"
                        )
                        if loc is not None:
                            all_urls.append(loc.text)

        except (ET.ParseError, aiohttp.ClientError, asyncio.TimeoutError) as e:
            logger.error("Error fetching main sitemap: %s", e)
            await self.log_error(
                f"{self.config.base_url}/sitemap.xml", "sitemap_error", str(e)
            )

        # Now fetch URLs from each individual sitemap file
        for sitemap_url in sitemap_files:
            try:
                if not self.session:
                    continue
                async with self.session.get(str(sitemap_url)) as response:
                    if response.status == 200:
                        content = await response.text()
                        root = ET.fromstring(content)

                        # Extract URLs from this sitemap
                        for url in root.findall(
                            ".//{http://www.sitemaps.org/schemas/sitemap/0.9}url"
                        ):
                            loc = url.find(
                                "{http://www.sitemaps.org/schemas/sitemap/0.9}loc"
                            )
                            if loc is not None:
                                all_urls.append(loc.text)

                        logger.info(
                            "Fetched %d URLs from %s",
                            len(
                                [
                                    url
                                    for url in root.findall(
                                        ".//{http://www.sitemaps.org/schemas/sitemap/0.9}url"
                                    )
                                ]
                            ),
                            sitemap_url,
                        )
                    else:
                        logger.warning(
                            "Failed to fetch sitemap %s: HTTP %d",
                            sitemap_url,
                            response.status,
                        )

            except (ET.ParseError, aiohttp.ClientError, asyncio.TimeoutError) as e:
                logger.error("Error fetching sitemap %s: %s", sitemap_url, e)
                await self.log_error(str(sitemap_url), "sitemap_error", str(e))

        # Remove duplicates and return
        unique_urls = list(set(url for url in all_urls if url is not None))
        logger.info("Total unique URLs found: %d", len(unique_urls))
        return unique_urls

    async def fetch_page(self, url: str) -> Optional[Dict]:
        """Fetch a single page with retry logic and exponential backoff for 403 errors"""
        async with self.semaphore:
            for attempt in range(self.config.max_retries):
                try:
                    # Exponential backoff for 403 errors, regular delay for others
                    if attempt > 0:
                        if hasattr(self, "_last_403_url") and self._last_403_url == url:
                            # Exponential backoff for 403 errors: 2, 4, 8 seconds
                            delay = self.config.request_delay * (2**attempt)
                        else:
                            delay = self.config.request_delay
                        await asyncio.sleep(delay)

                    if not self.session:
                        raise RuntimeError("HTTP session not initialized")

                    # Add referer header for internal links to appear more natural
                    headers = {}
                    if url.startswith(self.config.base_url):
                        headers["Referer"] = self.config.base_url

                    async with self.session.get(
                        url, headers=headers, allow_redirects=True
                    ) as response:
                        # Check if this is a binary file
                        is_binary = self.is_downloadable_file(url)
                        if is_binary:
                            # For binary files, we don't need to decode as text
                            content = (
                                f"[Binary file - {self.get_file_type(url).upper()}]"
                            )
                        else:
                            # For HTML/text files, decode as text
                            try:
                                content = await response.text()
                            except UnicodeDecodeError:
                                # If text decoding fails, treat as binary
                                content = "[Binary file - Unknown]"

                        if response.status == 200:
                            # Reset 403 tracking on success
                            if hasattr(self, "_last_403_url"):
                                delattr(self, "_last_403_url")

                            last_modified_raw = response.headers.get("Last-Modified")
                            last_modified_dt = None
                            if last_modified_raw:
                                try:
                                    # parsedate_to_datetime returns timezone-aware datetime
                                    # Convert to timezone-naive for PostgreSQL TIMESTAMP column
                                    last_modified_dt = parsedate_to_datetime(
                                        last_modified_raw
                                    )
                                    if last_modified_dt.tzinfo is not None:
                                        # Convert to UTC and remove timezone info
                                        last_modified_dt = (
                                            last_modified_dt.astimezone().replace(
                                                tzinfo=None
                                            )
                                        )
                                except (ValueError, TypeError):
                                    last_modified_dt = None

                            return {
                                "url": url,
                                "content": content,
                                "status_code": response.status,
                                "headers": dict(response.headers),
                                "last_modified": last_modified_dt,
                            }
                        elif response.status == 403:
                            # Track 403 errors for exponential backoff
                            self._last_403_url = url
                            logger.warning(
                                "HTTP 403 for %s (attempt %d/%d)",
                                url,
                                attempt + 1,
                                self.config.max_retries,
                            )

                            # For 403 errors, don't retry immediately - wait longer
                            if attempt < self.config.max_retries - 1:
                                continue
                            else:
                                await self.log_error(
                                    url,
                                    "http_403_forbidden",
                                    f"HTTP 403 - Access forbidden after {self.config.max_retries} attempts",
                                    response.status,
                                )
                        else:
                            logger.warning("HTTP %d for %s", response.status, url)
                            if attempt == self.config.max_retries - 1:
                                await self.log_error(
                                    url,
                                    "http_error",
                                    f"HTTP {response.status}",
                                    response.status,
                                )

                except asyncio.TimeoutError:
                    logger.warning("Timeout for %s (attempt %d)", url, attempt + 1)
                    if attempt == self.config.max_retries - 1:
                        await self.log_error(url, "timeout_error", "Request timeout")

                except aiohttp.ClientConnectorError as e:
                    # Handle DNS resolution failures and connection errors
                    error_msg = str(e)
                    if (
                        "getaddrinfo failed" in error_msg
                        or "Name or service not known" in error_msg
                    ):
                        logger.warning(
                            "DNS resolution failed for %s: %s", url, error_msg
                        )
                        if attempt == self.config.max_retries - 1:
                            await self.log_error(
                                url,
                                "dns_resolution_error",
                                f"DNS resolution failed: {error_msg}",
                            )
                    else:
                        logger.warning("Connection error for %s: %s", url, error_msg)
                        if attempt == self.config.max_retries - 1:
                            await self.log_error(
                                url,
                                "connection_error",
                                f"Connection failed: {error_msg}",
                            )

                except (aiohttp.ClientError, asyncio.CancelledError) as e:
                    logger.error("Error fetching %s: %s", url, e)
                    if attempt == self.config.max_retries - 1:
                        await self.log_error(url, "fetch_error", str(e))

            return None

    def _is_xml_content(self, content: str, url: str) -> bool:  # noqa: ARG002
        """Check if content is XML based on URL and content analysis"""
        # Check URL patterns that typically contain XML
        xml_url_patterns = [
            "sitemap.xml",
            ".xml",
            "/sitemap/",
            "/feed/",
            "/rss/",
            "/atom/",
        ]

        # Check if URL contains XML indicators
        if any(pattern in url.lower() for pattern in xml_url_patterns):
            return True

        # Check content for XML declaration or root elements
        content_start = content.strip()[:500].lower()
        xml_indicators = [
            "<?xml",
            "<sitemap",
            "<rss",
            "<feed",
            "<urlset",
            "<sitemapindex",
        ]

        return any(indicator in content_start for indicator in xml_indicators)

    def is_downloadable_file(self, url: str) -> bool:
        """Check if URL points to a downloadable file"""
        file_extensions = [
            ".pdf",
            ".doc",
            ".docx",
            ".xls",
            ".xlsx",
            ".ppt",
            ".pptx",
            ".txt",
            ".csv",
        ]
        file_indicators = ["/pdf/", "/document/", "/media/document/"]
        url_lower = url.lower()

        # Check for file extensions
        if any(url_lower.endswith(ext) for ext in file_extensions):
            return True

        # Check for file type indicators in URL path
        if any(indicator in url_lower for indicator in file_indicators):
            return True

        return False

    def get_file_type(self, url: str) -> str:
        """Get file type from URL"""
        url_lower = url.lower()

        # Check file extensions first
        if url_lower.endswith(".pdf"):
            return "pdf"
        elif url_lower.endswith((".doc", ".docx")):
            return "document"
        elif url_lower.endswith((".xls", ".xlsx")):
            return "excel"
        elif url_lower.endswith((".ppt", ".pptx")):
            return "presentation"
        elif url_lower.endswith(".txt"):
            return "text"
        elif url_lower.endswith(".csv"):
            return "csv"

        # Check URL path indicators
        elif "/pdf/" in url_lower or url_lower.endswith("pdf"):
            return "pdf"
        elif "/document/" in url_lower or "/media/document/" in url_lower:
            return "document"
        else:
            return "other"

    def get_download_path(self, url: str, file_type: str) -> str:
        """Generate local download path for file"""
        filename = os.path.basename(urlparse(url).path)
        if not filename:
            filename = f"file_{hash(url) % 100000}.{file_type}"

        # Ensure unique filename
        base_name, ext = os.path.splitext(filename)
        counter = 1
        while os.path.exists(
            os.path.join(self.config.downloads_dir, file_type, filename)
        ):
            filename = f"{base_name}_{counter}{ext}"
            counter += 1

        return os.path.join(self.config.downloads_dir, file_type, filename)

    async def download_file(self, url: str) -> Optional[str]:
        """Download file and return local path"""
        if not self.config.download_files or not self.is_downloadable_file(url):
            return None

        file_type = self.get_file_type(url)
        local_path = self.get_download_path(url, file_type)

        # Create directory if it doesn't exist
        os.makedirs(os.path.dirname(local_path), exist_ok=True)

        try:
            if not self.session:
                return None
            async with self.session.get(url) as response:
                if response.status == 200:
                    async with aiofiles.open(local_path, "wb") as f:
                        async for chunk in response.content.iter_chunked(8192):
                            await f.write(chunk)
                    logger.info("Downloaded file: %s -> %s", url, local_path)
                    return local_path
                else:
                    logger.warning(
                        "Failed to download %s: HTTP %d", url, response.status
                    )
                    return None
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            logger.error("Error downloading %s: %s", url, e)
            return None

    def extract_useful_content(
        self, soup: BeautifulSoup, url: str
    ) -> str:  # noqa: ARG002
        """Extract useful content from HTML page, focusing on main content"""
        # Remove script and style elements
        for script in soup(["script", "style", "nav", "header", "footer", "aside"]):
            script.decompose()

        # Try to find main content areas
        content_selectors = [
            "main",
            ".main-content",
            ".content",
            ".article-content",
            ".post-content",
            ".entry-content",
            ".news-content",
            ".press-release",
            "article",
            ".article",
        ]

        main_content = None
        for selector in content_selectors:
            main_content = soup.select_one(selector)
            if main_content:
                break

        # If no main content found, use body
        if not main_content:
            main_content = soup.find("body")

        if not main_content:
            return ""

        # Extract text content
        text_content = main_content.get_text(separator="\n", strip=True)

        # Clean up the text
        lines = text_content.split("\n")
        cleaned_lines = []

        for line in lines:
            line = line.strip()
            # Skip empty lines, navigation items, and common non-content elements
            if (
                line
                and len(line) > 10  # Skip very short lines
                and not line.lower().startswith(
                    ("home", "about", "contact", "privacy", "terms")
                )
                and not line.lower().endswith(("cookie", "policy", "sitemap"))
                and "©" not in line
                and "all rights reserved" not in line.lower()
            ):
                cleaned_lines.append(line)

        return "\n".join(cleaned_lines)

    def extract_comprehensive_metadata(
        self, soup: BeautifulSoup, url: str, title: str
    ) -> Dict[str, Any]:  # noqa: ARG002
        """Extract comprehensive metadata from the page"""
        metadata: Dict[str, Any] = {
            "author": None,
            "publish_date": None,
            "modified_date": None,
            "category": None,
            "tags": [],
            "language": "en",
            "word_count": 0,
            "reading_time": 0,
            "social_media_links": {},
            "related_articles": [],
            "content_rating": None,
            "content_source": None,
            "content_license": None,
            "geographic_scope": None,
            "target_audience": None,
            "content_format": None,
        }

        # Extract author information
        author_selectors = [
            'meta[name="author"]',
            'meta[property="article:author"]',
            ".author",
            ".byline",
            ".post-author",
            '[rel="author"]',
            ".article-author",
        ]

        for selector in author_selectors:
            author_elem = soup.select_one(selector)
            if author_elem:
                if author_elem.name == "meta":
                    content = author_elem.get("content", "")
                    metadata["author"] = str(content).strip() if content else ""
                else:
                    metadata["author"] = author_elem.get_text().strip()
                if metadata["author"]:
                    break

        # Extract publication date
        date_selectors = [
            'meta[property="article:published_time"]',
            'meta[name="date"]',
            'meta[name="pubdate"]',
            'meta[property="article:modified_time"]',
            ".publish-date",
            ".post-date",
            ".article-date",
            "time[datetime]",
            ".date",
            # Fannie Mae specific selectors (using deprecated but working selector)
            'div:-soup-contains("September")',
            'div:-soup-contains("January")',
            'div:-soup-contains("February")',
            'div:-soup-contains("March")',
            'div:-soup-contains("April")',
            'div:-soup-contains("May")',
            'div:-soup-contains("June")',
            'div:-soup-contains("July")',
            'div:-soup-contains("August")',
            'div:-soup-contains("October")',
            'div:-soup-contains("November")',
            'div:-soup-contains("December")',
        ]

        for selector in date_selectors:
            date_elem = soup.select_one(selector)
            if date_elem:
                date_value = None
                if date_elem.name == "meta":
                    content = date_elem.get("content", "")
                    date_value = str(content).strip() if content else ""
                elif date_elem.get("datetime"):
                    datetime_attr = date_elem.get("datetime")
                    date_value = str(datetime_attr).strip() if datetime_attr else ""
                else:
                    date_value = date_elem.get_text().strip()

                if date_value:
                    try:
                        # Try to parse the date
                        parsed_date = dateutil.parser.parse(date_value)
                        if "published" in selector or "pubdate" in selector:
                            metadata["publish_date"] = parsed_date
                        else:
                            metadata["modified_date"] = parsed_date
                    except (ValueError, TypeError):
                        pass
                break

        # If no date found with selectors, try to find date patterns in text
        if not metadata["publish_date"] and not metadata["modified_date"]:
            # Look for date patterns in the page text
            date_patterns = [
                r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4}",
                r"\d{1,2}/\d{1,2}/\d{4}",
                r"\d{4}-\d{2}-\d{2}",
            ]

            page_text = soup.get_text()
            for pattern in date_patterns:
                matches = re.findall(pattern, page_text)
                if matches:
                    try:
                        parsed_date = dateutil.parser.parse(matches[0])
                        metadata["publish_date"] = parsed_date
                        break
                    except (ValueError, TypeError):
                        pass

        # Extract category
        category_selectors = [
            'meta[property="article:section"]',
            ".category",
            ".post-category",
            ".article-category",
            ".breadcrumb a:last-child",
            ".section",
        ]

        for selector in category_selectors:
            cat_elem = soup.select_one(selector)
            if cat_elem:
                if cat_elem.name == "meta":
                    content = cat_elem.get("content", "")
                    metadata["category"] = str(content).strip() if content else ""
                else:
                    metadata["category"] = cat_elem.get_text().strip()
                if metadata["category"]:
                    break

        # Extract tags
        tag_selectors = [
            'meta[name="keywords"]',
            'meta[property="article:tag"]',
            ".tags a",
            ".post-tags a",
            ".article-tags a",
            ".tag",
        ]

        for selector in tag_selectors:
            tag_elems = soup.select(selector)
            if tag_elems:
                for tag_elem in tag_elems:
                    if tag_elem.name == "meta":
                        content = tag_elem.get("content", "")
                        tag_text = str(content).strip() if content else ""
                        if tag_text:
                            # Split comma-separated keywords
                            tags = [
                                tag.strip()
                                for tag in tag_text.split(",")
                                if tag.strip()
                            ]
                            if isinstance(metadata["tags"], list):
                                metadata["tags"].extend(tags)
                    else:
                        tag_text = tag_elem.get_text().strip()
                        if tag_text and isinstance(metadata["tags"], list):
                            metadata["tags"].append(tag_text)
                break

        # Remove duplicates from tags
        if isinstance(metadata["tags"], list):
            metadata["tags"] = list(set(metadata["tags"]))

        # Extract language
        lang_elem = soup.find("html")
        if lang_elem and lang_elem.get("lang"):
            lang_attr = lang_elem.get("lang")
            if lang_attr:
                metadata["language"] = str(lang_attr)[
                    :2
                ]  # Get first 2 chars (e.g., 'en' from 'en-US')

        # Extract social media links
        social_links = {}
        social_selectors = {
            "twitter": 'a[href*="twitter.com"]',
            "facebook": 'a[href*="facebook.com"]',
            "linkedin": 'a[href*="linkedin.com"]',
            "instagram": 'a[href*="instagram.com"]',
        }

        for platform, selector in social_selectors.items():
            social_elem = soup.select_one(selector)
            if social_elem:
                social_links[platform] = social_elem.get("href", "")

        metadata["social_media_links"] = social_links

        # Extract related articles
        related_selectors = [
            ".related-articles a",
            ".related-posts a",
            ".similar-articles a",
            ".recommended a",
        ]

        for selector in related_selectors:
            related_elems = soup.select(selector)
            for elem in related_elems:
                href = elem.get("href", "")
                if href and isinstance(metadata["related_articles"], list):
                    full_url = urljoin(url, str(href))
                    metadata["related_articles"].append(full_url)

        # Determine content format based on URL and content
        url_lower = url.lower()
        if "newsroom" in url_lower or "news" in url_lower:
            metadata["content_format"] = "press-release"
        elif "research" in url_lower or "insights" in url_lower:
            metadata["content_format"] = "research"
        elif "media/document" in url_lower:
            metadata["content_format"] = "document"
        elif "about" in url_lower:
            metadata["content_format"] = "about"
        else:
            metadata["content_format"] = "article"

        # Determine target audience based on content
        content_text = soup.get_text().lower()
        if any(word in content_text for word in ["lender", "lending", "mortgage"]):
            metadata["target_audience"] = "lenders"
        elif any(
            word in content_text for word in ["investor", "investment", "securities"]
        ):
            metadata["target_audience"] = "investors"
        elif any(
            word in content_text for word in ["borrower", "homebuyer", "consumer"]
        ):
            metadata["target_audience"] = "consumers"
        else:
            metadata["target_audience"] = "general"

        # Set content source
        metadata["content_source"] = "Fannie Mae"

        return metadata

    def calculate_content_metrics(self, useful_content: str) -> Dict:
        """Calculate word count and reading time"""
        if not useful_content:
            return {"word_count": 0, "reading_time": 0}

        # Count words (simple whitespace split)
        words = useful_content.split()
        word_count = len(words)

        # Estimate reading time (average 200 words per minute)
        reading_time = max(1, round(word_count / 200))

        return {"word_count": word_count, "reading_time": reading_time}

    def extract_page_info(self, url: str, content: str) -> Dict:
        """Extract structured information from page content"""
        # Detect if content is XML (sitemap, etc.) and use appropriate parser
        if self._is_xml_content(content, url):
            # For XML content, use lxml parser if available, otherwise suppress warning
            try:
                soup = BeautifulSoup(content, "xml")
            except (ValueError, TypeError):
                # Fallback to html parser with warning suppression
                from bs4 import XMLParsedAsHTMLWarning
                import warnings

                warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
                soup = BeautifulSoup(content, "html.parser")
        else:
            soup = BeautifulSoup(content, "html.parser")

        # Basic page information
        title = soup.find("title")
        title_text = title.get_text().strip() if title else ""

        meta_desc = soup.find("meta", attrs={"name": "description"})
        meta_description = meta_desc.get("content", "") if meta_desc else ""

        meta_keywords = soup.find("meta", attrs={"name": "keywords"})
        meta_keywords_text = meta_keywords.get("content", "") if meta_keywords else ""

        canonical = soup.find("link", attrs={"rel": "canonical"})
        canonical_url = canonical.get("href", "") if canonical else ""

        robots = soup.find("meta", attrs={"name": "robots"})
        robots_meta = robots.get("content", "") if robots else ""

        # Determine page type and section
        page_type = self.determine_page_type(url, title_text, content)
        section = self.determine_section(url)

        # Extract links
        links = self.extract_links(soup, url)

        # Extract images
        images = self.extract_images(soup, url)

        # Extract documents
        documents = self.extract_documents(soup, url)

        # Extract contact information
        contact_info = self.extract_contact_info(soup)

        # Extract forms
        forms = self.extract_forms(soup)

        # Extract news articles
        news_articles = self.extract_news_articles(soup, url)

        # Extract financial data
        financial_data = self.extract_financial_data(soup, url)

        # Extract products/services
        products_services = self.extract_products_services(soup, url)

        # Extract useful content (not full HTML)
        useful_content = ""
        if not self._is_xml_content(content, url):
            useful_content = self.extract_useful_content(soup, url)

        # Extract comprehensive metadata
        metadata = {}
        if not self._is_xml_content(content, url):
            metadata = self.extract_comprehensive_metadata(soup, url, title_text)

        # Calculate content metrics
        content_metrics = self.calculate_content_metrics(useful_content)
        metadata.update(content_metrics)

        # Check if this is a downloadable file
        local_file_path = None
        file_type = None
        if self.is_downloadable_file(url):
            file_type = self.get_file_type(url)

        return {
            "url": url,
            "title": title_text,
            "content": content,
            "useful_content": useful_content,
            "page_type": page_type,
            "section": section,
            "meta_description": meta_description,
            "meta_keywords": meta_keywords_text,
            "canonical_url": canonical_url,
            "robots_meta": robots_meta,
            "content_length": len(content),
            "local_file_path": local_file_path,
            "file_type": file_type,
            "links": links,
            "images": images,
            "documents": documents,
            "contact_info": contact_info,
            "forms": forms,
            "news_articles": news_articles,
            "financial_data": financial_data,
            "products_services": products_services,
            # Comprehensive metadata
            "author": metadata.get("author"),
            "publish_date": metadata.get("publish_date"),
            "modified_date": metadata.get("modified_date"),
            "category": metadata.get("category"),
            "tags": metadata.get("tags", []),
            "language": metadata.get("language", "en"),
            "word_count": metadata.get("word_count", 0),
            "reading_time": metadata.get("reading_time", 0),
            "social_media_links": metadata.get("social_media_links", {}),
            "related_articles": metadata.get("related_articles", []),
            "content_rating": metadata.get("content_rating"),
            "content_source": metadata.get("content_source"),
            "content_license": metadata.get("content_license"),
            "geographic_scope": metadata.get("geographic_scope"),
            "target_audience": metadata.get("target_audience"),
            "content_format": metadata.get("content_format"),
        }

    def determine_page_type(self, url: str, title: str, content: str) -> str:
        """Determine the type of page based on URL, title, and content"""
        url_lower = url.lower()
        # Use title and content for future enhancements
        _ = title.lower()
        _ = content.lower()

        if "news" in url_lower or "press" in url_lower or "announcement" in url_lower:
            return "news"
        elif "data" in url_lower or "report" in url_lower or "performance" in url_lower:
            return "data"
        elif "about" in url_lower or "company" in url_lower:
            return "about"
        elif "product" in url_lower or "service" in url_lower:
            return "products"
        elif "contact" in url_lower:
            return "contact"
        elif "career" in url_lower or "job" in url_lower:
            return "careers"
        elif "investor" in url_lower:
            return "investor"
        elif url_lower.endswith("/") or url_lower == self.config.base_url:
            return "home"
        else:
            return "general"

    def determine_section(self, url: str) -> str:
        """Determine the section of the website based on URL"""
        url_lower = url.lower()

        if "singlefamily" in url_lower:
            return "single-family"
        elif "multifamily" in url_lower:
            return "multifamily"
        elif "capitalmarkets" in url_lower:
            return "capital-markets"
        elif "corporate" in url_lower:
            return "corporate"
        else:
            return "main"

    def extract_links(self, soup: BeautifulSoup, base_url: str) -> List[Dict[str, Any]]:
        """Extract all links from the page"""
        links = []

        for link in soup.find_all("a", href=True):
            href = str(link["href"])
            full_url = urljoin(base_url, href)
            link_text = link.get_text().strip()

            # Determine link type
            if href.startswith("mailto:"):
                link_type = "email"
            elif href.startswith("tel:"):
                link_type = "phone"
            elif urlparse(full_url).netloc == urlparse(base_url).netloc:
                link_type = "internal"
            else:
                link_type = "external"

            links.append(
                {
                    "url": full_url,
                    "text": link_text,
                    "type": link_type,
                    "rel": [],
                }
            )

        return links

    def extract_images(
        self, soup: BeautifulSoup, base_url: str
    ) -> List[Dict[str, Any]]:
        """Extract all images from the page"""
        images = []

        for img in soup.find_all("img"):
            src = img.get("src")
            if src:
                full_url = urljoin(base_url, str(src))
                # Convert width and height to integers, defaulting to None if not numeric
                width_attr = img.get("width")
                height_attr = img.get("height")
                try:
                    width = (
                        int(str(width_attr))
                        if width_attr and str(width_attr).isdigit()
                        else None
                    )
                except (ValueError, TypeError):
                    width = None
                try:
                    height = (
                        int(str(height_attr))
                        if height_attr and str(height_attr).isdigit()
                        else None
                    )
                except (ValueError, TypeError):
                    height = None

                images.append(
                    {
                        "url": full_url,
                        "alt": img.get("alt", ""),
                        "title": img.get("title", ""),
                        "width": width,
                        "height": height,
                    }
                )

        return images

    def extract_documents(
        self, soup: BeautifulSoup, base_url: str
    ) -> List[Dict[str, Any]]:
        """Extract downloadable documents from the page"""
        documents = []

        # Look for PDF links
        for link in soup.find_all("a", href=True):
            href = str(link["href"])
            if href.lower().endswith(
                (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx")
            ):
                full_url = urljoin(base_url, href)
                documents.append(
                    {
                        "url": full_url,
                        "name": link.get_text().strip(),
                        "type": href.split(".")[-1].lower(),
                    }
                )

        return documents

    def extract_contact_info(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Extract contact information from the page"""
        contact_info = []

        # Extract phone numbers
        phone_pattern = r"\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}"
        phone_matches = re.findall(phone_pattern, soup.get_text())
        for phone in phone_matches:
            contact_info.append(
                {"type": "phone", "value": phone, "department": "general"}
            )

        # Extract email addresses
        email_pattern = r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b"
        email_matches = re.findall(email_pattern, soup.get_text())
        for email in email_matches:
            contact_info.append(
                {"type": "email", "value": email, "department": "general"}
            )

        return contact_info

    def extract_forms(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Extract form information from the page"""
        forms = []

        for form in soup.find_all("form"):
            form_data: Dict[str, Any] = {
                "name": form.get("name", ""),
                "action": form.get("action", ""),
                "method": str(form.get("method", "get")).lower(),
                "fields": [],
            }

            for field in form.find_all(["input", "textarea", "select"]):
                field_data: Dict[str, Any] = {
                    "type": field.get("type", field.name),
                    "name": field.get("name", ""),
                    "id": field.get("id", ""),
                    "required": field.has_attr("required"),
                }
                form_data["fields"].append(field_data)

            forms.append(form_data)

        return forms

    def extract_news_articles(
        self, soup: BeautifulSoup, _url: str
    ) -> List[Dict[str, Any]]:
        """Extract news articles from the page"""
        articles = []

        # Look for common news article patterns
        article_selectors = [
            "article",
            ".news-item",
            ".press-release",
            ".announcement",
            '[class*="news"]',
            '[class*="article"]',
        ]

        for selector in article_selectors:
            for article in soup.select(selector):
                headline = article.find(["h1", "h2", "h3", ".headline", ".title"])
                if headline:
                    articles.append(
                        {
                            "headline": headline.get_text().strip(),
                            "summary": "",
                            "author": "",
                            "publish_date": None,
                            "type": "news",
                        }
                    )

        return articles

    def extract_financial_data(
        self, soup: BeautifulSoup, _url: str
    ) -> List[Dict[str, Any]]:
        """Extract financial data from the page"""
        financial_data = []

        # Look for data tables and financial information
        tables = soup.find_all("table")
        for table in tables:
            # Check if table contains financial data
            table_text = table.get_text().lower()
            if any(
                keyword in table_text
                for keyword in ["loan", "performance", "financial", "revenue", "profit"]
            ):
                financial_data.append(
                    {"type": "table_data", "data": str(table), "category": "financial"}
                )

        return financial_data

    def extract_products_services(
        self, soup: BeautifulSoup, _url: str
    ) -> List[Dict[str, Any]]:
        """Extract products and services information"""
        products = []

        # Look for product/service sections
        product_selectors = [
            ".product",
            ".service",
            '[class*="product"]',
            '[class*="service"]',
        ]

        for selector in product_selectors:
            for product in soup.select(selector):
                name = product.find(["h1", "h2", "h3", ".name", ".title"])
                if name:
                    products.append(
                        {
                            "name": name.get_text().strip(),
                            "description": "",
                            "category": "general",
                            "features": [],
                        }
                    )

        return products

    async def is_url_already_scraped(self, url: str) -> bool:
        """Check if a URL has already been scraped"""
        if not self.db_pool:
            return False

        async with self.db_pool.acquire() as conn:
            result = await conn.fetchval(
                "SELECT 1 FROM pages WHERE url = $1 LIMIT 1", url
            )
            return result is not None

    async def is_file_already_downloaded(self, url: str) -> Optional[str]:
        """Check if a file has already been downloaded and return local path if exists"""
        if not self.db_pool:
            return None

        async with self.db_pool.acquire() as conn:
            result = await conn.fetchrow(
                "SELECT local_file_path, download_successful FROM downloaded_files WHERE original_url = $1",
                url,
            )

            if result and result["download_successful"]:
                # Check if file still exists on disk
                if os.path.exists(result["local_file_path"]):
                    # Update last accessed time
                    await conn.execute(
                        "UPDATE downloaded_files SET last_accessed = CURRENT_TIMESTAMP WHERE original_url = $1",
                        url,
                    )
                    return result["local_file_path"]
                else:
                    # File was deleted, mark as unsuccessful
                    await conn.execute(
                        "UPDATE downloaded_files SET download_successful = FALSE WHERE original_url = $1",
                        url,
                    )

            return None

    async def record_downloaded_file(
        self, url: str, local_path: str, file_type: str, file_size: Optional[int] = None
    ):
        """Record a successfully downloaded file"""
        if not self.db_pool:
            return

        async with self.db_pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO downloaded_files (original_url, local_file_path, file_type, file_size, download_successful)
                   VALUES ($1, $2, $3, $4, TRUE)
                   ON CONFLICT (original_url) DO UPDATE SET
                   local_file_path = EXCLUDED.local_file_path,
                   file_type = EXCLUDED.file_type,
                   file_size = EXCLUDED.file_size,
                   download_successful = TRUE,
                   download_date = CURRENT_TIMESTAMP""",
                url,
                local_path,
                file_type,
                file_size,
            )

    async def get_scraping_stats(self) -> Dict:
        """Get statistics about scraped URLs and downloaded files"""
        if not self.db_pool:
            return {}

        async with self.db_pool.acquire() as conn:
            # Get page statistics
            page_stats = await conn.fetchrow(
                """
                SELECT 
                    COUNT(*) as total_pages,
                    COUNT(CASE WHEN local_file_path IS NOT NULL THEN 1 END) as pages_with_files,
                    COUNT(CASE WHEN useful_content IS NOT NULL AND useful_content != '' THEN 1 END) as pages_with_content,
                    COUNT(CASE WHEN publish_date IS NOT NULL THEN 1 END) as pages_with_dates,
                    COUNT(CASE WHEN author IS NOT NULL THEN 1 END) as pages_with_authors
                FROM pages
            """
            )

            # Get file statistics
            file_stats = await conn.fetchrow(
                """
                SELECT 
                    COUNT(*) as total_downloads,
                    COUNT(CASE WHEN download_successful = TRUE THEN 1 END) as successful_downloads,
                    COUNT(CASE WHEN download_successful = FALSE THEN 1 END) as failed_downloads,
                    SUM(file_size) as total_size_bytes,
                    COUNT(DISTINCT file_type) as unique_file_types
                FROM downloaded_files
            """
            )

            # Get file type breakdown
            file_types = await conn.fetch(
                """
                SELECT file_type, COUNT(*) as count, SUM(file_size) as total_size
                FROM downloaded_files 
                WHERE download_successful = TRUE
                GROUP BY file_type
                ORDER BY count DESC
            """
            )

            return {
                "pages": dict(page_stats) if page_stats else {},
                "files": dict(file_stats) if file_stats else {},
                "file_types": [dict(row) for row in file_types] if file_types else [],
            }

    async def save_page_data(self, page_data: Dict):
        """Save page data to database"""
        if not self.db_pool:
            raise RuntimeError("Database pool not initialized")
        async with self.db_pool.acquire() as conn:
            async with conn.transaction():
                # Prepare data with proper type conversion
                url = page_data["url"]
                title = page_data["title"]
                content = page_data["content"]
                useful_content = page_data.get("useful_content", "")
                page_type = page_data["page_type"]
                section = page_data["section"]
                meta_description = page_data["meta_description"]
                meta_keywords = page_data["meta_keywords"]
                canonical_url = page_data["canonical_url"]
                robots_meta = page_data["robots_meta"]
                content_length = int(page_data["content_length"])
                status_code = int(page_data.get("status_code", 200))
                last_modified = page_data.get("last_modified")
                local_file_path = page_data.get("local_file_path")
                file_type = page_data.get("file_type")

                # Prepare metadata fields
                author = page_data.get("author")
                publish_date = page_data.get("publish_date")
                modified_date = page_data.get("modified_date")
                category = page_data.get("category")
                tags = page_data.get("tags", [])
                language = page_data.get("language", "en")
                word_count = int(page_data.get("word_count", 0))
                reading_time = int(page_data.get("reading_time", 0))
                social_media_links = json.dumps(page_data.get("social_media_links", {}))
                related_articles = page_data.get("related_articles", [])
                content_rating = page_data.get("content_rating")
                content_source = page_data.get("content_source")
                content_license = page_data.get("content_license")
                geographic_scope = page_data.get("geographic_scope")
                target_audience = page_data.get("target_audience")
                content_format = page_data.get("content_format")

                # Insert main page data with comprehensive metadata
                page_id = await conn.fetchval(
                    """INSERT INTO pages 
                       (url, title, content, useful_content, page_type, section, meta_description, 
                        meta_keywords, canonical_url, robots_meta, content_length, 
                        status_code, last_modified, local_file_path, file_type,
                        author, publish_date, modified_date, category, tags, language,
                        word_count, reading_time, social_media_links, related_articles,
                        content_rating, content_source, content_license, geographic_scope,
                        target_audience, content_format)
                       VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15,
                               $16, $17, $18, $19, $20, $21, $22, $23, $24, $25, $26, $27, $28, $29, $30, $31)
                       ON CONFLICT (url) DO UPDATE SET
                       title = EXCLUDED.title, content = EXCLUDED.content, useful_content = EXCLUDED.useful_content,
                       page_type = EXCLUDED.page_type, section = EXCLUDED.section,
                       meta_description = EXCLUDED.meta_description,
                       meta_keywords = EXCLUDED.meta_keywords,
                       canonical_url = EXCLUDED.canonical_url,
                       robots_meta = EXCLUDED.robots_meta,
                       content_length = EXCLUDED.content_length,
                       status_code = EXCLUDED.status_code,
                       last_modified = EXCLUDED.last_modified,
                       local_file_path = EXCLUDED.local_file_path,
                       file_type = EXCLUDED.file_type,
                       author = EXCLUDED.author,
                       publish_date = EXCLUDED.publish_date,
                       modified_date = EXCLUDED.modified_date,
                       category = EXCLUDED.category,
                       tags = EXCLUDED.tags,
                       language = EXCLUDED.language,
                       word_count = EXCLUDED.word_count,
                       reading_time = EXCLUDED.reading_time,
                       social_media_links = EXCLUDED.social_media_links,
                       related_articles = EXCLUDED.related_articles,
                       content_rating = EXCLUDED.content_rating,
                       content_source = EXCLUDED.content_source,
                       content_license = EXCLUDED.content_license,
                       geographic_scope = EXCLUDED.geographic_scope,
                       target_audience = EXCLUDED.target_audience,
                       content_format = EXCLUDED.content_format,
                       updated_at = CURRENT_TIMESTAMP
                       RETURNING id""",
                    url,
                    title,
                    content,
                    useful_content,
                    page_type,
                    section,
                    meta_description,
                    meta_keywords,
                    canonical_url,
                    robots_meta,
                    content_length,
                    status_code,
                    last_modified,
                    local_file_path,
                    file_type,
                    author,
                    publish_date,
                    modified_date,
                    category,
                    tags,
                    language,
                    word_count,
                    reading_time,
                    social_media_links,
                    related_articles,
                    content_rating,
                    content_source,
                    content_license,
                    geographic_scope,
                    target_audience,
                    content_format,
                )

                # Save links
                for link in page_data["links"]:
                    await conn.execute(
                        """INSERT INTO page_links 
                           (source_page_id, target_url, link_text, link_type, anchor_text, rel_attributes)
                           VALUES ($1, $2, $3, $4, $5, $6)
                           ON CONFLICT DO NOTHING""",
                        page_id,
                        link["url"],
                        link["text"],
                        link["type"],
                        link["text"],
                        ",".join(link["rel"]),
                    )

                # Save images
                for img in page_data["images"]:
                    await conn.execute(
                        """INSERT INTO page_images 
                           (page_id, image_url, alt_text, title, width, height)
                           VALUES ($1, $2, $3, $4, $5, $6)
                           ON CONFLICT DO NOTHING""",
                        page_id,
                        img["url"],
                        img["alt"],
                        img["title"],
                        img["width"],
                        img["height"],
                    )

                # Save documents
                for doc in page_data["documents"]:
                    await conn.execute(
                        """INSERT INTO page_documents 
                           (page_id, document_url, document_name, file_type)
                           VALUES ($1, $2, $3, $4)
                           ON CONFLICT DO NOTHING""",
                        page_id,
                        doc["url"],
                        doc["name"],
                        doc["type"],
                    )

                # Save contact info
                for contact in page_data["contact_info"]:
                    await conn.execute(
                        """INSERT INTO contact_info 
                           (page_id, contact_type, contact_value, department)
                           VALUES ($1, $2, $3, $4)
                           ON CONFLICT DO NOTHING""",
                        page_id,
                        contact["type"],
                        contact["value"],
                        contact["department"],
                    )

                # Save forms
                for form in page_data["forms"]:
                    await conn.execute(
                        """INSERT INTO forms 
                           (page_id, form_name, form_action, form_method, form_fields, purpose)
                           VALUES ($1, $2, $3, $4, $5, $6)
                           ON CONFLICT DO NOTHING""",
                        page_id,
                        form["name"],
                        form["action"],
                        form["method"],
                        json.dumps(form["fields"]),
                        "general",
                    )

                # Save news articles
                for article in page_data["news_articles"]:
                    await conn.execute(
                        """INSERT INTO news_articles 
                           (page_id, headline, summary, author, article_type)
                           VALUES ($1, $2, $3, $4, $5)
                           ON CONFLICT DO NOTHING""",
                        page_id,
                        article["headline"],
                        article["summary"],
                        article["author"],
                        article["type"],
                    )

                # Save financial data
                for data in page_data["financial_data"]:
                    await conn.execute(
                        """INSERT INTO financial_data 
                           (page_id, data_type, data_category, data_points)
                           VALUES ($1, $2, $3, $4)
                           ON CONFLICT DO NOTHING""",
                        page_id,
                        data["type"],
                        data["category"],
                        json.dumps(data),
                    )

                # Save products/services
                for product in page_data["products_services"]:
                    await conn.execute(
                        """INSERT INTO products_services 
                           (page_id, name, description, category, features)
                           VALUES ($1, $2, $3, $4, $5)
                           ON CONFLICT DO NOTHING""",
                        page_id,
                        product["name"],
                        product["description"],
                        product["category"],
                        product["features"],
                    )

    async def scrape_url(self, url: str) -> bool:
        """Scrape a single URL"""
        # Check if URL should be skipped due to known issues
        if self.should_skip_url(url):
            self.failed_urls.add(url)
            return False

        # Check if URL has already been scraped (in memory or database)
        if url in self.scraped_urls or url in self.failed_urls:
            return False

        # Check database for already scraped URLs
        if await self.is_url_already_scraped(url):
            logger.info("URL already scraped (skipping): %s", url)
            self.scraped_urls.add(url)  # Add to memory cache
            return True

        logger.info("Scraping: %s", url)

        # Fetch page content
        page_response = await self.fetch_page(url)
        if not page_response:
            self.failed_urls.add(url)
            return False

        # Extract structured data
        page_data = self.extract_page_info(url, page_response["content"])
        page_data["status_code"] = page_response["status_code"]
        page_data["last_modified"] = page_response["last_modified"]

        # Download file if it's a downloadable file
        if self.is_downloadable_file(url):
            # Check if file has already been downloaded
            existing_path = await self.is_file_already_downloaded(url)
            if existing_path:
                page_data["local_file_path"] = existing_path
                logger.info(
                    "File already downloaded (using existing): %s -> %s",
                    url,
                    existing_path,
                )
            else:
                local_path = await self.download_file(url)
                if local_path:
                    page_data["local_file_path"] = local_path
                    # Record the download in database
                    file_type = self.get_file_type(url)
                    file_size = None
                    try:
                        file_size = os.path.getsize(local_path)
                    except (OSError, IOError):
                        pass
                    await self.record_downloaded_file(
                        url, local_path, file_type, file_size
                    )
                    logger.info("Downloaded file: %s -> %s", url, local_path)

        # Save to database
        try:
            await self.save_page_data(page_data)
            self.scraped_urls.add(url)
            logger.info("Successfully scraped: %s", url)
            return True
        except (asyncpg.PostgresError, ValueError, KeyError) as e:
            logger.error("Error saving data for %s: %s", url, e)
            await self.log_error(url, "save_error", str(e))
            self.failed_urls.add(url)
            return False

    async def scrape_sitemap(self):
        """Scrape all URLs from sitemap"""
        logger.info("Fetching sitemap URLs...")
        sitemap_urls = await self.fetch_sitemap_urls()

        if not sitemap_urls:
            logger.warning("No sitemap URLs found")
            return

        logger.info("Found %d URLs in sitemap", len(sitemap_urls))

        # Create tasks for concurrent scraping
        tasks = []
        for url in sitemap_urls[: self.config.max_pages_per_session]:
            task = asyncio.create_task(self.scrape_url(url))
            tasks.append(task)

        # Wait for all tasks to complete
        results = await asyncio.gather(*tasks, return_exceptions=True)

        successful = sum(1 for r in results if r is True)
        logger.info(
            "Scraping completed: %d/%d pages successful", successful, len(tasks)
        )

    async def run(self):
        """Main scraping method"""
        logger.info("Starting Fannie Mae scraper...")

        try:
            await self.scrape_sitemap()
        except (asyncio.CancelledError, aiohttp.ClientError) as e:
            logger.error("Scraping failed: %s", e)
            await self.log_error("scraper", "scraping_failed", str(e))
        finally:
            await self.end_scraping_session()

        logger.info("Scraping session completed")


async def main():
    """Main function"""
    # Load configuration from .env file
    raw_config = {}
    try:
        raw_config = load_config()
    except (OSError, IOError, ValueError) as e:
        logger.warning("Failed to load .env configuration: %s", e)

    # Build ScrapingConfig from environment variables
    cfg = ScrapingConfig()

    # Database URL: use get_database_url() which validates required params
    try:
        cfg.database_url = get_database_url()
    except (ValueError, KeyError) as e:
        # Fall back to existing value and log the issue
        logger.warning("Could not construct database URL from config: %s", e)

    scraping_cfg = (
        raw_config.get("scraping", {}) if isinstance(raw_config, dict) else {}
    )
    cfg.base_url = scraping_cfg.get("base_url", cfg.base_url)
    cfg.max_concurrent_requests = int(
        scraping_cfg.get("max_concurrent_requests", cfg.max_concurrent_requests)
    )
    cfg.request_delay = float(scraping_cfg.get("request_delay", cfg.request_delay))
    cfg.timeout = int(scraping_cfg.get("timeout", cfg.timeout))
    cfg.max_retries = int(scraping_cfg.get("max_retries", cfg.max_retries))
    cfg.user_agent = scraping_cfg.get("user_agent", cfg.user_agent)
    cfg.max_pages_per_session = int(
        scraping_cfg.get("max_pages_per_session", cfg.max_pages_per_session)
    )

    async with FannieMaeScraper(cfg) as scraper:
        await scraper.run()


if __name__ == "__main__":
    asyncio.run(main())
