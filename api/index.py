from http.server import BaseHTTPRequestHandler
import json
import requests
import re
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad
from urllib.parse import quote, urlparse, parse_qs, urljoin

class MasterExtractor:
    def __init__(self):
        self.session = requests.Session()
        # Set a common browser User-Agent to prevent blocking
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        })
        # Hardcoded Keys for the decryption logic provided
        self.key = bytes.fromhex("6b69656d7469656e6d75613931316361")
        self.iv = bytes.fromhex("313233343536373839306f6975797472")
        self.origin = "https://watchout.rpmvid.com"

    def get_stream(self, title):
        """Finds the video ID and decrypts the final M3U8 source link."""
        try:
            # 1. Search for Title via Worker
            search_url = f"https://hlsworker.watchoutofficial2006.workers.dev/?title={quote(title)}"
            res = self.session.get(search_url, timeout=10).json()
            
            # Defensive check to prevent crash if no results
            if not res.get('result') or not res['result'].get('files'):
                return None
            
            video_id = res['result']['files'][0]['file_code']

            # 2. Get Encrypted Data from API
            api_url = f"{self.origin}/api/v1/video?id={video_id}"
            enc_data = self.session.get(api_url, headers={"Referer": self.origin}).text
            
            # 3. Decrypt AES-CBC
            cipher = AES.new(self.key, AES.MODE_CBC, self.iv)
            decrypted = unpad(cipher.decrypt(bytes.fromhex(enc_data)), AES.block_size)
            return json.loads(decrypted).get('source')
        except Exception:
            return None

master = MasterExtractor()

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url_parts = urlparse(self.path)
        qs = parse_qs(url_parts.query)
        
        # Route logic: title for initial search, url for the recursive segment proxy
        title = qs.get('title', [None])[0]
        proxy_url = qs.get('url', [None])[0]

        try:
            # Determine if we are starting a search or fetching a proxied URL
            target = master.get_stream(title) if title else proxy_url
            
            if not target:
                self.send_response(404)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"error": "Video search failed or URL missing"}).encode())
                return

            # Request the file with the bypass headers required by the source
            resp = master.session.get(target, headers={"Referer": master.origin}, stream=True, timeout=20)
            c_type = resp.headers.get('Content-Type', '')

            # IF PLAYLIST: Rewrite all internal links to come back through THIS script
            if "mpegurl" in c_type.lower() or target.endswith(".m3u8"):
                text = resp.text
                base = target.rsplit('/', 1)[0] + '/'
                host = self.headers.get('Host')
                # Route back to /api/play as defined in your vercel.json
                proxy_path = f"https://{host}/api/play?url="

                def fix_url(match):
                    u = match.group(1)
                    # Convert relative paths to absolute before proxying
                    full = u if u.startswith('http') else urljoin(base, u)
                    return f"{proxy_path}{quote(full)}"

                # Rewrite segment lines (not starting with #)
                text = re.sub(r'^(?!#)(.+)$', fix_url, text, flags=re.MULTILINE)
                # Rewrite URI references (Keys, Maps, etc.)
                text = re.sub(r'URI="([^"]+)"', lambda m: f'URI="{fix_url(m)}"', text)

                self.send_response(200)
                self.send_header('Content-Type', 'application/vnd.apple.mpegurl')
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
                self.wfile.write(text.encode())
            
            # IF BINARY (TS/MP4/M4S): Stream raw video data directly
            else:
                self.send_response(200)
                self.send_header('Content-Type', c_type)
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
                # Use raw content to preserve binary integrity
                self.wfile.write(resp.content)

        except Exception as e:
            # Catch runtime errors to prevent the 500 Serverless crash screen
            self.send_response(500)
            self.send_header('Content-Type', 'text/plain')
            self.end_headers()
            self.wfile.write(f"Internal Master Error: {str(e)}".encode())
