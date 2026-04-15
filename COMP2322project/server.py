import socket
import threading
import os
import sys
import time
import logging
import mimetypes
from urllib.parse import unquote

# ------------------ Configuration ------------------
HOST = '127.0.0.1'
PORT = 8080
BASE_DIR = os.path.join(os.path.dirname(__file__), 'www')   # Web root directory
LOG_FILE = 'server.log'
MAX_REQUEST_SIZE = 8192                                     # 8KB max request size
KEEP_ALIVE_TIMEOUT = 5                                      # seconds for keep-alive
MAX_KEEP_ALIVE_REQUESTS = 10                                # max requests per connection
# ---------------------------------------------------

# Ensure the web root exists
if not os.path.exists(BASE_DIR):
    os.makedirs(BASE_DIR)

# Thread-safe logging
log_lock = threading.Lock()
logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format='%(asctime)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

def log_request(client_ip, method, path, status_code):
    """Write one line to the log file in thread-safe manner."""
    with log_lock:
        logging.info(f"{client_ip} - {method} {path} - {status_code}")

def get_mime_type(file_path):
    """Return MIME type for a given file path."""
    mime_type, _ = mimetypes.guess_type(file_path)
    return mime_type or 'application/octet-stream'

def format_date(timestamp=None):
    """Format a timestamp as HTTP-date (RFC 1123)."""
    if timestamp is None:
        timestamp = time.time()
    return time.strftime('%a, %d %b %Y %H:%M:%S GMT', time.gmtime(timestamp))

def parse_http_date(date_str):
    """Parse an HTTP-date string into a timestamp. Returns None if parsing fails."""
    try:
        # Try common formats (RFC 1123, RFC 850, asctime)
        import email.utils
        parsed = email.utils.parsedate_to_datetime(date_str)
        return parsed.timestamp()
    except (ValueError, TypeError):
        return None

class HTTPRequest:
    """Parsed HTTP request."""
    def __init__(self, raw_data):
        self.method = None
        self.path = None
        self.version = None
        self.headers = {}
        self.raw = raw_data
        self._parse()

    def _parse(self):
        lines = self.raw.split('\r\n')
        if not lines:
            return
        # Request line
        request_line = lines[0].split()
        if len(request_line) != 3:
            raise ValueError("Malformed request line")
        self.method, raw_path, self.version = request_line
        # Decode URL-encoded path and remove query string
        self.path = unquote(raw_path.split('?', 1)[0])

        # Headers
        for line in lines[1:]:
            if line == '':
                break
            if ': ' in line:
                key, value = line.split(': ', 1)
                self.headers[key.lower()] = value

class HTTPResponse:
    """Builds and sends HTTP response."""
    def __init__(self, client_socket, client_addr):
        self.socket = client_socket
        self.addr = client_addr
        self.status_code = 200
        self.headers = {
            'Server': 'Comp2322-Server',
            'Date': format_date(),
            'Connection': 'close'  # default to close
        }
        self.body = b''

    def set_status(self, code):
        self.status_code = code

    def set_header(self, key, value):
        self.headers[key] = value

    def set_body(self, data):
        self.body = data
        self.set_header('Content-Length', str(len(data)))

    def send(self):
        """Send the response to the client."""
        status_line = f"HTTP/1.1 {self.status_code} {self._reason_phrase()}"
        header_lines = [f"{k}: {v}" for k, v in self.headers.items()]
        response = (status_line + '\r\n' + '\r\n'.join(header_lines) + '\r\n\r\n').encode()
        self.socket.sendall(response)
        if self.body:
            self.socket.sendall(self.body)
        # Log after sending
        log_request(self.addr[0], 'GET' if self.status_code else 'HEAD', self._request_path, self.status_code)

    def _reason_phrase(self):
        phrases = {
            200: 'OK',
            304: 'Not Modified',
            400: 'Bad Request',
            403: 'Forbidden',
            404: 'Not Found'
        }
        return phrases.get(self.status_code, 'Unknown')

