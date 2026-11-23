
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class GailClient:

    def __init__(self):

        self.base_url = "https://gailtenders.in/"

        self.session = requests.Session()

        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Referer": self.base_url
        })

        retry_strategy = Retry(
            total=3,
            backoff_factor=2,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "POST"]
        )

        adapter = HTTPAdapter(max_retries=retry_strategy)

        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

    def get_homepage(self):

        response = self.session.get(
            self.base_url,
            timeout=30
        )

        response.raise_for_status()

        return response

    def post(self, endpoint, data=None, params=None):

        """
        Send a POST request to a GAIL endpoint.
        """

        url = self.base_url.rstrip("/") + "/" + endpoint.lstrip("/")

        response = self.session.post(
            url,
            data=data,
            params=params,
            timeout=45
        )

        response.raise_for_status()

        return response

    def close(self):

        self.session.close()
