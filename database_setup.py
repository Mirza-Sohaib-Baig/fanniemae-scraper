#!/usr/bin/env python3
"""
Database Setup Script for Fannie Mae Scraper
This script creates the database schema and sets up initial data.
"""

import asyncio
import logging
from pathlib import Path
import os
from dotenv import load_dotenv
import asyncpg  # type: ignore

# from config_loader import ConfigLoader

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def create_database(config: dict):
    """Create the database if it doesn't exist"""
    db_config = config["database"]

    # Connect to postgres database to create our target database
    conn = await asyncpg.connect(
        host=db_config["host"],
        port=db_config["port"],
        user=db_config["user"],
        password=db_config["password"],
        database="postgres",  # Connect to default postgres database
    )

    try:
        # Check if database exists
        exists = await conn.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1", db_config["name"]
        )

        if not exists:
            await conn.execute(f'CREATE DATABASE "{db_config["name"]}"')
            logger.info("Created database: %s", db_config["name"])
        else:
            logger.info("Database %s already exists", db_config["name"])

    finally:
        await conn.close()


async def setup_schema(config: dict):
    """Set up the database schema"""
    db_config = config["database"]

    # Read the schema file
    schema_file = Path("database_schema.sql")
    if not schema_file.exists():
        logger.error("database_schema.sql file not found!")
        return

    with open(schema_file, "r", encoding="utf-8") as f:
        schema_sql = f.read()

    # Connect to our target database
    conn = await asyncpg.connect(
        host=db_config["host"],
        port=db_config["port"],
        user=db_config["user"],
        password=db_config["password"],
        database=db_config["name"],
    )

    try:
        # Execute the schema
        await conn.execute(schema_sql)
        logger.info("Database schema created successfully")

        # Create some initial data
        await create_initial_data(conn)

    except (asyncpg.PostgresError, FileNotFoundError, ValueError) as e:
        logger.error("Error setting up schema: %s", e)
        raise
    finally:
        await conn.close()


async def create_initial_data(conn):
    """Create initial data and indexes"""
    try:
        # Insert initial scraping session
        await conn.execute(
            "INSERT INTO scraping_sessions (session_name, status) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            "Initial Setup Session",
            "completed",
        )

        # Create some useful views
        await conn.execute(
            """
            CREATE OR REPLACE VIEW scraping_stats AS
            SELECT 
                DATE(scraped_at) as scrape_date,
                page_type,
                section,
                COUNT(*) as page_count,
                AVG(content_length) as avg_content_length
            FROM pages
            GROUP BY DATE(scraped_at), page_type, section
            ORDER BY scrape_date DESC, page_count DESC;
        """
        )

        # Create a function to get page statistics
        await conn.execute(
            """
            CREATE OR REPLACE FUNCTION get_page_stats()
            RETURNS TABLE (
                total_pages BIGINT,
                pages_by_type JSONB,
                pages_by_section JSONB,
                avg_content_length NUMERIC,
                last_scraped TIMESTAMP
            ) AS $$
            BEGIN
                RETURN QUERY
                SELECT 
                    COUNT(*) as total_pages,
                    jsonb_object_agg(page_type, type_count) as pages_by_type,
                    jsonb_object_agg(section, section_count) as pages_by_section,
                    AVG(content_length) as avg_content_length,
                    MAX(scraped_at) as last_scraped
                FROM (
                    SELECT 
                        page_type,
                        section,
                        COUNT(*) as type_count,
                        COUNT(*) as section_count,
                        content_length,
                        scraped_at
                    FROM pages
                    GROUP BY page_type, section, content_length, scraped_at
                ) stats;
            END;
            $$ LANGUAGE plpgsql;
        """
        )

        logger.info("Initial data and functions created successfully")

    except asyncpg.PostgresError as e:
        logger.error("Error creating initial data: %s", e)


async def test_connection(config: dict):
    """Test database connection"""
    db_config = config["database"]

    try:
        conn = await asyncpg.connect(
            host=db_config["host"],
            port=db_config["port"],
            user=db_config["user"],
            password=db_config["password"],
            database=db_config["name"],
        )

        # Test basic query
        result = await conn.fetchval("SELECT version()")
        logger.info("Database connection successful: %s", result)

        # Test our custom function
        stats = await conn.fetchrow("SELECT * FROM get_page_stats()")
        logger.info("Page statistics: %s", dict(stats))

        await conn.close()
        return True

    except (asyncpg.PostgresError, ConnectionError) as e:
        logger.error("Database connection failed: %s", e)
        return False


async def main():
    """Main setup function using .env only"""
    # Load environment variables
    load_dotenv()

    # Build config from environment vars
    config = {
        "database": {
            "host": os.getenv("DB_HOST", "localhost"),
            "port": int(os.getenv("DB_PORT", "5432")),
            "user": os.getenv("DB_USER", "postgres"),
            "password": os.getenv("DB_PASSWORD", ""),
            "name": os.getenv("DB_NAME", "fannie_mae_db"),
        }
    }

    logger.info("Starting database setup (using .env only)...")

    try:
        # Create database
        await create_database(config)

        # Setup schema
        await setup_schema(config)

        # Test connection
        if await test_connection(config):
            logger.info("Database setup completed successfully!")
        else:
            logger.error("Database setup completed but connection test failed")

    except (asyncpg.PostgresError, ConnectionError, ValueError) as e:
        logger.error("Database setup failed: %s", e)
        raise



# async def main():
#     """Main setup function"""
#     # Load configuration with environment variable support
#     config_loader = ConfigLoader()
#     config = config_loader.load()

#     # Validate configuration
#     if not config_loader.validate_config():
#         logger.error(
#             "Configuration validation failed. Please check your config.yaml and .env files."
#         )
#         return

#     logger.info("Starting database setup...")

#     try:
#         # Create database
#         await create_database(config)

#         # Setup schema
#         await setup_schema(config)

#         # Test connection
#         if await test_connection(config):
#             logger.info("Database setup completed successfully!")
#         else:
#             logger.error("Database setup completed but connection test failed")

#     except (asyncpg.PostgresError, ConnectionError, ValueError) as e:
#         logger.error("Database setup failed: %s", e)
#         raise


if __name__ == "__main__":
    asyncio.run(main())
