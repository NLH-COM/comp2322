# comp2322
# Comp2322 Multi-threaded Web Server

## Author
- Name: HUA YUJING
- Student ID: 24103325D

## Requirements
- Python 3.6 or higher

## How to Run
1. Clone or download this repository.
2. Place your web files (HTML, images) inside the `www/` folder.
3. Run the server: python server.py
4. Open a browser and visit: `http://127.0.0.1:8080/`

## Features
- Multi-threaded request handling
- GET and HEAD methods
- Supports text and image files with correct MIME types
- Five response statuses: 200, 400, 403, 404, 304
- Last-Modified and If-Modified-Since cache validation
- Persistent (keep-alive) and non-persistent connections
- Thread-safe request logging to `server.log`
- Path traversal prevention

## Configuration
Edit the variables at the top of `server.py` to change host, port, or web root.
