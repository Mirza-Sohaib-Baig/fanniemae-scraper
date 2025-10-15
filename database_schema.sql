-- Fannie Mae Web Scraper Database Schema
-- PostgreSQL Database Schema for storing scraped data from Fannie Mae website

-- Enable UUID extension for unique identifiers
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- Create database (run this separately if needed)
-- CREATE DATABASE fanniemae_scraper;

-- Main pages table to store all scraped pages
CREATE TABLE pages (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    url TEXT NOT NULL UNIQUE,
    title TEXT,
    content TEXT,
    useful_content TEXT, -- Extracted useful content (not full HTML)
    page_type VARCHAR(50), -- 'home', 'data', 'news', 'about', 'products', 'services', etc.
    section VARCHAR(100), -- 'single-family', 'multifamily', 'capital-markets', 'corporate', etc.
    scraped_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_modified TIMESTAMP,
    status_code INTEGER,
    content_length INTEGER,
    meta_description TEXT,
    meta_keywords TEXT,
    canonical_url TEXT,
    robots_meta TEXT,
    local_file_path TEXT, -- Path to downloaded file if it's a document
    file_type VARCHAR(20), -- Type of file if downloaded
    
    -- Enhanced metadata fields
    author TEXT, -- Article/Content author
    publish_date TIMESTAMP, -- Publication date
    modified_date TIMESTAMP, -- Last modified date
    category TEXT, -- Content category
    tags TEXT[], -- Array of tags
    language VARCHAR(10) DEFAULT 'en', -- Content language
    word_count INTEGER, -- Word count of useful content
    reading_time INTEGER, -- Estimated reading time in minutes
    social_media_links JSONB, -- Social media sharing links
    related_articles TEXT[], -- Related article URLs
    content_rating VARCHAR(20), -- Content rating if available
    content_source VARCHAR(100), -- Source of content
    content_license VARCHAR(100), -- License information
    geographic_scope VARCHAR(100), -- Geographic relevance
    target_audience VARCHAR(100), -- Target audience
    content_format VARCHAR(50), -- Format (article, press-release, report, etc.)
    
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Table for storing links found on pages
CREATE TABLE page_links (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    source_page_id UUID REFERENCES pages(id) ON DELETE CASCADE,
    target_url TEXT NOT NULL,
    link_text TEXT,
    link_type VARCHAR(50), -- 'internal', 'external', 'email', 'phone'
    anchor_text TEXT,
    rel_attributes TEXT, -- 'nofollow', 'sponsored', etc.
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Table for storing images found on pages
CREATE TABLE page_images (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    page_id UUID REFERENCES pages(id) ON DELETE CASCADE,
    image_url TEXT NOT NULL,
    alt_text TEXT,
    title TEXT,
    width INTEGER,
    height INTEGER,
    file_size INTEGER,
    file_type VARCHAR(20),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Table for storing downloadable files (PDFs, documents, etc.)
CREATE TABLE page_documents (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    page_id UUID REFERENCES pages(id) ON DELETE CASCADE,
    document_url TEXT NOT NULL,
    document_name TEXT,
    file_type VARCHAR(20),
    file_size INTEGER,
    download_path TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Table for storing news articles and press releases
CREATE TABLE news_articles (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    page_id UUID REFERENCES pages(id) ON DELETE CASCADE,
    headline TEXT NOT NULL,
    summary TEXT,
    author TEXT,
    publish_date DATE,
    article_type VARCHAR(50), -- 'press-release', 'news', 'announcement', 'blog'
    tags TEXT[], -- Array of tags
    featured_image_url TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Table for storing financial data and reports
CREATE TABLE financial_data (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    page_id UUID REFERENCES pages(id) ON DELETE CASCADE,
    data_type VARCHAR(100), -- 'loan-performance', 'issuance-data', 'financial-results', etc.
    report_period VARCHAR(50), -- 'Q1-2024', '2024', etc.
    data_category VARCHAR(100), -- 'single-family', 'multifamily', 'capital-markets'
    file_url TEXT,
    file_type VARCHAR(20),
    data_points JSONB, -- Store structured data as JSON
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Table for storing product and service information
CREATE TABLE products_services (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    page_id UUID REFERENCES pages(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT,
    category VARCHAR(100), -- 'lending', 'technology', 'data', 'analytics'
    target_audience VARCHAR(100), -- 'lenders', 'investors', 'borrowers'
    features TEXT[],
    pricing_info TEXT,
    availability_status VARCHAR(50),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Table for storing contact information
CREATE TABLE contact_info (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    page_id UUID REFERENCES pages(id) ON DELETE CASCADE,
    contact_type VARCHAR(50), -- 'phone', 'email', 'address', 'social'
    contact_value TEXT NOT NULL,
    department VARCHAR(100),
    purpose VARCHAR(100), -- 'general', 'support', 'sales', 'media'
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Table for storing form information
CREATE TABLE forms (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    page_id UUID REFERENCES pages(id) ON DELETE CASCADE,
    form_name TEXT,
    form_action TEXT,
    form_method VARCHAR(10),
    form_fields JSONB, -- Store form fields as JSON
    purpose VARCHAR(100),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Table for storing scraping sessions and logs
CREATE TABLE scraping_sessions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    session_name VARCHAR(100),
    start_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    end_time TIMESTAMP,
    total_pages INTEGER DEFAULT 0,
    successful_pages INTEGER DEFAULT 0,
    failed_pages INTEGER DEFAULT 0,
    status VARCHAR(20) DEFAULT 'running', -- 'running', 'completed', 'failed', 'paused'
    error_log TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Table for storing scraping errors
CREATE TABLE scraping_errors (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    session_id UUID REFERENCES scraping_sessions(id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    error_type VARCHAR(100),
    error_message TEXT,
    http_status_code INTEGER,
    occurred_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Table for storing sitemap information
CREATE TABLE sitemap_urls (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    sitemap_url TEXT NOT NULL,
    page_url TEXT NOT NULL,
    last_modified TIMESTAMP,
    change_frequency VARCHAR(20),
    priority DECIMAL(3,2),
    discovered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Create indexes for better query performance
CREATE INDEX idx_pages_url ON pages(url);
CREATE INDEX idx_pages_type ON pages(page_type);
CREATE INDEX idx_pages_section ON pages(section);
CREATE INDEX idx_pages_scraped_at ON pages(scraped_at);
CREATE INDEX idx_pages_created_at ON pages(created_at);

CREATE INDEX idx_page_links_source ON page_links(source_page_id);
CREATE INDEX idx_page_links_target ON page_links(target_url);
CREATE INDEX idx_page_links_type ON page_links(link_type);

CREATE INDEX idx_page_images_page ON page_images(page_id);
CREATE INDEX idx_page_images_type ON page_images(file_type);

CREATE INDEX idx_news_articles_date ON news_articles(publish_date);
CREATE INDEX idx_news_articles_type ON news_articles(article_type);
CREATE INDEX idx_news_articles_tags ON news_articles USING GIN(tags);

CREATE INDEX idx_financial_data_type ON financial_data(data_type);
CREATE INDEX idx_financial_data_category ON financial_data(data_category);
CREATE INDEX idx_financial_data_period ON financial_data(report_period);
CREATE INDEX idx_financial_data_points ON financial_data USING GIN(data_points);

CREATE INDEX idx_products_category ON products_services(category);
CREATE INDEX idx_products_audience ON products_services(target_audience);
CREATE INDEX idx_products_features ON products_services USING GIN(features);

CREATE INDEX idx_contact_type ON contact_info(contact_type);
CREATE INDEX idx_contact_department ON contact_info(department);

CREATE INDEX idx_forms_page ON forms(page_id);
CREATE INDEX idx_forms_purpose ON forms(purpose);

CREATE INDEX idx_sessions_status ON scraping_sessions(status);
CREATE INDEX idx_sessions_start_time ON scraping_sessions(start_time);

-- Table for tracking downloaded files to avoid re-downloading
CREATE TABLE downloaded_files (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    original_url TEXT NOT NULL UNIQUE,
    local_file_path TEXT NOT NULL,
    file_type VARCHAR(20),
    file_size INTEGER,
    download_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_accessed TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    download_successful BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Indexes for efficient querying
CREATE INDEX idx_downloaded_files_url ON downloaded_files(original_url);
CREATE INDEX idx_downloaded_files_path ON downloaded_files(local_file_path);
CREATE INDEX idx_downloaded_files_type ON downloaded_files(file_type);
CREATE INDEX idx_downloaded_files_date ON downloaded_files(download_date);

CREATE INDEX idx_errors_session ON scraping_errors(session_id);
CREATE INDEX idx_errors_type ON scraping_errors(error_type);
CREATE INDEX idx_errors_occurred_at ON scraping_errors(occurred_at);

CREATE INDEX idx_sitemap_urls_sitemap ON sitemap_urls(sitemap_url);
CREATE INDEX idx_sitemap_urls_page ON sitemap_urls(page_url);

-- Create a function to update the updated_at timestamp
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = CURRENT_TIMESTAMP;
    RETURN NEW;
END;
$$ language 'plpgsql';

-- Create trigger to automatically update updated_at column
CREATE TRIGGER update_pages_updated_at BEFORE UPDATE ON pages
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- Create views for common queries
CREATE VIEW recent_pages AS
SELECT 
    id,
    url,
    title,
    page_type,
    section,
    scraped_at,
    status_code
FROM pages
WHERE scraped_at >= CURRENT_DATE - INTERVAL '7 days'
ORDER BY scraped_at DESC;

CREATE VIEW page_statistics AS
SELECT 
    page_type,
    section,
    COUNT(*) as page_count,
    AVG(content_length) as avg_content_length,
    MAX(scraped_at) as last_scraped
FROM pages
GROUP BY page_type, section
ORDER BY page_count DESC;

CREATE VIEW news_summary AS
SELECT 
    na.id,
    na.headline,
    na.publish_date,
    na.article_type,
    p.url,
    p.scraped_at
FROM news_articles na
JOIN pages p ON na.page_id = p.id
ORDER BY na.publish_date DESC;

-- Create a function to get pages by filters
CREATE OR REPLACE FUNCTION get_filtered_pages(
    p_page_type VARCHAR DEFAULT NULL,
    p_section VARCHAR DEFAULT NULL,
    p_date_from TIMESTAMP DEFAULT NULL,
    p_date_to TIMESTAMP DEFAULT NULL,
    p_limit INTEGER DEFAULT 100,
    p_offset INTEGER DEFAULT 0
)
RETURNS TABLE (
    id UUID,
    url TEXT,
    title TEXT,
    page_type VARCHAR,
    section VARCHAR,
    scraped_at TIMESTAMP,
    content_length INTEGER
) AS $$
BEGIN
    RETURN QUERY
    SELECT 
        p.id,
        p.url,
        p.title,
        p.page_type,
        p.section,
        p.scraped_at,
        p.content_length
    FROM pages p
    WHERE 
        (p_page_type IS NULL OR p.page_type = p_page_type)
        AND (p_section IS NULL OR p.section = p_section)
        AND (p_date_from IS NULL OR p.scraped_at >= p_date_from)
        AND (p_date_to IS NULL OR p.scraped_at <= p_date_to)
    ORDER BY p.scraped_at DESC
    LIMIT p_limit
    OFFSET p_offset;
END;
$$ LANGUAGE plpgsql;

-- Insert some sample data for testing
INSERT INTO scraping_sessions (session_name, status) VALUES 
('Initial Setup', 'completed'),
('Daily Scrape', 'running');

-- Create a function to clean old data (for maintenance)
CREATE OR REPLACE FUNCTION clean_old_data(days_to_keep INTEGER DEFAULT 90)
RETURNS INTEGER AS $$
DECLARE
    deleted_count INTEGER;
BEGIN
    -- Delete old scraping errors
    DELETE FROM scraping_errors 
    WHERE occurred_at < CURRENT_DATE - INTERVAL '1 day' * days_to_keep;
    
    GET DIAGNOSTICS deleted_count = ROW_COUNT;
    
    RETURN deleted_count;
END;
$$ LANGUAGE plpgsql;


