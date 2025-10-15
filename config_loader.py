#!/usr/bin/env python3
"""
Configuration loader for Fannie Mae Web Scraper
Loads configuration from environment variables (.env file)
"""

import os
import logging
from typing import Dict, Any

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


class ConfigLoader:
    """Loads configuration from environment variables and .env file"""

    def __init__(self, env_file: str = ".env"):
        self.env_file = env_file
        self.config: Dict[str, Any] = {}
        self._load_environment()

    def _load_environment(self):
        """Load environment variables from .env file and system environment"""
        # Try to load python-dotenv if available
        try:
            from dotenv import load_dotenv

            load_dotenv(self.env_file)
            logger.info("Loaded environment variables from .env")
        except ImportError:
            # Fallback: manually parse .env file
            self._load_dotenv_fallback()
        except (OSError, IOError, ValueError) as e:
            logger.warning("Failed to load .env file: %s", e)

        # Load all configuration from environment variables
        self._load_config_from_env()

    def _load_dotenv_fallback(self):
        """Fallback method to load .env file without python-dotenv"""
        if not os.path.exists(self.env_file):
            logger.warning(".env file not found: %s", self.env_file)
            return

        try:
            with open(self.env_file, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        key, value = line.split("=", 1)
                        key = key.strip()
                        value = value.strip().strip("\"'")
                        os.environ[key] = value
            logger.info("Loaded environment variables from .env (fallback method)")
        except (OSError, IOError, ValueError) as e:
            logger.error("Failed to load .env file: %s", e)

    def _load_config_from_env(self):
        """Load configuration from environment variables"""
        # Database configuration
        self.config["database"] = {
            "host": os.getenv("DB_HOST", "localhost"),
            "port": int(os.getenv("DB_PORT", "5432")),
            "name": os.getenv("DB_NAME", "fanniemae_scraper"),
            "user": os.getenv("DB_USER", "postgres"),
            "password": os.getenv("DB_PASSWORD", "postgres"),
            "pool_size": int(os.getenv("DB_POOL_SIZE", "20")),
            "max_overflow": int(os.getenv("DB_MAX_OVERFLOW", "30")),
        }

        # Scraping configuration
        self.config["scraping"] = {
            "base_url": os.getenv("SCRAPER_BASE_URL", "https://www.fanniemae.com"),
            "max_concurrent_requests": int(
                os.getenv("SCRAPER_MAX_CONCURRENT_REQUESTS", "10")
            ),
            "request_delay": float(os.getenv("SCRAPER_REQUEST_DELAY", "1.0")),
            "timeout": int(os.getenv("SCRAPER_TIMEOUT", "30")),
            "max_retries": int(os.getenv("SCRAPER_MAX_RETRIES", "3")),
            "max_pages_per_session": int(
                os.getenv("SCRAPER_MAX_PAGES_PER_SESSION", "1000")
            ),
            "respect_robots_txt": os.getenv(
                "SCRAPER_RESPECT_ROBOTS_TXT", "true"
            ).lower()
            == "true",
            "user_agent": os.getenv(
                "SCRAPER_USER_AGENT",
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
            ),
            "download_files": os.getenv("DOWNLOAD_FILES", "true").lower() == "true",
            "downloads_dir": os.getenv("DOWNLOADS_DIR", "downloads"),
        }

        # Rate limiting
        self.config["rate_limit"] = {
            "enabled": os.getenv("RATE_LIMIT_ENABLED", "true").lower() == "true",
            "requests_per_minute": int(
                os.getenv("RATE_LIMIT_REQUESTS_PER_MINUTE", "60")
            ),
            "burst_size": int(os.getenv("RATE_LIMIT_BURST_SIZE", "10")),
        }

        # Logging configuration
        self.config["logging"] = {
            "level": os.getenv("LOG_LEVEL", "INFO"),
            "file": os.getenv("LOG_FILE", "scraper.log"),
            "max_size": os.getenv("LOG_MAX_SIZE", "10MB"),
            "backup_count": int(os.getenv("LOG_BACKUP_COUNT", "5")),
            "format": os.getenv(
                "LOG_FORMAT", "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
            ),
        }

        # Data processing configuration
        self.config["data_processing"] = {
            "extract_images": os.getenv("EXTRACT_IMAGES", "true").lower() == "true",
            "extract_documents": os.getenv("EXTRACT_DOCUMENTS", "true").lower()
            == "true",
            "extract_forms": os.getenv("EXTRACT_FORMS", "true").lower() == "true",
            "extract_contact_info": os.getenv("EXTRACT_CONTACT_INFO", "true").lower()
            == "true",
            "extract_news_articles": os.getenv("EXTRACT_NEWS_ARTICLES", "true").lower()
            == "true",
            "extract_financial_data": os.getenv(
                "EXTRACT_FINANCIAL_DATA", "true"
            ).lower()
            == "true",
            "extract_products_services": os.getenv(
                "EXTRACT_PRODUCTS_SERVICES", "true"
            ).lower()
            == "true",
            "min_content_length": int(os.getenv("MIN_CONTENT_LENGTH", "100")),
            "max_content_length": int(os.getenv("MAX_CONTENT_LENGTH", "10000000")),
            "exclude_file_types": os.getenv(
                "EXCLUDE_FILE_TYPES", ".jpg,.jpeg,.png,.gif,.css,.js,.ico"
            ).split(","),
            "clean_html": os.getenv("CLEAN_HTML", "true").lower() == "true",
            "extract_text_only": os.getenv("EXTRACT_TEXT_ONLY", "false").lower()
            == "true",
            "preserve_structure": os.getenv("PRESERVE_STRUCTURE", "true").lower()
            == "true",
        }

        # Security configuration
        self.config["security"] = {
            "verify_ssl": os.getenv("VERIFY_SSL", "true").lower() == "true",
            "ssl_context": os.getenv("SSL_CONTEXT", "default"),
            "headers": {
                "Accept": os.getenv(
                    "HEADER_ACCEPT",
                    "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
                ),
                "Accept-Language": os.getenv(
                    "HEADER_ACCEPT_LANGUAGE", "en-US,en;q=0.5"
                ),
                "Accept-Encoding": os.getenv("HEADER_ACCEPT_ENCODING", "gzip, deflate"),
                "Connection": os.getenv("HEADER_CONNECTION", "keep-alive"),
                "Upgrade-Insecure-Requests": os.getenv(
                    "HEADER_UPGRADE_INSECURE_REQUESTS", "1"
                ),
            },
        }

        # Development configuration
        self.config["development"] = {
            "debug_mode": os.getenv("DEBUG_MODE", "false").lower() == "true",
            "test_mode": os.getenv("TEST_MODE", "false").lower() == "true",
            "save_raw_responses": os.getenv("SAVE_RAW_RESPONSES", "false").lower()
            == "true",
            "mock_responses": os.getenv("MOCK_RESPONSES", "false").lower() == "true",
        }

        # Monitoring configuration
        self.config["monitoring"] = {
            "health_check_interval": int(os.getenv("HEALTH_CHECK_INTERVAL", "300")),
            "max_failure_rate": float(os.getenv("MAX_FAILURE_RATE", "0.1")),
            "alert_on_high_failure_rate": os.getenv(
                "ALERT_ON_HIGH_FAILURE_RATE", "true"
            ).lower()
            == "true",
        }

        # Data retention configuration
        self.config["data_retention"] = {
            "keep_scraping_logs_days": int(os.getenv("KEEP_SCRAPING_LOGS_DAYS", "30")),
            "keep_error_logs_days": int(os.getenv("KEEP_ERROR_LOGS_DAYS", "90")),
            "archive_old_data": os.getenv("ARCHIVE_OLD_DATA", "true").lower() == "true",
            "archive_after_days": int(os.getenv("ARCHIVE_AFTER_DAYS", "365")),
        }

        # Notifications (optional)
        self.config["notifications"] = {
            "enabled": False,  # Disabled by default
            "email": {
                "smtp_server": os.getenv("EMAIL_SMTP_SERVER", ""),
                "smtp_port": int(os.getenv("EMAIL_SMTP_PORT", "587")),
                "username": os.getenv("EMAIL_USERNAME", ""),
                "password": os.getenv("EMAIL_PASSWORD", ""),
                "to_addresses": (
                    os.getenv("EMAIL_TO_ADDRESSES", "").split(",")
                    if os.getenv("EMAIL_TO_ADDRESSES")
                    else []
                ),
            },
            "slack": {
                "webhook_url": os.getenv("SLACK_WEBHOOK_URL", ""),
                "channel": os.getenv("SLACK_CHANNEL", ""),
            },
        }

        logger.info("Configuration loaded from environment variables")

    def get(self, key: str, default: Any = None) -> Any:
        """Get configuration value by key (supports dot notation)"""
        keys = key.split(".")
        value = self.config

        try:
            for k in keys:
                value = value[k]
            return value
        except (KeyError, TypeError):
            return default

    def get_database_url(self) -> str:
        """Get database connection URL"""
        db_config = self.config["database"]
        return f"postgresql://{db_config['user']}:{db_config['password']}@{db_config['host']}:{db_config['port']}/{db_config['name']}"

    def validate_config(self) -> bool:
        """Validate that required configuration is present"""
        required_vars = ["DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD"]

        missing_vars = []
        for var in required_vars:
            if not os.getenv(var):
                missing_vars.append(var)

        if missing_vars:
            logger.error(
                "Missing required environment variables: %s", ", ".join(missing_vars)
            )
            return False

        return True


# Global configuration loader instance
_config_loader = None


def get_config_loader() -> ConfigLoader:
    """Get the global configuration loader instance"""
    global _config_loader  # noqa: PLW0603
    if _config_loader is None:
        _config_loader = ConfigLoader()
    return _config_loader


def load_config(env_file: str = ".env") -> Dict[str, Any]:
    """Load configuration from environment variables"""
    loader = ConfigLoader(env_file)
    return loader.config


def get_database_url(env_file: str = ".env") -> str:
    """Get database connection URL from environment variables"""
    loader = ConfigLoader(env_file)
    return loader.get_database_url()


def validate_config(env_file: str = ".env") -> bool:
    """Validate configuration"""
    loader = ConfigLoader(env_file)
    return loader.validate_config()


if __name__ == "__main__":
    # Test configuration loading
    config = load_config()
    print("Configuration loaded successfully!")
    print(f"Database URL: {get_database_url()}")
    print(f"Base URL: {config['scraping']['base_url']}")
    print(f"Max concurrent requests: {config['scraping']['max_concurrent_requests']}")
    print(f"Validation: {'PASSED' if validate_config() else 'FAILED'}")