class WebServer:
    def __init__(self, host=HOST, port=PORT):
        self.host = host
        self.port = port
        self.server_socket = None

    def start(self):
        """Start the server and listen for incoming connections."""
        self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_socket.bind((self.host, self.port))
        self.server_socket.listen(10)
        print(f"[Server] Running on http://{self.host}:{self.port}/")
        print(f"[Server] Serving files from: {BASE_DIR}")
        print(f"[Server] Press Ctrl+C to stop.\n")

        try:
            while True:
                client_sock, addr = self.server_socket.accept()
                # Handle each connection in a separate thread
                thread = threading.Thread(target=self.handle_connection, args=(client_sock, addr))
                thread.daemon = True
                thread.start()
        except KeyboardInterrupt:
            print("\n[Server] Shutting down...")
        finally:
            if self.server_socket:
                self.server_socket.close()

    def handle_connection(self, client_sock, addr):
        """Handle a client connection, supporting keep-alive for multiple requests."""
        request_count = 0
        client_sock.settimeout(KEEP_ALIVE_TIMEOUT)

        try:
            while request_count < MAX_KEEP_ALIVE_REQUESTS:
                # Receive request data
                data = b''
                while True:
                    try:
                        chunk = client_sock.recv(MAX_REQUEST_SIZE)
                        if not chunk:
                            break
                        data += chunk
                        if b'\r\n\r\n' in data:
                            break
                    except socket.timeout:
                        break
                if not data:
                    break

                try:
                    request = HTTPRequest(data.decode('utf-8', errors='ignore'))
                except Exception:
                    # 400 Bad Request
                    resp = HTTPResponse(client_sock, addr)
                    resp.set_status(400)
                    resp.set_header('Connection', 'close')
                    resp.send()
                    break

                # Process request and build response
                resp = HTTPResponse(client_sock, addr)
                self.handle_request(request, resp)
                resp.send()

                request_count += 1

                # Check connection header
                conn_header = request.headers.get('connection', '').lower()
                if conn_header == 'close' or resp.headers.get('Connection', '').lower() == 'close':
                    break
                # If client didn't ask for keep-alive, we default to close
                if 'keep-alive' not in conn_header:
                    break

        except Exception as e:
            # Unexpected error, close connection
            pass
        finally:
            client_sock.close()

    def handle_request(self, request, response):
        print(f"[DEBUG] Raw path from request: {request.path}")
        safe_path = os.path.normpath(os.path.join(BASE_DIR, request.path.lstrip('/')))
        print(f"[DEBUG] Safe path after join: {safe_path}")
        print(f"[DEBUG] BASE_DIR abs path: {os.path.abspath(BASE_DIR)}")
        if not safe_path.startswith(os.path.abspath(BASE_DIR)):
            print("[DEBUG] 403 triggered")
            response.set_status(403)
            response.set_header('Connection', 'close')
            return
        
    def handle_request(self, request, response):
        """Main request dispatching logic."""
        # Only GET and HEAD are supported
        if request.method not in ('GET', 'HEAD'):
            response.set_status(400)
            response.set_header('Connection', 'close')
            return

        # Sanitize path to prevent directory traversal
        safe_path = os.path.normpath(os.path.join(BASE_DIR, request.path.lstrip('/')))
        if not safe_path.startswith(os.path.abspath(BASE_DIR)):
            response.set_status(403)
            response.set_header('Connection', 'close')
            return

        # If path is a directory, try index.html
        if os.path.isdir(safe_path):
            safe_path = os.path.join(safe_path, 'index.html')

        # Check file existence
        if not os.path.exists(safe_path):
            response.set_status(404)
            return

        # Check read permission
        if not os.access(safe_path, os.R_OK):
            response.set_status(403)
            return

        # Get file stats (for Last-Modified and cache validation)
        file_stat = os.stat(safe_path)
        last_modified = format_date(file_stat.st_mtime)
        response.set_header('Last-Modified', last_modified)

        # Handle If-Modified-Since (cache validation)
        if 'if-modified-since' in request.headers:
            if_modified = parse_http_date(request.headers['if-modified-since'])
            if if_modified and if_modified >= file_stat.st_mtime:
                response.set_status(304)
                # No body for 304
                return

        # Set MIME type
        mime_type = get_mime_type(safe_path)
        response.set_header('Content-Type', mime_type)

        # For HEAD method, we don't send body, but we need content-length
        if request.method == 'HEAD':
            response.set_header('Content-Length', str(file_stat.st_size))
            return

        # GET: read file and send body
        try:
            with open(safe_path, 'rb') as f:
                content = f.read()
            response.set_body(content)
            response.set_status(200)
        except Exception:
            response.set_status(403)  # Permission or IO error

        # Handle Connection header
        client_conn = request.headers.get('connection', '').lower()
        if 'keep-alive' in client_conn:
            response.set_header('Connection', 'keep-alive')
            response.set_header('Keep-Alive', f'timeout={KEEP_ALIVE_TIMEOUT}, max={MAX_KEEP_ALIVE_REQUESTS}')
        else:
            response.set_header('Connection', 'close')

# ------------------ Entry Point ------------------
if __name__ == '__main__':
    # Initialize MIME types
    mimetypes.init()
    server = WebServer()
    server.start()