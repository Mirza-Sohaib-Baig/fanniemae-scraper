# Fannie Mae Web Scraper

A comprehensive web scraper for extracting data from Fannie Mae's website with a well-structured PostgreSQL database schema for efficient data filtering and analysis.

## Features

- **Comprehensive Data Extraction**: Scrapes pages, links, images, documents, forms, contact info, news articles, financial data, and products/services
- **Robust Error Handling**: Implements retry logic, rate limiting, and comprehensive error logging
- **Database Integration**: Stores all scraped data in a structured PostgreSQL database with proper indexing
- **Async/Await Support**: High-performance asynchronous scraping with concurrent request handling
- **Configurable**: YAML-based configuration for easy customization
- **Monitoring**: Built-in logging and session tracking
- **Data Filtering**: Rich database schema with views and functions for efficient data querying

## Database Schema

The scraper uses a comprehensive PostgreSQL schema with the following main tables:

### Core Tables
- **pages**: Main table storing all scraped pages with metadata
- **page_links**: All links found on pages (internal/external/email/phone)
- **page_images**: Images with metadata (alt text, dimensions, etc.)
- **page_documents**: Downloadable files (PDFs, documents, etc.)

### Content-Specific Tables
- **news_articles**: News articles and press releases
- **financial_data**: Financial reports and data with JSONB storage
- **products_services**: Product and service information
- **contact_info**: Contact information (phone, email, addresses)
- **forms**: Form data and field information

### Operational Tables
- **scraping_sessions**: Track scraping sessions and statistics
- **scraping_errors**: Detailed error logging
- **sitemap_urls**: Sitemap URL tracking

## Installation

1. **Clone the repository**:
   ```bash
   git clone <repository-url>
   cd fanniemae-scraper
   ```

2. **Install Python dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

3. **Set up PostgreSQL database**:
   ```bash
   # Install PostgreSQL (Ubuntu/Debian)
   sudo apt-get install postgresql postgresql-contrib
   
   # Or use Docker
   docker run --name fanniemae-db -e POSTGRES_PASSWORD=your_password -p 5432:5432 -d postgres:13
   ```

4. **Configure the application**:
   ```bash
   # Create .env file from template
   cp env.example .env
   # Then edit .env with your database credentials
   nano .env
   ```

5. **Set up the database schema**:
   ```bash
   python database_setup.py
   ```

## Configuration

The scraper supports multiple configuration methods:

### 1. Environment Variables (.env file) - Recommended
Create a `.env` file with your credentials:

```bash
# Database Configuration
DB_HOST=localhost
DB_PORT=5432
DB_NAME=fanniemae_scraper
DB_USER=your_username
DB_PASSWORD=your_password

# Scraping Configuration (optional overrides)
SCRAPER_BASE_URL=https://www.fanniemae.com
SCRAPER_MAX_CONCURRENT_REQUESTS=10
SCRAPER_REQUEST_DELAY=1.0
SCRAPER_TIMEOUT=30
SCRAPER_MAX_RETRIES=3
```

### 2. Environment Configuration
Edit your `.env` file to customize the scraper settings. All configuration options are available as environment variables.

### 3. Configuration Options
All configuration is done through environment variables in the `.env` file. See `env.example` for all available options.

**Note**: All configuration is managed through environment variables, providing a secure way to manage credentials.

## Usage

### Basic Scraping

```bash
# Run the scraper
python scraper.py
```

### Database Queries

The database schema includes several useful views and functions for filtering data:

```sql
-- Get recent pages
SELECT * FROM recent_pages;

-- Get page statistics by type and section
SELECT * FROM page_statistics;

-- Get news articles
SELECT * FROM news_summary;

-- Filter pages with custom function
SELECT * FROM get_filtered_pages(
    p_page_type := 'news',
    p_section := 'corporate',
    p_date_from := '2024-01-01'::timestamp,
    p_limit := 50
);

-- Get scraping statistics
SELECT * FROM get_page_stats();
```

### Example Backend Integration

```python
import asyncpg
import asyncio

async def get_filtered_data():
    conn = await asyncpg.connect("postgresql://user:pass@localhost/fanniemae_scraper")
    
    # Get all news articles from last 30 days
    news = await conn.fetch("""
        SELECT na.headline, na.publish_date, p.url, p.scraped_at
        FROM news_articles na
        JOIN pages p ON na.page_id = p.id
        WHERE na.publish_date >= CURRENT_DATE - INTERVAL '30 days'
        ORDER BY na.publish_date DESC
    """)
    
    # Get financial data by category
    financial_data = await conn.fetch("""
        SELECT data_type, data_category, data_points
        FROM financial_data
        WHERE data_category = 'single-family'
        ORDER BY created_at DESC
    """)
    
    await conn.close()
    return news, financial_data
```

## Data Filtering Examples

### Filter by Page Type
```sql
SELECT url, title, scraped_at 
FROM pages 
WHERE page_type = 'news' 
ORDER BY scraped_at DESC;
```

