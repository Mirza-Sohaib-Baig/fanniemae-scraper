#!/usr/bin/env python3
"""
Fannie Mae Scraper Runner
A simple script to run the scraper with proper configuration loading.
"""

import asyncio
import logging
from scraper import FannieMaeScraper, ScrapingConfig
from config_loader import ConfigLoader


async def main():
    """Main function to run the scraper"""
    try:
        # Load configuration with environment variable support
        config_loader = ConfigLoader()
        config = config_loader.config

        # Validate configuration
        if not config_loader.validate_config():
            print("Configuration validation failed. Please check your .env file.")
            return

        # Create scraping configuration
        scraping_config = ScrapingConfig(
            base_url=config["scraping"]["base_url"],
            max_concurrent_requests=config["scraping"]["max_concurrent_requests"],
            request_delay=config["scraping"]["request_delay"],
            timeout=config["scraping"]["timeout"],
            max_retries=config["scraping"]["max_retries"],
            user_agent=config["scraping"]["user_agent"],
            respect_robots_txt=config["scraping"]["respect_robots_txt"],
            max_pages_per_session=config["scraping"]["max_pages_per_session"],
            database_url=config_loader.get_database_url(),
        )

        # Set up logging
        logging_config = config.get("logging", {})
        logging.basicConfig(
            level=getattr(logging, logging_config.get("level", "INFO")),
            format=logging_config.get(
                "format", "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
            ),
            handlers=[
                logging.FileHandler(logging_config.get("file", "scraper.log")),
                logging.StreamHandler(),
            ],
        )

        logger = logging.getLogger(__name__)
        logger.info("Starting Fannie Mae scraper...")

        # Run the scraper
        async with FannieMaeScraper(scraping_config) as scraper:
            await scraper.run()

        logger.info("Scraping completed successfully!")

    except FileNotFoundError as e:
        print("Configuration error: %s", e)
        print("Please ensure .env file exists and is properly configured.")
    except ValueError as e:
        print("Configuration error: %s", e)
        print("Please check your database credentials in .env file")
    except (asyncio.CancelledError, ConnectionError) as e:
        print("Scraping failed: %s", e)
        logging.error("Scraping failed: %s", e, exc_info=True)


if __name__ == "__main__":
    asyncio.run(main())
