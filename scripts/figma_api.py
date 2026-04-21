import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


class FigmaAPIError(Exception):
    def __init__(self, status, body):
        super().__init__(f"HTTP {status}: {body}")
        self.status = status
        self.body = body


class FigmaAPI:
    BASE_URL = "https://api.figma.com/v1"

    def __init__(self):
        self.api_key = os.environ.get("FIGMA_API_KEY", "")
        self.oauth_token = os.environ.get("FIGMA_OAUTH_TOKEN", "")
        self.use_oauth = bool(self.oauth_token)
        if not self.api_key and not self.oauth_token:
            print("Error: Set FIGMA_API_KEY or FIGMA_OAUTH_TOKEN", file=sys.stderr)
            print("Add to ~/.claude/settings.json:", file=sys.stderr)
            print('  {"env": {"FIGMA_API_KEY": "your-figma-token"}}', file=sys.stderr)
            sys.exit(1)

    def _get_auth_headers(self):
        if self.use_oauth:
            return {"Authorization": f"Bearer {self.oauth_token}"}
        return {"X-Figma-Token": self.api_key}

    def _request(self, endpoint, raise_on_error=False):
        url = f"{self.BASE_URL}{endpoint}"
        headers = self._get_auth_headers()
        for attempt in range(3):
            req = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    return json.loads(resp.read().decode())
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    retry_after = e.headers.get("Retry-After")
                    wait = float(retry_after) if retry_after else (2 ** attempt)
                    if wait > 60:
                        error_body = e.read().decode()
                        msg = f"Rate limited for {wait}s (~{wait/3600:.1f}h). Retry-After too long to wait. Response: {error_body}"
                        if raise_on_error:
                            raise FigmaAPIError(429, msg)
                        print(msg, file=sys.stderr)
                        sys.exit(1)
                    if attempt < 2:
                        print(f"Rate limited, retrying in {wait}s...", file=sys.stderr)
                        time.sleep(wait)
                        continue
                error_body = e.read().decode()
                if raise_on_error:
                    raise FigmaAPIError(e.code, error_body)
                print(f"Error {e.code}: {error_body}", file=sys.stderr)
                sys.exit(1)

    def get_raw_file(self, file_key, depth=None):
        endpoint = f"/files/{file_key}"
        if depth:
            endpoint += f"?depth={depth}"
        return self._request(endpoint)

    def get_raw_node(self, file_key, node_id, depth=None):
        endpoint = f"/files/{file_key}/nodes?ids={urllib.parse.quote(node_id)}"
        if depth:
            endpoint += f"&depth={depth}"
        return self._request(endpoint)

    def get_image_fill_urls(self, file_key):
        resp = self._request(f"/files/{file_key}/images")
        return resp.get("meta", {}).get("images", {})

    def get_raw_variables(self, file_key):
        """GET /v1/files/:key/variables/local — returns design tokens.

        Requires a paid Figma plan; raises FigmaAPIError on non-2xx.
        Callers should treat failure as non-fatal.
        """
        return self._request(f"/files/{file_key}/variables/local", raise_on_error=True)

    def get_node_render_urls(self, file_key, node_ids, fmt="png", scale=2):
        if not node_ids:
            return {}
        ids = ",".join(node_ids)
        if fmt == "png":
            endpoint = f"/images/{file_key}?ids={urllib.parse.quote(ids)}&format=png&scale={scale}"
        else:
            endpoint = (
                f"/images/{file_key}?ids={urllib.parse.quote(ids)}"
                f"&format=svg&svg_outline_text=true&svg_simplify_stroke=true"
            )
        resp = self._request(endpoint)
        images = resp.get("images", {})
        return {k: v for k, v in images.items() if v}

    def download_file(self, url, dest_path):
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=60) as resp:
            with open(dest_path, "wb") as f:
                while True:
                    chunk = resp.read(8192)
                    if not chunk:
                        break
                    f.write(chunk)
        return dest_path
