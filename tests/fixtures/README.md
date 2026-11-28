# Test fixtures

Captured on 2026-11-21, directly (no proxy), one plain `GET` each, saved byte for byte:

- `books_index.html`: `http://books.toscrape.com/` (51,294 bytes). The home page, page 1 of 50: 20 books.
- `books_page_2.html`: `http://books.toscrape.com/catalogue/page-2.html` (50,877 bytes). Page 2 of 50: 20 books.

books.toscrape.com is a public practice site for scraping exercises. Both pages came back as `Content-Type: text/html` with no charset; the charset (UTF-8) is only in the page's `<meta>` tag. The mock proxy sends them with the same header, so the tests see what a real response looks like.

Nothing in this folder is hand-built.
