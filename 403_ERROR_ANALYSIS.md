# HTTP 403 Error Analysis and Solutions

## Problem Summary

Your Fannie Mae scraper was encountering numerous HTTP 403 (Forbidden) errors when trying to access certain URLs. These warnings appeared in your log output like:

```
2025-10-13 01:52:12,500 - __main__ - WARNING - HTTP 403 for https://www.fanniemae.com/media/document/pdf/safety-and-emergency-preparedness
```

## Root Causes

The 403 errors were occurring because:

1. **Access Restrictions**: Fannie Mae has implemented access controls that block certain URLs
2. **Rate Limiting**: The server was detecting and blocking automated requests
3. **Missing Headers**: Requests lacked realistic browser headers
4. **Aggressive Requesting**: Too many concurrent requests were being made
5. **Internal Documents**: Many 403 errors were for internal employee documents that require authentication

## Implemented Solutions

### 1. Enhanced HTTP Headers
- Added comprehensive browser headers including:
  - `Accept`, `Accept-Language`, `Accept-Encoding`
  - `DNT`, `Connection`, `Upgrade-Insecure-Requests`
  - `Sec-Fetch-*` headers for modern browser compatibility
  - `Cache-Control` and `Referer` headers

### 2. Improved Retry Logic
- **Exponential Backoff**: 403 errors now trigger exponential backoff (2, 4, 8 seconds)
- **Specialized 403 Handling**: Different retry strategy for forbidden errors
- **Better Logging**: More detailed logging for 403 attempts

### 3. Conservative Rate Limiting
- **Reduced Concurrent Requests**: From 10 to 5 concurrent requests
- **Increased Delays**: From 1.0 to 2.0 seconds between requests
- **Updated User Agent**: More recent Chrome user agent string

### 4. URL Filtering
- **Problematic URL Patterns**: Added filtering for known 403-prone URLs
- **Automatic Skipping**: URLs matching problematic patterns are skipped entirely
- **Comprehensive List**: Includes all URLs that were causing 403 errors in your logs

### 5. Better Error Tracking
- **Specific Error Types**: 403 errors are now logged as "http_403_forbidden"
- **Database Logging**: All 403 errors are recorded in the database for analysis

## Configuration Changes

The default configuration has been updated to be more conservative:

```python
max_concurrent_requests: int = 5  # Reduced from 10
request_delay: float = 2.0       # Increased from 1.0
user_agent: str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
```

## Expected Results

After these changes, you should see:

1. **Fewer 403 Warnings**: Most problematic URLs will be skipped entirely
2. **Better Success Rate**: More successful page scrapes
3. **Cleaner Logs**: Less noise from repeated 403 attempts
4. **More Realistic Behavior**: Requests will appear more like real browser traffic

## Monitoring Recommendations

1. **Watch the Logs**: Monitor for new 403 patterns that might need to be added to the filter list
2. **Success Rate**: Track the overall success rate of your scraping sessions
3. **Database Errors**: Check the `scraping_errors` table for patterns in 403 errors
4. **Performance**: Monitor if the reduced concurrency affects overall scraping speed

## Additional Recommendations

### Environment Configuration
Consider updating your `.env` file with these more conservative settings:

```env
SCRAPER_MAX_CONCURRENT_REQUESTS=5
SCRAPER_REQUEST_DELAY=2.0
SCRAPER_MAX_RETRIES=3
```

### Future Improvements
1. **Dynamic URL Filtering**: Learn from 403 errors to automatically add new patterns
2. **Session Management**: Implement session cookies for authenticated areas
3. **Proxy Rotation**: Use rotating proxies for high-volume scraping
4. **Respect robots.txt**: Ensure compliance with Fannie Mae's robots.txt file

## Testing the Changes

To test the improvements:

1. Run the scraper and monitor the logs
2. Check that problematic URLs are being skipped (you'll see "Skipping known problematic URL" messages)
3. Verify that 403 errors are now much less frequent
4. Monitor the overall success rate in your database

The changes should significantly reduce the 403 warnings you were seeing while maintaining effective scraping of accessible content.

