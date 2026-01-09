from http.server import BaseHTTPRequestHandler
import json
import requests
import re
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad
from urllib.parse import quote, urlparse, parse_qs, urljoin

class MasterHandler:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        })
        self.key = bytes.fromhex("6b69656d7469656e6d75613931316361")
        self.iv = bytes.fromhex("313233343536373839306f6975797472")
        self.origin = "https://watchout.rpmvid.com"

    def get_source_from_title(self, title):
        try:
            # Step 1: Search worker for Video ID
            search_url = f"https://hlsworker.watchoutofficial2006.workers.dev/?title={quote(title)}"
            res = self.session.get(search_url, timeout=10).json()
            if not res.get('result') or not res['result'].get('files'):
                return None
            video_id = res['result']['files'][0]['file_code']

            # Step 2: Get Encrypted API Response
            api_url = f"{self.origin}/api/v1/video?id={video_id}"
            enc_data = self.session.get(api_url, headers={"Referer": self.origin}).text
            
            # Step 3: Decrypt AES
            cipher = AES.new(self.key, AES.MODE_CBC, self.iv)
            decrypted = unpad(cipher.decrypt(bytes.fromhex(enc_data)), AES.block_size)
            return json.loads(decrypted).get('source')
        except Exception:
            return None

master_logic = MasterHandler()

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        # Parse the incoming request
        url_parts = urlparse(self.path)
        params = parse_qs(url_parts.query)
        
        title = params.get('title', [None])[0]
        proxy_url = params.get('url', [None])[0]

        try:
            # MODE A: If 'title' is provided, we search and get the master M3U8
            if title:
                target_url = master_logic.get_source_from_title(title)
            # MODE B: If 'url' is provided, we are proxying a segment or sub-playlist
            elif proxy_url:
                target_url = proxy_url
            else:
                self.send_error_res("Missing ?title= or ?url= parameter")
                return

            if not target_url:
                self.send_error_res("Could not find or decrypt the video source.")
                return

            # Fetch the actual content from the remote server
            resp = master_logic.session.get(target_url, headers={"Referer": master_logic.origin}, stream=True, timeout=15)
            content_type = resp.headers.get('Content-Type', '')

            # If it's a playlist (M3U8), we must rewrite all links to point back to our proxy
            if "mpegurl" in content_type.lower() or target_url.endswith(".m3u8"):
                m3u8_text = resp.text
                base_dir = target_url.rsplit('/', 1)[0] + '/'
                current_host = self.headers.get('Host', '')
                # Ensure the proxy links point back to this SAME script
                proxy_prefix = f"https://{current_host}/api/play?url="

                def rewrite_line(match):
                    found_url = match.group(1)
                    full_link = found_url if found_url.startswith('http') else urljoin(base_dir, found_url)
                    return f"{proxy_prefix}{quote(full_link)}"

                # Rewrite video segments and encryption keys
                m3u8_text = re.sub(r'^(?!#)(.+)$', rewrite_line, m3u8_text, flags=re.MULTILINE)
                m3u8_text = re.sub(r'URI="([^"]+)"', lambda m: f'URI="{rewrite_line(m)}"', m3u8_text)

                self.send_response(200)
                self.send_header('Content-Type', 'application/vnd.apple.mpegurl')
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
                self.wfile.write(m3u8_text.encode('utf-8'))

            # If it's a video segment (TS/MP4), stream the raw bytes
            else:
                self.send_response(200)
                self.send_header('Content-Type', content_type)
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
                self.wfile.write(resp.content)

        except Exception as e:
            self.send_error_res(f"Runtime Error: {str(e)}")

    def send_error_res(self, message):
        self.send_response(400)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps({"error": message}).encode('utf-8'))