### Filter by Section
```sql
SELECT url, title, content_length 
FROM pages 
WHERE section = 'single-family' 
AND content_length > 1000;
```

### Filter by Date Range
```sql
SELECT * FROM pages 
WHERE scraped_at BETWEEN '2024-01-01' AND '2024-12-31'
AND page_type IN ('data', 'news');
```

### Filter Financial Data
```sql
SELECT data_type, report_period, data_points
FROM financial_data
WHERE data_category = 'multifamily'
AND report_period LIKE '2024%';
```

### Filter Contact Information
```sql
SELECT contact_type, contact_value, department
FROM contact_info ci
JOIN pages p ON ci.page_id = p.id
WHERE p.section = 'corporate'
AND contact_type = 'email';
```

## Monitoring and Logging

The scraper provides comprehensive logging:

- **Session Tracking**: Each scraping session is tracked with statistics
- **Error Logging**: Detailed error information with HTTP status codes
- **Performance Metrics**: Request timing and success rates
- **Data Quality**: Content length and structure validation

View logs:
```bash
tail -f scraper.log
```

## Database Maintenance

### Clean Old Data
```sql
-- Clean errors older than 30 days
SELECT clean_old_data(30);
```

### Update Statistics
```sql
-- Refresh materialized views (if using them)
REFRESH MATERIALIZED VIEW page_statistics;
```

## API Integration

The database schema is designed to work seamlessly with backend APIs. Example FastAPI integration:

```python
from fastapi import FastAPI
import asyncpg

app = FastAPI()

@app.get("/pages")
async def get_pages(page_type: str = None, section: str = None, limit: int = 100):
    conn = await asyncpg.connect(DATABASE_URL)
    pages = await conn.fetch(
        "SELECT * FROM get_filtered_pages($1, $2, NULL, NULL, $3, 0)",
        page_type, section, limit
    )
    await conn.close()
    return [dict(page) for page in pages]

@app.get("/news")
async def get_news(limit: int = 50):
    conn = await asyncpg.connect(DATABASE_URL)
    news = await conn.fetch(
        "SELECT * FROM news_summary ORDER BY publish_date DESC LIMIT $1",
        limit
    )
    await conn.close()
    return [dict(article) for article in news]
```

## Performance Considerations

- **Concurrent Requests**: Configurable concurrent request limit (default: 10)
- **Rate Limiting**: Built-in delay between requests (default: 1 second)
- **Database Indexing**: Comprehensive indexes for fast queries
- **Connection Pooling**: Efficient database connection management
- **Memory Management**: Streaming content processing for large pages

## Error Handling

The scraper includes robust error handling:

- **Retry Logic**: Automatic retry for failed requests
- **Timeout Handling**: Configurable request timeouts
- **Database Rollback**: Transaction safety for data integrity
- **Error Classification**: Categorized error types for analysis

## Legal and Ethical Considerations

- **Respect robots.txt**: Configurable robots.txt compliance
- **Rate Limiting**: Built-in delays to avoid overwhelming servers
- **Terms of Service**: Ensure compliance with Fannie Mae's terms
- **Data Usage**: Use scraped data responsibly and legally

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests if applicable
5. Submit a pull request

## License

This project is for educational and research purposes. Please ensure compliance with all applicable laws and terms of service when using this scraper.

## Troubleshooting

### Common Installation Issues

**Python Version Compatibility**:
- Ensure you're using Python 3.8 or higher
- Some packages may require Python 3.9+ for optimal performance

**Package Installation Errors**:
```bash
# If you get version conflicts, try installing minimal requirements first
pip install -r requirements-minimal.txt

# Then install additional packages as needed
pip install fastapi uvicorn  # For web interface
pip install pandas numpy     # For data analysis
```

**Database Connection Issues**:
- Verify PostgreSQL is running: `sudo systemctl status postgresql`
- Check database credentials in `.env` file
- Ensure the database exists: `createdb fanniemae_scraper`

**Permission Errors**:
```bash
# On Linux/Mac, you might need to install psycopg2 dependencies
sudo apt-get install libpq-dev python3-dev  # Ubuntu/Debian
brew install postgresql                      # macOS
```

### Runtime Issues

**Memory Issues with Large Sites**:
- Reduce `SCRAPER_MAX_CONCURRENT_REQUESTS` in .env file
- Increase `SCRAPER_REQUEST_DELAY` to slow down scraping
- Use `SCRAPER_MAX_PAGES_PER_SESSION` to limit pages per run

**Rate Limiting**:
- Increase `request_delay` if getting blocked
- Reduce `max_concurrent_requests`
- Check if the site has changed their robots.txt

**Database Performance**:
- Run `ANALYZE` on tables after large scraping sessions
- Consider adding more indexes for your specific queries
- Monitor database size and clean old data regularly

## Support

For issues and questions:
1. Check the logs in `scraper.log`
2. Review the database error logs
3. Ensure your configuration is correct
4. Check network connectivity and database access
5. Verify Python version compatibility (3.8+)
6. Try installing minimal requirements first if having package conflicts
